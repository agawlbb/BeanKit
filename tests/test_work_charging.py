"""Trip timers and physical dispatch use synthetic provider data exclusively."""
import asyncio
import time
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from server.beankit.car_automations import iso
from server.beankit.rules import Rules, LIMIT, CABLE
from server.beankit.work_charging import test_time as scheduled_test_time
from .test_car_automations import direct
from .test_server import service


@pytest.mark.parametrize('hours,expected', [(72, 24), (60, 12), (59, 35), (36, 12), (35, 6), (12, 6)])
def test_trip_duration_boundaries(hours, expected):
    assert scheduled_test_time(1000, 1000 + hours * 3600) == 1000 + expected * 3600


async def setup(service, tmp_path, monkeypatch, *, timers=False):
    b, _, _ = service
    provider, car = await direct(b, tmp_path)
    clock = [float(int(time.time()))]
    monkeypatch.setattr('server.beankit.work_charging.time.time', lambda: clock[0])
    trip = {'on_trip': True, 'current_trip_id': 'synthetic-trip',
            'current_trip_start': iso(clock[0] - 24 * 3600), 'current_trip_end': iso(clock[0] + (49 if timers else 48) * 3600)}
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': trip}
    rules = Rules(b)
    rules.state = {'seen': {}, 'jobs': {}}
    b.rules = rules
    if not timers:
        monkeypatch.setattr(rules.work, 'arm', lambda: None)
    rules.notify = AsyncMock()
    raw = car['raw']['charge_state']
    raw.update(charge_limit_soc=60, battery_level=59)
    car['raw']['drive_state'].update(latitude=35, longitude=-80)
    async def refresh(deadline):
        raw['timestamp'] = clock[0] * 1000
        car['raw']['drive_state']['timestamp'] = clock[0] * 1000
    rules.refresh = AsyncMock(side_effect=refresh)
    async def call(domain, service, data, **kwargs):
        raw['charge_limit_soc'] = data['value']
        raw['timestamp'] = clock[0] * 1000
        rules.changes.notify()
    provider.call_service = AsyncMock(side_effect=call)
    provider.request_wake = AsyncMock()
    provider.refresh_weather = AsyncMock()
    provider.temperature_nearest = lambda station, end: 55
    await rules.work.sync(trip)
    return b, rules, provider, car, clock, trip, rules.work.current()


@pytest.mark.asyncio
async def test_measure_restore_and_actual_policy_are_separate(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    assert r.work.status()['offset_minutes'] is None
    assert r.work.status()['test_at'] == iso(clock[0])
    await r.work.run(record)
    assert record['test_limit'] == 95  # nearest 55°F minus 5°F
    assert record['phase'] == 'stabilizing'
    assert car['raw']['charge_state']['charge_limit_soc'] == 95
    clock[0] += 300
    car['raw']['charge_state']['minutes_to_full_charge'] = 100
    await r.work.run(record)
    assert record['phase'] == 'ready' and record['offset_minutes'] == 120
    assert car['raw']['charge_state']['charge_limit_soc'] == 60
    assert r.work.status()['test_at'] is None
    p.temperature_window = lambda *args, **kwargs: {'temperature_f': 70, 'source': 'forecast', 'complete': True}
    clock[0] = record['end'] - 120 * 60
    await r.work.run(record)
    job = next(iter(r.state['jobs'].values()))
    assert job['actions'][0]['value'] == 90  # actual policy has no minus-five adjustment
    assert job['work_trip_id'] == trip['current_trip_id']
    assert job['status'] == 'pending'
    assert record['phase'] == 'charging'


@pytest.mark.asyncio
@pytest.mark.parametrize('limit,battery,skipped', [(60,58,True), (60,57,True), (60,59,False), (65,58,False)])
async def test_initial_charge_exception(service, tmp_path, monkeypatch, limit, battery, skipped):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    car['raw']['charge_state'].update(charge_limit_soc=limit, battery_level=battery)
    await r.work.run(record)
    if skipped:
        assert record['source'] == 'initial_charge'
        assert r.work.status()['offset_minutes'] is None
        p.call_service.assert_not_awaited()
        await r.work.run(record)
        assert record['phase'] == 'charging'
        assert next(iter(r.state['jobs'].values()))['actions'][0]['entity'] == LIMIT
    else:
        assert record['phase'] == 'stabilizing'


@pytest.mark.asyncio
async def test_failed_test_notifies_once_and_uses_twelve_hours(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    car['raw']['charge_state']['conn_charge_cable'] = 'Disconnected'
    await r.work.run(record)
    await r.work.fallback(record)
    assert record['offset_minutes'] == 720 and record['source'] == 'fallback'
    assert r.work.status()['planned_at'] == iso(record['end'] - 43200)
    r.notify.assert_awaited_once()
    p.call_service.assert_not_awaited()


@pytest.mark.asyncio
async def test_manual_offset_revision_and_schedule_changes(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        await r.work.update({'trip_id': record['id'], 'revision': record['revision'], 'offset_minutes': 100})
    await r.work.fallback(record)
    revision = record['revision']
    await r.work.update({'trip_id': record['id'], 'revision': revision, 'offset_minutes': 180})
    with pytest.raises(HTTPException):
        await r.work.update({'trip_id': record['id'], 'revision': revision, 'offset_minutes': 240})
    trip['current_trip_end'] = iso(record['end'] + 3600)
    await r.work.sync(trip)
    assert record['offset_minutes'] == 180
    assert r.work.status()['planned_at'] == iso(record['end'] - 10800)
    await r.work.fallback(record)
    assert record['offset_minutes'] == 180 and record['source'] == 'manual'


@pytest.mark.asyncio
@pytest.mark.parametrize('phase', ['scheduled', 'stabilizing', 'restoring', 'ready'])
async def test_disable_survives_restart_and_prevents_adjustments(service, tmp_path, monkeypatch, phase):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    if phase != 'scheduled':
        await r.work.run(record)
    record['phase'] = phase
    await r.work.update({'trip_id': record['id'], 'revision': record['revision'], 'disable': True})
    p.call_service.reset_mock()
    await r.work.run(record)
    assert r.work.status()['disabled'] is True
    assert r.work.status()['test_at'] is None and r.work.status()['planned_at'] is None
    restored = Rules(b)
    restored.state = await b.db.store('rules').async_load()
    assert restored.work.blocked(record['id'])
    trip['current_trip_end'] = iso(record['end'] + 7200)
    await restored.work.sync(trip)
    assert restored.work.current()['disabled']
    p.call_service.assert_not_awaited()
    await restored.work.close()


@pytest.mark.asyncio
async def test_disable_only_limits_preserves_return_current_and_next_trip(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    r.state['on_trip'] = True
    r.state['active_work_trip'] = record['id']
    from server.beankit.rules import AMPS
    r.state['monitors'] = {str(record['end']): {'next': clock[0] + 300, 'stopped': False}}
    await r.schedule('amps:synthetic:20', [r.action(AMPS, 20)], 'zone.work_parking',
                     'Synthetic current', work_trip_id=record['id'])
    current_id = next(iter(r.state['jobs']))
    await r.schedule('work:synthetic', [r.action(LIMIT, 100)], 'zone.work_parking',
                     'Synthetic limit', work_trip_id=record['id'])
    await r.work.update({'trip_id': record['id'], 'revision': record['revision'], 'disable': True})
    assert r.state['jobs'][current_id]['status'] == 'pending'
    assert r.context(r.state['jobs'][current_id]) is True
    assert not r.state['monitors'][str(record['end'])]['stopped']
    assert next(j for j in r.state['jobs'].values() if j.get('preparation'))['status'] == 'cancelled'
    # Return handling uses parked/cable evidence; no commands are sent by evaluation.
    trip['on_trip'] = False
    await r.tick(clock[0])
    actions = [a['entity'] for j in r.state['jobs'].values() if j['key'].startswith('return:') for a in j['actions']]
    assert actions == ['climate.baby_blue_climate', 'switch.baby_blue_sentry_mode']
    assert r.context(next(j for j in r.state['jobs'].values() if j['key'].startswith('return:'))) is True
    assert r.work.status() is None
    trip.update(on_trip=True, current_trip_id='next-trip', current_trip_start=iso(clock[0]), current_trip_end=iso(clock[0] + 72 * 3600))
    await r.work.sync(trip)
    assert not r.work.current()['disabled']
    assert r.work.current()['offset_minutes'] is None


@pytest.mark.asyncio
async def test_one_shot_timers_reschedule_and_cancel(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch, timers=True)
    try:
        first = r.work.handles[record['id']][0]
        trip['current_trip_end'] = iso(record['end'] + 3600)
        await r.work.sync(trip)
        second = r.work.handles[record['id']][0]
        assert first.cancelled() and second is not first
        # An unchanged input event keeps the existing timer.
        await r.work.sync(trip)
        assert r.work.handles[record['id']][0] is second
        await r.work.update({'trip_id': record['id'], 'revision': record['revision'], 'disable': True})
        assert second.cancelled() and not r.work.handles
        r.work.fire(record['id'], 'scheduled')
        assert not r.work.tasks
    finally:
        await r.work.close()


@pytest.mark.asyncio
async def test_manual_limit_during_stabilization_is_preserved(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    await r.work.run(record)
    car['raw']['charge_state']['charge_limit_soc'] = 80
    clock[0] += 300
    p.call_service.reset_mock()
    await r.work.run(record)
    assert record['source'] == 'fallback'
    assert record['phase'] == 'ready'
    p.call_service.assert_not_awaited()


@pytest.mark.asyncio
async def test_owner_trip_update_requires_auth_and_current_revision(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    _, client, owner = service
    body = {'trip_id': record['id'], 'revision': record['revision'], 'disable': True}
    assert (await client.post('/v1/owner/car_automations_trip_update', json=body)).status_code == 401
    response = await client.post('/v1/owner/car_automations_trip_update', json=body, headers=owner)
    assert response.status_code == 200 and response.json()['work_trip']['disabled']
    assert (await client.post('/v1/owner/car_automations_trip_update', json=body, headers=owner)).status_code == 409


@pytest.mark.asyncio
async def test_restart_resumes_stabilization_and_restores_original_limit(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    await r.work.run(record)
    saved = await b.db.store('rules').async_load()
    restored = Rules(b)
    restored.state = saved
    restored.refresh = r.refresh
    restored.changes = r.changes
    restored.notify = AsyncMock()
    monkeypatch.setattr(restored.work, 'arm', lambda: None)
    clock[0] += 300
    await restored.work.run(restored.work.current())
    assert restored.work.current()['source'] == 'measured'
    assert restored.work.current()['phase'] == 'ready'
    assert car['raw']['charge_state']['charge_limit_soc'] == 60
    assert [c.args[2]['value'] for c in p.call_service.await_args_list] == [95, 60]


@pytest.mark.asyncio
async def test_disable_during_read_prevents_late_test_dispatch(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    entered, release = asyncio.Event(), asyncio.Event()
    async def refresh(deadline):
        entered.set()
        await release.wait()
    r.refresh = refresh
    task = asyncio.create_task(r.work.run(record))
    await entered.wait()
    await r.work.update({'trip_id': record['id'], 'revision': record['revision'], 'disable': True})
    release.set()
    await task
    assert record['phase'] == 'disabled'
    p.call_service.assert_not_awaited()
    p.request_wake.assert_not_awaited()
    r.notify.assert_not_awaited()


@pytest.mark.asyncio
async def test_changed_deadline_during_read_does_not_run_test_early(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    async def changed_end(deadline):
        trip['current_trip_end'] = iso(record['end'] + 3600)
        await r.work.sync(trip)
    r.refresh = changed_end
    await r.work.run(record)
    assert record['phase'] == 'scheduled'
    p.call_service.assert_not_awaited()


@pytest.mark.asyncio
async def test_charge_observations_are_available_outside_trip(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    trip.clear()
    result = b.car_automations.status()
    assert not result['available']
    assert result['charging']['battery_percent'] == 59
    assert result['charging']['limit_percent'] == 60
    p.request_wake.assert_not_awaited()


@pytest.mark.asyncio
async def test_nearest_forecast_tie_conversion_and_freshness(service, tmp_path, monkeypatch):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    now = float(int(time.time()))
    monkeypatch.setattr('server.beankit.providers.time.time', lambda: now)
    forecast = {'generatedAt': iso(now), 'periods': [
        {'startTime': iso(now + 3600), 'temperature': 10, 'temperatureUnit': 'C'},
        {'startTime': iso(now + 10800), 'temperature': 45, 'temperatureUnit': 'F'}]}
    p.weather_data['KCLT:forecast'] = {'properties': forecast}
    assert p.temperature_nearest('KCLT', now + 3600) == 50
    assert p.temperature_nearest('KCLT', now + 7200) == 45
    forecast['generatedAt'] = iso(now - 7201)
    assert p.temperature_nearest('KCLT', now + 3600) is None


@pytest.mark.asyncio
async def test_pending_limit_job_tracks_revised_end_and_disable_cancels_it(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    car['raw']['charge_state']['battery_level'] = 58
    await r.work.run(record)
    await r.work.run(record)
    identity, job = next(iter(r.state['jobs'].items()))
    trip['current_trip_end'] = iso(record['end'] + 3600)
    await r.work.sync(trip)
    assert job['trip_value'] == trip['current_trip_end']
    await r.work.update({'trip_id': record['id'], 'revision': record['revision'], 'disable': True})
    await r.execute(identity)
    assert job['status'] == 'cancelled'
    p.call_service.assert_not_awaited()


@pytest.mark.asyncio
async def test_manual_offset_reschedules_a_limit_change_already_waiting_for_work(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    car['raw']['charge_state']['battery_level'] = 58
    await r.work.run(record)
    await r.work.run(record)
    identity, job = next(iter(r.state['jobs'].items()))
    job['waiting_for_work'] = True
    await r.work.update({'trip_id': record['id'], 'revision': record['revision'], 'offset_minutes': 120})
    assert job['status'] == 'cancelled' and job['superseded']
    assert record['phase'] == 'ready'
    assert r.work.status()['planned_at'] == iso(record['end'] - 7200)
    await r.execute(identity)
    p.call_service.assert_not_awaited()


@pytest.mark.asyncio
async def test_disabling_preserves_previously_completed_job_outcomes(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    car['raw']['charge_state']['battery_level'] = 58
    await r.work.run(record)
    await r.work.run(record)
    job = next(iter(r.state['jobs'].values()))
    job['status'] = 'completed'
    await r.work.update({'trip_id': record['id'], 'revision': record['revision'], 'disable': True})
    assert job['status'] == 'completed'
    assert job['superseded']


@pytest.mark.asyncio
async def test_restoration_requires_current_limit_evidence(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    await r.work.run(record)
    record.update(phase='restoring', outcome=True, offset_minutes=120, source='measured')
    clock[0] += 300
    r.refresh = AsyncMock()  # no fresh telemetry after the test
    async def advance(revision, deadline=None):
        clock[0] = deadline
    r.changes.wait = advance
    p.call_service.reset_mock()
    await r.work.run(record)
    assert record['phase'] == 'ready'
    p.call_service.assert_not_awaited()
    r.notify.assert_awaited_once()


@pytest.mark.asyncio
async def test_sleeping_stale_car_is_woken_before_unavailability_decision(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    raw = car['raw']['charge_state']
    raw['timestamp'] = (clock[0] - 10000) * 1000
    car['status'] = 'asleep'
    fresh_refresh = r.refresh.side_effect
    async def refresh(deadline):
        if p.request_wake.await_count:
            await fresh_refresh(deadline)
    r.refresh.side_effect = refresh
    await r.work.run(record)
    p.request_wake.assert_awaited_once()
    assert record['phase'] == 'stabilizing'
    clock[0] += 300
    raw['minutes_to_full_charge'] = 125
    await r.work.run(record)
    assert record['source'] == 'measured' and record['offset_minutes'] == 150
    assert raw['charge_limit_soc'] == 60
    assert [c.args[2]['value'] for c in p.call_service.await_args_list] == [95, 60]
    r.notify.assert_not_awaited()


@pytest.mark.asyncio
async def test_unavailable_after_wake_uses_bounded_failure_with_reason(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    car['raw']['charge_state']['timestamp'] = (clock[0] - 10000) * 1000
    r.refresh = AsyncMock()
    async def advance(revision, deadline):
        clock[0] = deadline
    r.changes.wait = advance
    started = clock[0]
    await r.work.run(record)
    assert clock[0] == started + 180
    assert record['offset_minutes'] == 720
    assert record['failure']['reason'] == 'unavailable_after_wake'
    p.request_wake.assert_awaited_once()
    p.call_service.assert_not_awaited()
    r.notify.assert_awaited_once()


@pytest.mark.asyncio
async def test_estimate_waits_for_post_stabilization_telemetry(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    await r.work.run(record)
    clock[0] += 300
    raw = car['raw']['charge_state']
    raw.update(timestamp=(clock[0] - 10) * 1000, minutes_to_full_charge=70)
    r.refresh = AsyncMock()
    async def delayed_telemetry(revision, deadline):
        clock[0] = deadline
        raw['timestamp'] = clock[0] * 1000
    r.changes.wait = delayed_telemetry
    await r.work.run(record)
    assert record['source'] == 'measured' and record['offset_minutes'] == 84
    assert record['remaining_minutes'] == 70
    assert raw['charge_limit_soc'] == 60


@pytest.mark.asyncio
async def test_preparing_restart_preserves_wake_boundary(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    record.update(phase='preparing', prepare_deadline=clock[0] + 180, wake_requested=True)
    await r.save()
    restored = Rules(b)
    restored.state = await b.db.store('rules').async_load()
    restored.refresh, restored.changes = r.refresh, r.changes
    monkeypatch.setattr(restored.work, 'arm', lambda: None)
    await restored.work.run(restored.work.current())
    assert restored.work.current()['phase'] == 'stabilizing'
    p.request_wake.assert_not_awaited()


@pytest.mark.asyncio
async def test_disable_during_wake_cancels_test_without_adjustment(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    async def disable(*args):
        await r.work.update({'trip_id': record['id'], 'revision': record['revision'], 'disable': True})
    p.request_wake.side_effect = disable
    await r.work.run(record)
    assert record['phase'] == 'disabled'
    p.call_service.assert_not_awaited()
    r.notify.assert_not_awaited()


@pytest.mark.asyncio
async def test_lost_wake_response_continues_to_fresh_evidence(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    p.request_wake.side_effect = TimeoutError('synthetic lost response')
    await r.work.run(record)
    assert record['phase'] == 'stabilizing'
    p.request_wake.assert_awaited_once()


@pytest.mark.asyncio
async def test_operator_corrective_attempt_has_its_own_failure_notification(service, tmp_path, monkeypatch):
    b, r, p, car, clock, trip, record = await setup(service, tmp_path, monkeypatch)
    record['attempt_id'] = 'synthetic-authorized-correction'
    car['raw']['charge_state']['conn_charge_cable'] = 'Disconnected'
    await r.work.run(record)
    await r.work.fallback(record)
    assert record['failure']['reason'] == 'unplugged'
    assert r.notify.await_args.args[0] == 'work-test:synthetic-authorized-correction'
    r.notify.assert_awaited_once()
