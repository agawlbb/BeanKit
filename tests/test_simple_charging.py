"""Scheduled charging policy: synthetic providers, no live vehicle requests."""
from datetime import datetime
import time
from unittest.mock import AsyncMock
from types import SimpleNamespace

import pytest

from server.beankit.car_automations import iso
from server.beankit.ha import HomeAssistantError, ServiceValidationError
from server.beankit.rules import Rules, LIMIT, AMPS
from .test_car_automations import direct
from .test_server import service


def weather(provider, station, now, end, current=65, forecast=65):
    provider.weather_data[station] = {'properties': {
        'timestamp': iso(now), 'temperature': {'value': current, 'unitCode': 'wmoUnit:degF'}}}
    first = int(now // 3600) * 3600
    provider.weather_data[station + ':forecast'] = {'properties': {
        'generatedAt': iso(now), 'updateTime': iso(now - 4 * 3600), 'periods': [
            {'startTime': iso(stamp), 'endTime': iso(stamp + 3600),
             'temperature': forecast, 'temperatureUnit': 'F'}
            for stamp in range(first, int(end) + 3600, 3600)]}}


@pytest.mark.asyncio
@pytest.mark.parametrize('kind,amps,current,forecast,expected,hours', [
    ('pre_trip', 32, 65, 65, 95, 11), ('pre_trip', 32, 65, 45, 100, 11),
    ('trip_end', 32, 65, 65, 90, 5), ('trip_end', 32, 65, 45, 95, 5),
    ('trip_end', 32, 65, 38, 100, 5), ('trip_end', 16, 65, 65, 90, 11),
    ('trip_end', 20, 65, 45, 95, 11), ('trip_end', None, 65, 65, 100, 11),
])
async def test_complete_weather_and_capacity_select_the_limit_and_time(service, tmp_path, kind, amps, current, forecast, expected, hours):
    b, _, _ = service
    p, _ = await direct(b, tmp_path)
    now = float(int(time.time()))
    end = now + 20 * 3600
    weather(p, 'KGVL' if kind == 'pre_trip' else 'KCLT', now, end, current, forecast)
    result = b.car_automations.prepare(kind, end, amps)
    assert result['target_percent'] == expected
    assert datetime.fromisoformat(result['planned_at']).timestamp() == end - hours * 3600
    p.json.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('missing', ['all', 'current', 'forecast', 'gap', 'units', 'amps'])
async def test_missing_or_ambiguous_data_always_chooses_higher_and_earlier(service, tmp_path, missing):
    b, _, _ = service
    p, _ = await direct(b, tmp_path)
    now = float(int(time.time()))
    end = now + 20 * 3600
    weather(p, 'KCLT', now, end)
    amps = 32
    if missing == 'all':
        p.weather_data = {}
    elif missing == 'current':
        del p.weather_data['KCLT']
    elif missing == 'forecast':
        del p.weather_data['KCLT:forecast']
    elif missing == 'gap':
        p.weather_data['KCLT:forecast']['properties']['periods'].pop(18)
    elif missing == 'units':
        p.weather_data['KCLT']['properties']['temperature']['unitCode'] = 'unknown'
    else:
        amps = None
    result = b.car_automations.prepare('trip_end', end, amps)
    assert result['conservative']
    assert result['target_percent'] == 100
    assert datetime.fromisoformat(result['planned_at']).timestamp() == end - 11 * 3600


@pytest.mark.asyncio
async def test_home_sends_without_location_cable_telemetry_or_related_settings_revision(service, tmp_path):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    end = iso(time.time() + 3600)
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'on_trip': False, 'next_trip_start': end}}
    car.update(status='asleep', status_at=0, raw={})
    r = Rules(b); r.state = {'jobs': {}, 'seen': {}}
    await r.tick()
    identity = next(iter(r.state['jobs']))
    b.car_automations.record['revision'] += 1
    b.car_automations.record['settings']['trip_end']['hours_before'] = 6
    await r.execute(identity)
    assert r.state['jobs'][identity]['status'] == 'completed'
    commands = [call for call in p.json.await_args_list if call.args[1].endswith('/command/set_charge_limit')]
    assert len(commands) == 1 and commands[0].kwargs['params']['percent'] == 100
    await r.tick()
    assert len(r.state['jobs']) == 1  # the consumed timer does not become an idle command loop


@pytest.mark.asyncio
async def test_same_limit_can_be_sent_again_after_any_previous_result(service, tmp_path):
    b, _, _ = service
    p, _ = await direct(b, tmp_path)
    snapshot = {'available': True, 'trip_status': {'next_trip_start': iso(time.time()+3600)}}
    b.flight_snapshot = lambda _: snapshot
    r = Rules(b); r.state = {'jobs': {}, 'seen': {}}
    for previous in ('completed', 'unconfirmed', 'cancelled', 'skipped'):
        await r.schedule('home:same:95', [r.action(LIMIT, 95)], 'zone.home', 'Charging')
        identity = next(reversed(r.state['jobs']))
        await r.execute(identity)
        assert r.state['jobs'][identity]['status'] == 'completed'
        r.state['jobs'][identity]['status'] = previous
    assert len([call for call in p.json.await_args_list if call.args[1].endswith('/command/set_charge_limit')]) == 4


@pytest.mark.asyncio
async def test_work_uses_current_trip_end_and_waits_for_last_known_work_location(service, tmp_path):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    now = time.time()
    trip = {'on_trip': True, 'current_trip_end': iso(now+3600), 'next_trip_end': iso(now+48*3600)}
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': trip}
    r = Rules(b); r.state = {'jobs': {}, 'seen': {}}
    await r.tick()
    identity = next(iter(r.state['jobs']))
    await r.execute(identity)
    assert r.state['jobs'][identity]['waiting_for_work']
    p.json.assert_not_awaited()
    car['raw']['drive_state'].update(latitude=35, longitude=-80,
                                    timestamp=int((now-86400)*1000), gps_as_of=now-86400)
    car['raw']['charge_state'] = {}
    await r.execute(identity)
    assert r.state['jobs'][identity]['status'] == 'completed'
    assert r.state['jobs'][identity]['trip_field'] == 'current_trip_end'
    assert p.json.await_args.kwargs['params']['percent'] == 100


@pytest.mark.asyncio
async def test_provider_failure_can_retry_without_permanent_trip_lockout(service, tmp_path, monkeypatch):
    b, _, _ = service
    p, _ = await direct(b, tmp_path)
    now = [float(int(time.time()))]
    monkeypatch.setattr('server.beankit.rules.time.time', lambda: now[0])
    end = iso(now[0]+3600)
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'on_trip': False, 'next_trip_start': end}}
    b.rule_notification = AsyncMock()
    r = Rules(b); r.state = {'jobs': {}, 'seen': {}}
    async def advance(revision, deadline=None):
        now[0] = max(now[0]+.01, deadline or now[0])
    r.changes.wait = advance
    await r.tick()
    first = next(iter(r.state['jobs']))
    p.json = AsyncMock(side_effect=HomeAssistantError('Synthetic provider outage'))
    await r.execute(first)
    assert r.state['jobs'][first]['status'] == 'unconfirmed'
    b.rule_notification.assert_awaited_once()
    now[0] += 15
    await r.tick()
    second = next(reversed(r.state['jobs']))
    assert second != first
    p.json = AsyncMock(return_value={'result': True})
    await r.execute(second)
    assert r.state['jobs'][second]['status'] == 'completed'


@pytest.mark.asyncio
async def test_saved_start_survives_feed_outage_and_restart(service, tmp_path):
    b, _, _ = service
    p, _ = await direct(b, tmp_path)
    end = time.time() + 12 * 3600
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'on_trip': False, 'next_trip_start': iso(end)}}
    r = Rules(b); r.state = {'jobs': {}, 'seen': {}}
    await r.tick()
    assert not r.state['jobs']
    await r.save()
    restored = Rules(b); restored.state = await b.db.store('rules').async_load()
    b.flight_snapshot = lambda _: {'available': False}
    await restored.tick(end-11*3600+1)
    assert len(restored.state['jobs']) == 1
    p.json.assert_not_awaited()


@pytest.mark.asyncio
async def test_scheduled_limit_flag_does_not_bypass_other_command_readiness(service, tmp_path):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    car.update(status='asleep', status_at=0, raw={})
    with pytest.raises(HomeAssistantError):
        await p.call_service('lock', 'lock', {'entity_id': 'lock.car'}, scheduled_charge=True)
    with pytest.raises(ServiceValidationError):
        await p.call_service('number', 'set_value', {'entity_id': LIMIT, 'value': 101}, scheduled_charge=True)
    p.json.assert_not_awaited()


@pytest.mark.asyncio
async def test_conservative_started_plan_stays_higher_and_screen_matches_it(service, tmp_path):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    now = float(int(time.time()))
    end = now + 10 * 3600
    trip = {'on_trip': True, 'current_trip_end': iso(end)}
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': trip}
    car['raw']['charge_state']['charger_pilot_current'] = 32
    r = Rules(b); r.state = {'jobs': {}, 'seen': {}}; b.rules = r
    await r.tick()
    assert len(r.state['jobs']) == 1
    weather(p, 'KCLT', now, end)
    await r.tick()
    status = b.car_automations.status()
    b.rules = None
    assert status['target_percent'] == 100
    assert datetime.fromisoformat(status['planned_at']).timestamp() == end - 11 * 3600
    assert len(r.state['jobs']) == 1
    p.json.assert_not_awaited()


@pytest.mark.asyncio
async def test_configured_work_start_is_not_limited_to_24_hour_monitor_window(service, tmp_path):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    now = float(int(time.time()))
    end = now + 30 * 3600
    b.car_automations.record['settings']['trip_end'].update(hours_before=30, low_amps_hours_before=36)
    car['raw']['charge_state']['charger_pilot_current'] = 32
    weather(p, 'KCLT', now, end)
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'on_trip': True, 'current_trip_end': iso(end)}}
    r = Rules(b); r.state = {'jobs': {}, 'seen': {}}
    await r.tick()
    assert len(r.state['jobs']) == 1
    assert next(iter(r.state['jobs'].values()))['actions'][0]['value'] == 90
    p.json.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('oversized', [False, True])
async def test_provider_reads_all_chunks_but_keeps_the_response_size_bound(service, tmp_path, oversized):
    b, _, _ = service
    p, _ = await direct(b, tmp_path)
    del p.json
    class Response:
        status = 200
        headers = {}
        content = None
        async def __aenter__(self):
            self.content = self
            return self
        async def __aexit__(self, *args):
            pass
        async def iter_chunked(self, size):
            if oversized:
                for _ in range(17):
                    yield b'x' * 65536
            else:
                for chunk in (b'{"res', b'ult":', b'true}'):
                    yield chunk
    p.session = SimpleNamespace(request=lambda *args, **kwargs: Response(), close=AsyncMock())
    if oversized:
        with pytest.raises(HomeAssistantError, match='too large'):
            await p.json('GET', 'https://provider.test/state')
    else:
        assert await p.json('GET', 'https://provider.test/state') == {'result': True}


@pytest.mark.asyncio
async def test_failed_current_setting_does_not_block_the_next_monitor_attempt(service, tmp_path):
    b, _, _ = service
    p, _ = await direct(b, tmp_path)
    snapshot = {'available': True, 'trip_status': {'on_trip': True, 'current_trip_end': iso(time.time()+3600)}}
    b.flight_snapshot = lambda _: snapshot
    r = Rules(b); r.state = {'jobs': {}, 'seen': {}}
    await r.schedule('amps:same:32', [r.action(AMPS, 32)], 'zone.work_parking', 'Current')
    first = next(iter(r.state['jobs']))
    r.state['jobs'][first]['status'] = 'unconfirmed'
    await r.schedule('amps:same:32', [r.action(AMPS, 32)], 'zone.work_parking', 'Current')
    assert len(r.state['jobs']) == 2
    assert r.state['jobs'][next(reversed(r.state['jobs']))]['status'] == 'pending'
    p.json.assert_not_awaited()
