"""Direct providers and charging status: synthetic vehicles, never live commands."""
import asyncio
import copy
from datetime import datetime, timezone
import time
from unittest.mock import AsyncMock
import uuid

import pytest

from server.beankit.car_automations import CarAutomations, DEFAULTS, iso, validate
from server.beankit.ha import HomeAssistantError, State
from server.beankit.providers import Providers, available_current
from server.beankit.domain import vehicle_operations as operations
from server.beankit.domain.panels import validate_panel
from server.beankit.rules import CAR, CABLE, AMPS, LIMIT, Rules
from .test_server import service

ENTITIES = {CAR: 'location', CABLE: 'cable', AMPS: 'charge_current', LIMIT: 'charge_limit',
            'climate.car': 'climate', 'lock.car': 'lock', 'button.wake': 'wake',
            'binary_sensor.online': 'awake', 'button.horn': 'horn', 'cover.trunk': 'trunk'}


async def direct(backend, tmp_path):
    token = tmp_path / 'synthetic-tessie'
    token.write_text('synthetic-tessie-credential')
    configuration = {'tessie': {'token_file': str(token), 'vehicles': {
        'blue': {'vin': 'SYNTHETIC00000001', 'timezone': 'America/New_York', 'entities': ENTITIES}}},
        'zones': {'zone.home': {'latitude': 34, 'longitude': -83, 'radius': 100, 'timezone': 'America/New_York'},
                  'zone.work_parking': {'latitude': 35, 'longitude': -80, 'radius': 100, 'timezone': 'America/New_York'}}}
    provider = Providers(backend.ha, configuration, backend.db)
    backend.ha = provider
    await provider.prepare()
    provider.ha.ready = False
    provider.json = AsyncMock(return_value={'result': True})
    car = provider.vehicles['blue']
    stamp = int(time.time() * 1000)
    car.update(status='awake', status_at=time.time(), raw={
        'charge_state': {'timestamp': stamp, 'battery_level': 60, 'conn_charge_cable': 'SAE',
                         'charge_limit_soc': 95, 'charge_limit_soc_min': 50, 'charge_limit_soc_max': 100,
                         'charge_current_request': 16, 'charger_pilot_current': 20, 'charge_current_request_max': 48,
                         'charging_state': 'Charging', 'minutes_to_full_charge': 90},
        'drive_state': {'timestamp': stamp, 'gps_as_of': time.time(), 'latitude': 34, 'longitude': -83},
        'climate_state': {'timestamp': stamp, 'is_climate_on': False, 'min_avail_temp': 15, 'max_avail_temp': 28},
        'vehicle_state': {'timestamp': stamp, 'locked': False, 'rt': 0}})
    backend.config['rules'] = {'watch_id': 'a'*32, 'enabled': True}
    return provider, car


@pytest.mark.asyncio
async def test_owner_settings_are_atomic_revision_checked_and_restart_safe(service):
    b, client, owner = service
    assert (await client.post('/v1/owner/car_automations', json={})).status_code == 401
    initial = (await client.post('/v1/owner/car_automations', json={}, headers=owner)).json()
    changed = copy.deepcopy(initial['settings']); changed['pre_trip']['hours_before'] = 12.5
    value = {'revision': initial['revision'], 'settings': changed}
    accepted = await client.post('/v1/owner/car_automations_update', json=value, headers=owner)
    assert accepted.status_code == 200
    assert (await client.post('/v1/owner/car_automations_update', json=value, headers=owner)).json() == accepted.json()
    stale = copy.deepcopy(value); stale['settings']['pre_trip']['hours_before'] = 9
    assert (await client.post('/v1/owner/car_automations_update', json=stale, headers=owner)).status_code == 409
    invalid = copy.deepcopy(value); invalid['revision'] = accepted.json()['revision']
    invalid['settings']['trip_end']['cold_temperature_f'] = 60
    assert (await client.post('/v1/owner/car_automations_update', json=invalid, headers=owner)).status_code == 400
    restored = CarAutomations(b); await restored.start()
    assert restored.record == b.car_automations.record
    b.ha.services.async_call.assert_not_awaited()


@pytest.mark.parametrize('key,value', [('hours_before', 0), ('hours_before', float('nan')),
                                    ('base_percent', 110), ('base_percent', True), ('cold_percent', 90)])
def test_invalid_settings(key, value):
    settings = copy.deepcopy(DEFAULTS); settings['pre_trip'][key] = value
    with pytest.raises(ValueError):
        validate(settings)


@pytest.mark.asyncio
async def test_status_boundary_completion_time_and_no_wake(service, tmp_path, monkeypatch):
    b, client, owner = service
    p, car = await direct(b, tmp_path)
    now = float(int(time.time()))
    monkeypatch.setattr('server.beankit.car_automations.time.time', lambda: now)
    trip = {'on_trip': False, 'on_duty': False, 'next_trip_start': iso(now+86400)}
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': trip}
    first = (await client.post('/v1/owner/car_automations_status', json={}, headers=owner)).json()
    assert first['kind'] == 'pre_trip' and first['at_location'] is True and first['plugged_in'] is True
    assert first['available_amps'] == 20
    assert first['car_timezone'] == 'America/New_York'
    completion = datetime.fromisoformat(first['charging']['completion_at']).timestamp()
    assert completion == pytest.approx(car['raw']['charge_state']['timestamp']/1000 + 5400)
    trip['next_trip_start'] = iso(now+86401)
    assert b.car_automations.status()['visible'] is False
    trip['on_trip'] = True; trip['next_trip_end'] = iso(now+7200)
    assert b.car_automations.status()['kind'] == 'trip_end'
    trip['on_trip'] = False; trip['last_completed_trip'] = {'end': iso(now-3600)}
    assert b.car_automations.status()['kind'] == 'trip_end'
    trip['last_completed_trip'] = {'end': iso(now-3601)}
    assert b.car_automations.status()['visible'] is False
    p.json.assert_not_awaited()


@pytest.mark.parametrize('pilot,maximum,expected', [
    (0, 32, 32), (None, 32, 32), (20, 48, 20), (48, 32, 32),
    (0, 0, None), (None, None, None), (-1, 0, None),
])
@pytest.mark.asyncio
async def test_available_capacity_ignores_zero_pilot_without_inventing_amps(service, tmp_path, pilot, maximum, expected):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    raw = car['raw']['charge_state']
    raw.update(charger_pilot_current=pilot, charge_current_request_max=maximum,
               charging_state='Stopped', charger_actual_current=0)
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {
        'on_trip': True, 'next_trip_end': iso(time.time() + 10 * 3600)}}
    assert available_current(raw) == expected
    status = b.car_automations.status()
    assert status['available_amps'] == expected
    # Missing weather still chooses the higher limit, but no test outcome means no start time.
    assert status['target_percent'] == 100
    assert status['planned_at'] is None
    p.json.assert_not_awaited()


@pytest.mark.asyncio
async def test_weather_deadlines_cover_status_window_before_jobs_exist(service, tmp_path, monkeypatch):
    b, _, _ = service
    p, _ = await direct(b, tmp_path)
    now = float(int(time.time()))
    monkeypatch.setattr('server.beankit.rules.time.time', lambda: now)
    p.weather = {'enabled': True}
    p.weather_checked = {key: now for key in ('KGVL', 'KCLT', 'KGVL:forecast', 'KCLT:forecast')}
    r = Rules(b)
    r.state = {'jobs': {}}
    trip = {'on_trip': False, 'on_duty': False, 'next_trip_start': iso(now + 25 * 3600)}
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': trip}
    assert not r.weather_needed()
    assert now + 3600 in r.deadlines()  # opens the 24-hour display window
    trip['next_trip_start'] = iso(now + 24 * 3600)
    assert not r.state['jobs']
    assert r.weather_needed()
    assert now + 600 in r.deadlines() and now + 1800 in r.deadlines()
    trip.update(on_trip=True, next_trip_end=iso(now + 2 * 86400))
    assert not r.weather_needed()  # work timers fetch weather only when they fire
    trip.update(on_trip=False, last_completed_trip={'end': iso(now - 3600)})
    assert not r.weather_needed()
    assert now + 1 in r.deadlines()
    trip['last_completed_trip']['end'] = iso(now - 3601)
    trip['next_trip_start'] = iso(now + 25 * 3600)
    assert not r.weather_needed()
    p.weather['enabled'] = False
    trip['on_trip'] = True
    assert not r.weather_needed()
    p.json.assert_not_awaited()


@pytest.mark.asyncio
async def test_status_keeps_last_known_data_but_commands_still_reject_stale_evidence(service, tmp_path):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'on_trip': True, 'next_trip_end': iso(time.time()+3600)}}
    car['raw']['drive_state']['timestamp'] -= 86400000
    car['raw']['charge_state']['timestamp'] -= 86400000
    source = car['raw']['charge_state']['timestamp'] / 1000
    status = b.car_automations.status()
    assert status['at_location'] is False and status['plugged_in'] is True
    assert status['available_amps'] == 20
    assert status['charging']['battery_percent'] == 60
    assert status['charging']['limit_percent'] == 95
    assert datetime.fromisoformat(status['observed_at']).timestamp() == pytest.approx(source)
    assert datetime.fromisoformat(status['charging']['completion_at']).timestamp() == pytest.approx(source + 5400)
    assert p.state(CAR) is None and p.state(CABLE) is None and p.state(AMPS) is None
    assert Rules(b).state_of(CABLE) is None
    car['raw']['charge_state'] = {}
    status = b.car_automations.status()
    assert status['plugged_in'] is None and status['available_amps'] is None and status['charging'] is None
    p.json.assert_not_awaited()


@pytest.mark.asyncio
async def test_ha_status_uses_last_reported_age_without_relaxing_fresh_state_reads(service):
    b, _, _ = service
    b.config['rules'] = {'watch_id': 'a'*32}
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {
        'on_trip': False, 'on_duty': False, 'next_trip_start': iso(time.time()+3600)}}
    stamp = datetime.fromtimestamp(time.time() - 3600, timezone.utc)
    for entity, state, attrs in (
        (CAR, 'home', {'latitude': 34, 'longitude': -83}),
        (CABLE, 'on', {}), (AMPS, '16', {'max': 32}),
        ('zone.home', '0', {'latitude': 34, 'longitude': -83, 'radius': 100}),
    ):
        b.ha._states[entity] = State(state, attrs, stamp, stamp)
    status = b.car_automations.status()
    assert status['at_location'] is True and status['plugged_in'] is True
    assert status['available_amps'] == 32
    assert datetime.fromisoformat(status['observed_at']).timestamp() == stamp.timestamp()
    assert b.car_automations.state(CABLE) is None
    b.ha._states[CABLE] = State('unavailable', {}, stamp)
    assert b.car_automations.status()['plugged_in'] is None
    b.ha.services.async_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_last_known_unplugged_and_old_gps_keep_their_original_age(service, tmp_path):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {
        'on_trip': False, 'on_duty': False, 'next_trip_start': iso(time.time()+3600)}}
    gps = time.time() - 7 * 86400
    car['raw']['drive_state']['gps_as_of'] = gps
    car['raw']['charge_state'].update(conn_charge_cable='Disconnected', charging_state='Disconnected')
    status = b.car_automations.status()
    assert status['at_location'] is True and status['plugged_in'] is False
    assert datetime.fromisoformat(status['observed_at']).timestamp() == pytest.approx(gps)
    assert p.state(CAR) is None
    car['raw']['drive_state'] = {}
    assert b.car_automations.status()['at_location'] is None
    car['raw']['charge_state']['timestamp'] = (time.time()+3600)*1000
    status = b.car_automations.status()
    assert status['plugged_in'] is None and status['charging'] is None
    p.json.assert_not_awaited()


@pytest.mark.asyncio
async def test_forecast_window_and_exact_amp_threshold_share_rule_calculation(service, tmp_path):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    end = time.time()+36000
    p.weather_data = {'KCLT': {'properties': {'timestamp': iso(time.time()), 'temperature': {'value': 20, 'unitCode': 'wmoUnit:degC'}}},
        'KCLT:forecast': {'properties': {'updateTime': iso(time.time()), 'periods': [
            {'startTime': iso(end-3600), 'temperature': 35, 'temperatureUnit': 'F'},
            {'startTime': iso(end+3600), 'temperature': -20, 'temperatureUnit': 'F'}]}}}
    projection = b.car_automations.prepare('trip_end', end, 20)
    assert projection['target_percent'] == 100
    assert datetime.fromisoformat(projection['planned_at']).timestamp() == pytest.approx(end-12*3600)
    assert projection['temperature'] == {'temperature_f': 35, 'source': 'forecast'}
    assert datetime.fromisoformat(b.car_automations.prepare('trip_end', end, 20.1)['planned_at']).timestamp() == pytest.approx(end-12*3600)
    assert b.car_automations.prepare('pre_trip', end)['target_percent'] == 100


@pytest.mark.asyncio
@pytest.mark.parametrize('kind,station,target', [('pre_trip', 'KGVL', 100), ('trip_end', 'KCLT', 95)])
async def test_recent_forecast_generation_drives_display_and_due_rule_limit(service, tmp_path, monkeypatch, kind, station, target):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    now = float(int(time.time()))
    monkeypatch.setattr('server.beankit.providers.time.time', lambda: now)
    end = now + 3600
    generated = iso(now - 1800)
    forecast = {'properties': {'updateTime': iso(now - 3 * 3600), 'generatedAt': generated, 'periods': [
        {'startTime': iso(now), 'temperature': 45, 'temperatureUnit': 'F'},
        {'startTime': iso(end - 60), 'temperature': 60, 'temperatureUnit': 'F'},
        {'startTime': iso(end + 3600), 'temperature': 10, 'temperatureUnit': 'F'}]}}
    p.weather_data[station] = {'geometry': {'coordinates': [-83, 34]}, 'properties': {
        'timestamp': iso(now), 'temperature': {'value': 65, 'unitCode': 'wmoUnit:degF'}}}
    p.weather_checked[station] = now
    p.json = AsyncMock(side_effect=[{'properties': {'forecastHourly': 'https://api.weather.gov/gridpoints/test/hourly'}}, forecast])
    await p.refresh_station(station)
    assert all(period['_source_time'] == generated for period in p.weather_data[station + ':forecast']['properties']['periods'])
    trip = {'on_trip': kind == 'trip_end', 'on_duty': False,
            'next_trip_start': iso(end), 'next_trip_end': iso(end)}
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': trip}
    car['raw']['charge_state']['charger_pilot_current'] = 32
    if kind == 'trip_end':
        car['raw']['drive_state'].update(latitude=35, longitude=-80)
    status = b.car_automations.status()
    assert status['temperature'] == {'temperature_f': 45, 'source': 'forecast'}
    assert status['target_percent'] == target
    if kind == 'pre_trip':
        assert datetime.fromisoformat(status['planned_at']).timestamp() == pytest.approx(end - 11 * 3600)
    else:
        assert status['planned_at'] is None
    r = Rules(b)
    r.state = {'seen': {}, 'jobs': {}, 'on_trip': trip['on_trip']}
    await r.tick()
    limits = [a['value'] for job in r.state['jobs'].values() for a in job['actions'] if a['entity'] == LIMIT]
    assert limits == ([target] if kind == 'pre_trip' else [])
    assert all(call.args[0] == 'GET' for call in p.json.await_args_list)


@pytest.mark.asyncio
@pytest.mark.parametrize('refresh', ['failed', 'empty', 'invalid', 'stale'])
async def test_unusable_forecast_refresh_preserves_cache_and_original_age(service, tmp_path, monkeypatch, refresh):
    b, _, _ = service
    p, _ = await direct(b, tmp_path)
    now = time.time()
    monkeypatch.setattr('server.beankit.providers.time.time', lambda: now)
    source = iso(now - 3600)
    cached = {'properties': {'generatedAt': source, 'updateTime': iso(now - 4 * 3600), 'periods': [
        {'startTime': iso(now + 3600), 'temperature': 35, 'temperatureUnit': 'F', '_source_time': source}]}}
    p.weather_data = {'KGVL': {'geometry': {'coordinates': [-83, 34]}}, 'KGVL:forecast': copy.deepcopy(cached)}
    p.weather_checked['KGVL'] = now
    incoming = {'properties': {'generatedAt': iso(now), 'periods': []}}
    if refresh == 'invalid':
        incoming['properties']['periods'] = [{'startTime': iso(now + 3600), 'temperature': 999, 'temperatureUnit': 'F'}]
    if refresh == 'stale':
        incoming = {'properties': {'generatedAt': iso(now - 3 * 3600), 'periods': cached['properties']['periods']}}
    p.json = AsyncMock(side_effect=[{'properties': {'forecastHourly': 'https://api.weather.gov/gridpoints/test/hourly'}},
                                   HomeAssistantError('Synthetic read failure') if refresh == 'failed' else incoming])
    if refresh == 'failed':
        with pytest.raises(HomeAssistantError):
            await p.refresh_station('KGVL')
    else:
        await p.refresh_station('KGVL')
    assert p.weather_data['KGVL:forecast'] == cached
    assert p.temperature_window('KGVL', now, now + 7200) == {'temperature_f': 35, 'source': 'forecast'}
    now += 3601
    assert p.temperature_window('KGVL', now - 3601, now + 3600) is None


@pytest.mark.asyncio
async def test_partial_forecast_refresh_does_not_renew_retained_period_age(service, tmp_path, monkeypatch):
    b, _, _ = service
    p, _ = await direct(b, tmp_path)
    now = float(int(time.time()))
    monkeypatch.setattr('server.beankit.providers.time.time', lambda: now)
    source = iso(now - 3600)
    end = now + 7200
    p.weather_data = {'KGVL': {'geometry': {'coordinates': [-83, 34]}},
        'KGVL:forecast': {'properties': {'generatedAt': source, 'periods': [
            {'startTime': iso(now + 600), 'temperature': 35, 'temperatureUnit': 'F', '_source_time': source}]}}}
    p.weather_checked['KGVL'] = now
    p.json = AsyncMock(side_effect=[{'properties': {'forecastHourly': 'https://api.weather.gov/gridpoints/test/hourly'}},
        {'properties': {'generatedAt': iso(now), 'updateTime': iso(now - 3 * 3600), 'periods': [
            {'startTime': iso(end), 'temperature': 13, 'temperatureUnit': 'C'}]}}])
    await p.refresh_station('KGVL')
    assert p.weather_data['KGVL:forecast']['properties']['periods'][0]['_source_time'] == source
    assert p.temperature_window('KGVL', now, end)['temperature_f'] == 35
    now += 3601
    assert p.temperature_window('KGVL', now - 3601, end)['temperature_f'] == pytest.approx(55.4)


@pytest.mark.asyncio
async def test_shared_wake_is_durable_across_lost_response_and_restart(service, tmp_path):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    car['status'] = 'asleep'
    async def lost(*args, **kwargs):
        saved = await b.db.store('provider_wakes').async_load()
        assert next(iter(saved.values()))['dispatched'] is True
        raise HomeAssistantError('Synthetic lost wake response')
    p.json = AsyncMock(side_effect=lost)
    with pytest.raises(HomeAssistantError):
        await p.request_wake('button.wake', time.time()+90)
    await p.request_wake('climate.car', time.time()+90)
    await p.prepare()
    await p.request_wake('button.wake', time.time()+90)
    assert p.json.await_count == 1


@pytest.mark.asyncio
async def test_cached_reads_never_wake_or_promote_old_timestamps(service, tmp_path):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    old = copy.deepcopy(car['raw']); old['vin'] = car['vin']; old['climate_state']['timestamp'] -= 300000
    car['raw'] = {}
    p.json = AsyncMock(side_effect=[{'status': 'asleep'}, old])
    await p.refresh_car('blue')
    assert p.state('climate.car') is None
    assert all(c.args[0] == 'GET' for c in p.json.await_args_list)
    assert p.json.await_args_list[1].kwargs['params'] == {'use_cache': 'true'}
    await p.refresh_car('blue')
    assert p.json.await_count == 2


@pytest.mark.asyncio
async def test_direct_commands_use_single_attempt_and_keep_house_actions_on_ha(service, tmp_path):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    await p.call_service('climate', 'turn_on', {'entity_id': 'climate.car'})
    assert p.json.await_args.kwargs['params'] == {'max_attempts': 1, 'wait_for_completion': 'true'}
    assert p.json.await_args.args[1].endswith('/command/start_climate')
    await p.call_service('cover', 'close_cover', {'entity_id': 'cover.trunk'})
    assert p.json.await_count == 1  # already closed: never toggle it open
    p.ha.call_service = AsyncMock()
    await p.call_service('script', 'turn_on', {'entity_id': 'script.house'})
    p.ha.call_service.assert_awaited_once_with('script', 'turn_on', {'entity_id': 'script.house'})


@pytest.mark.asyncio
async def test_binding_change_cancels_accepted_work_without_new_dispatch(service, tmp_path):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    panel = validate_panel({'type': 'driving', 'id': 'drive', 'garage_entity': 'cover.house',
        'trunk_entity': 'cover.trunk', 'climate_entity': 'climate.car', 'wake_entity': 'button.wake',
        'awake_entity': 'binary_sensor.online', 'horn_entity': 'button.horn'})
    watch = b.runtime['manager'].watches['a'*32]; watch['panels'] = [panel]
    value = {'action': 'operation_submit', 'operation_id': str(uuid.uuid4()), 'issued_at_ms': operations.now_ms(),
             'panel_id': 'drive', 'panel_config': panel, 'command': 'honk'}
    operations.handle(p, b.runtime, 'a'*32, watch, value)
    op = b.runtime['vehicle_operations'][('a'*32, value['operation_id'])]
    assert await operations.valid(p, b.runtime, op)
    car['vin'] = 'SYNTHETIC00000002'
    assert not await operations.valid(p, b.runtime, op)
    op['gate'].set(); await op['task']
    p.json.assert_not_awaited()


def driving_watch(backend):
    panel = validate_panel({'type': 'driving', 'id': 'drive', 'garage_entity': 'cover.house',
        'trunk_entity': 'cover.trunk', 'climate_entity': 'climate.car', 'wake_entity': 'button.wake',
        'awake_entity': 'binary_sensor.online', 'horn_entity': 'button.horn'})
    watch = backend.runtime['manager'].watches['a'*32]; watch['panels'] = [panel]
    return watch, {'action': 'operation_submit', 'operation_id': str(uuid.uuid4()),
        'issued_at_ms': operations.now_ms(), 'panel_id': 'drive', 'panel_config': panel, 'command': 'climate_on'}


@pytest.mark.asyncio
async def test_ha_outage_command_is_durable_confirmed_and_duplicate_safe(service, tmp_path):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    watch, body = driving_watch(b)
    async def transport(method, url, **kwargs):
        if method == 'GET':
            return {'status': 'awake'} if url.endswith('/status') else {**copy.deepcopy(car['raw']), 'vin': car['vin']}
        saved = (await b.db.store('operations').async_load())['operations'][0]
        assert saved['status'] == 'delivering' and saved['provider_bindings']
        car['raw']['climate_state'].update(is_climate_on=True, timestamp=int(time.time()*1000))
        return {'result': True}
    p.json = AsyncMock(side_effect=transport)
    result = await b.operation('a'*32, watch, body, operations.now_ms())
    assert result['operation_status'] in operations.ACTIVE
    op = b.runtime['vehicle_operations'][('a'*32, body['operation_id'])]
    await asyncio.wait_for(op['task'], 3)
    assert op['status'] == 'complete'
    await b.operation('a'*32, watch, body, operations.now_ms())
    posts = [c for c in p.json.await_args_list if c.args[0] == 'POST']
    assert len(posts) == 1 and posts[0].args[1].endswith('/command/start_climate')
    assert not p.ha.ready


@pytest.mark.asyncio
async def test_ambiguous_horn_boundary_survives_recovery_without_replay(service, tmp_path):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    watch, body = driving_watch(b); body['command'] = 'honk'
    async def transport(method, url, **kwargs):
        if method == 'GET':
            return {'status': 'awake'} if url.endswith('/status') else {**copy.deepcopy(car['raw']), 'vin': car['vin']}
        saved = (await b.db.store('operations').async_load())['operations'][0]
        assert saved['sent'] is True
        raise HomeAssistantError('Synthetic ambiguous command response')
    p.json = AsyncMock(side_effect=transport)
    await b.operation('a'*32, watch, body, operations.now_ms())
    op = b.runtime['vehicle_operations'][('a'*32, body['operation_id'])]
    await asyncio.sleep(.05)
    assert op['sent'] is True
    saved = operations.records(b.runtime)[0]
    saved['issued'] = operations.now_ms() - 196000
    saved['not_before'] = saved['issued']
    op['task'].cancel(); await op['task']
    await operations.restore(p, b.runtime, [saved])
    restored = b.runtime['vehicle_operations'][('a'*32, body['operation_id'])]
    await asyncio.wait_for(restored['task'], 1)
    assert restored['status'] == 'unconfirmed'
    assert len([c for c in p.json.await_args_list if c.args[0] == 'POST']) == 1


@pytest.mark.asyncio
async def test_due_sleeping_rule_can_wake_once_but_status_never_does(service, tmp_path):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    car['status'] = 'asleep'
    car['raw']['drive_state']['timestamp'] -= 300000
    car['raw']['charge_state']['timestamp'] -= 300000
    car['raw']['charge_state']['charge_limit_soc'] = 80
    b.flight_snapshot = lambda _: {'available': True, 'trip_status': {'on_trip': False, 'on_duty': False,
                                                                  'next_trip_start': iso(time.time()+3600)}}
    # Fixed source timestamp prevents repeated tick identities changing.
    snapshot = b.flight_snapshot(None); b.flight_snapshot = lambda _: snapshot
    r = Rules(b); r.state = {'jobs': {}, 'seen': {}}
    await r.tick()
    assert len(r.state['jobs']) == 1
    await r.tick()
    assert len(r.state['jobs']) == 1
    b.car_automations.status()
    p.json.assert_not_awaited()
    assert p.sleeping_parked(CAR, 'zone.home') is not None
    assert p.sleeping_parked(CAR, 'zone.work_parking') is None


@pytest.mark.asyncio
async def test_provider_cannot_mix_two_cars_or_fall_back_to_ha_roles(service, tmp_path):
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    watch, body = driving_watch(b)
    p.validate_panels(watch['panels'])
    changed = copy.deepcopy(body['panel_config']); changed['climate_entity'] = 'climate.unbound'
    with pytest.raises(ValueError):
        p.validate_panels([changed])


@pytest.mark.asyncio
async def test_cancelled_before_external_wake_does_not_poison_next_donor(service, tmp_path, monkeypatch):
    from types import SimpleNamespace
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    car['status'] = 'asleep'
    original = b.db.store
    real = original('provider_wakes')
    calls = 0
    async def cancelled_save(value):
        nonlocal calls
        await real.async_save(value)
        calls += 1
        if calls == 1:
            raise asyncio.CancelledError
    monkeypatch.setattr(b.db, 'store', lambda name: SimpleNamespace(async_save=cancelled_save) if name == 'provider_wakes' else original(name))
    watch, body = driving_watch(b)
    operations.handle(p, b.runtime, 'a'*32, watch, body)
    op = b.runtime['vehicle_operations'][('a'*32, body['operation_id'])]
    with pytest.raises(asyncio.CancelledError):
        await operations.service(p, b.runtime, op, 'button', 'press', {'entity_id': 'button.wake'})
    assert not p.wakes
    assert await real.async_load() == {}
    assert op['wake_started'] is False and 'wake_call_started' not in op
    saved_op = (await original('operations').async_load())['operations'][0]
    assert saved_op['wake_started'] is False
    op['task'].cancel(); await asyncio.gather(op['task'], return_exceptions=True)
    p.json.assert_not_awaited()
    await p.request_wake('climate.car', time.time()+90)
    p.json.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('cancel_store', ['provider_wakes', 'rules'])
async def test_rule_cancelled_before_wake_remains_recoverable(service, tmp_path, monkeypatch, cancel_store):
    from types import SimpleNamespace
    b, _, _ = service
    p, car = await direct(b, tmp_path)
    car['status'] = 'asleep'
    snapshot = {'available': True, 'trip_status': {'on_trip': False, 'next_trip_start': iso(time.time()+3600)}}
    b.flight_snapshot = lambda _: snapshot
    r = Rules(b); r.state = {'jobs': {}, 'seen': {}}
    await r.schedule('home:synthetic:100', [r.action(LIMIT, 100)], 'zone.home', 'Synthetic rule')
    original = b.db.store; real = original(cancel_store); called = False
    async def cancelled_save(value):
        nonlocal called
        await real.async_save(value)
        if not called:
            called = True
            raise asyncio.CancelledError
    monkeypatch.setattr(b.db, 'store', lambda name: SimpleNamespace(async_save=cancelled_save) if name == cancel_store else original(name))
    identity = next(iter(r.state['jobs']))
    with pytest.raises(asyncio.CancelledError):
        await r.execute(identity)
    assert r.state['jobs'][identity]['wake_requested'] is False
    saved = await original('rules').async_load()
    assert saved['jobs'][identity]['wake_requested'] is False
    assert all(call.args[0] == 'GET' for call in p.json.await_args_list)
