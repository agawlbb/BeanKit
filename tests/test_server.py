"""Standalone service acceptance, recovery, permissions, and notification boundaries."""
import asyncio
import copy
from datetime import datetime, timezone, timedelta
import secrets
from types import SimpleNamespace
from unittest.mock import AsyncMock
import uuid

import httpx
import pytest
import pytest_asyncio

from server.beankit.app import create_app, digest, internal_app
from server.beankit.ha import HA, State, HomeAssistantError
from server.beankit.domain import vehicle_operations as operations
from server.beankit.domain.protocol import open_request
from .test_protocol import packet


class FakeHA(HA):
    def __init__(self, directory):
        super().__init__("http://ha.test", "synthetic", directory)
        self.ready = True
        self._states = {"fan.example": State("off", {"friendly_name": "Fan", "percentage": 0}, datetime.now(timezone.utc))}
        self.services.async_call = AsyncMock()

    async def start(self):
        pass

    async def close(self):
        pass


@pytest_asyncio.fixture
async def service(tmp_path):
    ha = FakeHA(tmp_path)
    config = {"public_url": "https://beankit.test", "private_dir": str(tmp_path),
              "setup_credential_hash": digest("setup-synthetic"), "services": {
                  "flightsync": {"credential_hash": digest("service-synthetic"), "capabilities": ["data:flights", "notifications"], "watch_ids": ["a"*32]}}}
    app = create_app(config, ha)
    async with app.router.lifespan_context(app):
        backend = app.state.backend
        backend.runtime["manager"].watches["a"*32] = {
            "name": "Watch", "owner_id": "owner", "secret": "b"*64, "platform": "watch_os", "revision": 1,
            "url": config["public_url"], "remote_url": config["public_url"], "entity": "fan.example",
            "devices": [{"entity": "fan.example", "title": "Fan"}], "panels": [],
            "companion": {"secret": "c"*64}}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://beankit.test") as client:
            result = await client.post("/v1/owner/setup", json={"credential": "setup-synthetic"})
            assert result.status_code == 200
            owner = {"Authorization": "Bearer " + result.json()["token"]}
            yield backend, client, owner


def command(**changes):
    return {"action": "operation_submit", "operation_id": str(uuid.uuid4()), "issued_at_ms": operations.now_ms(),
            "entity": "fan.example", "command": "turn_on", **changes}


@pytest.mark.asyncio
async def test_internal_message_without_credentials_is_durable_and_private(service):
    backend, public, _ = service
    value = {"message": "Synthetic backup complete", "event_id": "backup-1"}
    assert (await public.post("/message", json=value)).status_code == 404
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=internal_app(backend)), base_url="http://beankit:3001") as client:
        first = await client.post("/message", json=value)
        assert first.status_code == 202
        saved = await backend.db.store("deliveries").async_load()
        job = next(iter(saved.values()))
        assert job["message"] == value["message"]
        assert job["destination"] == "phone"
        assert job["watch_id"] == "a" * 32
        assert (await client.post("/message", json=value)).json() == first.json()
        assert (await client.post("/message", json={**value, "message": "Changed"})).status_code == 409
        assert (await client.post("/v1/owner/watches", json={})).status_code == 404
        assert (await client.post("/message", json={"message": "Watch alert", "destination": "watch"})).status_code == 202
        assert len(backend.deliveries) == 2
        assert (await client.post("/message", json={"message": "Bad", "ttl_seconds": 0})).status_code == 400
        assert (await client.post("/message", json={})).status_code == 400
        backend.runtime["manager"].watches.clear()
        assert (await client.post("/message", json={"message": "No recipient"})).status_code == 503
        assert len(backend.deliveries) == 2


@pytest.mark.asyncio
async def test_internal_message_deduplicates_phone_and_bounds_queue(service):
    backend, _, _ = service
    backend.runtime["manager"].watches["d" * 32] = copy.deepcopy(backend.runtime["manager"].watches["a" * 32])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=internal_app(backend)), base_url="http://beankit:3001") as client:
        result = await client.post("/message", json={"message": "One phone"})
        assert result.status_code == 202
        assert len(result.json()["ids"]) == 1
        backend.deliveries.update({str(i): {} for i in range(4095)})
        assert (await client.post("/message", json={"message": "Full"})).status_code == 503


@pytest.mark.asyncio
@pytest.mark.parametrize("destination", ["phone", "watch"])
async def test_delivered_message_has_mark_read_category_and_phone_only_extension(service, destination):
    backend, _, _ = service
    field = "push_registration" if destination == "phone" else "command_push_registration"
    backend.runtime["manager"].watches["a" * 32][field] = {
        "destination": destination, "device_token": "d" * 64, "environment": "production"}
    backend.runtime["push"].send = AsyncMock(return_value={"http_status": 202, "apns_status": 200})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=internal_app(backend)), base_url="http://beankit:3001") as client:
        assert (await client.post("/message", json={"message": "Unread test", "destination": destination})).status_code == 202
    for _ in range(100):
        messages = [call for call in backend.runtime["push"].send.call_args_list
                    if call.args[1].get("fancontrol", {}).get("notification")]
        if messages:
            break
        await asyncio.sleep(0.02)
    assert len(messages) == 1
    target, payload = messages[0].args
    assert target["destination"] == destination
    assert payload["aps"]["category"] == "BEANKIT_MESSAGE"
    assert payload["aps"].get("mutable-content") == (1 if destination == "phone" else None)
    assert "badge" not in payload["aps"]
    assert payload["fancontrol"]["watch_id"] == "a" * 32
    assert payload["fancontrol"]["update_id"]


@pytest.mark.asyncio
async def test_internal_listener_starts_and_stops_with_backend(tmp_path, monkeypatch):
    monkeypatch.setenv("BEANKIT_INTERNAL_PORT", "0")
    app = create_app({"public_url": "https://beankit.test", "private_dir": str(tmp_path)}, FakeHA(tmp_path))
    async with app.router.lifespan_context(app):
        server = app.state.internal_server
        port = server.servers[0].sockets[0].getsockname()[1]
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
            assert (await client.post("/message", json={"message": "No recipient yet"})).status_code == 503
            assert (await client.get("/health")).status_code == 404
    assert all(not listener.is_serving() for listener in server.servers)


async def submit(client, value, companion=False):
    request = packet("a"*32, "c"*64 if companion else "b"*64, value)
    if companion:
        request["credential"] = "companion"
    return await client.post("/v1/watch/request", json=request)


@pytest.mark.asyncio
async def test_setup_single_use_and_owner_scope(service):
    backend, client, owner = service
    assert (await client.post("/v1/owner/setup", json={"credential": "setup-synthetic"})).status_code == 403
    assert (await client.post("/v1/owner/watches", json={})).status_code == 401
    assert (await client.post("/v1/owner/watches", json={}, headers=owner)).json()["watches"][0]["name"] == "Watch"
    assert (await client.post("/v1/watch/request", content=b"{}", headers={"Content-Type": "text/plain"})).status_code == 415
    assert (await client.post("/v1/watch/request", json={"oversized": "x"*25000})).status_code == 413


@pytest.mark.asyncio
async def test_acceptance_persisted_before_dispatch_and_duplicate_id(service):
    backend, client, _ = service
    value = command()
    async def dispatch(*args, **kwargs):
        saved = await backend.runtime["operation_store"].async_load()
        assert saved["operations"][0]["id"] == value["operation_id"]
    backend.ha.services.async_call.side_effect = dispatch
    assert (await submit(client, value)).status_code == 200
    assert (await submit(client, value)).status_code == 200
    assert (await submit(client, {**value, "command": "turn_off"})).status_code == 403
    assert len(backend.runtime["vehicle_operations"]) == 1
    saved = await backend.runtime["operation_store"].async_load()
    assert saved["operations"][0]["timing"]["accepted_ms"] >= saved["operations"][0]["timing"]["received_ms"]


@pytest.mark.asyncio
async def test_unavailable_ha_does_not_block_durable_acceptance(service):
    backend, client, _ = service
    backend.ha.ready = False
    assert (await submit(client, command())).status_code == 200
    backend.ha.services.async_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_storage_never_dispatches(service, monkeypatch):
    backend, client, _ = service
    monkeypatch.setattr(backend.runtime["operation_store"], "async_save", AsyncMock(side_effect=OSError("synthetic disk error")))
    with pytest.raises(OSError):
        await submit(client, command())
    await asyncio.sleep(0)
    backend.ha.services.async_call.assert_not_awaited()
    monkeypatch.undo()


@pytest.mark.asyncio
async def test_cancel_before_submit_and_recovery(service):
    backend, client, _ = service
    value = command()
    await submit(client, {"action": "operation_cancel", "operation_id": value["operation_id"]})
    saved = await backend.runtime["operation_store"].async_load()
    backend.runtime["operation_cancellations"] = {}
    await operations.restore(backend.ha, backend.runtime, saved)
    await submit(client, value)
    assert not backend.runtime["vehicle_operations"]
    backend.ha.services.async_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_phone_observation_key_cannot_submit_commands(service):
    _, client, _ = service
    assert (await submit(client, command(), companion=True)).status_code == 403
    assert (await submit(client, {"action": "flight_snapshot"}, companion=True)).status_code == 200


@pytest.mark.asyncio
async def test_configuration_revision_and_target_revocation(service):
    backend, client, owner = service
    update = {"watch_id": "a"*32, "revision": 1, "entities": ["fan.example"], "panels": [], "active": "fan.example"}
    assert (await client.post("/v1/owner/configure", json=update, headers=owner)).status_code == 200
    assert (await client.post("/v1/owner/configure", json=update, headers=owner)).status_code == 409
    await submit(client, command())
    op = next(iter(backend.runtime["vehicle_operations"].values()))
    assert (await client.post("/v1/owner/revoke", json={"watch_id": "a"*32}, headers=owner)).status_code == 200
    assert not await operations.valid(backend.ha, backend.runtime, op)
    assert (await submit(client, {"action": "config"})).status_code == 403


@pytest.mark.asyncio
async def test_freshness_and_disconnected_cache_cannot_confirm(service):
    backend, _, _ = service
    op = {"panel": {"type": "device", "entity": "fan.example"}, "command": "turn_on"}
    backend.ha._states["fan.example"] = State("on", {}, datetime.now(timezone.utc) - timedelta(minutes=5))
    assert not operations.matches(backend.ha, op)
    backend.ha._states["fan.example"].last_updated = datetime.now(timezone.utc)
    assert operations.matches(backend.ha, op)
    backend.ha.ready = False
    assert not operations.matches(backend.ha, op)


@pytest.mark.asyncio
async def test_flight_publish_idempotency_scope_and_expiry(service):
    backend, client, _ = service
    value = {"event_id": "flights:1", "watch_id": "a"*32, "type": "flights", "version": 1, "revision": 1,
             "payload": {"version": 1, "available": False, "flights": []}}
    headers = {"Authorization": "Bearer service-synthetic"}
    assert (await client.post("/v1/services/data", json=value)).status_code == 401
    assert (await client.post("/v1/services/data", json={**value, "watch_id": "d"*32}, headers=headers)).status_code == 403
    first = await client.post("/v1/services/data", json=value, headers=headers)
    assert first.status_code == 202
    assert (await client.post("/v1/services/data", json=value, headers=headers)).json()["id"] == first.json()["id"]
    assert (await client.post("/v1/services/data", json={**value, "revision": 2}, headers=headers)).status_code == 409
    assert (await client.post("/v1/services/data", json={**value, "event_id": "flights:0"}, headers=headers)).status_code == 409
    backend.state["data"]["a"*32]["flights"]["expires"] = 0
    assert backend.flight_snapshot("a"*32)["available"] is False
    assert backend.flight_snapshot("a"*32)["beankit_configured"] is True


@pytest.mark.asyncio
async def test_flight_source_lease_expires_even_when_a_delayed_delivery_has_ttl_remaining(service):
    backend, client, _ = service
    now = datetime.now(timezone.utc)
    source = now - timedelta(minutes=30)
    deadline = now + timedelta(minutes=35)
    value = {"event_id": "flights:lease", "watch_id": "a"*32, "type": "flights", "version": 1,
             "revision": 1, "ttl_seconds": 3900, "payload": {"version": 1, "available": True,
             "flights": [], "source_last_success": source.isoformat(), "source_valid_until": deadline.isoformat()}}
    headers = {"Authorization": "Bearer service-synthetic"}
    assert (await client.post("/v1/services/data", json=value, headers=headers)).status_code == 202
    assert backend.flight_snapshot("a"*32)["available"] is True
    from unittest.mock import patch
    with patch("server.beankit.app.time.time", return_value=deadline.timestamp()):
        assert backend.state["data"]["a"*32]["flights"]["expires"] > deadline.timestamp()
        assert backend.flight_snapshot("a"*32)["available"] is False
    assert backend.state["data"]["a"*32]["flights"]["payload"]["available"] is True
    for bad in ("invalid", source.isoformat(), (source+timedelta(hours=13)).isoformat()):
        rejected = copy.deepcopy(value)
        rejected["payload"]["source_valid_until"] = bad
        rejected.update(event_id="flights:bad-"+str(uuid.uuid4()), revision=2)
        assert (await client.post("/v1/services/data", json=rejected, headers=headers)).status_code == 400


@pytest.mark.asyncio
async def test_notification_saved_and_watch_route_is_separate(service):
    backend, client, _ = service
    value = {"event_id": "alert:1", "watch_id": "a"*32, "destination": "watch", "message": "Synthetic failure"}
    result = await client.post("/v1/services/notifications", json=value, headers={"Authorization": "Bearer service-synthetic"})
    assert result.status_code == 202
    saved = await backend.db.store("deliveries").async_load()
    assert saved["flightsync:alert:1"]["destination"] == "watch"
    assert saved["flightsync:alert:1"]["status"] == "pending"
    assert (await submit(client, {"action": "push_register", "purpose": "command_outcomes", "device_token": "e"*64, "environment": "sandbox"})).status_code == 200
    assert (await submit(client, {"action": "companion_push_register", "device_token": "f"*64, "environment": "sandbox"}, companion=True)).status_code == 200
    watch = backend.runtime["manager"].watches["a"*32]
    assert watch["command_push_registration"]["device_token"] == "e"*64
    assert watch["push_registration"]["device_token"] == "f"*64


@pytest.mark.asyncio
async def test_websocket_failure_clears_pending_without_retry(tmp_path):
    ha = HA("https://ha.test", "synthetic", tmp_path)
    ha.ws = SimpleNamespace(closed=False, send_json=AsyncMock(side_effect=OSError("lost")))
    with pytest.raises(HomeAssistantError):
        await ha.request("get_states")
    assert not ha.pending
    ha.ws.send_json.assert_awaited_once()


def phone_pair_request(backend, installation='d'*32, **configuration):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from server.beankit.domain.protocol import encode
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    created = backend.runtime['manager'].create(encode(key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)))
    return key, created, {'code': created['code'], 'fingerprint': created['fingerprint'],
                         'installation_id': installation, 'configuration': {'entities': ['fan.example'], 'panels': [], 'active': 'fan.example', **configuration}}


@pytest.mark.asyncio
async def test_phone_pair_owner_only_encrypted_and_preserves_configuration(service):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from server.beankit.domain.protocol import decode
    import json
    backend, client, owner = service
    key, created, request = phone_pair_request(backend, panels=[{'type': 'fan', 'id': 'office', 'name': 'Office', 'fan_entity': 'fan.example'}],
        active='panel.office', settings={'order': ['panel.office', 'fan.example'], 'headset': 'Headset'})
    assert (await client.post('/v1/owner/pair_phone', json=request)).status_code == 401
    assert (await client.post('/v1/owner/pair_phone', json={**request, 'fingerprint': '0'*12}, headers=owner)).status_code == 400
    response = await client.post('/v1/owner/pair_phone', json=request, headers=owner)
    assert response.json() == {'watch_id': 'd'*32}
    assert len(backend.runtime['manager'].watches) == 2
    wrapped = backend.runtime['manager'].poll(created['device_token'])['envelope']
    secret = key.decrypt(decode(wrapped['wrapped_key']), padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    payload = json.loads(AESGCM(secret).decrypt(decode(wrapped['iv']), decode(wrapped['ciphertext']), created['code'].encode()))
    assert payload['watch_id'] == 'd'*32 and payload['entity'] == ''
    assert payload['devices'][1]['panel']['name'] == 'Office'
    assert payload['companion_settings']['order'] == ['panel.office', 'fan.example']
    assert payload['token'] not in response.text
    assert (await backend.db.store('devices').async_load())['watches']['d'*32]['secret'] == payload['token']
    assert (await backend.db.store('owner').async_load())['phone_watches']['d'*32] == 'd'*32
    backend.ha.services.async_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_phone_pair_lost_response_and_restarted_session_preserve_newer_edits(service):
    backend, client, owner = service
    _, created, request = phone_pair_request(backend)
    first = await client.post('/v1/owner/pair_phone', json=request, headers=owner)
    original = copy.deepcopy(backend.runtime['manager'].watches['d'*32])
    assert (await client.post('/v1/owner/pair_phone', json=request, headers=owner)).json() == first.json()
    backend.runtime['manager'].sessions.clear()  # Server/watch restart loses temporary session, not durable ownership.
    backend.state = await backend.db.store('owner').async_load()
    backend.runtime['manager'].watches = (await backend.db.store('devices').async_load())['watches']
    backend.runtime['manager'].watches['d'*32]['name'] = 'Edited later'
    _, _, fresh = phone_pair_request(backend, active='')
    assert (await client.post('/v1/owner/pair_phone', json=fresh, headers=owner)).status_code == 200
    watch = backend.runtime['manager'].watches['d'*32]
    assert watch['secret'] == original['secret'] and watch['entity'] == '' and watch['name'] == 'Edited later'
    assert len(backend.runtime['manager'].watches) == 2
    assert (await client.post('/v1/owner/revoke', json={'watch_id': 'd'*32}, headers=owner)).status_code == 200
    _, _, fresh = phone_pair_request(backend)
    assert (await client.post('/v1/owner/pair_phone', json=fresh, headers=owner)).status_code == 409
    assert 'd'*32 not in backend.runtime['manager'].watches


@pytest.mark.asyncio
async def test_phone_pair_rejects_invalid_roles_collision_and_expiry(service):
    backend, client, owner = service
    for overrides in [{'entities': ['lock.front']},
                      {'panels': [{'type': 'fan', 'fan_entity': 'switch.example'}]},
                      {'settings': {'order': ['fan.other'], 'headset': 'Headset'}}]:
        _, _, request = phone_pair_request(backend, **overrides)
        assert (await client.post('/v1/owner/pair_phone', json=request, headers=owner)).status_code == 400
    _, _, request = phone_pair_request(backend, installation='a'*32)
    assert (await client.post('/v1/owner/pair_phone', json=request, headers=owner)).status_code == 409
    _, created, request = phone_pair_request(backend)
    backend.runtime['manager'].sessions[created['code']]['expires_at'] = 0
    assert (await client.post('/v1/owner/pair_phone', json=request, headers=owner)).status_code == 400
    assert len(backend.runtime['manager'].watches) == 1


@pytest.mark.asyncio
async def test_phone_pair_persistence_failure_has_no_credential_or_approval(service):
    backend, client, owner = service
    _, created, request = phone_pair_request(backend)
    original = backend.persist_acceptance
    backend.persist_acceptance = AsyncMock(side_effect=OSError('synthetic storage failure'))
    with pytest.raises(OSError):
        await client.post('/v1/owner/pair_phone', json=request, headers=owner)
    assert 'd'*32 not in backend.runtime['manager'].watches
    assert 'phone_watches' not in backend.state
    assert backend.runtime['manager'].poll(created['device_token']) == {'status': 'pending'}
    backend.persist_acceptance = original
    assert (await client.post('/v1/owner/pair_phone', json=request, headers=owner)).status_code == 200


@pytest.mark.asyncio
async def test_phone_enrollment_diagnostics_do_not_log_private_values(service, caplog):
    import logging
    backend, client, owner = service
    _, _, request = phone_pair_request(backend)
    backend.persist_acceptance = AsyncMock(side_effect=ValueError('synthetic-private-credential-and-url'))
    with caplog.at_level(logging.WARNING):
        result = await client.post('/v1/owner/pair_phone', json=request, headers=owner)
    assert result.status_code == 400
    assert 'Phone enrollment rejected: panel_or_envelope_invalid' in caplog.text
    for private in ['synthetic-private-credential-and-url', owner['Authorization'], request['code'], request['installation_id'], request['fingerprint']]:
        assert private not in caplog.text


@pytest.mark.asyncio
async def test_phone_migration_keeps_missing_legacy_roles_without_dispatch(service):
    backend, client, owner = service
    backend.ha.ready = False
    panel = {'type': 'work_morning', 'id': 'morning', 'name': 'Work Morning',
             'battery_entity': 'sensor.removed_battery', 'climate_entity': 'climate.removed_car',
             'script_entity': 'script.removed_morning'}
    _, _, request = phone_pair_request(backend, entities=['fan.removed'], panels=[panel], active='panel.morning')
    result = await client.post('/v1/owner/pair_phone', json=request, headers=owner)
    assert result.status_code == 200
    watch = backend.runtime['manager'].watches['d'*32]
    assert watch['devices'] == [{'entity': 'fan.removed', 'title': 'fan.removed'}]
    assert watch['panels'][0]['climate_entity'] == 'climate.removed_car'
    assert not watch.get('active_panel')
    backend.ha.services.async_call.assert_not_awaited()
    linked = (await client.post('/v1/owner/link', json={'watch_id': 'd'*32}, headers=owner)).json()
    snapshot_request = packet('d'*32, linked['token'], {'action': 'companion_snapshot'})
    snapshot_request['credential'] = 'companion'
    assert (await client.post('/v1/watch/request', json=snapshot_request)).status_code == 200
    backend.ha.services.async_call.assert_not_awaited()
    # Ordinary configuration edits still reject missing entities: this is only
    # preservation of the owner's existing OS-connected watch configuration.
    backend.ha.ready = True
    result = await client.post('/v1/owner/configure', headers=owner, json={
        'watch_id': 'd'*32, 'revision': 1, 'entities': ['fan.removed'], 'panels': [], 'active': 'fan.removed'})
    assert result.status_code == 400
    assert watch['revision'] == 1
    assert backend.runtime['manager'].watches['a'*32]['secret'] == 'b'*64


@pytest.mark.asyncio
async def test_server_cannot_select_and_ignores_legacy_opening_tile(service):
    backend, client, owner = service
    watch = backend.runtime['manager'].watches['a'*32]
    watch['active_panel'] = 'obsolete'
    from server.beankit.domain.panels import configuration
    assert configuration(watch)['entity'] == ''
    response = await client.post('/v1/services/selection', json={'active': 'fan.example'})
    assert response.status_code == 410
    response = await client.post('/v1/owner/configure', headers=owner, json={
        'watch_id': 'a'*32, 'revision': watch['revision'], 'entities': ['fan.example'],
        'panels': [], 'active': 'fan.unapproved'})
    assert response.status_code == 200
    assert not watch.get('active_panel') and watch['entity'] == ''
    response = await client.post('/v1/owner/configuration', headers=owner, json={'watch_id': 'a'*32})
    assert 'active' not in response.json()
    backend.ha.services.async_call.assert_not_awaited()


def test_flight_meal_validation():
    from server.beankit.app import flight_data
    value = {"version": 1, "available": True, "flights": [
        {"number": "AA1", "city_pair": "CLT → BOS", "departure": "2026-12-27T12:00:00Z",
         "arrival": "2026-12-27T14:00:00Z", "meal": "Breakfast"}]}
    flight_data(value)
    for meal in (None, "", "Midnight"):
        value["flights"][0]["meal"] = meal
        flight_data(value)
    for meal in (42, {}, "x" * 161):
        value["flights"][0]["meal"] = meal
        with pytest.raises(ValueError, match="Invalid flight field"):
            flight_data(value)
