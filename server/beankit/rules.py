"""Owner-approved fixed rules. HA supplies observations; BeanKit owns execution."""
import asyncio
from datetime import datetime, timezone
import hashlib
import math
import json
import time
import uuid
from zoneinfo import ZoneInfo
from .events import Changes

ZONE = ZoneInfo("America/New_York")
PHONE = "device_tracker.josephs_iphone"
PERSON = "person.jtcoffey"
CAR = "device_tracker.baby_blue_location"
CABLE = "binary_sensor.baby_blue_charge_cable"
LIMIT = "number.baby_blue_charge_limit"
AMPS = "number.baby_blue_charge_current"
EXERCISE = ("zone.tadmore_park", "zone.east_hall_community_center")

RULES = [
    {"id": "home_charge", "title": "Home charging before a trip", "description": "During the final 11 hours before departure, if Blue Car is home and plugged in, raise its charge limit to at least 95%. Raise it to 100% if Gainesville's current temperature, or the hourly forecast nearest five hours before departure (within one hour), is 50°F or below. Missing weather never blocks 95%. Never lower a higher limit or explicitly start charging."},
    {"id": "work_charge", "title": "Work charging before your return", "description": "If Blue Car is at Work Parking and plugged in, set its charge limit 11 hours before trip end when available charging capacity is below 20 A, or five hours before trip end at 20 A or more. Use Charlotte airport temperature: 100% at 40°F or below, 95% above 40°F through 50°F, otherwise 90%. Skip missing or invalid weather/capacity. Set current to the reported available maximum. Allow three minutes for charge-limit confirmation and notify your phone if unconfirmed."},
    {"id": "work_current", "title": "Available work charging current", "description": "During the final 24 hours before trip end, while Blue Car is at Work Parking and plugged in, raise charging current when the available maximum increases above its setting. Never lower current or explicitly start charging."},
    {"id": "return", "title": "Prepare Blue Car when your trip ends", "description": "When FlightSync changes from on a trip to off a trip, if Blue Car's last known location is Work Parking and it is plugged in, turn on climate and Sentry and send a BeanKit notification. Location and plug reports have no age cutoff. Report failure if the settings remain unconfirmed. Going off duty during a layover does not trigger this rule."},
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
    dependencies = {CAR, CABLE, LIMIT, AMPS, 'sensor.baby_blue_battery', 'zone.home', 'zone.work_parking',
                    'weather.kgvl', 'weather.nws_35_214_80_943_kclt',
                    'climate.baby_blue_climate', 'switch.baby_blue_sentry_mode'}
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
        self.changes = Changes()
        self.tick_lock = asyncio.Lock()
        self.alert_lock = asyncio.Lock()
        from .work_charging import WorkCharging
        self.work = WorkCharging(self)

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
        self.state.setdefault('monitors', {})
        self.task = asyncio.create_task(self.run())

    async def close(self):
        await self.work.close()
        if self.task:
            self.task.cancel()
        for t in self.jobs.values():
            t.cancel()
        await asyncio.gather(*([self.task] if self.task else []), *self.jobs.values(), return_exceptions=True)
        await self.save()

    async def save(self):
        encoded = json.dumps(self.state, sort_keys=True)
        if encoded != self.saved:
            self.saved = None  # a cancelled durable write may have committed
            await self.b.db.store('rules').async_save(self.state)
            self.saved = encoded

    async def notify(self, identity, title, message):
        alerts = self.state.setdefault('alerts', {})
        if identity not in alerts:
            watch = self.b.runtime['manager'].watches.get(self.b.config['rules']['watch_id'])
            if not watch:
                return
            alerts[identity] = {'title': title, 'message': message, 'expires': time.time() + 300,
                                'watch_hash': hashlib.sha256(watch['secret'].encode()).hexdigest()}
            await self.save()
        await self.flush_alert(identity)

    async def flush_alert(self, identity):
        async with self.alert_lock:
            if identity in self.state.get('alerts', {}):
                await self.deliver_alert(identity)

    async def deliver_alert(self, identity):
        alert = self.state['alerts'][identity]
        watch = self.b.runtime['manager'].watches.get(self.b.config['rules']['watch_id'])
        job = self.state['jobs'].get(identity.split(':')[0])
        if (watch and hashlib.sha256(watch['secret'].encode()).hexdigest() == alert['watch_hash']
                and time.time() < alert['expires'] and (not job or self.context(job) is not False)
                and not (identity.endswith(':verification') and job and job.get('verification') == 'superseded')):
            await self.b.rule_notification(identity, alert['title'], alert['message'])
        self.state['alerts'].pop(identity, None)
        await self.save()

    def state_of(self, entity):
        s = self.b.ha.states.get(entity)
        if s and hasattr(self.b.ha, 'capture') and not entity.startswith('zone.'):
            from .providers import recent
            stamp = s.last_reported or s.last_updated
            if stamp is None or not recent(stamp.timestamp()):
                return None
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

    def return_parked(self, zone):
        """Trip-end eligibility uses last known location/plug reports, without an age cutoff."""
        read = getattr(self.b.ha, 'last_known_state', self.b.ha.states.get)
        car, cable, destination = read(CAR), read(CABLE), read(zone)
        if not car or not cable or not destination or cable.state not in ('on', 'off'):
            return None
        separation = distance(car.attributes, destination.attributes)
        radius = number(destination.attributes.get('radius'))
        if separation is None or radius is None:
            return None
        return separation <= radius and cable.state == 'on'

    async def edge(self, key, value):
        seen = self.state['seen']
        old = seen.get(key)
        first = key not in seen
        seen[key] = value
        if first or old == value:
            return False
        await self.save()
        return True

    async def schedule(self, key, actions, guard, title, success=None, *, work_trip_id=None, sentry_only=False):
        if key.startswith(('home:', 'work:')):
            key = ':'.join(key.split(':')[:2])
        charging = key.startswith(('home:', 'work:'))
        repeatable = charging or key.startswith('amps:')
        identity = uuid.uuid4().hex if repeatable else hashlib.sha256(key.encode()).hexdigest()
        existing = self.state['jobs'].get(identity)
        if not repeatable and existing and existing['status'] in ('skipped', 'cancelled', 'unconfirmed'):
            return
        other_jobs = sum(not j.get('preparation') and not j.get('key', '').startswith('amps:') for j in self.state['jobs'].values())
        if not repeatable and (identity in self.state['jobs'] or other_jobs >= 256):
            return
        now = time.time()
        self.state['jobs'][identity] = {'actions': actions, 'guard': guard, 'title': title,
            'success': success, 'created': now, 'deadline': now + 180, 'status': 'pending',
            'watch_hash': hashlib.sha256(self.b.runtime['manager'].watches[self.b.config['rules']['watch_id']]['secret'].encode()).hexdigest()}
        trip = self.b.flight_snapshot(self.b.config['rules']['watch_id']).get('trip_status', {})
        field = ('next_trip_start' if key.startswith('home:') else 'on_trip' if key.startswith('return:')
                 else 'current_trip_end' if trip.get('current_trip_end') else 'next_trip_end')
        self.state['jobs'][identity].update(trip_field=field, trip_value=trip.get(field))
        self.state['jobs'][identity]['at_least'] = key.startswith(('home:', 'amps:'))
        job = self.state['jobs'][identity]
        if work_trip_id:
            job.update(work_trip_id=work_trip_id, sentry_only=sentry_only)
        job['preparation'] = key.startswith(('home:', 'work:'))
        job['key'] = key
        if job['preparation']:
            for old in self.state['jobs'].values():
                if old is not job and old.get('preparation') and old.get('trip_field') == field and old.get('trip_value') == trip.get(field):
                    old['verification'] = 'superseded'
                    old['superseded'] = True
        elif key.startswith('amps:'):
            for old in self.state['jobs'].values():
                if (old is not job and old.get('key', '').startswith('amps:')
                        and old.get('trip_field') == field and old.get('trip_value') == trip.get(field)):
                    old['superseded'] = True
        job['settings_revision'] = self.b.car_automations.record['revision']
        if hasattr(self.b.ha, 'binding'):
            entities = {a['entity'] for a in actions}
            if not key.startswith('home:'):
                entities.update((CAR, guard))
            if not job['preparation']:
                entities.add(CABLE)
            job['provider_bindings'] = {e: self.b.ha.binding(e) for e in entities}
        await self.save()  # durable before dispatch; retries only absolute desired states
        if self.task is not None:
            self.jobs[identity] = asyncio.create_task(self.execute(identity))

    def context(self, job):
        if job.get('superseded'):
            return False
        if (job.get('work_trip_id') and any(a['entity'] == LIMIT for a in job['actions'])
                and self.work.blocked(job['work_trip_id'])):
            return False
        if job.get('work_trip_id') and job.get('key', '').startswith('amps:') and job['work_trip_id'] != self.work.identity():
            return False
        watch = self.b.runtime['manager'].watches.get(self.b.config['rules']['watch_id'])
        if not watch or hashlib.sha256(watch['secret'].encode()).hexdigest() != job['watch_hash']:
            return False
        if hasattr(self.b.ha, 'binding') and any(self.b.ha.binding(e) != v for e, v in job.get('provider_bindings', {}).items()):
            return False
        snapshot = self.b.flight_snapshot(self.b.config['rules']['watch_id'])
        if job.get('work_trip_id') and job.get('preparation'):
            record = self.work.records.get(job['work_trip_id'])
            return bool(record and self.work.allowed(record))
        if job.get('preparation'):
            trip = snapshot.get('trip_status', {})
            latest = (trip.get('next_trip_start') if job['key'].startswith('home:')
                      else trip.get('current_trip_end') or trip.get('next_trip_end'))
            return latest is None or latest == job['trip_value']
        if not job.get('key', '').startswith('return:') and job.get('settings_revision') != self.b.car_automations.record['revision']:
            return False
        if not snapshot.get('available') or not self.b.ha.ready:
            return None
        return snapshot.get('trip_status', {}).get(job['trip_field']) == job['trip_value']

    def location(self, zone, require_cable=False):
        if self.state_of(CAR) is not None and self.state_of(zone) is not None:
            if require_cable and self.value(CABLE) is None:
                return None
            return self.parked(zone) if require_cable else self.inside(CAR, zone)
        if hasattr(self.b.ha, 'sleeping_parked'):
            cached = self.b.ha.sleeping_parked(CAR, zone, require_cable=require_cable)
            if cached is not None:
                return True
        return None

    async def refresh(self, deadline):
        if hasattr(self.b.ha, 'refresh_active'):
            if hasattr(self.b.ha, 'bindings'):
                await self.b.ha.refresh_active(int(deadline * 1000), [CAR, CABLE, LIMIT, AMPS, 'sensor.baby_blue_battery'])
            else:
                await self.b.ha.refresh_active(int(deadline * 1000))

    async def verify(self, identity):
        job = self.state['jobs'][identity]
        if job.get('verification') != 'pending' or time.time() < job['verify_at']:
            return
        deadline = job['verify_at'] + 180
        try:
            while True:
                revision = self.changes.revision
                context = self.context(job)
                if context is False or job.get('verification') == 'superseded':
                    job['verification'] = 'cancelled'; return
                await self.refresh(deadline)
                if job.get('verification') != 'pending' or self.context(job) is False:
                    job['verification'] = 'cancelled'
                    return
                value = self.state_of(LIMIT) if self.context(job) is True else None
                if value is not None:
                    desired = next(a['value'] for a in job['actions'] if a['entity'] == LIMIT)
                    actual = number(value.state)
                    correct = actual is not None and (actual >= desired if job.get('at_least') else actual == desired)
                    job['verification'] = 'confirmed' if correct else 'incorrect'
                    if not correct:
                        await self.notify(identity + ':verification', job['title'], 'The charge limit does not match the requested setting. Please check Blue Car.')
                    return
                if time.time() >= deadline:
                    job['verification'] = 'unavailable'
                    await self.notify(identity + ':verification', job['title'], 'BeanKit could not verify the charge limit ten minutes after setting it. Please check Blue Car.')
                    return
                await self.changes.wait(revision, min(deadline, time.time() + 15))
        finally:
            await self.save()
            self.changes.notify()

    async def execute(self, identity):
        job = self.state['jobs'][identity]
        if job['status'] != 'pending':
            return
        if job.get('preparation'):
            await self.execute_charge(identity)
            return
        def valid():
            if self.context(job) is False:
                return False
            snapshot = self.b.flight_snapshot(self.b.config['rules']['watch_id'])
            watch = self.b.runtime['manager'].watches.get(self.b.config['rules']['watch_id'])
            if not watch or hashlib.sha256(watch['secret'].encode()).hexdigest() != job['watch_hash']:
                return False
            if hasattr(self.b.ha, 'binding') and any(self.b.ha.binding(e) != binding for e, binding in job.get('provider_bindings', {}).items()):
                return False
            if not self.b.ha.ready or not snapshot.get('available'):
                return None  # recover a temporary observation outage within the original deadline
            if snapshot.get('trip_status', {}).get(job['trip_field']) != job['trip_value']:
                return False
            if job.get('key', '').startswith('return:'):
                return self.return_parked(job['guard'])
            if self.value(CABLE) is None or self.state_of(CAR) is None or self.state_of(job['guard']) is None:
                return None
            return self.parked(job['guard'])
        try:
            if valid() is False:
                job['status'] = 'cancelled'
                return
            if time.time() > job['deadline'] + 300:
                job['status'] = 'expired'
                return
            if hasattr(self.b.ha, 'request_wake') and not job.get('wake_requested') and time.time() < job['deadline']:
                # Only an already-due durable rule can request readiness, never passive ticks.
                if job.get('provider_bindings') is None:
                    job['status'] = 'cancelled'; return  # do not reroute legacy jobs
                job['wake_requested'] = True
                first = next((a['entity'] for a in job['actions'] if a['entity'] in self.b.ha.bindings), None)
                try:
                    await self.save()
                    if first and valid() is not False:
                        await self.b.ha.request_wake(first, min(job['deadline'], time.time() + 90), lambda: valid() is not False)
                except asyncio.CancelledError:
                    if first and not self.b.ha.wake_dispatched(first):
                        job['wake_requested'] = False
                        await self.save()
                    raise
                except Exception:
                    pass
            while time.time() < job['deadline'] + 15:
                revision = self.changes.revision
                await self.refresh(job['deadline'] + 15)
                permitted = valid()
                if permitted is False:
                    job['status'] = 'cancelled'
                    return
                if permitted is None:
                    await self.changes.wait(revision, min(job['deadline'] + 15, time.time() + 5))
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
                                permitted = valid()
                                if permitted is False:
                                    job['status'] = 'cancelled'
                                    return
                                if permitted is not True or time.time() >= job['deadline']:
                                    continue
                                latest = self.state_of(entity)
                                if (job.get('at_least') and latest and number(latest.state) is not None
                                        and number(latest.state) >= number(desired)):
                                    continue
                                await self.b.ha.call_service(action['domain'], action['service'], {'entity_id': entity, **fields})
                        except Exception:
                            pass
                if complete:
                    break
                await self.changes.wait(revision, min(job['deadline'] + 15, time.time() + 5))
            else:
                if valid() is False:
                    job['status'] = 'cancelled'; return
                job['status'] = 'unconfirmed'
                await self.notify(identity, job['title'], 'BeanKit could not confirm the requested setting. Please check Blue Car in Tessie or the Tesla app.')
                return
            job['status'] = 'completed'
            if job.get('success'):
                await self.notify(identity, job['title'], job['success'])
        finally:
            await self.save()
            self.changes.notify()

    def at_work(self):
        location = self.b.car_automations.display_state(CAR)
        zone = self.b.ha.states.get('zone.work_parking')
        separation = distance(location.attributes, zone.attributes) if location and zone else None
        radius = number(zone.attributes.get('radius')) if zone else None
        return separation is not None and radius is not None and separation <= radius

    async def plan_charge(self, kind, end, now):
        if kind == 'trip_end':
            await self.work.sync(self.b.flight_snapshot(self.b.config['rules']['watch_id']).get('trip_status', {}))
            return
        projection = self.b.car_automations.prepare(kind, end, self.b.car_automations.amperage())
        planned = instant(projection['planned_at'])
        plans = self.state.setdefault('charge_plans', {})
        signature = {key: projection[key] for key in ('planned_at', 'target_percent')}
        signature['end'] = datetime.fromtimestamp(end, timezone.utc).isoformat()
        signature['settings'] = dict(self.b.car_automations.record['settings'][kind])
        plan = plans.get(kind)
        if (plan and plan.get('end') == signature['end'] and plan.get('started')
                and plan.get('settings') == signature['settings']):
            signature['target_percent'] = max(plan['target_percent'], signature['target_percent'])
            signature['planned_at'] = min(plan['planned_at'], signature['planned_at'])
        planned = instant(signature['planned_at'])
        if plan is None or any(plan.get(key) != value for key, value in signature.items()):
            if plan and plan.get('job') in self.state['jobs']:
                self.state['jobs'][plan['job']]['superseded'] = True
            plan = plans[kind] = signature
        if now >= end or now < planned or plan.get('job') or now < plan.get('retry_at', 0):
            return
        prefix = 'home' if kind == 'pre_trip' else 'work'
        await self.schedule(f'{prefix}:{end}', [self.action(LIMIT, signature['target_percent'])],
                            'zone.home' if prefix == 'home' else 'zone.work_parking', 'Blue Car charging')
        # The one-shot deadline owns a job; failed delivery releases it for retry.
        plan['job'] = next(reversed(self.state['jobs']))
        plan['started'] = True
        if plan.get('wake_requested'):
            self.state['jobs'][plan['job']]['wake_requested'] = True
        await self.save()

    async def execute_charge(self, identity):
        job = self.state['jobs'][identity]
        work = job['key'].startswith('work:')
        end = instant(job.get('trip_value'))
        try:
            if self.context(job) is False:
                job['status'] = 'cancelled'
                return
            if job.get('work_trip_id'):
                end = self.work.records[job['work_trip_id']]['end']
            if end and time.time() >= end:
                job['status'] = 'unconfirmed'
                await self.notify('charge:' + job['trip_value'], job['title'],
                                  'Blue Car charging could not be set before departure. Please check the car.')
                return
            if work and not self.at_work():
                job['waiting_for_work'] = True
                return
            job['waiting_for_work'] = False
            job['deadline'] = min(time.time() + 180, end) if end else time.time() + 180
            job.setdefault('wake_requested', False)
            await self.save()
            provider = self.b.ha
            if hasattr(provider, 'request_wake') and not job.get('wake_requested'):
                job['wake_requested'] = True
                try:
                    await self.save()
                    await provider.request_wake(LIMIT, min(job['deadline'], time.time() + 90),
                                                lambda: self.context(job) is not False and (not work or self.at_work()))
                except asyncio.CancelledError:
                    if not provider.wake_dispatched(LIMIT):
                        job['wake_requested'] = False
                        await self.save()
                    raise
                except Exception:
                    pass
            while time.time() < job['deadline']:
                revision = self.changes.revision
                if self.context(job) is False:
                    job['status'] = 'cancelled'
                    return
                if work and not self.at_work():
                    job['waiting_for_work'] = True
                    return
                if time.time() < job.get('retry_at', 0):
                    await self.changes.wait(revision, min(job['deadline'], job['retry_at']))
                    continue
                job['retry_at'] = time.time() + 15
                job['actions'][0]['sent'] = time.time()
                await self.save()
                try:
                    async with self.dispatch_lock:
                        if self.context(job) is False or work and not self.at_work():
                            continue
                        options = {'scheduled_charge': True} if hasattr(provider, 'bindings') else {}
                        await provider.call_service('number', 'set_value',
                                                    {'entity_id': LIMIT, 'value': job['actions'][0]['value']}, **options)
                    job['status'] = 'completed'
                    return
                except Exception:
                    pass
            job['status'] = 'unconfirmed'
            if self.context(job) is False:
                job['status'] = 'cancelled'
                return
            await self.notify('charge:' + job['trip_value'], job['title'],
                              'Blue Car charge limit could not be set. BeanKit will retry. Please check the car.')
            if job.get('work_trip_id'):
                job.update(status='pending', not_before=time.time() + 15)
            for plan in self.state.get('charge_plans', {}).values():
                if plan.get('job') == identity:
                    plan.pop('job')
                    plan['retry_at'] = time.time() + 15
                    plan['wake_requested'] = job.get('wake_requested', False)
        finally:
            if job['status'] == 'cancelled' and not job.get('superseded'):
                for plan in self.state.get('charge_plans', {}).values():
                    if plan.get('job') == identity:
                        plan.pop('job')
                        plan['retry_at'] = time.time() + 15
            await self.save()
            self.changes.notify()

    def action(self, entity, value, domain='number', service='set_value', field='value'):
        return dict(entity=entity, value=value, domain=domain, service=service, field=field)

    def temperature(self, entity):
        s = self.state_of(entity)
        t = number(s.attributes.get('temperature')) if s and s.attributes.get('temperature_unit') == '°F' else None
        return t if t is not None and -100 < t < 150 else None

    async def tick(self, now=None):
        async with self.tick_lock:
            await self.evaluate(now)

    async def evaluate(self, now=None):
        now = now or time.time()
        self.state['monitors'] = {key: value for key, value in self.state.get('monitors', {}).items() if float(key) > now}
        local = datetime.fromtimestamp(now, ZONE)
        first = not self.connected
        self.connected = True
        data = self.b.flight_snapshot(self.b.config['rules']['watch_id'])
        trip = data.get('trip_status', {})
        completed_trip = self.work.current()
        if data.get('available'):
            await self.work.sync(trip)
        on = trip.get('on_trip')
        if type(on) is not bool:
            for kind, plan in list(self.state.get('charge_plans', {}).items()):
                end = instant(plan['end'])
                if kind == 'pre_trip' and end and end > now:
                    await self.plan_charge(kind, end, now)
            return
        previous = self.state.get('on_trip')
        if type(on) is bool and data.get('available'):
            if previous is True and not on:
                # Persist due work before acquiring vehicle readiness. The worker
                # bounds wake/recovery. Last known location/plug reports have no
                # age cutoff, and a sleeping car must not lose the trip-end edge.
                identity = (completed_trip or {}).get('id') or self.state.get('active_work_trip')
                event = str(data.get('trip_status_event', {}).get('id', data.get('generation')))
                await self.schedule('return:' + event,
                    [self.action('climate.baby_blue_climate', 'heat_cool', 'climate', 'set_hvac_mode', 'hvac_mode'),
                     self.action('switch.baby_blue_sentry_mode', 'on', 'switch', 'turn_on', 'unused')],
                    'zone.work_parking', 'Baby Blue ready', 'Baby Blue’s climate and Sentry are on. The car is getting ready for your drive home.',
                    work_trip_id=identity)
            self.state['on_trip'] = on
            await self.save()  # consume the edge only after the return job is durable
        if trip.get('on_trip') is True and self.work.identity(trip):
            self.state['active_work_trip'] = self.work.identity(trip)
        start, end = instant(trip.get('next_trip_start')), instant(trip.get('current_trip_end') or trip.get('next_trip_end'))
        if on is False and start and 0 < start - now:
            await self.plan_charge('pre_trip', start, now)
        cached_work = self.b.ha.sleeping_parked(CAR, 'zone.work_parking') if hasattr(self.b.ha, 'sleeping_parked') else None
        amps = self.state_of(AMPS)
        maximum = number(amps.attributes.get('max')) if amps else None
        current = number(amps.state) if amps else None
        if cached_work:
            from .providers import available_current
            maximum = available_current(cached_work)
            current = number(cached_work.get('charge_current_request'))
        work_id = self.work.identity(trip)
        if on is True and end and 0 < end-now <= 86400:
            monitor = self.state.setdefault('monitors', {}).setdefault(str(end), {'next': now, 'stopped': False})
            if not monitor['stopped'] and now >= monitor['next']:
                monitor['next'] = now + 300
                if self.task is not None:
                    await self.refresh(now + 5)
                parked = self.location('zone.work_parking', require_cable=True)
                if parked is False:
                    monitor['stopped'] = True
                if parked is True:
                    amps = self.state_of(AMPS)
                    maximum = number(amps.attributes.get('max')) if amps else maximum
                    current = number(amps.state) if amps else current
                    if maximum and current is not None and maximum > current:
                        await self.schedule(f'amps:{end}:{maximum}', [self.action(AMPS, maximum)], 'zone.work_parking', 'Baby Blue charging current', work_trip_id=work_id)

    def deadlines(self):
        now = time.time()
        trip = self.b.flight_snapshot(self.b.config['rules']['watch_id']).get('trip_status', {})
        start, end = instant(trip.get('next_trip_start')), instant(trip.get('current_trip_end') or trip.get('next_trip_end'))
        settings = self.b.car_automations.record['settings']
        dates = []
        if start and trip.get('on_trip') is False:
            dates += [start - 86400, start - settings['pre_trip']['hours_before'] * 3600, start]
        completed = instant((trip.get('last_completed_trip') or {}).get('end'))
        if completed:
            dates.append(completed + 3601)
        if end and trip.get('on_trip') is True:
            dates += [end - 24 * 3600]
            dates.append(end)
            monitor = self.state.get('monitors', {}).get(str(end))
            if monitor and not monitor['stopped'] and end > now:
                dates.append(monitor['next'])
        for plan in self.state.get('charge_plans', {}).values():
            if not plan.get('job'):
                dates += [instant(plan['planned_at']), plan.get('retry_at', 0)]
        for job in self.state['jobs'].values():
            dates.append(job['created'] + 172800)
            if job.get('preparation') and job.get('waiting_for_work'):
                dates.append(instant(job.get('trip_value')) or 0)
            if job.get('status') == 'pending' and job.get('not_before'):
                dates.append(job['not_before'])
            if job.get('verification') == 'pending':
                dates.append(job['verify_at'])
        if self.weather_needed():
            checked = self.b.ha.weather_checked
            for station in ('KGVL', 'KCLT'):
                dates += [checked.get(station, 0) + 600, checked.get(station + ':forecast', 0) + 1800]
        return [date for date in dates if date > now]

    def weather_needed(self):
        if not hasattr(self.b.ha, 'weather_checked') or not self.b.ha.weather.get('enabled'):
            return False
        status = self.b.car_automations.status()
        if status.get('visible') and status.get('available') and status.get('kind') == 'pre_trip':
            return True
        trip = self.b.flight_snapshot(self.b.config['rules']['watch_id']).get('trip_status', {})
        for job in self.state['jobs'].values():
            if job.get('key', '').startswith('home:') and job.get('preparation') and job['status'] in ('pending', 'completed') and self.context(job) is True:
                end = instant(trip.get(job['trip_field']))
                if end and time.time() < end:
                    return True
        return False

    async def run(self):
        while True:
            revision = self.changes.revision
            retry = None
            try:
                for task in self.jobs.values():
                    if task.done() and not task.cancelled():
                        task.exception()
                self.jobs = {k: t for k, t in self.jobs.items() if not t.done()}
                await self.tick()
                if self.weather_needed():
                    await self.b.ha.refresh_weather()
                for key, job in list(self.state['jobs'].items()):
                    waiting = job.get('waiting_for_work') and not self.at_work() and time.time() < (instant(job.get('trip_value')) or float('inf'))
                    if job['status'] == 'pending' and not waiting and key not in self.jobs and time.time() >= job.get('not_before', 0):
                        self.jobs[key] = asyncio.create_task(self.execute(key))
                    verify_key = key + ':verify'
                    if job.get('verification') == 'pending' and time.time() >= job['verify_at'] and verify_key not in self.jobs:
                        self.jobs[verify_key] = asyncio.create_task(self.verify(key))
                    if job['status'] != 'pending' and time.time()-job['created'] > 172800:
                        self.state['jobs'].pop(key, None)
                await self.save()
                for identity in list(self.state.get('alerts', {})):
                    await self.flush_alert(identity)
            except asyncio.CancelledError:
                raise
            except Exception:
                retry = time.time() + 15  # recovery of failed work, not an idle scan
            dates = self.deadlines()
            if retry:
                dates.append(retry)
            await self.changes.wait(revision, min(dates) if dates else None)
