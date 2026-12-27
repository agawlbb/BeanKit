"""Durable, trip-scoped one-shot charging timers. No idle schedule scans."""
import asyncio
import hashlib
import math
import time

from fastapi import HTTPException

from .car_automations import iso
from .providers import numeric, recent, timestamp
from .rules import CAR, CABLE, LIMIT


def test_time(start, end):
    duration = end - start
    return end - 48 * 3600 if duration >= 60 * 3600 else (
        end - 24 * 3600 if duration >= 36 * 3600 else start + 6 * 3600)


class WorkCharging:
    def __init__(self, rules):
        self.r = rules
        self.b = rules.b
        self.handles = {}
        self.tasks = {}
        self.closed = False

    @property
    def records(self):
        return self.r.state.setdefault('work_trips', {})

    def trip(self):
        return self.b.flight_snapshot(self.b.config['rules']['watch_id']).get('trip_status', {})

    def identity(self, trip=None):
        trip = trip if trip is not None else self.trip()
        return trip.get('current_trip_id')

    def current(self):
        return self.records.get(self.identity())

    def blocked(self, identity):
        record = self.records.get(identity)
        return not record or record.get('disabled', False)

    def allowed(self, record):
        watch = self.b.runtime['manager'].watches.get(self.b.config['rules']['watch_id'])
        provider = self.b.ha
        return (not self.closed and not record.get('disabled') and self.trip().get('on_trip') is True
                and self.identity() == record['id'] and time.time() < record['end']
                and watch is not None and hashlib.sha256(watch['secret'].encode()).hexdigest() == record['watch_hash']
                and (not hasattr(provider, 'binding') or all(provider.binding(e) == binding
                     for e, binding in record['bindings'].items())))

    async def changed(self, record):
        record['revision'] += 1
        await self.r.save()
        self.b.changed(topics=('car_automations',))

    async def sync(self, trip):
        """Called on input events. Only arm deadlines; never perform timed work here."""
        identity = self.identity(trip)
        self.r.state.get('charge_plans', {}).pop('trip_end', None)
        for job in self.r.state['jobs'].values():
            if job.get('key', '').startswith('work:') and not job.get('work_trip_id'):
                job['superseded'] = True
        if trip.get('on_trip') is False:
            for record in self.records.values():
                record['finished'] = True
        start, end = timestamp(trip.get('current_trip_start')), timestamp(trip.get('current_trip_end'))
        if identity and trip.get('on_trip') is True and start is not None and end is not None:
            watch = self.b.runtime['manager'].watches.get(self.b.config['rules']['watch_id'])
            if not watch:
                return
            record = self.records.get(identity)
            if record is None:
                record = self.records[identity] = {
                    'id': identity, 'start': start, 'end': end, 'test_at': test_time(start, end),
                    'phase': 'scheduled', 'revision': 1, 'disabled': False, 'offset_minutes': None,
                    'watch_hash': hashlib.sha256(watch['secret'].encode()).hexdigest(),
                    'bindings': {e: self.b.ha.binding(e) for e in (CAR, CABLE, LIMIT, 'zone.work_parking')}
                    if hasattr(self.b.ha, 'binding') else {}}
                # Retired work preparation must never run alongside the new timer.
                for job in self.r.state['jobs'].values():
                    if job.get('key', '').startswith('work:') and not job.get('work_trip_id'):
                        job['superseded'] = True
                await self.changed(record)
            elif (record['start'], record['end']) != (start, end):
                record.update(start=start, end=end)
                for job in self.r.state['jobs'].values():
                    if job.get('work_trip_id') == identity and job.get('preparation'):
                        job['trip_value'] = iso(end)
                if record['phase'] == 'scheduled':
                    record['test_at'] = test_time(start, end)
                await self.changed(record)
        # Keep just the active/recent completed trips, including the disabled completion latch.
        for old_id, record in list(self.records.items()):
            if old_id != identity and record['end'] < time.time() - 172800:
                del self.records[old_id]
        self.arm()

    def arm(self):
        desired = {}
        for identity, record in self.records.items():
            if not self.allowed(record) or record.get('finished'):
                continue
            phase = record['phase']
            due = (record['test_at'] if phase == 'scheduled' else
                   record['stabilize_at'] if phase == 'stabilizing' else
                   (time.time() if record.get('source') == 'initial_charge' else record['end'] - record['offset_minutes'] * 60) if phase == 'ready' else
                   time.time() if phase in ('preparing', 'applying', 'restoring') else None)
            if due is not None and identity not in self.tasks:
                desired[identity] = (max(due, record.get('resume_at', 0)), phase)
        for identity, (handle, due, phase) in list(self.handles.items()):
            if desired.get(identity) != (due, phase):
                handle.cancel()
                del self.handles[identity]
        for identity, (due, phase) in desired.items():
            if identity not in self.handles:
                handle = asyncio.get_running_loop().call_later(max(0, due - time.time()), self.fire, identity, phase)
                self.handles[identity] = (handle, due, phase)

    def fire(self, identity, phase):
        self.handles.pop(identity, None)
        record = self.records.get(identity)
        if record and self.allowed(record) and record['phase'] == phase and identity not in self.tasks:
            self.tasks[identity] = asyncio.create_task(self.run(record))

    async def close(self):
        self.closed = True
        for handle, _, _ in self.handles.values():
            handle.cancel()
        self.handles.clear()
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def observation(self):
        return self.b.car_automations.charge_observation()

    def test_limit(self, record):
        settings = self.b.car_automations.record['settings']['trip_end']
        method = getattr(self.b.ha, 'temperature_nearest', None)
        value = method('KCLT', record['end']) if method else None
        if value is None:
            return max(v for k, v in settings.items() if k.endswith('percent'))
        value -= 5
        return (settings['cold_percent'] if value <= settings['cold_temperature_f'] else
                settings['cool_percent'] if value <= settings['cool_temperature_f'] else settings['base_percent'])

    async def wake_for_test(self, record, deadline):
        provider = self.b.ha
        if hasattr(provider, 'request_wake') and not record.get('wake_requested'):
            record['wake_requested'] = True
            await self.r.save()  # restart must not replay an ambiguous wake
            try:
                await provider.request_wake(LIMIT, min(deadline, time.time() + 90), lambda: self.allowed(record))
            except asyncio.CancelledError:
                raise
            except Exception:
                pass  # the bounded refresh below resolves delayed/lost wake responses

    async def prepare_test(self, record):
        """Wake before interpreting stale telemetry as unavailability."""
        deadline = record['prepare_deadline']
        await self.wake_for_test(record, deadline)
        while self.allowed(record) and time.time() < deadline:
            revision = self.r.changes.revision
            await self.r.refresh(deadline)
            if not self.allowed(record):
                return None
            observation = self.observation()
            if observation and recent(observation['timestamp']) and observation.get('limit_percent') is not None:
                cable = self.r.value(CABLE)
                if cable == 'off':
                    await self.fallback(record, 'unplugged')
                    return None
                if not self.r.at_work():
                    await self.fallback(record, 'outside_work')
                    return None
                if cable == 'on':
                    return observation
            await self.r.changes.wait(revision, min(deadline, time.time() + 5))
        await self.fallback(record, 'unavailable_after_wake')
        return None

    async def measure(self, record):
        record.setdefault('estimate_deadline', min(time.time() + 180, record['end']))
        await self.r.save()
        deadline = record['estimate_deadline']
        while self.allowed(record) and time.time() < deadline:
            revision = self.r.changes.revision
            await self.r.refresh(deadline)
            if not self.allowed(record):
                return None
            observation = self.observation()
            if observation and observation['timestamp'] >= record['stabilize_at'] and recent(observation['timestamp']):
                if observation.get('limit_percent') != record['test_limit']:
                    record['manual_limit'] = True
                    await self.fallback(record, 'limit_changed')
                    return None
                minutes = observation.get('remaining_minutes')
                if observation.get('state') == 'Charging' and minutes is not None and 0 < minutes * 1.2 <= 168 * 60:
                    record['remaining_minutes'] = minutes
                    record['estimate_at'] = observation['timestamp']
                    return minutes
            await self.r.changes.wait(revision, min(deadline, time.time() + 5))
        await self.fallback(record, 'estimate_unavailable')
        return None

    async def set_limit(self, record, desired, *, restore=False):
        """Bounded desired-state delivery; durable dispatch intent precedes provider work."""
        key = 'restore_deadline' if restore else 'apply_deadline'
        record.setdefault(key, min(time.time() + 180, record['end']))
        await self.r.save()
        deadline = record[key]
        while self.allowed(record) and time.time() < deadline:
            revision = self.r.changes.revision
            await self.r.refresh(deadline)
            if not self.allowed(record):
                return False
            if not restore and (not self.r.at_work() or self.r.value(CABLE) != 'on'):
                return False
            observation = self.observation()
            observed = observation.get('limit_percent') if (observation and recent(observation['timestamp'])
                       and observation['timestamp'] >= record.get('apply_sent', 0)) else None
            if restore and observed is None:
                await self.r.changes.wait(revision, min(deadline, time.time() + 5))
                continue  # never overwrite an unseen manual limit while restoring
            if restore and observed is not None and observed != record['test_limit']:
                return True  # a newer manual setting wins, including an already-restored value
            if observed == desired and (restore or observation.get('state') == 'Charging'):
                return True
            if not restore and observed is not None and record.get('apply_sent') and observed != record['original_limit'] and observed != desired:
                record['manual_limit'] = True
                return False
            provider = self.b.ha
            await self.wake_for_test(record, deadline)
            if time.time() >= record.get('retry_at', 0):
                async with self.r.dispatch_lock:
                    if not self.allowed(record) or time.time() >= deadline:
                        return False
                    record['retry_at'] = time.time() + 15
                    record.setdefault('restore_sent' if restore else 'apply_sent', time.time())
                    await self.r.save()
                    if not self.allowed(record) or time.time() >= deadline:
                        return False
                    try:
                        options = {'scheduled_charge': True} if hasattr(provider, 'bindings') else {}
                        await provider.call_service('number', 'set_value', {'entity_id': LIMIT, 'value': desired}, **options)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        pass
            await self.r.changes.wait(revision, min(deadline, record.get('retry_at', deadline)))
        return False

    async def fallback(self, record, reason=None):
        if not self.allowed(record):
            return
        if reason:
            record['failure'] = {'phase': record['phase'], 'reason': reason, 'at': time.time()}
        if record.get('source') != 'manual':
            record.update(offset_minutes=720, source='fallback')
        record['outcome'] = True
        record['phase'] = 'restoring' if record.get('apply_sent') and not record.get('manual_limit') else 'ready'
        if not record.get('fallback_notified'):
            record['fallback_notified'] = True
            await self.r.notify('work-test:' + record.get('attempt_id', record['id']), 'Blue Car charging test',
                                'The charging test could not provide an estimate. Charging is set for 12 hours before trip end; you can edit the offset in Car Automations.')
        await self.changed(record)

    async def run(self, record):
        try:
            if not self.allowed(record):
                return
            phase = record['phase']
            if phase == 'scheduled':
                await self.r.refresh(min(time.time() + 5, record['end']))
                if not self.allowed(record) or time.time() < record['test_at']:
                    return
                record.update(phase='preparing', prepare_deadline=min(time.time() + 180, record['end']))
                await self.changed(record)
                phase = 'preparing'
            if phase == 'preparing':
                observation = await self.prepare_test(record)
                if observation is None:
                    return
                if observation['limit_percent'] == 60 and observation.get('battery_percent') is not None and observation['battery_percent'] <= 58:
                    record.update(phase='ready', source='initial_charge', outcome=True, offset_minutes=0, change_at=time.time())
                    await self.changed(record)
                    return
                if hasattr(self.b.ha, 'refresh_weather'):
                    await self.b.ha.refresh_weather()
                if not self.allowed(record):
                    return
                record.update(original_limit=observation['limit_percent'], test_limit=self.test_limit(record), phase='applying')
                await self.changed(record)
                phase = 'applying'
            if phase == 'applying':
                if not await self.set_limit(record, record['test_limit']):
                    await self.fallback(record, 'charging_unconfirmed')
                    return
                if not self.allowed(record):
                    return
                record.update(phase='stabilizing', stabilize_at=time.time() + 300)
                await self.changed(record)
                return
            if phase == 'stabilizing':
                minutes = await self.measure(record)
                if minutes is None:
                    return
                if record.get('source') != 'manual':
                    record.update(offset_minutes=math.ceil(minutes * 1.2), source='measured')
                record.update(phase='restoring', outcome=True)
                await self.changed(record)
                phase = 'restoring'
            if phase == 'restoring':
                record.pop('retry_at', None)
                restored = await self.set_limit(record, record['original_limit'], restore=True)
                if not self.allowed(record):
                    return
                record['phase'] = 'ready'
                await self.changed(record)
                if not restored:
                    await self.r.notify('work-restore:' + record['id'], 'Blue Car charge limit',
                                        'The original charge limit could not be restored after the test. Please check the car.')
                return
            if phase == 'ready':
                if hasattr(self.b.ha, 'refresh_weather'):
                    await self.b.ha.refresh_weather()
                async with self.r.dispatch_lock:
                    if not self.allowed(record) or record['phase'] != 'ready':
                        return
                    if record['source'] != 'initial_charge' and time.time() < record['end'] - record['offset_minutes'] * 60:
                        return
                    start = time.time() if record['source'] == 'initial_charge' else record['end'] - record['offset_minutes'] * 60
                    projection = self.b.car_automations.prepare('trip_end', record['end'], self.b.car_automations.amperage(), start=start)
                    record.update(phase='charging', change_at=time.time())
                    record['revision'] += 1
                    await self.r.schedule('work:' + str(record['end']), [self.r.action(LIMIT, projection['target_percent'])],
                                          'zone.work_parking', 'Blue Car charging', work_trip_id=record['id'])
                    self.b.changed(topics=('car_automations',))
        except asyncio.CancelledError:
            raise
        except Exception:
            if record['phase'] in ('scheduled', 'preparing', 'applying', 'stabilizing'):
                await self.fallback(record, 'unexpected_error')
            elif record['phase'] == 'restoring' and self.allowed(record):
                record['phase'] = 'ready'
                await self.changed(record)
                await self.r.notify('work-restore:' + record['id'], 'Blue Car charge limit', 'The original charge limit could not be restored. Please check the car.')
            elif record['phase'] == 'ready' and self.allowed(record):
                record['resume_at'] = time.time() + 15
                await self.r.save()
        finally:
            self.tasks.pop(record['id'], None)
            self.arm()

    async def update(self, body):
        async with self.r.dispatch_lock:
            record = self.current()
            if not record or self.trip().get('on_trip') is not True or record.get('finished'):
                raise HTTPException(409, 'No active trip')
            if body.get('trip_id') != record['id'] or type(body.get('revision')) is not int or body['revision'] != record['revision']:
                raise HTTPException(409, 'Trip changed. Refresh before saving.')
            if body.get('disable') is True:
                record.update(disabled=True, phase='disabled')
                monitor = self.r.state.get('monitors', {}).get(str(record['end']))
                if monitor:
                    monitor['stopped'] = True
                for job in self.r.state['jobs'].values():
                    if job.get('work_trip_id') == record['id'] and not job.get('sentry_only'):
                        job['superseded'] = True
                        if job['status'] == 'pending':
                            job['status'] = 'cancelled'
            else:
                minutes = numeric(body.get('offset_minutes'))
                if not record.get('outcome') or record.get('disabled') or minutes is None or not 0 < minutes <= 168 * 60:
                    raise ValueError('Enter an offset greater than zero and no more than 168 hours after the test')
                record.update(offset_minutes=minutes, source='manual')
                if record['phase'] == 'charging':
                    for job in self.r.state['jobs'].values():
                        if job.get('work_trip_id') == record['id'] and job.get('preparation'):
                            job['superseded'] = True
                            if job['status'] == 'pending':
                                job['status'] = 'cancelled'
                    record['phase'] = 'ready'
                record.pop('resume_at', None)
            await self.changed(record)
        self.arm()
        return self.b.car_automations.status()

    def status(self):
        record = self.current()
        if not record or self.trip().get('on_trip') is not True or record.get('finished'):
            return None
        disabled = record.get('disabled', False)
        outcome = record.get('outcome', False)
        skipped = record.get('source') == 'initial_charge'
        return {'trip_id': record['id'], 'revision': record['revision'], 'disabled': disabled,
                'phase': record['phase'], 'source': record.get('source'),
                'test_at': iso(record['test_at']) if not outcome and not disabled else None,
                'offset_minutes': record.get('offset_minutes') if outcome and not disabled and not skipped else None,
                'planned_at': (iso(record.get('change_at', time.time())) if skipped else
                               iso(record['end'] - record['offset_minutes'] * 60)) if outcome and not disabled else None}
