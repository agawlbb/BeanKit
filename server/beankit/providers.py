"""Provider routing behind the existing control protocol. Reads never wake a car."""
import asyncio
from datetime import datetime, timezone
import hashlib
import math
from pathlib import Path
from types import SimpleNamespace
import time
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import aiohttp

from .ha import State, HomeAssistantError, ServiceValidationError, async_dispatcher_send

ROLES = {
    'battery': 'sensor', 'location': 'device_tracker', 'cable': 'binary_sensor',
    'awake': 'binary_sensor', 'wake': 'button', 'horn': 'button', 'lock': 'lock',
    'climate': 'climate', 'trunk': 'cover', 'sentry': 'switch',
    'charge_limit': 'number', 'charge_current': 'number',
}


def numeric(value):
    return float(value) if type(value) in (int, float) and math.isfinite(value) else None


def numeric_string(value):
    try:
        return numeric(float(value))
    except (ValueError, TypeError):
        return None


def available_current(raw):
    # A stopped/scheduled charger may report a zero pilot alongside a valid
    # available maximum. Zero/missing readings do not cap positive capacity.
    values = [numeric(raw.get(key)) for key in ('charger_pilot_current', 'charge_current_request_max')]
    positive = [value for value in values if value is not None and value > 0]
    return min(positive) if positive else None


def timestamp(value):
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
    except (AttributeError, ValueError, TypeError):
        return None


def recent(stamp, age=120):
    return stamp is not None and -5 <= time.time() - stamp <= age


def forecast_periods(properties):
    # NWS can generate a current response from an older forecast issuance.
    source = properties.get('generatedAt') or properties.get('updateTime')
    if not recent(timestamp(source), 7200):
        return []
    result = []
    for item in properties.get('periods') or []:
        if not isinstance(item, dict):
            continue
        period = dict(item)
        period.setdefault('_source_time', source)
        stamp = timestamp(period.get('startTime'))
        value = numeric(period.get('temperature'))
        unit = period.get('temperatureUnit')
        if stamp is None or stamp < time.time() - 3600 or value is None or unit not in ('C', 'F'):
            continue
        fahrenheit = value * 9 / 5 + 32 if unit == 'C' else value
        if -100 < fahrenheit < 150 and recent(timestamp(period['_source_time']), 7200):
            result.append(period)
    return result


class Providers:
    """HA-shaped compatibility boundary; availability is scoped to each target."""
    def __init__(self, ha, configuration, database):
        self.ha, self.configuration, self.db = ha, configuration, database
        self.bindings, self.vehicles, self.tasks, self.wakes = {}, {}, [], {}
        self.zones = configuration.get('zones', {})
        for entity, zone in self.zones.items():
            if not entity.startswith('zone.') or not all(numeric(zone.get(k)) is not None for k in ('latitude', 'longitude', 'radius')):
                raise ValueError('Invalid zone')
            if not -90 <= zone['latitude'] <= 90 or not -180 <= zone['longitude'] <= 180 or zone['radius'] <= 0:
                raise ValueError('Invalid zone')
            ZoneInfo(zone.get('timezone', 'America/New_York'))
        settings = configuration.get('tessie', {})
        self.token = Path(settings['token_file']).read_text().strip() if settings.get('vehicles') else ''
        if settings.get('vehicles') and not self.token:
            raise ValueError('Tessie credential missing')
        for identity, value in settings.get('vehicles', {}).items():
            vin = value.get('vin', '')
            if len(vin) != 17 or not vin.isalnum() or len(self.vehicles) >= 4:
                raise ValueError('Invalid vehicle')
            ZoneInfo(value.get('timezone', 'America/New_York'))
            self.vehicles[identity] = {**value, 'raw': {}, 'status': None, 'status_at': 0,
                                      'checked': 0, 'lock': asyncio.Lock()}
            for entity, role in value.get('entities', {}).items():
                if role not in ROLES or entity.split('.')[0] != ROLES[role] or entity in self.bindings:
                    raise ValueError('Invalid vehicle role binding')
                self.bindings[entity] = (identity, role)
        self.states = SimpleNamespace(get=self.state)
        self.services = SimpleNamespace(async_call=self.call_service)
        self.session, self.wake_lock = None, asyncio.Lock()
        self.weather = configuration.get('weather', {})
        self.weather_data, self.weather_checked = {}, {}
        self.cooldowns = {}

    def __getattr__(self, key):
        return getattr(self.ha, key)

    @property
    def ready(self):
        # Queue acceptance and unrelated targets must not depend on HA availability.
        return True

    @property
    def _states(self):
        result = dict(self.ha._states)
        for entity in (*self.bindings, *self.zones):
            state = self.state(entity) or State('unavailable', {}, datetime.now(timezone.utc))
            attrs = dict(state.attributes)
            if entity in self.bindings:
                identity, role = self.bindings[entity]
                attrs['friendly_name'] = self.vehicles[identity].get('name', identity.title()) + ' ' + role.replace('_', ' ').title()
                if role == 'battery':
                    attrs['unit_of_measurement'] = '%'
            result[entity] = State(state.state, attrs, state.last_updated, state.last_reported)
        return result

    def binding(self, entity):
        if entity in self.zones:
            import json
            return hashlib.sha256(json.dumps(self.zones[entity], sort_keys=True).encode()).hexdigest()
        if entity not in self.bindings:
            return 'ha:' + entity
        identity, role = self.bindings[entity]
        return hashlib.sha256((self.vehicles[identity]['vin'] + ':' + role + ':' + self.token).encode()).hexdigest()

    def sleeping_parked(self, location_entity, zone_entity, require_cable=True):
        """Cached guards may authorize one due wake, never physical setting dispatch."""
        if location_entity not in self.bindings or zone_entity not in self.zones:
            return None
        car = self.vehicles[self.bindings[location_entity][0]]
        if not recent(car['status_at']) or car['status'] != 'asleep':
            return None
        location, charge = car['raw'].get('drive_state', {}), car['raw'].get('charge_state', {})
        if numeric(location.get('timestamp')) is None or numeric(charge.get('timestamp')) is None:
            return None
        from .rules import distance
        separation = distance(location, self.zones[zone_entity])
        if separation is None or separation > self.zones[zone_entity]['radius'] or (require_cable and charge.get('conn_charge_cable') not in ('SAE', 'IEC', 'GB', 'Tesla')):
            return None
        return charge

    def capture(self, panel):
        return {value: self.binding(value) for key, value in panel.items()
                if (key == 'entity' or key.endswith('_entity')) and value and not key.startswith('spotify_')}

    def validate_panels(self, panels):
        for panel in panels:
            wake = panel.get('wake_entity')
            if wake not in self.bindings:
                continue
            vehicle = self.bindings[wake][0]
            for role in ('awake_entity', 'climate_entity', 'battery_entity', 'trunk_entity', 'horn_entity', 'lock_entity'):
                entity = panel.get(role)
                if entity and (entity not in self.bindings or self.bindings[entity][0] != vehicle):
                    raise ValueError('Bind all vehicle roles to the same Tessie vehicle')

    def state(self, entity):
        return self._state(entity, require_recent=True)

    def last_known_state(self, entity):
        """Unaged reports for display and the approved trip-end location/plug check."""
        return self._state(entity, require_recent=False)

    def _state(self, entity, *, require_recent):
        if entity in self.zones:
            return State('0', dict(self.zones[entity]), datetime.now(timezone.utc))
        if entity not in self.bindings:
            return self.ha.states.get(entity)
        identity, role = self.bindings[entity]
        car = self.vehicles[identity]
        if role in ('awake', 'wake', 'horn'):
            if not recent(car['status_at']):
                return None
            value = ('on' if car['status'] == 'awake' else 'off') if role == 'awake' else 'unknown'
            return State(value, {}, datetime.fromtimestamp(car['status_at'], timezone.utc))
        block = ('charge_state' if role in ('battery', 'cable', 'charge_limit', 'charge_current') else
                 'drive_state' if role == 'location' else 'climate_state' if role == 'climate' else 'vehicle_state')
        raw = car['raw'].get(block, {})
        stamp = numeric(raw.get('timestamp'))
        stamp = stamp / 1000 if stamp is not None else None
        if stamp is None or stamp <= 0 or stamp > time.time() + 5 or (require_recent and not recent(stamp)):
            return None
        attrs = {}
        if role == 'battery':
            value = numeric(raw.get('battery_level')); attrs = {'unit_of_measurement': '%'}
        elif role == 'location':
            gps = numeric(raw.get('gps_as_of'))
            if gps is not None and (gps <= 0 or gps > time.time() + 5 or (require_recent and not recent(gps))):
                return None
            if not require_recent and gps is not None:
                stamp = min(stamp, gps)
            value = 'not_home'; attrs = {k: raw.get(k) for k in ('latitude', 'longitude')}
        elif role == 'cable':
            cable = raw.get('conn_charge_cable')
            if not isinstance(cable, str):
                return None
            value = 'off' if cable in ('<invalid>', '', 'Disconnected') else 'on'
        elif role == 'charge_limit':
            value = numeric(raw.get('charge_limit_soc'))
            attrs = {'min': raw.get('charge_limit_soc_min', 50), 'max': raw.get('charge_limit_soc_max', 100)}
        elif role == 'charge_current':
            value = numeric(raw.get('charge_current_request'))
            attrs = {'max': available_current(raw)}
        elif role == 'climate':
            enabled = raw.get('is_climate_on')
            if type(enabled) is not bool:
                return None
            value = 'heat_cool' if enabled else 'off'
            attrs = {'supported_features': 385, 'temperature_unit': '°C', 'min_temp': raw.get('min_avail_temp'),
                     'max_temp': raw.get('max_avail_temp'), 'temperature': raw.get('driver_temp_setting')}
        elif role == 'lock':
            enabled = raw.get('locked')
            if type(enabled) is not bool:
                return None
            value = 'locked' if enabled else 'unlocked'
        elif role == 'sentry':
            enabled = raw.get('sentry_mode')
            if type(enabled) is not bool:
                return None
            value = 'on' if enabled else 'off'
        else:
            opened = numeric(raw.get('rt'))
            if opened is None:
                return None
            value = 'closed' if opened == 0 else 'open'
            attrs = {'supported_features': 3}
        if value is None:
            return None
        return State(str(value), attrs, datetime.fromtimestamp(stamp, timezone.utc))

    async def prepare(self):
        self.wakes = await self.db.store('provider_wakes').async_load() or {}
        self.weather_data = await self.db.store('weather').async_load() or {}

    async def start(self):
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20))
        await self.ha.start()
        # Observations are fetched by visible reads or actual scheduled work.

    async def close(self):
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        await self.ha.close()
        if self.session:
            await self.session.close()

    async def json(self, method, url, *, tessie=False, params=None):
        if time.time() < self.cooldowns.get(urlsplit(url).netloc, 0):
            raise HomeAssistantError('Provider retry pending')
        headers = {'Authorization': 'Bearer ' + self.token} if tessie else {
            'User-Agent': self.weather.get('user_agent', 'BeanKit (https://beankit.coffeybean.com)'),
            'Accept': 'application/geo+json'}
        async with self.session.request(method, url, headers=headers, params=params, allow_redirects=False) as response:
            if response.status == 429:
                delay = numeric_string(response.headers.get('Retry-After'))
                self.cooldowns[urlsplit(url).netloc] = time.time() + min(180, max(5, delay or 30))
                raise HomeAssistantError('Provider retry pending')
            if response.status in (401, 403, 400, 404, 422):
                raise ServiceValidationError('Provider rejected request')
            if response.status != 200:
                raise HomeAssistantError('Provider temporarily unavailable')
            raw = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                raw.extend(chunk)
                if len(raw) > 1024 * 1024:
                    raise HomeAssistantError('Provider response too large')
            import json
            return json.loads(raw)

    async def refresh_car(self, identity, active=False):
        car = self.vehicles[identity]
        async with car['lock']:
            if time.monotonic() - car['checked'] < (5 if active else 60):
                return
            car['checked'] = time.monotonic()
            root = 'https://api.tessie.com/' + car['vin']
            status = await self.json('GET', root + '/status', tessie=True)
            if status.get('status') not in ('awake', 'asleep', 'waiting_for_sleep'):
                raise HomeAssistantError('Unknown vehicle status')
            car['status'], car['status_at'] = status['status'], time.time()
            raw = await self.json('GET', root + '/state', tessie=True, params={'use_cache': 'true'})
            if raw.get('vin') != car['vin']:
                raise HomeAssistantError('Vehicle identity mismatch')
            for block in ('drive_state', 'charge_state', 'climate_state', 'vehicle_state'):
                incoming = raw.get(block, {})
                old = car['raw'].get(block, {})
                if numeric(incoming.get('timestamp')) is not None and incoming['timestamp'] >= old.get('timestamp', 0):
                    car['raw'][block] = incoming
        async_dispatcher_send(self, 'updated')

    async def refresh_active(self, deadline_ms, entities=None):
        identities = set(self.vehicles) if entities is None else {self.bindings[e][0] for e in entities if e in self.bindings}
        try:
            async with asyncio.timeout(max(.01, min(5, deadline_ms / 1000 - time.time()))):
                await asyncio.gather(self.ha.refresh_active(deadline_ms),
                                     *(self.safe_refresh(identity, True) for identity in identities))
        except (TimeoutError, HomeAssistantError):
            pass

    async def safe_refresh(self, identity, active=False):
        try:
            await self.refresh_car(identity, active)
        except Exception:
            pass  # Never log provider bodies, credentials, URLs or locations.

    async def request_wake(self, entity, deadline, valid=None):
        identity, _ = self.bindings[entity]
        car = self.vehicles[identity]
        async with self.wake_lock:
            if recent(car['status_at']) and car['status'] == 'awake':
                return
            key = hashlib.sha256((car['vin'] + ':wake:' + self.token).encode()).hexdigest()
            old = self.wakes.get(key)
            if old and time.time() < old['expires']:
                return
            if time.time() >= deadline or valid is not None and not valid():
                return
            self.wakes = {k: v for k, v in self.wakes.items() if v['expires'] > time.time()}
            self.wakes[key] = {'expires': min(deadline, time.time() + 90), 'dispatched': True}
            try:
                await self.db.store('provider_wakes').async_save(self.wakes)
            except asyncio.CancelledError:
                # The external call has not begun. Do not poison another live donor.
                self.wakes.pop(key, None)
                await self.db.store('provider_wakes').async_save(self.wakes)
                raise
            if time.time() >= deadline or valid is not None and not valid():
                self.wakes.pop(key, None)
                await self.db.store('provider_wakes').async_save(self.wakes)
                return
        # Ambiguity is durable; timeout/restart never causes another wake in this window.
        await self.json('POST', 'https://api.tessie.com/' + car['vin'] + '/wake', tessie=True)

    def wake_dispatched(self, entity):
        identity, _ = self.bindings[entity]
        key = hashlib.sha256((self.vehicles[identity]['vin'] + ':wake:' + self.token).encode()).hexdigest()
        record = self.wakes.get(key)
        return bool(record and record['dispatched'] and record['expires'] > time.time())

    async def call_service(self, domain, service, data, **kwargs):
        entity = data.get('entity_id', '')
        if entity not in self.bindings:
            return await self.ha.call_service(domain, service, data, **kwargs)
        identity, role = self.bindings[entity]
        if role == 'wake' and service == 'press':
            return await self.request_wake(entity, kwargs.get('deadline', time.time() + 90))
        car = self.vehicles[identity]
        scheduled_charge = kwargs.get('scheduled_charge') is True and role == 'charge_limit' and service == 'set_value'
        if not scheduled_charge and (not recent(car['status_at']) or car['status'] != 'awake'):
            raise HomeAssistantError('Vehicle not ready')
        commands = {('lock', 'lock'): 'lock', ('lock', 'unlock'): 'unlock',
                    ('climate', 'turn_on'): 'start_climate', ('climate', 'turn_off'): 'stop_climate',
                    ('horn', 'press'): 'honk', ('sentry', 'turn_on'): 'enable_sentry',
                    ('sentry', 'turn_off'): 'disable_sentry', ('charge_limit', 'set_value'): 'set_charge_limit',
                    ('charge_current', 'set_value'): 'set_charging_amps',
                    ('climate', 'set_temperature'): 'set_temperatures', ('trunk', 'open_cover'): 'activate_rear_trunk',
                    ('trunk', 'close_cover'): 'activate_rear_trunk'}
        params = {'max_attempts': 1, 'wait_for_completion': 'true'}
        if role == 'climate' and service == 'set_hvac_mode':
            command = 'start_climate' if data.get('hvac_mode') == 'heat_cool' else None
        else:
            command = commands.get((role, service))
        if not command or domain != ROLES[role]:
            raise ServiceValidationError('Unsupported vehicle command')
        if role == 'trunk':
            state = self.state(entity)
            if state is None:
                raise HomeAssistantError('Trunk state unavailable')
            if state.state == ('open' if service == 'open_cover' else 'closed'):
                return {'result': True}
        field = {'charge_limit': 'percent', 'charge_current': 'amps'}.get(role)
        if field:
            value = numeric(data.get('value'))
            observed = self.state(entity)
            maximum = 100 if scheduled_charge else observed.attributes.get('max') if observed else None
            minimum = 50 if scheduled_charge else observed.attributes.get('min', 0) if observed else None
            if value is None or numeric(maximum) is None or numeric(minimum) is None or not minimum <= value <= maximum:
                raise ServiceValidationError('Vehicle setting outside capability')
            params[field] = value
        if service == 'set_temperature':
            value = numeric(data.get('temperature'))
            climate = self.state(entity)
            low = numeric(climate.attributes.get('min_temp')) if climate else None
            high = numeric(climate.attributes.get('max_temp')) if climate else None
            if value is None or low is None or high is None or not low <= value <= high:
                raise ServiceValidationError('Invalid temperature')
            params['temperature'] = value
        result = await self.json('POST', 'https://api.tessie.com/' + car['vin'] + '/command/' + command,
                                 tessie=True, params=params)
        if result.get('result') is not True:
            raise HomeAssistantError('Vehicle command unconfirmed')
        return result

    async def refresh_weather(self):
        if not self.weather.get('enabled'):
            return
        before = dict(self.weather_checked)
        await asyncio.gather(*(self.refresh_station(station) for station in ('KGVL', 'KCLT')), return_exceptions=True)
        await self.db.store('weather').async_save(self.weather_data)
        if before != self.weather_checked:
            async_dispatcher_send(self, 'updated')

    async def refresh_station(self, station):
        if station:
            if time.time() - self.weather_checked.get(station, 0) >= 600:
                self.weather_checked[station] = time.time()
                raw = await self.json('GET', 'https://api.weather.gov/stations/' + station + '/observations/latest')
                self.weather_data[station] = raw
            if time.time() - self.weather_checked.get(station + ':forecast', 0) >= 1800:
                observation = self.weather_data.get(station, {})
                coordinates = observation.get('geometry', {}).get('coordinates', [])
                if len(coordinates) != 2:
                    return
                point = await self.json('GET', f'https://api.weather.gov/points/{coordinates[1]},{coordinates[0]}')
                url = point.get('properties', {}).get('forecastHourly', '')
                if urlsplit(url).scheme != 'https' or urlsplit(url).netloc != 'api.weather.gov':
                    raise HomeAssistantError('Invalid forecast location')
                forecast = await self.json('GET', url)
                old = self.weather_data.get(station + ':forecast', {}).get('properties', {})
                fresh = forecast.get('properties', {})
                incoming = forecast_periods(fresh)
                if incoming:
                    periods = {period['startTime']: period for period in [*forecast_periods(old), *incoming]}
                    fresh['periods'] = [periods[key] for key in sorted(periods)][:192]
                    self.weather_data[station + ':forecast'] = forecast
                self.weather_checked[station + ':forecast'] = time.time()

    def temperature_nearest(self, station, when):
        forecast = self.weather_data.get(station + ':forecast', {}).get('properties', {})
        choices = []
        for period in forecast_periods(forecast):
            value = numeric(period['temperature'])
            value = value * 9 / 5 + 32 if period['temperatureUnit'] == 'C' else value
            choices.append((abs(timestamp(period['startTime']) - when), value))
        return min(choices)[1] if choices else None

    def temperature_window(self, station, start, end, *, include_completeness=False):
        choices = []
        obs = self.weather_data.get(station, {}).get('properties', {})
        value = numeric(obs.get('temperature', {}).get('value'))
        if recent(timestamp(obs.get('timestamp')), 7200) and value is not None:
            unit = obs['temperature'].get('unitCode')
            if unit in ('wmoUnit:degC', 'wmoUnit:degF'):
                choices.append((value * 9 / 5 + 32 if unit.endswith('degC') else value, 'current'))
        current_available = bool(choices) and -100 < choices[0][0] < 150
        forecast = self.weather_data.get(station + ':forecast', {}).get('properties', {})
        intervals = []
        for period in forecast_periods(forecast):
            stamp = timestamp(period['startTime'])
            value = numeric(period['temperature'])
            period_end = timestamp(period.get('endTime')) or stamp + 3600
            if stamp <= end and period_end > max(start, time.time()):
                choices.append((value * 9 / 5 + 32 if period['temperatureUnit'] == 'C' else value, 'forecast'))
                intervals.append((stamp, period_end))
        covered = max(start, time.time())
        for left, right in sorted(intervals):
            if left > covered:
                break
            covered = max(covered, right)
        if not choices:
            return None
        choices = [(value, source) for value, source in choices if -100 < value < 150]
        if not choices:
            return None
        value, source = min(choices)
        result = {'temperature_f': value, 'source': source}
        if include_completeness:
            result['complete'] = current_available and covered >= end
        return result
