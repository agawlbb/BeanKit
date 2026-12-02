"""Fixed rules use synthetic observations and never issue real physical actions."""
import copy
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from server.beankit.ha import State
from server.beankit.rules import Rules, distance, instant, number, PHONE, PERSON, CAR, CABLE, AMPS, LIMIT
from .test_server import service


def observation(backend, entity, value='on', **attrs):
    backend.ha._states[entity] = State(value, attrs, datetime.now(timezone.utc))


async def prepare(service):
    b, _, _ = service
    b.config['rules'] = {'enabled': True, 'watch_id': 'a'*32}
    r = Rules(b)
    r.state = {'seen': {}, 'jobs': {}}
    r.select = AsyncMock()
    r.connected = True
    return b, r


@pytest.mark.asyncio
async def test_drive_needs_gear_and_proximity_and_does_not_repeat(service):
    b, r = await prepare(service)
    observation(b, PHONE, 'not_home', latitude=34, longitude=-83)
    observation(b, CAR, 'not_home', latitude=34, longitude=-83)
    observation(b, 'sensor.baby_blue_shift_state', 'p')
    await r.tick()
    observation(b, 'sensor.baby_blue_shift_state', 'd')
    await r.tick()
    r.select.assert_awaited_once_with('panel.driving_blue')
    await r.tick()
    assert r.select.await_count == 1
    observation(b, PHONE, 'not_home', latitude=35, longitude=-83)
    await r.tick()
    assert r.select.await_count == 1


@pytest.mark.asyncio
async def test_exercise_priority_and_unavailable_coordinates(service):
    b, r = await prepare(service)
    now = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc).timestamp()
    observation(b, 'zone.tadmore_park', '0', latitude=34, longitude=-83, radius=100)
    observation(b, PERSON, 'not_home', latitude=35, longitude=-83)
    observation(b, PHONE, 'not_home', latitude=34, longitude=-83)
    observation(b, CAR, 'not_home', latitude=34, longitude=-83)
    observation(b, 'sensor.baby_blue_shift_state', 'd')
    await r.tick(now)
    observation(b, PERSON, 'Tadmore Park', latitude=34, longitude=-83)
    await r.tick(now+1)
    r.select.assert_awaited_once_with('panel.exercise')
    assert r.state['seen']['driving'] is None


@pytest.mark.asyncio
async def test_reconnect_is_not_new_drive_event(service):
    b, r = await prepare(service)
    r.connected = False
    r.state['seen']['driving'] = None
    observation(b, PHONE, 'not_home', latitude=34, longitude=-83)
    observation(b, CAR, 'not_home', latitude=34, longitude=-83)
    observation(b, 'sensor.baby_blue_shift_state', 'd')
    await r.tick()
    r.select.assert_not_awaited()


@pytest.mark.asyncio
async def test_trip_transition_is_not_duty_and_returns_only_when_parked(service):
    b, r = await prepare(service)
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'on_trip': True}, 'generation': 1}
    r.state['on_trip'] = False
    await r.tick()
    r.select.assert_awaited_once_with('panel.on_duty')
    await r.tick()
    assert r.select.await_count == 1
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'on_trip': False}, 'generation': 2}
    await r.tick()
    assert not r.state['jobs']  # not parked/plugged in; no physical job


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
    assert [j['actions'][0]['value'] for j in r.state['jobs'].values()] == [95]
    await r.tick(now+1)
    assert len(r.state['jobs']) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('capacity,hours,temp,target', [(16,11,40,100),(16,11,50,95),(32,5,51,90),(16,9,40,None),(0,11,40,None)])
async def test_work_charge_windows(service, capacity, hours, temp, target):
    b, r = await prepare(service)
    now = datetime.now(timezone.utc).timestamp()
    observation(b, CAR, 'work', latitude=34, longitude=-83)
    observation(b, 'zone.work_parking', '1', latitude=34, longitude=-83, radius=100)
    observation(b, CABLE)
    observation(b, AMPS, str(capacity), max=capacity)
    observation(b, 'weather.nws_35_214_80_943_kclt', 'sunny', temperature=temp, temperature_unit='°F')
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'on_trip': True, 'next_trip_end': datetime.fromtimestamp(now+hours*3600, timezone.utc).isoformat()}}
    await r.tick(now)
    limits = [a['value'] for j in r.state['jobs'].values() for a in j['actions'] if a['entity'] == LIMIT]
    assert limits == ([] if target is None else [target])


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
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'next_trip_start': '2026-12-03T12:00:00Z'}}
    await r.schedule('home:123:95', [r.action(LIMIT,95)], 'zone.home', 'Synthetic')
    saved = await b.db.store('rules').async_load()
    assert len(saved['jobs']) == 1
    identity = next(iter(r.state['jobs']))
    b.ha.call_service = AsyncMock()
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'next_trip_start': None}}
    await r.execute(identity)
    assert r.state['jobs'][identity]['status'] == 'cancelled'
    b.ha.call_service.assert_not_awaited()


@pytest.mark.asyncio
async def test_rules_api_requires_owner_and_preserves_watch_protocol(service):
    _, client, owner = service
    assert (await client.post('/v1/owner/rules',json={})).status_code == 401
    result = await client.post('/v1/owner/rules',json={},headers=owner)
    assert result.status_code == 200
    assert len(result.json()['rules']) == 10
    assert '11 hours' in next(r['description'] for r in result.json()['rules'] if r['id']=='work_charge')


def test_invalid_coordinates_and_times_are_unknown():
    assert distance({}, {}) is None
    assert distance({'latitude':float('nan'),'longitude':0},{'latitude':0,'longitude':0}) is None
    assert instant('2026-12-02T12:00:00') is None
    assert number('nan') is None


@pytest.mark.asyncio
async def test_lost_service_response_uses_fresh_evidence_and_durable_dispatch(service):
    b, r = await prepare(service)
    observation(b, CAR, 'home', latitude=34, longitude=-83)
    observation(b, 'zone.home', '1', latitude=34, longitude=-83, radius=100)
    observation(b, CABLE)
    observation(b, LIMIT, '80')
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'next_trip_start': '2026-12-03T12:00:00Z'}}
    await r.schedule('home:123:95', [r.action(LIMIT,95)], 'zone.home', 'Synthetic')
    identity = next(iter(r.state['jobs']))
    async def lost_reply(*args, **kwargs):
        saved = await b.db.store('rules').async_load()
        assert saved['jobs'][identity]['actions'][0]['sent']
        observation(b, LIMIT, '95.0')
        raise RuntimeError('synthetic lost response')
    b.ha.call_service = AsyncMock(side_effect=lost_reply)
    await r.execute(identity)
    assert r.state['jobs'][identity]['status'] == 'completed'
    assert b.ha.call_service.await_count == 1


@pytest.mark.asyncio
async def test_recovered_expired_work_does_not_notify_new_owner(service):
    b, r = await prepare(service)
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'next_trip_start': '2026-12-03T12:00:00Z'}}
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
    data = {'available': True, 'trip_status': {'next_trip_start': '2026-12-03T12:00:00Z'}}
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
    assert r.state['jobs'][identity]['deadline'] == deadline
    assert b.ha.call_service.await_count == 1


@pytest.mark.asyncio
async def test_minimum_job_can_start_while_optional_forecast_is_waiting(service):
    import asyncio
    b, r = await prepare(service)
    observation(b, CAR, 'home', latitude=34, longitude=-83)
    observation(b, 'zone.home', '1', latitude=34, longitude=-83, radius=100)
    observation(b, CABLE)
    observation(b, LIMIT, '80')
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'next_trip_start': '2026-12-03T12:00:00Z'}}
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
