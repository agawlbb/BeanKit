"""Owner settings and read-only charging projections shared with the rule worker."""
import copy
from datetime import datetime, timezone
import math
import time
from zoneinfo import ZoneInfo

from .providers import numeric, timestamp, recent

DEFAULTS = {
    'pre_trip': {'hours_before': 11, 'base_percent': 95, 'cold_temperature_f': 50, 'cold_percent': 100},
    'trip_end': {'base_percent': 90, 'cool_temperature_f': 50, 'cool_percent': 95,
                 'cold_temperature_f': 40, 'cold_percent': 100},
}


def validate(value):
    value = copy.deepcopy(value)
    if isinstance(value, dict) and isinstance(value.get('trip_end'), dict):
        for key in ('hours_before', 'low_amps_threshold', 'low_amps_hours_before'):
            value['trip_end'].pop(key, None)  # old clients cannot reactivate retired timing
    if not isinstance(value, dict) or set(value) != set(DEFAULTS):
        raise ValueError('Invalid charging settings')
    for section, fields in DEFAULTS.items():
        given = value[section]
        if not isinstance(given, dict) or set(given) != set(fields):
            raise ValueError('Invalid charging settings')
        for key, item in given.items():
            if numeric(item) is None:
                raise ValueError('Enter a finite number')
            if key.endswith('percent') and (not float(item).is_integer() or not 50 <= item <= 100):
                raise ValueError('Charge limits must be whole percentages from 50 to 100')
            if 'hours' in key and not 0 < item <= 168:
                raise ValueError('Hours must be greater than zero and no more than 168')
            if key == 'low_amps_threshold' and not 0 < item <= 100:
                raise ValueError('Amperage must be greater than zero and no more than 100')
            if key.endswith('temperature_f') and not -100 < item < 150:
                raise ValueError('Temperature outside supported range')
        targets = [given['base_percent']] + ([given['cool_percent']] if section == 'trip_end' else []) + [given['cold_percent']]
        if targets != sorted(targets):
            raise ValueError('Colder conditions cannot lower the charge target')
        if section == 'trip_end' and given['cold_temperature_f'] >= given['cool_temperature_f']:
            raise ValueError('Check temperature thresholds')
    result = copy.deepcopy(value)
    for fields in result.values():
        for key in fields:
            if key.endswith('percent'):
                fields[key] = int(fields[key])
    return result


def iso(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat() if value is not None else None


class CarAutomations:
    def __init__(self, backend):
        self.b = backend
        self.record = {'revision': 1, 'settings': copy.deepcopy(DEFAULTS)}

    async def start(self):
        saved = await self.b.db.store('car_automations').async_load()
        if saved:
            saved['settings'] = validate(saved['settings'])
            self.record = saved

    def read(self):
        return {**copy.deepcopy(self.record), 'enabled': self.b.rules is not None,
                'vehicle_name': 'Blue Car'}

    async def update(self, body):
        value = validate(body.get('settings'))
        if value == self.record['settings']:
            return self.read()
        if type(body.get('revision')) is not int or body['revision'] != self.record['revision']:
            from fastapi import HTTPException
            raise HTTPException(409, 'Settings changed. Refresh before saving.')
        record = {'revision': self.record['revision'] + 1, 'settings': value}
        await self.b.db.store('car_automations').async_save(record)
        self.record = record
        if self.b.rules:
            self.b.rules.changes.notify()
        self.b.changed(topics=('car_automations',))
        return self.read()

    def state(self, entity):
        value = self.b.ha.states.get(entity)
        if value is None or value.state in ('unknown', 'unavailable'):
            return None
        stamp = value.last_reported or value.last_updated
        return value if stamp and recent(stamp.timestamp()) else None

    def amperage(self):
        from .rules import AMPS
        state = self.display_state(AMPS)
        maximum = numeric(state.attributes.get('max')) if state else None
        return maximum if maximum is not None and maximum > 0 else None

    def display_state(self, entity):
        read = getattr(self.b.ha, 'last_known_state', self.b.ha.states.get)
        value = read(entity)
        if value is None or value.state in ('unknown', 'unavailable'):
            return None
        stamp = value.last_reported or value.last_updated
        return value if stamp and 0 < stamp.timestamp() <= time.time() + 5 else None

    def prepare(self, kind, end, amps=None, *, start=None):
        settings = self.record['settings'][kind]
        hours = settings.get('hours_before', 12)
        start = start if start is not None else end - hours * 3600
        method = getattr(self.b.ha, 'temperature_window', None)
        station = 'KGVL' if kind == 'pre_trip' else 'KCLT'
        weather = method(station, start, end, include_completeness=True) if method else None
        # HA remains a supported source until direct providers are explicitly configured.
        if method is None:
            entity = 'weather.kgvl' if kind == 'pre_trip' else 'weather.nws_35_214_80_943_kclt'
            observed = self.state(entity)
            value = numeric(observed.attributes.get('temperature')) if observed else None
            if value is not None and observed.attributes.get('temperature_unit') == '°F':
                weather = {'temperature_f': value, 'source': 'current', 'complete': False}
        conservative = not weather or not weather.get('complete') or amps is None or amps <= 0
        if conservative:
            if kind == 'pre_trip':
                start = end - hours * 3600
            if method:
                weather = method(station, start, end, include_completeness=True)
        temperature = weather['temperature_f'] if weather else None
        target = settings['base_percent']
        if conservative:
            target = max(value for key, value in settings.items() if key.endswith('percent'))
        elif temperature is not None:
            if temperature <= settings['cold_temperature_f']:
                target = settings['cold_percent']
            elif kind == 'trip_end' and temperature <= settings['cool_temperature_f']:
                target = settings['cool_percent']
        if kind == 'pre_trip':
            from .rules import LIMIT, number
            current = self.display_state(LIMIT)
            limit = number(current.state) if current else None
            if limit is not None and 50 <= limit <= 100:
                target = max(target, limit)
        return {'planned_at': iso(start),
                'temperature': {key: value for key, value in weather.items() if key != 'complete'} if weather else None,
                'target_percent': target, 'conservative': conservative, 'settings_revision': self.record['revision']}

    def charge_observation(self):
        from .rules import CAR, LIMIT
        binding = getattr(self.b.ha, 'bindings', {}).get(CAR)
        if binding:
            raw = self.b.ha.vehicles[binding[0]]['raw'].get('charge_state', {})
            source_ms = numeric(raw.get('timestamp'))
            source = source_ms / 1000 if source_ms is not None else None
            if source is None or not 0 < source <= time.time() + 5:
                return None
            minutes = numeric(raw.get('minutes_to_full_charge'))
            hours = numeric(raw.get('time_to_full_charge'))
            return {'timestamp': source, 'state': raw.get('charging_state'),
                    'battery_percent': numeric(raw.get('battery_level')), 'limit_percent': numeric(raw.get('charge_limit_soc')),
                    'remaining_minutes': minutes if minutes is not None else hours * 60 if hours is not None else None}
        battery, limit = self.display_state('sensor.baby_blue_battery'), self.display_state(LIMIT)
        stamps = [(s.last_reported or s.last_updated).timestamp() for s in (battery, limit) if s]
        if not stamps:
            return None
        return {'timestamp': min(stamps), 'state': None, 'remaining_minutes': None,
                'battery_percent': numeric(battery.state) if battery else None,
                'limit_percent': numeric(limit.state) if limit else None}

    def status(self):
        from .rules import CAR, CABLE, AMPS
        now = time.time()
        watch_id = self.b.config.get('rules', {}).get('watch_id')
        snapshot = self.b.flight_snapshot(watch_id)
        trip = snapshot.get('trip_status', {})
        charge = self.charge_observation()
        base = {'charging': charge, 'work_trip': self.b.rules.work.status() if self.b.rules else None}
        if not snapshot.get('available') or type(trip.get('on_trip')) is not bool:
            return {'visible': True, 'available': False, **base}
        completed = trip.get('last_completed_trip') or {}
        completed_at = timestamp(completed.get('end'))
        if trip['on_trip']:
            kind, end = 'trip_end', timestamp(trip.get('current_trip_end') or trip.get('next_trip_end'))
        elif completed_at is not None and 0 <= now - completed_at <= 3600:
            kind, end = 'trip_end', completed_at
        else:
            end = timestamp(trip.get('next_trip_start'))
            if trip.get('on_duty') is None:
                return {'visible': True, 'available': False, **base}
            if trip.get('on_duty') is not False or end is None or not 0 <= end - now <= 86400:
                return {'visible': False, 'available': True, **base}
            kind = 'pre_trip'
        if end is None:
            return {'visible': True, 'available': False, **base}
        amps = self.amperage()
        projection = self.prepare(kind, end, amps)
        if self.b.rules:
            plan = self.b.rules.state.get('charge_plans', {}).get(kind, {})
            if plan.get('started') and plan.get('end') == iso(end):
                projection['planned_at'] = plan['planned_at']
                projection['target_percent'] = plan['target_percent']
        if kind == 'trip_end':
            projection['planned_at'] = (base['work_trip'] or {}).get('planned_at')
        zone_id = 'zone.home' if kind == 'pre_trip' else 'zone.work_parking'
        location, cable = self.display_state(CAR), self.display_state(CABLE)
        zone = self.b.ha.states.get(zone_id)
        at_location = None
        if location and zone:
            from .rules import distance
            separation = distance(location.attributes, zone.attributes)
            radius = numeric(zone.attributes.get('radius'))
            if separation is not None and radius is not None:
                at_location = separation <= radius
        plugged = cable.state == 'on' if cable and cable.state in ('on', 'off') else None
        observations = [s for s in (location, cable, self.display_state(AMPS)) if s]
        stamp = min((s.last_reported or s.last_updated).timestamp() for s in observations) if observations else None
        zone_name = zone.attributes.get('timezone', 'America/New_York') if zone else None
        result = {'visible': True, 'available': True, 'kind': kind, 'trip_time': iso(end), **projection,
                  'at_location': at_location, 'plugged_in': plugged, 'available_amps': amps,
                  'observed_at': iso(stamp), 'car_timezone': zone_name, 'charging': None}
        # Completion belongs to actual charging telemetry, never operation acknowledgments.
        binding = getattr(self.b.ha, 'bindings', {}).get(CAR)
        if binding:
            car = self.b.ha.vehicles[binding[0]]
            raw = car['raw'].get('charge_state', {})
            source_ms = numeric(raw.get('timestamp'))
            source = source_ms / 1000 if source_ms is not None else None
            if source is not None and 0 < source <= now + 5:
                result['observed_at'] = iso(min(stamp, source) if stamp is not None else source)
                minutes = numeric(raw.get('minutes_to_full_charge'))
                if minutes is None:
                    hours = numeric(raw.get('time_to_full_charge'))
                    minutes = hours * 60 if hours is not None else None
                charging = raw.get('charging_state')
                result['charging'] = {'state': charging, 'battery_percent': numeric(raw.get('battery_level')),
                                      'limit_percent': numeric(raw.get('charge_limit_soc')),
                                      'completion_at': iso(source + minutes * 60) if charging == 'Charging' and minutes is not None and minutes > 0 else None}
                result['car_timezone'] = car.get('timezone', zone_name)
        result['work_trip'] = base['work_trip']
        if result['charging'] is None:
            result['charging'] = charge
        return result

    def descriptions(self, original):
        rules = copy.deepcopy(original)
        home, work = self.record['settings']['pre_trip'], self.record['settings']['trip_end']
        rules[0]['description'] = (f"Start charging {home['hours_before']:g} hours before a trip starts. Set the limit to {home['base_percent']}%, or {home['cold_percent']}% when the lowest current/forecast temperature is at or below {home['cold_temperature_f']:g}°F. No location or plug requirement.")
        rules[1]['description'] = ('One test per trip: 48 hours before the end for trips of 60 hours or more, '
            '24 hours before the end for trips of 36 to under 60 hours, otherwise six hours after the start. '
            'Test against the nearest trip-end forecast minus 5°F, wait five minutes, and add 20% to the remaining charge time. '
            'A failed test notifies and uses an editable 12-hour offset. At 60% limit and 58% charge or below, '
            'skip testing and set the return limit immediately. Actual charging uses the existing temperature policy. '
            'Disable for this trip stops automatic charge-limit adjustments for this trip only.')
        for rule, settings in zip(rules[:2], (home, work)):
            rule['description'] += (f" Missing or ambiguous weather/amps uses {settings['cold_percent']}%. Temporary delivery failures retry and alert; a failed attempt does not block the trip.")
        rules[2]['description'] = ('During the final 24 hours before trip end, check available current every five minutes while Blue Car is at Work Parking and plugged in. Raise current when capacity increases. Stop monitoring if the car leaves or is unplugged; never explicitly start charging.')
        return rules
