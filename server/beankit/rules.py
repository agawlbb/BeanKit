"""Owner-approved fixed rules. HA supplies observations; BeanKit owns execution."""
import asyncio
from datetime import datetime, timezone
import hashlib
import math
import json
import time
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("America/New_York")
PHONE = "device_tracker.josephs_iphone"
PERSON = "person.jtcoffey"
CAR = "device_tracker.baby_blue_location"
CABLE = "binary_sensor.baby_blue_charge_cable"
LIMIT = "number.baby_blue_charge_limit"
AMPS = "number.baby_blue_charge_current"
EXERCISE = ("zone.tadmore_park", "zone.east_hall_community_center")

RULES = [
    {"id": "driving", "title": "Driving Blue or White", "description": "Select the matching Driving tile when the car is in Drive and your phone is within 50 GPS feet. Recheck gear and location changes. The closest qualifying car wins; Blue wins a tie. Exercise takes priority at its venues from 06:00 to 09:00. No vehicle is woken or controlled."},
    {"id": "exercise", "title": "Exercise", "description": "When you arrive at Tadmore Park or East Hall Community Center between 06:00 and 09:00, select Exercise. During that window, Driving cannot replace Exercise while you remain at either venue. Stop Exercise can still select Driving."},
    {"id": "bedroom", "title": "Bedroom Fan", "description": "At 19:30, select Bedroom Fan if you are home. When you arrive home between 19:30 and 04:00, wait five minutes and select it if you are still home."},
    {"id": "morning", "title": "Work Morning", "description": "Six hours before your next trip starts, select Work Morning if you are home. Arriving home later does not trigger a catch-up selection."},
    {"id": "trip", "title": "On a Trip", "description": "Select the flight-information tile when FlightSync changes from off a trip to on a trip. Overnight layovers do not end a trip."},
    {"id": "home_charge", "title": "Home charging before a trip", "description": "During the final 11 hours before departure, if Blue Car is home and plugged in, raise its charge limit to at least 95%. Raise it to 100% if Gainesville's current temperature, or the hourly forecast nearest five hours before departure (within one hour), is 50°F or below. Missing weather never blocks 95%. Never lower a higher limit or explicitly start charging."},
    {"id": "work_charge", "title": "Work charging before your return", "description": "If Blue Car is at Work Parking and plugged in, set its charge limit 11 hours before trip end when available charging capacity is below 20 A, or five hours before trip end at 20 A or more. Use Charlotte airport temperature: 100% at 40°F or below, 95% above 40°F through 50°F, otherwise 90%. Skip missing or invalid weather/capacity. Set current to the reported available maximum. Allow three minutes for charge-limit confirmation and notify your phone if unconfirmed."},
    {"id": "work_current", "title": "Available work charging current", "description": "During the final 24 hours before trip end, while Blue Car is at Work Parking and plugged in, raise charging current when the available maximum increases above its setting. Never lower current or explicitly start charging."},
    {"id": "return", "title": "Prepare Blue Car when your trip ends", "description": "When FlightSync changes from on a trip to off a trip, if Blue Car is at Work Parking and plugged in, turn on climate and Sentry and select Driving Blue. Notify your phone after climate is confirmed; report failure if it remains unconfirmed. Going off duty during a layover does not trigger this rule."},
    {"id": "messages", "title": "FlightSync messages", "description": "FlightSync sends messages directly to BeanKit, which delivers phone notifications. Home Assistant is not part of the message path."},
]


def instant(value):
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return d.timestamp() if d.utcoffset() is not None else None
    except (ValueError, TypeError, AttributeError):
        return None


def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError):
        return None


def distance(a, b):
    try:
        lat1, lon1, lat2, lon2 = [float(x) for x in (a['latitude'], a['longitude'], b['latitude'], b['longitude'])]
        if not all(math.isfinite(x) for x in (lat1, lon1, lat2, lon2)) or not (-90 <= lat1 <= 90 and -90 <= lat2 <= 90 and -180 <= lon1 <= 180 and -180 <= lon2 <= 180):
            return None
        p, q = math.radians(lat1), math.radians(lat2)
        h = math.sin((q-p)/2)**2 + math.cos(p)*math.cos(q)*math.sin(math.radians(lon2-lon1)/2)**2
        return 6371000 * 2 * math.asin(min(1, math.sqrt(max(0, h))))
    except (KeyError, TypeError, ValueError):
        return None


class Rules:
    def __init__(self, backend):
        self.b = backend
        self.state = {}
        self.task = None
        self.jobs = {}
        self.connected = False
        self.forecast = None
        self.dispatch_lock = asyncio.Lock()
        self.saved = None
        self.previous_tick = None

    async def start(self):
        self.state = await self.b.db.store('rules').async_load() or {'seen': {}, 'jobs': {}}
        async with self.b.runtime['lock']:
            watch = self.b.runtime['manager'].watches.get(self.b.config['rules']['watch_id'])
            if watch:
                changed = False
                for panel in watch.get('panels', []):
                    if panel.get('type') == 'on_duty' and panel.get('name') == 'On Duty':
                        panel['name'] = 'On a Trip'
                        changed = True
                if changed:
                    watch['revision'] += 1
                    await self.b.persist_acceptance()
        self.task = asyncio.create_task(self.run())

    async def close(self):
        self.task.cancel()
        for t in self.jobs.values():
            t.cancel()
        await asyncio.gather(self.task, *self.jobs.values(), return_exceptions=True)
        await self.save()

    async def save(self):
        encoded = json.dumps(self.state, sort_keys=True)
        if encoded != self.saved:
            await self.b.db.store('rules').async_save(self.state)
            self.saved = encoded

    def state_of(self, entity):
        s = self.b.ha.states.get(entity)
        return s if s and s.state not in ('unknown', 'unavailable', '') else None

    def value(self, entity):
        s = self.state_of(entity)
        return s.state if s else None

    def inside(self, entity, zone):
        a, z = self.state_of(entity), self.state_of(zone)
        if not a or not z:
            return False
        d = distance(a.attributes, z.attributes)
        radius = number(z.attributes.get('radius'))
        return d is not None and radius is not None and d <= radius

    def parked(self, zone):
        return self.inside(CAR, zone) and self.value(CABLE) == 'on'

    async def select(self, tile):
        if tile != 'panel.exercise' and self.state['seen'].get('exercise'):
            return
        # Only the configured recipient; never select on unrelated watches.
        watch_id = self.b.config['rules']['watch_id']
        async with self.b.runtime['lock']:
            w = self.b.runtime['manager'].watches.get(watch_id)
            if not w:
                return
            if tile not in [d['entity'] for d in self.b.configuration(w)['devices']]:
                return
            active = 'panel.' + w['active_panel'] if w.get('active_panel') else w['entity']
            if active == tile:
                return
            w['active_panel'] = tile[6:] if tile.startswith('panel.') else ''
            if not tile.startswith('panel.'):
                w['entity'] = tile
            w['revision'] += 1
            await self.b.persist_acceptance()
        self.b.runtime['push'].queue(watch_id, 'configuration')

    async def edge(self, key, value):
        seen = self.state['seen']
        old = seen.get(key)
        first = key not in seen
        seen[key] = value
        if first or old == value:
            return False
        await self.save()
        return True

    async def schedule(self, key, actions, guard, title, success=None):
        if key.startswith('home:'):
            key = ':'.join(key.split(':')[:2])
        identity = hashlib.sha256(key.encode()).hexdigest()
        existing = self.state['jobs'].get(identity)
        if existing and key.startswith('home:') and actions[0]['value'] > existing['actions'][0]['value']:
            if existing['status'] == 'pending':
                existing['actions'][0]['value'] = actions[0]['value']
                await self.save()
                return
            key += ':' + str(actions[0]['value'])
            identity = hashlib.sha256(key.encode()).hexdigest()
        if identity in self.state['jobs'] or len(self.state['jobs']) >= 256:
            return
        now = time.time()
        self.state['jobs'][identity] = {'actions': actions, 'guard': guard, 'title': title,
            'success': success, 'created': now, 'deadline': now + 180, 'status': 'pending',
            'watch_hash': hashlib.sha256(self.b.runtime['manager'].watches[self.b.config['rules']['watch_id']]['secret'].encode()).hexdigest()}
        trip = self.b.flight_snapshot(self.b.config['rules']['watch_id']).get('trip_status', {})
        field = 'next_trip_start' if key.startswith('home:') else 'on_trip' if key.startswith('return:') else 'next_trip_end'
        self.state['jobs'][identity].update(trip_field=field, trip_value=trip.get(field))
        self.state['jobs'][identity]['at_least'] = key.startswith(('home:', 'amps:'))
        await self.save()  # durable before dispatch; retries only absolute desired states
        if self.task is not None:
            self.jobs[identity] = asyncio.create_task(self.execute(identity))

    async def execute(self, identity):
        job = self.state['jobs'][identity]
        def valid():
            snapshot = self.b.flight_snapshot(self.b.config['rules']['watch_id'])
            watch = self.b.runtime['manager'].watches.get(self.b.config['rules']['watch_id'])
            if not watch or hashlib.sha256(watch['secret'].encode()).hexdigest() != job['watch_hash']:
                return False
            if not self.b.ha.ready or not snapshot.get('available'):
                return None  # recover a temporary observation outage within the original deadline
            if snapshot.get('trip_status', {}).get(job['trip_field']) != job['trip_value']:
                return False
            if self.value(CABLE) is None or self.state_of(CAR) is None or self.state_of(job['guard']) is None:
                return None
            return self.parked(job['guard'])
        try:
            if valid() is False:
                job['status'] = 'cancelled'; return
            if time.time() > job['deadline'] + 300:
                job['status'] = 'expired'; return
            while time.time() < job['deadline'] + 15:
                permitted = valid()
                if permitted is False:
                    job['status'] = 'cancelled'; return
                if permitted is None:
                    await asyncio.sleep(1)
                    continue
                complete = True
                for action in job['actions']:
                    entity, desired = action['entity'], action['value']
                    observed = self.state_of(entity)
                    match = observed and (str(observed.state) == str(desired) or action['domain'] == 'number' and number(observed.state) == number(desired))
                    if observed and job.get('at_least') and number(observed.state) is not None and number(observed.state) >= number(desired):
                        match = True
                    if match:
                        reported = observed.last_reported or observed.last_updated
                        if not action.get('sent') or reported.timestamp() >= action['sent']:
                            continue
                    if action.get('best_effort') and action.get('sent'):
                        continue
                    complete = False
                    if self.b.ha.ready and time.time() < job['deadline'] and time.time() >= action.get('retry', 0):
                        action['sent'] = time.time(); action['retry'] = time.time() + 15
                        await self.save()
                        try:
                            fields = {} if action['domain'] == 'switch' else {action['field']: desired}
                            async with self.dispatch_lock:
                                await self.b.ha.call_service(action['domain'], action['service'], {'entity_id': entity, **fields})
                        except Exception:
                            pass
                if complete:
                    break
                await asyncio.sleep(1)
            else:
                if valid() is False:
                    job['status'] = 'cancelled'; return
                job['status'] = 'unconfirmed'
                await self.b.rule_notification(identity, job['title'], 'BeanKit could not confirm the requested setting. Please check Blue Car in Tessie or the Tesla app.')
                return
            job['status'] = 'completed'
            if job.get('success'):
                await self.b.rule_notification(identity, job['title'], job['success'])
        finally:
            await self.save()

    def action(self, entity, value, domain='number', service='set_value', field='value'):
        return dict(entity=entity, value=value, domain=domain, service=service, field=field)

    def temperature(self, entity):
        s = self.state_of(entity)
        t = number(s.attributes.get('temperature')) if s and s.attributes.get('temperature_unit') == '°F' else None
        return t if t is not None and -100 < t < 150 else None

    async def tick(self, now=None):
        now = now or time.time()
        local = datetime.fromtimestamp(now, ZONE)
        if not self.b.ha.ready:
            self.connected = False
            return
        first = not self.connected
        self.connected = True
        exercise = 6 <= local.hour < 9 and any(self.inside(PERSON, z) for z in EXERCISE)
        if await self.edge('exercise', exercise) and exercise and not first:
            await self.select('panel.exercise')
        candidates = []
        for prefix, tile in (('baby_blue', 'driving_blue'), ('loxi', 'driving_white')):
            car, phone = self.state_of('device_tracker.' + prefix + '_location'), self.state_of(PHONE)
            d = distance(car.attributes, phone.attributes) if car and phone else None
            if not exercise and self.value('sensor.'+prefix+'_shift_state') == 'd' and d is not None and d <= 15.24:
                candidates.append((d, tile))
        driving = min(candidates)[1] if candidates else None
        if await self.edge('driving', driving) and driving and not first:
            await self.select('panel.'+driving)
        home = self.value(PERSON) == 'home'
        if await self.edge('home', home):
            self.state['home_due'] = now + 300 if home and (local.hour >= 19 or local.hour < 4) and (local.hour != 19 or local.minute >= 30) else None
        due = self.state.get('home_due')
        if due and now >= due:
            self.state['home_due'] = None
            if home:
                await self.select('fan.bedroom_fan_local_trial_fan')
        evening = local.strftime('%Y-%m-%d') if local.hour == 19 and local.minute == 30 else None
        self.state['seen'].setdefault('evening', None)
        if evening and await self.edge('evening', evening) and home and not first:
            await self.select('fan.bedroom_fan_local_trial_fan')
        data = self.b.flight_snapshot(self.b.config['rules']['watch_id'])
        if not data.get('available'):
            return
        trip = data.get('trip_status', {})
        on = trip.get('on_trip')
        previous = self.state.get('on_trip')
        if type(on) is bool:
            self.state['on_trip'] = on
            if previous is False and on:
                await self.select('panel.on_duty')
            if previous is True and not on and self.parked('zone.work_parking'):
                await self.select('panel.driving_blue')
                await self.schedule('return:'+str(data.get('trip_status_event', {}).get('id', data.get('generation'))),
                    [self.action('climate.baby_blue_climate', 'heat_cool', 'climate', 'set_hvac_mode', 'hvac_mode'),
                     {**self.action('switch.baby_blue_sentry_mode', 'on', 'switch', 'turn_on', 'unused'), 'best_effort': True}],
                    'zone.work_parking', 'Baby Blue climate', 'Baby Blue’s climate is on and the car is getting ready for your drive home.')
        start, end = instant(trip.get('next_trip_start')), instant(trip.get('next_trip_end'))
        old_start = self.state.get('trip_start')
        old_time = self.previous_tick
        if start and old_start == start and old_time and now-old_time < 60 and old_time < start-21600 <= now and home:
            await self.select('panel.work_morning')
        self.state.update(trip_start=start)
        self.previous_tick = now
        if start and 0 < start-now <= 39600 and self.parked('zone.home'):
            current = number(self.value(LIMIT))
            temp = self.temperature('weather.kgvl')
            target = 100 if temp is not None and temp <= 50 else 95
            if current is not None and current < target:
                await self.schedule(f'home:{start}:{target}', [self.action(LIMIT, target)], 'zone.home', 'Baby Blue home charging')
            # Optional forecast cannot delay the weather-independent 95% job.
            if current is not None and current < 100 and (not self.forecast or now-self.forecast[0] >= 1800 or self.forecast[1] != start):
                self.forecast = (now, start)
                weather = self.state_of('weather.kgvl')
                if weather and weather.attributes.get('temperature_unit') == '°F':
                    try:
                        result = await self.b.ha.call_service('weather', 'get_forecasts', {'entity_id': 'weather.kgvl', 'type': 'hourly'}, return_response=True)
                        forecasts = (result or {}).get('response', {}).get('weather.kgvl', {}).get('forecast', [])
                        entries = [(abs(instant(f.get('datetime'))-(start-18000)), number(f.get('temperature'))) for f in forecasts if instant(f.get('datetime')) is not None and number(f.get('temperature')) is not None]
                        nearest = min(entries) if entries else None
                        if nearest and nearest[0] <= 3600 and -100 < nearest[1] <= 50:
                            await self.schedule(f'home:{start}:100', [self.action(LIMIT, 100)], 'zone.home', 'Baby Blue home charging')
                    except Exception:
                        pass
        amps = self.state_of(AMPS)
        maximum = number(amps.attributes.get('max')) if amps else None
        current = number(amps.state) if amps else None
        if end and 0 < end-now <= 86400 and self.parked('zone.work_parking') and maximum and maximum > 0:
            if current is not None and maximum > current:
                await self.schedule(f'amps:{end}:{maximum}', [self.action(AMPS, maximum)], 'zone.work_parking', 'Baby Blue charging current')
            window = 39600 if maximum < 20 else 18000
            key = f'work:{end}:{window}'
            # Once per window, including recovery within the scheduled minute.
            if 0 <= now-(end-window) < 60:
                temp = self.temperature('weather.nws_35_214_80_943_kclt')
                if temp is not None:
                    target = 100 if temp <= 40 else 95 if temp <= 50 else 90
                    await self.schedule(key, [{**self.action(AMPS, maximum), 'best_effort': True}, self.action(LIMIT, target)],
                                        'zone.work_parking', 'Baby Blue charging limit needs attention')

    async def run(self):
        while True:
            try:
                await self.tick()
                for key, job in list(self.state['jobs'].items()):
                    if job['status'] == 'pending' and key not in self.jobs:
                        self.jobs[key] = asyncio.create_task(self.execute(key))
                    if job['status'] != 'pending' and time.time()-job['created'] > 172800:
                        self.state['jobs'].pop(key, None)
                self.jobs = {k: t for k, t in self.jobs.items() if not t.done()}
                await self.save()
            except asyncio.CancelledError:
                raise
            except Exception:
                pass  # no HA bodies, location data or credentials in logs
            await asyncio.sleep(1)
