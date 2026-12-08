"""SetPanel forwards one silent phone notification without storing selection."""
import copy
from unittest.mock import AsyncMock

import pytest

from .test_server import service


def configure(backend):
    backend.config['rules'] = {'enabled': False, 'watch_id': 'a' * 32}
    watch = backend.runtime['manager'].watches['a' * 32]
    watch['panels'] = [
        {'id': identity, 'type': 'fan', 'name': identity, 'fan_entity': 'fan.example'}
        for identity in ('fan', 'any_new_panel')]
    watch['push_registration'] = {'destination': 'phone', 'device_token': 'd' * 64, 'environment': 'production'}
    backend.runtime['push_settings'] = {'enabled': True, 'team_id': 'SYNTHETIC1', 'key_id': 'SYNTHETIC2'}
    push = backend.runtime['push']
    push.send = AsyncMock(return_value={'http_status': 202})
    return watch, push


@pytest.mark.asyncio
@pytest.mark.parametrize('identity', ['fan', 'any_new_panel'])
async def test_any_approved_id_forwards_without_auth_body_or_server_selection(service, identity):
    backend, client, _ = service
    watch, push = configure(backend)
    before = copy.deepcopy(watch)
    deliveries = copy.deepcopy(backend.deliveries)
    persisted = await backend.db.store('devices').async_load()
    result = await client.post('/v1/webhooks/SetPanel?' + identity)
    assert result.status_code == 204 and not result.content
    push.send.assert_awaited_once()
    target, payload = push.send.call_args.args
    options = push.send.call_args.kwargs
    assert target == watch['push_registration']
    assert payload['aps'] == {'content-available': 1}
    assert payload['fancontrol']['panel_id'] == identity
    assert payload['fancontrol']['watch_id'] == 'a' * 32
    assert payload['fancontrol']['update_id'] == options['update_id']
    assert payload['fancontrol']['sent_at_ms'] > 0
    assert options['push_type'] == 'background' and options['current']()
    assert watch == before and backend.deliveries == deliveries
    assert await backend.db.store('devices').async_load() == persisted
    backend.ha.services.async_call.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('query', ['', 'unknown', 'panel.fan', 'panel_id=fan', 'fan&other', 'Fan', 'x' * 41])
async def test_bad_or_unapproved_ids_never_send(service, query):
    backend, client, _ = service
    _, push = configure(backend)
    assert (await client.post('/v1/webhooks/SetPanel?' + query)).status_code == 400
    push.send.assert_not_awaited()
    backend.ha.services.async_call.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('change', ['no_route', 'revoked', 'no_companion', 'watch_destination', 'disabled'])
async def test_unavailable_phone_has_no_fallback_or_queue(service, change):
    backend, client, _ = service
    watch, push = configure(backend)
    if change == 'no_route': backend.config.pop('rules')
    if change == 'revoked': backend.runtime['manager'].watches.clear()
    if change == 'no_companion': watch.pop('companion')
    if change == 'watch_destination': watch['push_registration']['destination'] = 'watch'
    if change == 'disabled': backend.runtime['push_settings']['enabled'] = False
    assert (await client.post('/v1/webhooks/SetPanel?fan')).status_code == 503
    push.send.assert_not_awaited()
    assert not backend.deliveries


@pytest.mark.asyncio
@pytest.mark.parametrize('status', [0, 409, 410, 502, 503])
async def test_unknown_or_failed_apns_response_is_not_retried(service, status):
    backend, client, _ = service
    _, push = configure(backend)
    push.send.return_value = {'http_status': status}
    assert (await client.post('/v1/webhooks/SetPanel?fan')).status_code == 503
    push.send.assert_awaited_once()
    assert not backend.deliveries


@pytest.mark.asyncio
async def test_revocation_during_signing_prevents_send_and_get_is_not_a_command(service):
    backend, client, _ = service
    watch, push = configure(backend)

    async def signing(*args, **kwargs):
        watch['companion']['secret'] = 'e' * 64
        assert not kwargs['current']()
        return {'http_status': 409}

    push.send.side_effect = signing
    assert (await client.get('/v1/webhooks/SetPanel?fan')).status_code == 405
    push.send.assert_not_awaited()
    assert (await client.post('/v1/webhooks/SetPanel?fan')).status_code == 503
    backend.ha.services.async_call.assert_not_awaited()
