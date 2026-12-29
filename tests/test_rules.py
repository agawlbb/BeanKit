"""Fixed rules use synthetic observations and never issue real physical actions."""
import copy
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from server.beankit.ha import State
from server.beankit.car_automations import iso
from server.beankit.rules import Rules, distance, instant, number, PHONE, PERSON, CAR, CABLE, AMPS, LIMIT
from .test_server import service


def observation(backend, entity, value='on', **attrs):
    backend.ha._states[entity] = State(value, attrs, datetime.now(timezone.utc))


async def prepare(service):
    b, _, _ = service
    b.config['rules'] = {'enabled': True, 'watch_id': 'a'*32}
    r = Rules(b)
    r.state = {'seen': {}, 'jobs': {}}
    r.connected = True
    return b, r


@pytest.mark.asyncio
async def test_location_time_and_trip_changes_never_select_tiles(service):
    b, r = await prepare(service)
    watch = b.runtime['manager'].watches['a'*32]
    before = copy.deepcopy(watch)
    observation(b, PHONE, 'not_home', latitude=34, longitude=-83)
    observation(b, CAR, 'not_home', latitude=34, longitude=-83)
    observation(b, PERSON, 'home', latitude=34, longitude=-83)
    observation(b, 'zone.tadmore_park', '0', latitude=34, longitude=-83, radius=100)
    observation(b, 'zone.work_parking', '0', latitude=35, longitude=-80, radius=100)
    observation(b, CABLE)
    observation(b, 'sensor.baby_blue_shift_state', 'd')
    for hour in (7, 19, 20):
        now = datetime(2026, 12, 2, hour, 30, tzinfo=timezone.utc).timestamp()
        for on_trip in (False, True, False):
            b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'on_trip': on_trip}}
            await r.tick(now)
    assert watch == before
    assert not hasattr(r, 'select')
    b.ha.services.async_call.assert_not_awaited()
    assert {a['entity'] for job in r.state['jobs'].values() for a in job['actions']} == {
        'climate.baby_blue_climate', 'switch.baby_blue_sentry_mode'}


@pytest.mark.asyncio
async def test_home_minimum_and_forecast_failure(service):
    b, r = await prepare(service)
    now = datetime.now(timezone.utc).timestamp()
    observation(b, CAR, 'home', latitude=34, longitude=-83)
    observation(b, 'zone.home', '1', latitude=34, longitude=-83, radius=100)
    observation(b, CABLE)
    observation(b, LIMIT, '80')
    observation(b, 'weather.kgvl', 'sunny', temperature=70, temperature_unit='°F')
    b.ha.call_service = AsyncMock(side_effect=RuntimeError('synthetic unavailable forecast'))
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'on_trip': False, 'next_trip_start': datetime.fromtimestamp(now+3600, timezone.utc).isoformat()}}
    await r.tick(now)
    assert [j['actions'][0]['value'] for j in r.state['jobs'].values()] == [100]
    await r.tick(now+1)
    assert len(r.state['jobs']) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('capacity,hours,temp,target', [(16,11,40,100),(16,11,50,95),(32,5,51,90),(16,9,40,100),(0,11,40,100),(20,11,50,95)])
async def test_retired_work_windows_do_not_dispatch_limits(service, capacity, hours, temp, target):
    b, r = await prepare(service)
    now = datetime.now(timezone.utc).timestamp()
    b.ha.temperature_window = lambda station, start, end, **kwargs: {'temperature_f': temp, 'source': 'current', 'complete': True}
    observation(b, CAR, 'work', latitude=34, longitude=-83)
    observation(b, 'zone.work_parking', '1', latitude=34, longitude=-83, radius=100)
    observation(b, CABLE)
    observation(b, AMPS, str(capacity), max=capacity)
    observation(b, 'weather.nws_35_214_80_943_kclt', 'sunny', temperature=temp, temperature_unit='°F')
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'on_trip': True, 'next_trip_end': datetime.fromtimestamp(now+hours*3600, timezone.utc).isoformat()}}
    await r.tick(now)
    limits = [a['value'] for j in r.state['jobs'].values() for a in j['actions'] if a['entity'] == LIMIT]
    assert limits == []  # work limits now belong exclusively to trip timers


@pytest.mark.asyncio
async def test_current_only_raises_and_missing_trip_is_silent(service):
    b, r = await prepare(service)
    observation(b, CAR, 'work', latitude=34, longitude=-83)
    observation(b, 'zone.work_parking', '1', latitude=34, longitude=-83, radius=100)
    observation(b, CABLE)
    observation(b, AMPS, '32', max=16)
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'next_trip_end': datetime.fromtimestamp(datetime.now(timezone.utc).timestamp()+7200, timezone.utc).isoformat()}}
    await r.tick()
    assert not r.state['jobs']


@pytest.mark.asyncio
async def test_persist_before_dispatch_and_cancel_changed_trip_or_revocation(service):
    b, r = await prepare(service)
    snapshot = {'available': True, 'trip_status': {'next_trip_start': iso(time.time()+3600)}}
    b.flight_snapshot = lambda _: snapshot
    await r.schedule('home:123:95', [r.action(LIMIT,95)], 'zone.home', 'Synthetic')
    saved = await b.db.store('rules').async_load()
    assert len(saved['jobs']) == 1
    identity = next(iter(r.state['jobs']))
    b.ha.call_service = AsyncMock()
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'next_trip_start': iso(time.time()+7200)}}
    await r.execute(identity)
    assert r.state['jobs'][identity]['status'] == 'cancelled'
    b.ha.call_service.assert_not_awaited()


@pytest.mark.asyncio
async def test_rules_api_requires_owner_and_preserves_watch_protocol(service):
    _, client, owner = service
    assert (await client.post('/v1/owner/rules',json={})).status_code == 401
    result = await client.post('/v1/owner/rules',json={},headers=owner)
    assert result.status_code == 200
    assert {rule['id'] for rule in result.json()['rules']} == {'home_charge', 'work_charge', 'work_current', 'return', 'messages'}
    assert 'One test per trip' in next(r['description'] for r in result.json()['rules'] if r['id']=='work_charge')


def test_invalid_coordinates_and_times_are_unknown():
    assert distance({}, {}) is None
    assert distance({'latitude':float('nan'),'longitude':0},{'latitude':0,'longitude':0}) is None
    assert instant('2026-12-02T12:00:00') is None
    assert number('nan') is None


@pytest.mark.asyncio
@pytest.mark.parametrize('outage', ['telemetry', 'connection', 'snapshot'])
async def test_return_event_survives_missing_readiness_and_restart(service, outage):
    b, r = await prepare(service)
    r.state['on_trip'] = True
    data = {'available': outage != 'snapshot', 'trip_status': {'on_trip': False},
            'trip_status_event': {'id': 'synthetic-return'}}
    b.flight_snapshot = lambda _: data
    b.ha.ready = outage != 'connection'
    await r.tick()
    if outage == 'snapshot':
        assert r.state['on_trip'] is True
        assert not r.state['jobs']
        data['available'] = True
        await r.tick()
    saved = await b.db.store('rules').async_load()
    assert len(saved['jobs']) == 1
    deadlines = {key: job['deadline'] for key, job in saved['jobs'].items()}
    restored = Rules(b)
    restored.state = saved
    await restored.tick()
    assert {key: job['deadline'] for key, job in restored.state['jobs'].items()} == deadlines
    b.ha.ready = True
    observation(b, CAR, 'work', latitude=34, longitude=-83)
    observation(b, 'zone.work_parking', '1', latitude=34, longitude=-83, radius=100)
    observation(b, CABLE)
    async def confirmed(domain, service, fields):
        entity = fields['entity_id']
        observation(b, entity, 'on' if domain == 'switch' else 'heat_cool')
    b.ha.call_service = AsyncMock(side_effect=confirmed)
    b.rule_notification = AsyncMock()
    async def immediately(revision, deadline=None):
        pass
    restored.changes.wait = immediately
    for identity in restored.state['jobs']:
        await restored.execute(identity)
    assert all(job['status'] == 'completed' for job in restored.state['jobs'].values())
    assert b.ha.call_service.await_count == 2
    assert b.rule_notification.await_count == 1


@pytest.mark.asyncio
async def test_return_due_job_wakes_and_confirms_both_settings(service):
    b, r = await prepare(service)
    r.state['on_trip'] = True
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'on_trip': False},
                                  'trip_status_event': {'id': 'sleeping-return'}}
    b.ha.bindings = {'switch.baby_blue_sentry_mode': 'synthetic', 'climate.baby_blue_climate': 'synthetic'}
    b.ha.binding = lambda entity: 'synthetic:' + entity
    async def wake(entity, deadline, valid):
        assert valid()
        assert len((await b.db.store('rules').async_load())['jobs']) == 1
        observation(b, CAR, 'work', latitude=34, longitude=-83)
        observation(b, 'zone.work_parking', '1', latitude=34, longitude=-83, radius=100)
        observation(b, CABLE)
        observation(b, 'switch.baby_blue_sentry_mode', 'on')
        observation(b, 'climate.baby_blue_climate', 'heat_cool')
    b.ha.request_wake = AsyncMock(side_effect=wake)
    r.refresh = AsyncMock()
    b.ha.call_service = AsyncMock()
    b.rule_notification = AsyncMock()
    await r.tick()
    assert len(r.state['jobs']) == 1
    for identity in r.state['jobs']:
        await r.execute(identity)
    assert all(job['status'] == 'completed' for job in r.state['jobs'].values())
    assert b.ha.request_wake.await_count == 1
    b.ha.call_service.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('age_days,at_work,plugged', [(0, True, True), (7, True, True),
                                                    (7, False, True), (7, True, False)])
async def test_return_uses_last_known_location_and_plug_without_age_cutoff(
        service, tmp_path, age_days, at_work, plugged):
    from .test_car_automations import direct
    b, _, _ = service
    provider, car = await direct(b, tmp_path)
    provider.bindings.update({'climate.baby_blue_climate': ('blue', 'climate'),
                              'switch.baby_blue_sentry_mode': ('blue', 'sentry')})
    stamp = time.time() - age_days * 86400
    car['raw']['drive_state'].update(timestamp=stamp * 1000, gps_as_of=stamp,
                                     latitude=35 if at_work else 34, longitude=-80 if at_work else -83)
    car['raw']['charge_state'].update(timestamp=stamp * 1000, conn_charge_cable='SAE' if plugged else '')
    car['raw']['climate_state'].update(timestamp=stamp * 1000, is_climate_on=False)
    car['raw']['vehicle_state'].update(timestamp=stamp * 1000, sentry_mode=False)
    r = Rules(b)
    r.state = {'seen': {}, 'jobs': {}, 'on_trip': True, 'active_work_trip': 'disabled-trip',
               'work_trips': {'disabled-trip': {'id': 'disabled-trip', 'disabled': True,
                                               'end': time.time(), 'phase': 'disabled'}}}
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'on_trip': False},
                                  'trip_status_event': {'id': 'unaged-return'}}
    async def confirmed(domain, service, fields):
        saved = await b.db.store('rules').async_load()
        assert next(iter(saved['jobs'].values()))['actions'][0]['sent']
        block, field = ('climate_state', 'is_climate_on') if domain == 'climate' else ('vehicle_state', 'sentry_mode')
        car['raw'][block].update(timestamp=time.time() * 1000, **{field: True})
        raise RuntimeError('synthetic lost response after setting applied')
    provider.call_service = AsyncMock(side_effect=confirmed)
    provider.request_wake = AsyncMock()
    r.refresh = AsyncMock()
    async def immediately(revision, deadline=None):
        pass
    r.changes.wait = immediately
    b.rule_notification = AsyncMock()
    await r.tick()
    await r.execute(next(iter(r.state['jobs'])))
    if at_work and plugged:
        assert next(iter(r.state['jobs'].values()))['status'] == 'completed'
        assert provider.call_service.await_count == 2
        assert provider.request_wake.await_count == 1
        b.rule_notification.assert_awaited_once()
        assert 'climate and Sentry are on' in b.rule_notification.call_args.args[2]
    else:
        assert next(iter(r.state['jobs'].values()))['status'] == 'cancelled'
        provider.call_service.assert_not_awaited()
        provider.request_wake.assert_not_awaited()
        b.rule_notification.assert_not_awaited()
    await r.tick()
    assert len(r.state['jobs']) == 1


@pytest.mark.asyncio
async def test_lost_service_response_uses_fresh_evidence_and_durable_dispatch(service):
    b, r = await prepare(service)
    observation(b, CAR, 'home', latitude=34, longitude=-83)
    observation(b, 'zone.home', '1', latitude=34, longitude=-83, radius=100)
    observation(b, CABLE)
    observation(b, LIMIT, '80')
    snapshot = {'available': True, 'trip_status': {'next_trip_start': iso(time.time()+3600)}}
    b.flight_snapshot = lambda _: snapshot
    await r.schedule('home:123:95', [r.action(LIMIT,95)], 'zone.home', 'Synthetic')
    identity = next(iter(r.state['jobs']))
    async def lost_reply(*args, **kwargs):
        saved = await b.db.store('rules').async_load()
        assert saved['jobs'][identity]['actions'][0]['sent']
        observation(b, LIMIT, '95.0')
        if b.ha.call_service.await_count == 1:
            raise RuntimeError('synthetic lost response')
    b.ha.call_service = AsyncMock(side_effect=lost_reply)
    async def retry_immediately(revision, deadline=None):
        r.state['jobs'][identity]['retry_at'] = 0
    r.changes.wait = retry_immediately
    await r.execute(identity)
    assert r.state['jobs'][identity]['status'] == 'completed'
    assert b.ha.call_service.await_count == 2


@pytest.mark.asyncio
async def test_recovered_expired_work_does_not_notify_new_owner(service):
    b, r = await prepare(service)
    snapshot = {'available': True, 'trip_status': {'next_trip_start': iso(time.time()+3600)}}
    b.flight_snapshot = lambda _: snapshot
    await r.schedule('home:123:95', [r.action(LIMIT,95)], 'zone.home', 'Synthetic')
    identity = next(iter(r.state['jobs']))
    r.state['jobs'][identity]['deadline'] = 0
    b.runtime['manager'].watches['a'*32]['secret'] = 'revoked-synthetic'
    b.rule_notification = AsyncMock()
    await r.execute(identity)
    assert r.state['jobs'][identity]['status'] == 'cancelled'
    b.rule_notification.assert_not_awaited()


@pytest.mark.asyncio
async def test_temporary_trip_observation_outage_recovers_without_new_deadline(service):
    b, r = await prepare(service)
    observation(b, CAR, 'home', latitude=34, longitude=-83)
    observation(b, 'zone.home', '1', latitude=34, longitude=-83, radius=100)
    observation(b, CABLE)
    observation(b, LIMIT, '80')
    data = {'available': True, 'trip_status': {'next_trip_start': iso(time.time()+3600)}}
    b.flight_snapshot = lambda _: data
    await r.schedule('home:123:95', [r.action(LIMIT,95)], 'zone.home', 'Synthetic')
    identity = next(iter(r.state['jobs']))
    deadline = r.state['jobs'][identity]['deadline']
    reads = 0
    def temporarily_unavailable(_):
        nonlocal reads
        reads += 1
        return {'available': False} if reads <= 2 else data
    b.flight_snapshot = temporarily_unavailable
    async def confirmed(*args, **kwargs):
        observation(b, LIMIT, '95')
    b.ha.call_service = AsyncMock(side_effect=confirmed)
    await r.execute(identity)
    assert r.state['jobs'][identity]['status'] == 'completed'
    assert r.state['jobs'][identity]['deadline'] >= deadline
    assert b.ha.call_service.await_count == 1


@pytest.mark.asyncio
async def test_minimum_job_can_start_while_optional_forecast_is_waiting(service):
    import asyncio
    b, r = await prepare(service)
    observation(b, CAR, 'home', latitude=34, longitude=-83)
    observation(b, 'zone.home', '1', latitude=34, longitude=-83, radius=100)
    observation(b, CABLE)
    observation(b, LIMIT, '80')
    snapshot = {'available': True, 'trip_status': {'next_trip_start': iso(time.time()+3600)}}
    b.flight_snapshot = lambda _: snapshot
    sent = asyncio.Event()
    async def dispatch(*args, **kwargs):
        assert (await b.db.store('rules').async_load())['jobs']
        observation(b, LIMIT, '95')
        sent.set()
    b.ha.call_service = AsyncMock(side_effect=dispatch)
    r.task = object()  # active scheduler; caller need not finish its optional forecast
    await r.schedule('home:123:95', [r.action(LIMIT,95)], 'zone.home', 'Synthetic')
    await asyncio.wait_for(sent.wait(), 1)
    await asyncio.gather(*r.jobs.values())
    assert next(iter(r.state['jobs'].values()))['status'] == 'completed'
