"""Event scheduling, restart recovery and scoped refreshes with synthetic sources."""
import asyncio
import copy
from datetime import datetime, timezone
import time
import socket
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from server.beankit.app import create_app
from server.beankit.events import Changes
from server.beankit.rules import CAR, CABLE, LIMIT, AMPS, Rules
from server.beankit.ha import State
from .test_rules import prepare, observation
from .test_server import service, FakeHA, submit
from .test_protocol import packet


@pytest.mark.asyncio
async def test_change_during_work_is_not_cleared_and_idle_wait_has_no_timeout():
    changes = Changes()
    revision = changes.revision
    changes.notify()  # arrives while worker is processing its previous claim
    await asyncio.wait_for(changes.wait(revision), .1)
    task = asyncio.create_task(changes.wait(changes.revision))
    await asyncio.sleep(.02)
    assert not task.done()
    changes.notify()
    await asyncio.wait_for(task, .1)


@pytest.mark.asyncio
async def test_idle_rules_only_run_again_on_a_change(service):
    b, r = await prepare(service)
    r.tick = AsyncMock()
    b.flight_snapshot = lambda _: {'available': False}
    r.task = asyncio.create_task(r.run())
    try:
        await asyncio.sleep(.03)
        assert r.tick.await_count == 1
        r.changes.notify()
        await asyncio.sleep(.03)
        assert r.tick.await_count == 2
    finally:
        await r.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('kind,zone', [('home', 'zone.home'), ('work', 'zone.work_parking')])
async def test_limit_delivery_is_durable_without_plug_or_confirmation_gates(service, kind, zone):
    b, r = await prepare(service)
    observation(b, CAR, 'parked', latitude=34, longitude=-83)
    observation(b, zone, '0', latitude=34, longitude=-83, radius=100)
    observation(b, CABLE, 'off')  # a power/cable report never blocks the limit
    observation(b, LIMIT, '80')
    observation(b, AMPS, '16', max=16)
    observation(b, 'weather.nws_35_214_80_943_kclt', 'sunny', temperature=45, temperature_unit='°F')
    field = 'next_trip_start' if kind == 'home' else 'next_trip_end'
    trip_time = datetime.fromtimestamp(time.time()+3600, timezone.utc).isoformat()
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {field: trip_time}}
    b.rule_notification = AsyncMock()
    async def dispatched(*args, **kwargs):
        saved = await b.db.store('rules').async_load()
        job = next(iter(saved['jobs'].values()))
        assert job['actions'][0]['sent']
        observation(b, LIMIT, '95')
    b.ha.call_service = AsyncMock(side_effect=dispatched)
    await r.schedule(f'{kind}:synthetic:95', [r.action(LIMIT, 95)], zone, 'Charging')
    identity = next(iter(r.state['jobs']))
    await r.execute(identity)
    assert r.state['jobs'][identity]['status'] == 'completed'
    assert 'verification' not in r.state['jobs'][identity]
    assert b.ha.call_service.await_count == 1
    restored = Rules(b)
    restored.state = await b.db.store('rules').async_load()
    assert restored.state['jobs'][identity]['status'] == 'completed'
    await r.schedule(f'{kind}:synthetic:95', [r.action(LIMIT, 95)], zone, 'Charging')
    assert len(r.state['jobs']) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize('zone', ['zone.home', 'zone.work_parking'])
async def test_home_ignores_location_and_work_waits_for_arrival(service, zone):
    b, r = await prepare(service)
    observation(b, CAR, 'elsewhere', latitude=35, longitude=-82)
    observation(b, zone, '0', latitude=34, longitude=-83, radius=100)
    b.rule_notification = AsyncMock()
    b.ha.call_service = AsyncMock()
    kind = 'home' if zone == 'zone.home' else 'work'
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'next_trip_start': 'future', 'next_trip_end': 'future'}}
    await r.schedule(f'{kind}:trip:95', [r.action(LIMIT, 95)], zone, 'Charging')
    identity = next(iter(r.state['jobs']))
    await r.execute(identity)
    assert r.state['jobs'][identity]['status'] == ('completed' if kind == 'home' else 'pending')
    if kind == 'work':
        assert r.state['jobs'][identity]['waiting_for_work']
        b.ha.call_service.assert_not_awaited()
        observation(b, CAR, 'parked', latitude=34, longitude=-83)
        await r.execute(identity)
    assert r.state['jobs'][identity]['status'] == 'completed'
    b.ha.call_service.assert_awaited_once()
    b.rule_notification.assert_not_awaited()
    await r.schedule(f'{kind}:trip:100', [r.action(LIMIT, 100)], zone, 'Charging')
    assert len(r.state['jobs']) == 2


@pytest.mark.asyncio
async def test_verification_never_dispatches_or_wakes_and_revocation_cancels(service):
    b, r = await prepare(service)
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'next_trip_start': 'trip'}}
    await r.schedule('home:trip:95', [r.action(LIMIT, 95)], 'zone.home', 'Charging')
    identity = next(iter(r.state['jobs']))
    job = r.state['jobs'][identity]
    job.update(verify_at=time.time(), verification='pending', status='completed')
    observation(b, LIMIT, '80')
    b.ha.call_service = AsyncMock()
    b.rule_notification = AsyncMock()
    await r.verify(identity)
    assert job['verification'] == 'incorrect'
    b.rule_notification.assert_awaited_once()
    await r.verify(identity)
    b.rule_notification.assert_awaited_once()
    b.ha.call_service.assert_not_awaited()
    job['verification'] = 'pending'
    b.runtime['manager'].watches['a'*32]['secret'] = 'revoked'
    await r.verify(identity)
    assert job['verification'] == 'cancelled'
    b.rule_notification.assert_awaited_once()


@pytest.mark.asyncio
async def test_work_capacity_checks_every_five_minutes_and_stop_after_unplug(service):
    b, r = await prepare(service)
    now = time.time()
    observation(b, CAR, 'parked', latitude=34, longitude=-83)
    observation(b, 'zone.work_parking', '0', latitude=34, longitude=-83, radius=100)
    observation(b, CABLE, 'on')
    observation(b, AMPS, '16', max=32)
    end = datetime.fromtimestamp(now+23*3600, timezone.utc).isoformat()
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'on_trip': True, 'next_trip_end': end}}
    await r.tick(now)
    assert len(r.state['jobs']) == 1
    observation(b, AMPS, '16', max=48)
    await r.tick(now+299)
    assert len(r.state['jobs']) == 1
    await r.tick(now+300)
    assert len(r.state['jobs']) == 2
    observation(b, CABLE, 'off')
    await r.tick(now+600)
    observation(b, CABLE, 'on')
    observation(b, AMPS, '16', max=64)
    await r.tick(now+900)
    assert len(r.state['jobs']) == 2
    assert next(iter(r.state['monitors'].values()))['stopped']


@pytest.mark.asyncio
async def test_subscription_coalesces_inflight_changes_and_scopes_revocation(service):
    b, _, _ = service
    q = b.updates.subscribe('a'*32, 'c'*64)
    await q.get()
    b.updates.publish({'flights'}, 'd'*32)
    assert q.empty()
    b.updates.publish({'flights'}, 'a'*32)
    b.updates.publish({'configuration'}, 'a'*32)
    assert await q.get() == {'flights', 'configuration'}
    b.runtime['manager'].watches['a'*32].pop('companion')
    b.updates.publish({'observations'})
    assert await q.get() == {'revoked'}
    b.updates.subscribers.pop(q)


@pytest.mark.asyncio
async def test_background_ack_cannot_clear_newer_or_other_topic_changes(service):
    b, client, _ = service
    watch = b.runtime['manager'].watches['a'*32]
    watch['refresh_versions'] = {'flights': 2, 'configuration': 3}
    result = await submit(client, {'action': 'refresh_ack', 'versions': {'flights': 1}}, companion=True)
    assert result.status_code == 200
    assert watch['refresh_versions'] == {'flights': 2, 'configuration': 3}
    await submit(client, {'action': 'refresh_ack', 'versions': {'flights': 2}}, companion=True)
    assert watch['refresh_versions'] == {'configuration': 3}


def test_foreground_socket_requires_scoped_auth_and_rejects_command_credentials(tmp_path):
    app = create_app({'public_url': 'https://beankit.test', 'private_dir': str(tmp_path)}, FakeHA(tmp_path))
    with TestClient(app) as client:
        app.state.backend.runtime['manager'].watches['a'*32] = {'secret': 'b'*64, 'companion': {'secret': 'c'*64}}
        with client.websocket_connect('/v1/events') as ws:
            request = packet('a'*32, 'c'*64, {'action': 'events_subscribe'})
            request['credential'] = 'companion'
            ws.send_json(request)
            assert 'flights' in ws.receive_json()['topics']
        with client.websocket_connect('/v1/events') as ws:
            ws.send_json(packet('a'*32, 'b'*64, {'action': 'events_subscribe'}))
            assert ws.receive()['type'] == 'websocket.close'


@pytest.mark.asyncio
async def test_restart_restores_due_verification_without_dispatch(service):
    b, r = await prepare(service)
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'next_trip_start': 'trip'}}
    await r.schedule('home:trip:95', [r.action(LIMIT, 95)], 'zone.home', 'Charging')
    identity = next(iter(r.state['jobs']))
    r.state['jobs'][identity].update(status='completed', verify_at=time.time() - 1, verification='pending')
    await r.save()
    observation(b, LIMIT, '80')
    notified = asyncio.Event()
    async def notification(*args):
        notified.set()
    b.rule_notification = AsyncMock(side_effect=notification)
    b.ha.call_service = AsyncMock()
    restored = Rules(b)
    await restored.start()
    try:
        await asyncio.wait_for(notified.wait(), 1)
        assert restored.state['jobs'][identity]['verification'] == 'incorrect'
        restored.changes.notify()
        await asyncio.sleep(.02)
        b.rule_notification.assert_awaited_once()
        b.ha.call_service.assert_not_awaited()
    finally:
        await restored.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('kind', ['home', 'work'])
async def test_missing_location_does_not_expire_home_or_pending_work(service, kind):
    b, r = await prepare(service)
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'next_trip_start': 'trip', 'next_trip_end': 'trip'}}
    b.rule_notification = AsyncMock()
    b.ha.call_service = AsyncMock()
    await r.schedule(f'{kind}:trip:95', [r.action(LIMIT, 95)], 'zone.'+('home' if kind == 'home' else 'work_parking'), 'Charging')
    identity = next(iter(r.state['jobs']))
    deadline = time.time() - .1
    r.state['jobs'][identity]['deadline'] = deadline
    await r.execute(identity)
    assert r.state['jobs'][identity]['status'] == ('completed' if kind == 'home' else 'pending')
    if kind == 'work':
        assert r.state['jobs'][identity]['waiting_for_work']
        b.ha.call_service.assert_not_awaited()
    else:
        b.ha.call_service.assert_awaited_once()
    b.rule_notification.assert_not_awaited()


@pytest.mark.asyncio
async def test_real_websocket_transport_supports_owner_and_changes(tmp_path):
    import aiohttp
    import uvicorn
    from server.beankit.app import digest
    app = create_app({'public_url': 'https://beankit.test', 'private_dir': str(tmp_path)}, FakeHA(tmp_path))
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0)); listener.listen(); listener.setblocking(False)
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level='critical', ws_max_size=24576, ws_max_queue=4))
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        async with asyncio.timeout(5):
            while not server.started:
                if task.done():
                    await task
                await asyncio.sleep(.01)
        backend = app.state.backend
        backend.state['credential_hash'] = digest('synthetic-owner')
        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(f'http://127.0.0.1:{port}/v1/events', headers={'Authorization': 'Bearer synthetic-owner'}) as ws:
                await ws.send_json({})
                assert 'configuration' in (await ws.receive_json())['topics']
                backend.changed(topics=('flights',))
                assert (await ws.receive_json())['topics'] == ['flights']
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, 5)
        listener.close()


@pytest.mark.asyncio
async def test_failed_alert_enqueue_is_durable_and_recovered_once(service):
    b, r = await prepare(service)
    b.rule_notification = AsyncMock(side_effect=OSError('synthetic queue write failure'))
    with pytest.raises(OSError):
        await r.notify('synthetic-alert', 'Charging', 'Synthetic verification failure')
    saved = await b.db.store('rules').async_load()
    assert 'synthetic-alert' in saved['alerts']
    recovered = asyncio.Event()
    async def notification(*args):
        recovered.set()
    b.rule_notification = AsyncMock(side_effect=notification)
    b.ha.call_service = AsyncMock()
    restored = Rules(b)
    await restored.start()
    try:
        await asyncio.wait_for(recovered.wait(), 1)
        restored.changes.notify()
        await asyncio.sleep(.02)
        assert not restored.state['alerts']
        b.rule_notification.assert_awaited_once()
        b.ha.call_service.assert_not_awaited()
    finally:
        await restored.close()


@pytest.mark.asyncio
async def test_restart_preserves_future_preparation_deadline_without_early_reads(service):
    b, r = await prepare(service)
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'next_trip_start': 'trip'}}
    await r.schedule('home:trip:95', [r.action(LIMIT, 95)], 'zone.home', 'Charging')
    identity = next(iter(r.state['jobs']))
    due = time.time() + 3600
    r.state['jobs'][identity].update(not_before=due, deadline=due+180)
    await r.save()
    b.ha.refresh_active = AsyncMock()
    b.ha.call_service = AsyncMock()
    restored = Rules(b)
    await restored.start()
    try:
        await asyncio.sleep(.02)
        assert due in restored.deadlines()
        assert restored.state['jobs'][identity]['deadline'] == due+180
        b.ha.refresh_active.assert_not_awaited()
        b.ha.call_service.assert_not_awaited()
    finally:
        await restored.close()


@pytest.mark.asyncio
async def test_supersession_during_verification_read_suppresses_stale_alert(service):
    b, r = await prepare(service)
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'next_trip_start': 'trip'}}
    await r.schedule('home:trip:95', [r.action(LIMIT, 95)], 'zone.home', 'Charging')
    identity = next(iter(r.state['jobs']))
    job = r.state['jobs'][identity]
    job.update(status='completed', verify_at=time.time()-1, verification='pending')
    observation(b, LIMIT, '80')
    async def replaced_during_read(_):
        job['verification'] = 'superseded'
    r.refresh = AsyncMock(side_effect=replaced_during_read)
    b.rule_notification = AsyncMock()
    await r.verify(identity)
    assert job['verification'] == 'cancelled'
    b.rule_notification.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('kind', ['home', 'amps'])
async def test_higher_target_supersedes_old_dispatch_waiting_for_lock(service, kind):
    b, r = await prepare(service)
    field = 'next_trip_start' if kind == 'home' else 'next_trip_end'
    entity, original, replacement = (LIMIT, 95, 100) if kind == 'home' else (AMPS, 16, 32)
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {field: 'trip'}}
    observation(b, CAR, 'home', latitude=34, longitude=-83)
    observation(b, 'zone.home', '0', latitude=34, longitude=-83, radius=100)
    observation(b, LIMIT, '80')
    observation(b, AMPS, '8', max=32)
    observation(b, CABLE, 'on')
    b.ha.call_service = AsyncMock()
    b.rule_notification = AsyncMock()
    await r.schedule(f'{kind}:trip:{original}', [r.action(entity, original)], 'zone.home', 'Charging')
    previous = next(iter(r.state['jobs']))
    await r.dispatch_lock.acquire()
    task = asyncio.create_task(r.execute(previous))
    try:
        async with asyncio.timeout(1):
            while not r.state['jobs'][previous]['actions'][0].get('sent'):
                await asyncio.sleep(.001)
        await r.schedule(f'{kind}:trip:{replacement}', [r.action(entity, replacement)], 'zone.home', 'Charging')
    finally:
        r.dispatch_lock.release()
    await asyncio.wait_for(task, 1)
    assert r.state['jobs'][previous]['status'] == 'cancelled'
    b.ha.call_service.assert_not_awaited()
    b.rule_notification.assert_not_awaited()
