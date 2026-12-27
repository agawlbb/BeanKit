"""BeanKit's app API, owner administration, and scoped service publishing."""
import asyncio
import copy
import hashlib
import json
import logging
import os
from contextlib import asynccontextmanager, nullcontext
from datetime import datetime
from pathlib import Path
import re
import secrets
import socket
import time
import uuid

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response

from .ha import HA, HomeAssistantError, async_dispatcher_send
from .storage import Database
from .domain import save
from .domain.const import DOMAIN
from .domain.manager import Manager
from .domain.panels import configuration, find_panel, panel_state, validate_panel
from .domain.protocol import address, devices, seal_response, envelope
from .domain import companion, vehicle_operations as operations
from .domain.push import PushCoordinator, registration
from .domain.notifications import notification_text
from .rules import Rules, RULES, instant
from .providers import Providers
from .car_automations import CarAutomations
from .events import Changes
from .updates import Updates

_LOGGER = logging.getLogger(__name__)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


async def body(request, limit=262144):
    raw = bytearray()
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(415, "JSON required")
    async with asyncio.timeout(5):
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > limit:
                raise HTTPException(413, "Request too large")
    try:
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError()
        json.dumps(value, allow_nan=False)
        return value
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(400, "Invalid JSON") from None


def flight_data(value):
    if not isinstance(value, dict) or value.get("version") != 1 or type(value.get("available")) is not bool:
        raise ValueError("Invalid flight data")
    if len(json.dumps(value).encode()) > 262144:
        raise ValueError("Flight snapshot too large")
    flights = value.get("flights")
    if not isinstance(flights, list) or len(flights) > 200:
        raise ValueError("Invalid flights")
    index = value.get("focused_flight_index")
    if index is not None and (type(index) is not int or not 0 <= index < max(1, len(flights))):
        raise ValueError("Invalid flight index")
    for flight in flights:
        for key in ("number", "city_pair", "departure", "arrival"):
            text = flight.get(key) if isinstance(flight, dict) else None
            if not isinstance(text, str) or not text or len(text) > 160:
                raise ValueError("Invalid flight")
        for key in ("departure", "arrival"):
            if datetime.fromisoformat(flight[key].replace("Z", "+00:00")).tzinfo is None:
                raise ValueError("Flight date requires timezone")
        crew = flight.get("crew") or []
        if not isinstance(crew, list) or len(crew) > 20:
            raise ValueError("Invalid crew")
        for member in crew:
            if not isinstance(member, dict) or not isinstance(member.get("employee_number"), str) or not 1 <= len(member["employee_number"]) <= 160:
                raise ValueError("Invalid crew member")
            for key in ("first_name", "last_name"):
                if member.get(key) is not None and (not isinstance(member[key], str) or len(member[key]) > 255):
                    raise ValueError("Invalid crew name")
        for key in ("departure_timezone", "scheduled_departure", "scheduled_arrival", "actual_departure", "actual_arrival", "status", "route", "departure_gate", "meal"):
            if flight.get(key) is not None and (not isinstance(flight[key], str) or len(flight[key]) > (4096 if key == "route" else 160)):
                raise ValueError("Invalid flight field")
        inbound = flight.get("inbound")
        if inbound is not None:
            if not isinstance(inbound, dict):
                raise ValueError("Invalid inbound flight")
            for key in ("number", "city_pair", "status", "estimated_arrival"):
                if inbound.get(key) is not None and (not isinstance(inbound[key], str) or len(inbound[key]) > (64 if key == "status" else 160)):
                    raise ValueError("Invalid inbound field")
    if value.get("source_last_success") is not None and not isinstance(value["source_last_success"], str):
        raise ValueError("Invalid source timestamp")
    if value.get('source_valid_until') is not None:
        source = instant(value.get('source_last_success'))
        deadline = instant(value['source_valid_until'])
        if source is None or deadline is None or not 0 < deadline - source <= 43200:
            raise ValueError('Invalid source freshness deadline')
    trip = value.get('trip_status')
    if trip is not None:
        if not isinstance(trip, dict) or trip.get('on_trip') is not None and type(trip['on_trip']) is not bool:
            raise ValueError('Invalid trip status')
        for key in ('next_trip_start', 'next_trip_end'):
            if trip.get(key) is not None and instant(trip[key]) is None:
                raise ValueError('Invalid trip timestamp')
        if trip.get('on_duty') is not None and type(trip['on_duty']) is not bool:
            raise ValueError('Invalid duty status')
        if trip.get('current_trip_end') is not None and instant(trip['current_trip_end']) is None:
            raise ValueError('Invalid trip end')
        if trip.get('current_trip_start') is not None and instant(trip['current_trip_start']) is None:
            raise ValueError('Invalid trip start')
        if trip.get('current_trip_id') is not None and (not isinstance(trip['current_trip_id'], str) or not 1 <= len(trip['current_trip_id']) <= 128):
            raise ValueError('Invalid trip identity')
        completed = trip.get('last_completed_trip')
        if completed is not None and (not isinstance(completed, dict) or instant(completed.get('end')) is None or
                                      not isinstance(completed.get('id'), str) or len(completed['id']) > 128):
            raise ValueError('Invalid completed trip')
    return value


class Backend:
    configuration = staticmethod(configuration)
    def __init__(self, config, ha=None):
        self.config = config
        self.public_url = address(config["public_url"], external=True)
        self.db = Database(Path(config["private_dir"]) / "beankit.sqlite3")
        self.ha = ha or HA(config["ha_url"], Path(config["ha_token_file"]).read_text().strip(), config["private_dir"])
        if any(config.get(key) for key in ('tessie', 'zones', 'weather')):
            self.ha = Providers(self.ha, config, self.db)
        self.state, self.deliveries, self.attempts = {}, {}, {}
        self.admin_lock, self.delivery_lock = asyncio.Lock(), asyncio.Lock()
        self.runtime = None
        self.worker = None
        self.rules = None
        self.car_automations = CarAutomations(self)
        self.delivery_changes = Changes()
        self.updates = Updates(self)

    def changed(self, entity=None, topics=('observations', 'car_automations'), watch_id=None):
        if self.rules and (entity is None or entity in self.rules.dependencies):
            self.rules.changes.notify()
        self.updates.publish(topics, watch_id, entity)

    async def start(self):
        await self.car_automations.start()
        if isinstance(self.ha, Providers):
            await self.ha.prepare()
        # Reserved identity for trusted-network messages; never a Bearer credential.
        self.config.setdefault("services", {})["internal-messages"] = {
            "credential_hash": "internal-network-v1", "capabilities": [], "watch_ids": []}
        self.state = await self.db.store("owner").async_load() or {}
        self.deliveries = await self.db.store("deliveries").async_load() or {}
        store = self.db.store("devices")
        saved = await store.async_load() or {}
        if isinstance(self.ha, Providers):
            for watch in saved.get('watches', {}).values():
                self.ha.validate_panels(watch.get('panels', []))
        self.runtime = {"manager": Manager(saved.get("watches"), nonces=saved.get("nonces")),
                        "store": store, "lock": asyncio.Lock(), "operation_store": self.db.store("operations"),
                        "push_settings": self.config.get("apns", {})}
        self.ha.data[DOMAIN] = self.runtime
        self.runtime['changed'] = self.changed
        self.runtime["push"] = PushCoordinator(self.ha, self.runtime)
        await operations.restore(self.ha, self.runtime, await self.runtime["operation_store"].async_load())
        # An interrupted notification dispatch is ambiguous and must not be replayed.
        for job in self.deliveries.values():
            if job.get("status") == "dispatching":
                job["status"] = "unconfirmed"
        await self.persist_deliveries()
        await self.ha.start()
        self.runtime["push"].updated()
        self.worker = asyncio.create_task(self.deliver())
        if self.config.get('rules', {}).get('enabled'):
            self.config.setdefault('services', {})['rules'] = {'credential_hash': digest(self.state.get('credential_hash', '') + ':rules'), 'capabilities': [], 'watch_ids': []}
            self.rules = Rules(self)
            await self.rules.start()

    async def close(self):
        await self.updates.close()
        if self.rules:
            await self.rules.close()
        self.runtime["unloading"] = True
        self.worker.cancel()
        await asyncio.gather(self.worker, return_exceptions=True)
        tasks = [op["task"] for op in self.runtime.get("vehicle_operations", {}).values()]
        tasks += list(self.runtime.get("operation_notifications", {}).values())
        tasks += [wake["task"] for wake in self.runtime.get("vehicle_wakes", {}).values()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await operations.persist(self.runtime)
        await self.runtime["push"].close()
        await self.ha.close()
        await self.db.close()

    async def persist_deliveries(self):
        await self.db.store("deliveries").async_save(self.deliveries)
        self.delivery_changes.notify()

    async def rule_notification(self, identity, title, message):
        watch_id = self.config['rules']['watch_id']
        watch = self.runtime['manager'].watches.get(watch_id)
        if not watch:
            return
        key = 'rules:' + identity
        async with self.delivery_lock:
            if key in self.deliveries:
                await self.persist_deliveries()
                return
            now = time.time()
            self.deliveries[key] = {'id': str(uuid.uuid4()), 'service': 'rules',
                'service_hash': self.config['services']['rules']['credential_hash'],
                'watch_id': watch_id, 'recipient_hash': digest(watch['secret']),
                'expires': now + 300, 'accepted_ms': int(now*1000), 'status': 'pending',
                'destination': 'phone', 'title': title, 'message': message}
            await self.persist_deliveries()

    async def persist_acceptance(self):
        await self.db.save_many({"owner": self.state, "deliveries": self.deliveries,
                                "devices": {"watches": self.runtime["manager"].watches,
                                            "nonces": self.runtime["manager"].nonces,
                                            "push_settings": self.runtime.get("push_settings", {})}})
        self.delivery_changes.notify()

    async def operation(self, watch_id, watch, value, received):
        result = operations.handle(self.ha, self.runtime, watch_id, watch, value, received_ms=received)
        await operations.persist(self.runtime)
        op = self.runtime.get("vehicle_operations", {}).get((watch_id, value["operation_id"]))
        if op:
            operations.event(op, "accepted")
            await operations.persist(self.runtime)
            if op.get("gate"):
                op["gate"].set()
            result = operations.snapshot(self.ha, op)
        return result

    def authorize_owner(self, request):
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        expected = self.state.get("credential_hash", "")
        if not expected or not secrets.compare_digest(digest(token), expected):
            raise HTTPException(401, "Owner authentication required")

    def authorize_service(self, request, capability, watch_id):
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        for name, scope in self.config.get("services", {}).items():
            if secrets.compare_digest(digest(token), scope.get("credential_hash", "")):
                if capability not in scope.get("capabilities", []) or watch_id not in scope.get("watch_ids", []):
                    raise HTTPException(403, "Service scope denied")
                return name
        raise HTTPException(401, "Service authentication required")

    def rate_limit(self, request, action, maximum):
        now = time.monotonic()
        self.attempts = {key: [t for t in values if t > now - 60] for key, values in self.attempts.items() if values and values[-1] > now - 60}
        key = (request.client.host if request.client else "unknown", action)
        if key not in self.attempts and len(self.attempts) >= 128:
            raise HTTPException(429, "Try later")
        queue = self.attempts.setdefault(key, [])
        if len(queue) >= maximum:
            raise HTTPException(429, "Try later")
        queue.append(now)

    async def request(self, packet, received):
        runtime = self.runtime
        async with runtime["lock"]:
            watch, value = runtime["manager"].authenticate(packet)
            secret = watch["companion"]["secret"] if packet.get("credential") == "companion" else watch["secret"]
            await save(runtime)
            action = value.get("action")
        if value.get('visible') is True and action in ('companion_snapshot', 'panel_state', 'state'):
            entities = [d['entity'] for d in watch.get('devices', [])]
            if action == 'panel_state':
                panel = find_panel(watch, value.get('panel_id'))
                entities = [v for k, v in panel.items() if k == 'entity' or k.endswith('_entity')]
            elif action == 'state':
                if value.get('entity') not in entities:
                    raise ValueError('Device not approved')
                entities = [value['entity']]
            else:
                entities += [v for p in watch.get('panels', []) for k, v in p.items() if k.endswith('_entity')]
            if isinstance(self.ha, Providers):
                await self.ha.refresh_active(int(time.time() * 1000) + 5000, entities)
            else:
                await self.ha.refresh_active(int(time.time() * 1000) + 5000)
        async with runtime['lock']:
            current = runtime['manager'].watches.get(packet['watch_id'])
            current_secret = current.get('companion', {}).get('secret') if current and packet.get('credential') == 'companion' else current.get('secret') if current else None
            if current is not watch or current_secret != secret:
                raise ValueError('Credential revoked')
            if action in ("companion_grant", "companion_revoke", "companion_snapshot", "companion_settings", "companion_push_register", "companion_unlink"):
                result = companion.handle(self.ha, watch, value)
                await save(runtime)
                if action not in ('companion_snapshot',):
                    async_dispatcher_send(self.ha, "updated")
                    self.changed(topics=('configuration',), watch_id=packet['watch_id'])
                    self.delivery_changes.notify()
            elif action == "config":
                result = configuration(watch)
            elif action in ("operation_submit", "operation_status", "operation_cancel"):
                result = await self.operation(packet["watch_id"], watch, value, received)
            elif action == "push_register":
                if value.get("purpose") not in (None, "command_outcomes"):
                    raise ValueError("Invalid notification purpose")
                field = "command_push_registration" if value.get("purpose") else "push_registration"
                if field != "push_registration" or watch.get(field, {}).get("destination") != "phone":
                    watch[field] = registration(value)
                await save(runtime)
                self.delivery_changes.notify()
                for op in runtime.get("vehicle_operations", {}).values():
                    if op["watch_id"] == packet["watch_id"]:
                        operations.queue_outcome(self.ha, runtime, op)
                result = {"status": "registered_with_server"}
            elif action == "push_receipts":
                from .domain.push_trace import record_events
                result = record_events(watch, packet["watch_id"], value.get("events"))
                await save(runtime)
            elif action == 'refresh_ack':
                versions = value.get('versions')
                if not isinstance(versions, dict) or len(versions) > 4:
                    raise ValueError('Invalid refresh acknowledgment')
                pending = watch.get('refresh_versions', {})
                for topic, version in versions.items():
                    if topic in pending and type(version) is int and version == pending[topic]:
                        del pending[topic]
                await save(runtime)
                result = {'status': 'acknowledged'}
            elif action == "panel_state":
                result = operations.observed(self.ha, find_panel(watch, value.get("panel_id")))
            elif action == "state":
                entity = value.get("entity")
                if entity not in [d["entity"] for d in watch["devices"]]:
                    raise ValueError("Device not approved")
                result = operations.observed(self.ha, {"type": "device", "entity": entity})
            elif action == "flight_snapshot":
                result = self.flight_snapshot(packet["watch_id"])
            else:
                raise ValueError("Unsupported action; commands require durable operations")
            return seal_response(secret, packet, result)

    def flight_snapshot(self, watch_id):
        record = self.state.get("data", {}).get(watch_id, {}).get("flights")
        if record is None:
            return {"version": 1, "available": False, "flights": [], "beankit_configured": False}
        result = copy.deepcopy(record["payload"])
        deadline = instant(result.get('source_valid_until'))
        if (time.time() > record["expires"] or
                result.get('source_valid_until') is not None and
                (deadline is None or time.time() >= deadline)):
            result["available"] = False
        result["beankit_configured"] = True
        result["generation"] = record["generation"]
        return result

    async def deliver(self):
        while True:
            revision = self.delivery_changes.revision
            try:
                for key in list(self.deliveries):
                    async with self.delivery_lock:
                        job = self.deliveries.get(key)
                        if not job or 'expires' not in job:
                            continue
                        if time.time() > job["expires"] + 86400:
                            del self.deliveries[key]
                            await self.persist_deliveries()
                            continue
                        if job["status"] != "pending":
                            continue
                        if time.time() < job.get("retry_at", 0):
                            continue
                        watch = self.runtime["manager"].watches.get(job["watch_id"])
                        service = self.config.get("services", {}).get(job["service"], {})
                        if (not watch or digest(watch["secret"]) != job["recipient_hash"]
                                or service.get("credential_hash") != job["service_hash"]):
                            job["status"] = "cancelled"
                        elif time.time() >= job["expires"]:
                            job["status"] = "expired"
                        if job["status"] != "pending":
                            await self.persist_deliveries()
                            continue
                        field = "push_registration" if job["destination"] == "phone" else "command_push_registration"
                        target = dict(watch.get(field, {}))
                        target["destination"] = job["destination"]
                        if not target.get("device_token"):
                            continue
                        credential = watch.get("companion", {}).get("secret") if job["destination"] == "phone" else watch["secret"]
                        def current():
                            latest = self.runtime["manager"].watches.get(job["watch_id"])
                            current_credential = (watch.get("companion", {}).get("secret") if job["destination"] == "phone" else watch.get("secret"))
                            current_target = dict(watch.get(field, {}))
                            current_target["destination"] = job["destination"]
                            return (latest is watch and current_credential == credential and credential is not None
                                    and current_target == target and digest(watch["secret"]) == job["recipient_hash"])
                        job["status"] = "dispatching"
                        await self.persist_deliveries()
                    from .domain.notifications import message_aps
                    payload = {"aps": message_aps(job["title"], job["message"], phone=job["destination"] == "phone"),
                               "fancontrol": {"notification": True, "update_id": job["id"], "watch_id": job["watch_id"], "sent_at_ms": job["accepted_ms"]}}
                    result = await self.runtime["push"].send(target, payload, update_id=job["id"], push_type="alert", collapse_id="bk-" + job["id"], current=current, expires_at=job["expires"])
                    async with self.delivery_lock:
                        code = result["http_status"]
                        job["status"] = "accepted_by_apns" if code == 202 else "unconfirmed" if code == 0 else "failed"
                        if result.get("apns_status") in (429, 500, 503):
                            job["status"] = "pending"
                            job["retry_at"] = time.time() + 15
                        job["result"] = result
                        if job["status"] != "pending":
                            job.pop("message", None)
                            job.pop("title", None)
                        await self.persist_deliveries()
            except asyncio.CancelledError:
                raise
            except Exception:
                # A job saved at the dispatch boundary is never blindly replayed.
                pass
            deadlines = []
            now = time.time()
            for job in self.deliveries.values():
                if 'expires' not in job:
                    continue
                deadlines.append(job['expires'] + 86400 + .01)
                if job.get('status') == 'pending':
                    deadlines.append(job['expires'])
                    if job.get('retry_at', 0) > now:
                        deadlines.append(min(job['retry_at'], job['expires']))
            await self.delivery_changes.wait(revision, min(deadlines) if deadlines else None)


def internal_app(backend):
    """Only served on the Docker-only listener, never mounted on the public API."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(ValueError)
    async def invalid(request, error):
        return JSONResponse({"error": "Invalid message"}, status_code=400)

    @app.post("/message")
    async def message(request: Request):
        value = await body(request, 8192)
        title = notification_text(value.get("title", "BeanKit"), 200)
        text = notification_text(value.get("message"), 1500)
        destination = value.get("destination", "phone")
        ttl = value.get("ttl_seconds", 300)
        identity = value.get("event_id", str(uuid.uuid4()))
        if (destination not in ("phone", "watch") or type(ttl) is not int or not 1 <= ttl <= 43200
                or not isinstance(identity, str) or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", identity)):
            raise ValueError("Invalid message")
        payload_hash = digest(json.dumps(value, sort_keys=True, separators=(",", ":")))
        key = "internal-messages:" + identity
        async with backend.delivery_lock:
            # Snapshot recipients under the device lock, preserving revocation checks
            # in the shared delivery worker. One phone notification per companion.
            async with backend.runtime["lock"]:
                recipients, seen = [], set()
                for watch_id, watch in backend.runtime["manager"].watches.items():
                    recipient = watch.get("companion", {}).get("secret") if destination == "phone" else watch["secret"]
                    if recipient and recipient not in seen:
                        seen.add(recipient)
                        recipients.append((watch_id, digest(watch["secret"])))
            old = [job for job in backend.deliveries.values() if job.get("message_key") == key]
            if old:
                if any(job["payload_hash"] != payload_hash for job in old):
                    raise HTTPException(409, "Event ID payload changed")
                await backend.persist_acceptance()
                return JSONResponse({"ids": [job["id"] for job in old], "status": "queued"}, status_code=202)
            if not recipients:
                raise HTTPException(503, "No enrolled recipient")
            if len(backend.deliveries) + len(recipients) > 4096:
                raise HTTPException(503, "Delivery queue full")
            now, jobs = time.time(), []
            for watch_id, recipient_hash in recipients:
                job = {"id": str(uuid.uuid4()), "service": "internal-messages",
                       "service_hash": "internal-network-v1", "message_key": key,
                       "watch_id": watch_id, "recipient_hash": recipient_hash,
                       "payload_hash": payload_hash, "expires": now + ttl,
                       "accepted_ms": int(now * 1000), "status": "pending",
                       "title": title, "message": text, "destination": destination}
                backend.deliveries[key + ":" + watch_id] = job
                jobs.append(job)
            await backend.persist_acceptance()
        return JSONResponse({"ids": [job["id"] for job in jobs], "status": "queued"}, status_code=202)

    return app


def create_app(config, ha=None):
    @asynccontextmanager
    async def lifespan(app):
        backend = Backend(config, ha)
        app.state.backend = backend
        await backend.start()
        listener = task = server = None
        try:
            if os.environ.get("BEANKIT_INTERNAL_PORT"):
                import uvicorn
                listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                listener.bind(("0.0.0.0", int(os.environ["BEANKIT_INTERNAL_PORT"])))
                listener.listen(128)
                listener.setblocking(False)
                server = uvicorn.Server(uvicorn.Config(internal_app(backend), lifespan="off", access_log=False))
                app.state.internal_server = server
                server.capture_signals = nullcontext
                task = asyncio.create_task(server.serve(sockets=[listener]))
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("Internal message listener failed")
                    await asyncio.sleep(0.01)
            yield
        finally:
            try:
                if server:
                    server.should_exit = True
                if task:
                    await task
            finally:
                if listener:
                    listener.close()
                await backend.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def privacy(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(ValueError)
    async def invalid(request, error):
        if request.url.path == "/v1/owner/pair_phone":
            # Fixed codes only: never put request bodies, entity IDs, pairing
            # codes, URLs or credentials into enrollment diagnostics.
            code = {"Invalid watch installation": "installation_invalid",
                    "Pairing expired or fingerprint mismatch": "pairing_mismatch_or_expired",
                    "Invalid configuration": "configuration_invalid",
                    "HA entity unavailable": "entity_missing_or_ha_offline",
                    "Invalid opening tile": "selection_invalid",
                    "Invalid preferences": "preferences_invalid"}.get(str(error), "panel_or_envelope_invalid")
            _LOGGER.warning("Phone enrollment rejected: %s", code)
        return JSONResponse({"error": "Request rejected"}, status_code=400)

    @app.get("/health")
    async def health(request: Request):
        provider = request.app.state.backend.ha
        return {"status": "running", "ha_connected": provider.ha.ready if isinstance(provider, Providers) else provider.ready,
                "tessie_connected": any(time.time() - c['status_at'] < 120 for c in provider.vehicles.values()) if isinstance(provider, Providers) else False}

    @app.post('/v1/webhooks/SetPanel')
    async def set_panel(request: Request):
        from .domain.panels import navigation_target
        backend = request.app.state.backend
        panel_id = request.url.query
        if not re.fullmatch(r'[a-z][a-z0-9_]{0,39}', panel_id):
            raise HTTPException(400, 'Panel ID required')
        # Reuse the existing single-watch routing configuration. This webhook
        # forwards an event; it never stores selection or creates a rule job.
        watch_id = backend.config.get('rules', {}).get('watch_id')
        async with backend.runtime['lock']:
            watch = backend.runtime['manager'].watches.get(watch_id)
            if watch is None or watch.get('platform') != 'watch_os':
                raise HTTPException(503, 'Watch unavailable')
            if navigation_target(watch, panel_id) is None:
                raise HTTPException(400, 'Panel not approved')
            target = dict(watch.get('push_registration', {}))
            companion_key = watch.get('companion', {}).get('secret')
            owner_id = watch.get('owner_id')
            push = backend.runtime['push']
            if not companion_key or target.get('destination') != 'phone' or not push.enabled:
                raise HTTPException(503, 'Phone notification unavailable')
        owner = await backend.ha.auth.async_get_user(owner_id)

        def current():
            return (not push.closed and not backend.runtime.get('unloading')
                    and backend.config.get('rules', {}).get('watch_id') == watch_id
                    and backend.runtime['manager'].watches.get(watch_id) is watch
                    and watch.get('owner_id') == owner_id
                    and watch.get('companion', {}).get('secret') == companion_key
                    and watch.get('push_registration') == target
                    and navigation_target(watch, panel_id) is not None
                    and owner is not None and owner.is_active and owner.is_admin)

        if not current():
            raise HTTPException(503, 'Phone notification unavailable')
        update_id = str(uuid.uuid4())
        payload = {'aps': {'content-available': 1}, 'fancontrol': {
            'panel_id': panel_id, 'watch_id': watch_id, 'update_id': update_id,
            'sent_at_ms': int(time.time() * 1000)}}
        result = await push.send(target, payload, update_id=update_id,
                                 push_type='background', collapse_id='beankit-set-panel', current=current)
        if push.status(result) != 202:
            raise HTTPException(503, 'Phone notification not accepted')
        return Response(status_code=204)

    @app.websocket('/v1/events')
    async def events(socket: WebSocket):
        backend = socket.app.state.backend
        queue = None
        try:
            await socket.accept()
            async with asyncio.timeout(10):
                raw = await socket.receive_text()
                if len(raw) > 24576:
                    raise ValueError('Oversized subscription')
                value = json.loads(raw)
                if socket.headers.get('authorization'):
                    backend.authorize_owner(socket)
                    queue = backend.updates.subscribe(owner_hash=backend.state['credential_hash'])
                else:
                    async with backend.runtime['lock']:
                        watch, request = backend.runtime['manager'].authenticate(value)
                        if value.get('credential') != 'companion' or request.get('action') != 'events_subscribe':
                            raise ValueError('Read-only subscription required')
                        await save(backend.runtime)
                        queue = backend.updates.subscribe(value['watch_id'], watch['companion']['secret'])
            while True:
                change = asyncio.create_task(queue.get())
                closed = asyncio.create_task(socket.receive_text())
                try:
                    done, _ = await asyncio.wait((change, closed), return_when=asyncio.FIRST_COMPLETED)
                    if closed in done:
                        break
                    topics = change.result()
                    if not backend.updates.current(queue) or 'revoked' in topics:
                        break
                    await socket.send_json({'version': 1, 'topics': sorted(topics)})
                finally:
                    change.cancel(); closed.cancel()
                    await asyncio.gather(change, closed, return_exceptions=True)
        except (ValueError, KeyError, TypeError, HTTPException, WebSocketDisconnect, TimeoutError):
            pass
        finally:
            if queue is not None:
                backend.updates.subscribers.pop(queue, None)
            try:
                await socket.close(code=1008)
            except RuntimeError:
                pass

    @app.post("/v1/owner/setup")
    async def setup(request: Request):
        backend = request.app.state.backend
        backend.rate_limit(request, "setup", 5)
        value = await body(request, 4096)
        async with backend.admin_lock:
            expected = backend.config.get("setup_credential_hash", "")
            if backend.state.get("credential_hash") or not expected or not secrets.compare_digest(digest(value.get("credential", "")), expected):
                raise HTTPException(403, "Setup unavailable")
            token = secrets.token_hex(32)
            backend.state["credential_hash"] = digest(token)
            try:
                await backend.db.store("owner").async_save(backend.state)
            except Exception:
                backend.state.pop("credential_hash", None)
                raise
            return {"token": token, "url": backend.public_url}

    @app.post("/v1/pair/{action}")
    async def pair(action: str, request: Request):
        backend = request.app.state.backend
        backend.rate_limit(request, action, 5 if action == "create" else 30)
        value = await body(request, 4096)
        async with backend.runtime["lock"]:
            manager = backend.runtime["manager"]
            if action == "create" and value.get("platform") == "watch_os":
                return manager.create(value["public_key"], "watch_os")
            if action in ("poll", "acknowledge"):
                return manager.poll(request.headers.get("X-Fan-Control-Pairing", ""), action == "acknowledge")
            raise ValueError("Unsupported pairing action")

    @app.post("/v1/watch/request")
    async def watch(request: Request):
        received = int(time.time() * 1000)
        packet = await body(request, 24576)
        try:
            return await request.app.state.backend.request(packet, received)
        except (ValueError, KeyError, TypeError, HomeAssistantError):
            raise HTTPException(403, "Request rejected") from None
        except Exception as error:
            from cryptography.exceptions import InvalidTag
            if isinstance(error, InvalidTag):
                raise HTTPException(403, "Request rejected") from None
            raise

    @app.post("/v1/owner/{action}")
    async def owner(action: str, request: Request):
        backend = request.app.state.backend
        backend.authorize_owner(request)
        value = await body(request)
        runtime = backend.runtime
        if action in ('car_automations', 'car_automations_update', 'car_automations_status', 'car_automations_trip_update'):
            if action == 'car_automations_status' and value.get('visible') is True:
                if isinstance(backend.ha, Providers):
                    from .rules import CAR, CABLE, LIMIT, AMPS
                    await backend.ha.refresh_active(int(time.time() * 1000) + 5000, [CAR, CABLE, LIMIT, AMPS])
                else:
                    await backend.ha.refresh_active(int(time.time() * 1000) + 5000)
            async with backend.admin_lock:
                if action == 'car_automations_trip_update':
                    if not backend.rules:
                        raise HTTPException(409, 'Car automations are disabled')
                    try:
                        return await backend.rules.work.update(value)
                    except ValueError as exc:
                        raise HTTPException(400, str(exc)) from exc
                if action == 'car_automations_update':
                    return await backend.car_automations.update(value)
                if action == 'car_automations_status':
                    return backend.car_automations.status()
                return backend.car_automations.read()
        async with runtime["lock"]:
            manager = runtime["manager"]
            if action == 'rules':
                return {'enabled': backend.rules is not None, 'rules': backend.car_automations.descriptions(RULES)}
            if action == "catalog":
                if not backend.ha.ready:
                    raise HTTPException(503, "Home Assistant unavailable")
                return {"entities": [{"id": entity, "name": state.attributes.get("friendly_name", entity)} for entity, state in sorted(backend.ha._states.items())]}
            if action == "watches":
                return {"watches": [{"id": key, "name": watch["name"]} for key, watch in manager.watches.items()]}
            if action == "pair_phone":
                # Only the owner phone may approve a request delivered by its
                # OS-paired watch. The command key remains RSA-wrapped to watch.
                installation = value.get("installation_id", "")
                if not isinstance(installation, str) or not re.fullmatch(r"[a-f0-9]{32}", installation):
                    raise ValueError("Invalid watch installation")
                manager.prune()
                session = manager.sessions.get(value.get("code"))
                if session is None or value.get("fingerprint") != session["fingerprint"]:
                    raise ValueError("Pairing expired or fingerprint mismatch")
                existing = backend.state.get("phone_watches", {}).get(installation)
                if existing and existing not in manager.watches:
                    raise HTTPException(409, "Watch revoked; explicit enrollment required")
                if "envelope" in session:
                    if existing != session["watch_id"]:
                        raise ValueError("Pairing already approved")
                    return {"watch_id": existing}
                previous_state = copy.deepcopy(backend.state)
                previous_watches = copy.deepcopy(manager.watches)
                try:
                    if existing:
                        watch_id = existing
                    else:
                        if len(manager.watches) >= 32 or len(backend.state.get("phone_watches", {})) >= 64:
                            raise ValueError("Too many watches")
                        # Preserve the old ID for local libraries and selection.
                        # Never overwrite an unrelated or manually paired watch.
                        watch_id = installation
                        if watch_id in manager.watches:
                            raise HTTPException(409, "Watch ID already paired")
                        source = value.get("configuration", {})
                        if not isinstance(source, dict) or not isinstance(source.get("entities", []), list) or not isinstance(source.get("panels", []), list):
                            raise ValueError("Invalid configuration")
                        entity_ids = source.get("entities", [])
                        if entity_ids:
                            devices(entity_ids)
                        panels = [validate_panel(p) for p in source.get("panels", [])]
                        if len(entity_ids) + len(panels) > 16 or len({p["id"] for p in panels}) != len(panels):
                            raise ValueError("Invalid configuration")
                        # Enrollment imports already captured, typed roles. A
                        # removed entity or reconnect must not block the entire
                        # watch. New configuration edits still require catalog
                        # membership; commands keep their existing readiness,
                        # permission and fresh-evidence checks.
                        candidates = entity_ids + ["panel." + p["id"] for p in panels]
                        watch = {"name": "Watch", "owner_id": backend.ha.owner_id, "platform": "watch_os",
                                 "url": backend.public_url, "remote_url": backend.public_url,
                                 "secret": secrets.token_hex(32), "revision": 1,
                                 "entity": "",
                                 "devices": [{"entity": e, "title": str(backend.ha._states[e].attributes.get("friendly_name", e) if e in backend.ha._states else e)[:80]} for e in entity_ids],
                                 "panels": panels}
                        settings = source.get("settings")
                        if settings is not None:
                            if (not isinstance(settings, dict) or set(settings) != {"order", "headset"}
                                    or not isinstance(settings["order"], list) or len(settings["order"]) != len(candidates)
                                    or any(not isinstance(e, str) for e in settings["order"])
                                    or set(settings["order"]) != set(candidates)
                                    or not isinstance(settings["headset"], str) or not 1 <= len(settings["headset"]) <= 80):
                                raise ValueError("Invalid preferences")
                            watch["companion_settings"] = settings
                        manager.watches[watch_id] = watch
                        backend.state.setdefault("phone_watches", {})[installation] = watch_id
                    watch = manager.watches[watch_id]
                    payload = {**configuration(watch), "version": 1, "integration": True,
                               "watch_id": watch_id, "token": watch["secret"]}
                    wrapped = envelope(session["key"], value["code"], payload)
                    await backend.persist_acceptance()
                except BaseException:
                    backend.state = previous_state
                    manager.watches = previous_watches
                    raise
                session.update(envelope=wrapped, watch_id=watch_id)
                return {"watch_id": watch_id}
            if action == "pair_lookup":
                session = manager.lookup(value["code"])
                return {"fingerprint": session["fingerprint"]}
            if action == "pair_approve":
                session = manager.lookup(value["code"])
                if value.get("fingerprint") != session["fingerprint"]:
                    raise ValueError("Fingerprint mismatch")
                config = {"name": value.get("name", "Watch")[:80], "url": backend.public_url, "remote_url": backend.public_url,
                          "entity": "", "devices": [], "panels": [], "owner_id": backend.ha.owner_id, "platform": "watch_os"}
                watch_id = manager.approve(value["code"], config)
                try:
                    await save(runtime)
                except Exception:
                    manager.watches.pop(watch_id, None)
                    session.pop("envelope", None)
                    session.pop("watch_id", None)
                    raise
                return {"watch_id": watch_id}
            watch_id = value.get("watch_id")
            watch = manager.watches.get(watch_id)
            if watch is None:
                raise HTTPException(404, "Watch unavailable")
            if action in ("operation_submit", "operation_status", "operation_cancel"):
                return await backend.operation(watch_id, watch, {**value, "action": action}, int(time.time() * 1000))
            if action == "configuration":
                return {"revision": watch["revision"], "devices": watch["devices"], "panels": watch.get("panels", [])}
            if action == "configure":
                if value.get("revision") != watch["revision"]:
                    raise HTTPException(409, "Refresh configuration first")
                entity_ids = value.get("entities", [])
                if entity_ids:
                    devices(entity_ids)
                panels = [validate_panel(panel) for panel in value.get("panels", [])]
                if isinstance(backend.ha, Providers):
                    backend.ha.validate_panels(panels)
                if len(entity_ids) + len(panels) > 16 or len({p["id"] for p in panels}) != len(panels):
                    raise ValueError("Invalid panel count or duplicate ID")
                approved = set(entity_ids)
                approved.update(v for p in panels for k, v in p.items() if k.endswith("_entity") and v)
                retained = {d['entity'] for d in watch.get('devices', [])}
                retained.update(v for p in watch.get('panels', []) for k, v in p.items() if k.endswith('_entity') and v)
                if not isinstance(backend.ha, Providers) or backend.ha.ha.ready:
                    retained = set()
                catalog = backend.ha._states
                if not backend.ha.ready or any(entity not in catalog and entity not in retained for entity in approved):
                    raise ValueError("HA entity unavailable")
                if any(p["type"] == "work_morning" and p['battery_entity'] in catalog and catalog[p["battery_entity"]].attributes.get("unit_of_measurement") != "%" for p in panels):
                    raise ValueError("Select a percentage battery sensor")
                previous = copy.deepcopy(watch)
                watch.update(devices=[{"entity": entity, "title": str(catalog[entity].attributes.get("friendly_name", entity) if entity in catalog else entity)[:80]} for entity in entity_ids],
                             panels=panels, entity="", revision=watch["revision"] + 1)
                watch.pop("active_panel", None)
                try:
                    await save(runtime)
                except Exception:
                    watch.clear()
                    watch.update(previous)
                    raise
                async_dispatcher_send(backend.ha, "updated")
                backend.changed(topics=('configuration',), watch_id=watch_id)
                return {"revision": watch["revision"]}
            if action == "link":
                result = companion.handle(backend.ha, watch, {"action": "companion_grant"})
                await save(runtime)
                backend.delivery_changes.notify()
                return {**result, "watch_id": watch_id}
            if action == "revoke":
                del manager.watches[watch_id]
                try:
                    await save(runtime)
                except Exception:
                    manager.watches[watch_id] = watch
                    raise
                backend.changed(topics=('configuration',), watch_id=watch_id)
                backend.delivery_changes.notify()
                return {"status": "revoked"}
            raise ValueError("Unsupported owner action")

    @app.post("/v1/services/{kind}")
    async def publish(kind: str, request: Request):
        backend = request.app.state.backend
        if kind == "selection":
            raise HTTPException(410, "Tile selection is watch-owned")
        value = await body(request, 524288)
        watch_id = value.get("watch_id")
        capability = "notifications" if kind == "notifications" else "data:flights" if kind == "data" and value.get("type") == "flights" else ""
        service = backend.authorize_service(request, capability, watch_id)
        identity = value.get("event_id")
        if not isinstance(identity, str) or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", identity):
            raise ValueError("Invalid event ID")
        ttl = value.get("ttl_seconds", 300)
        if type(ttl) is not int or not 1 <= ttl <= 43200:
            raise ValueError("Invalid expiry")
        async with backend.runtime["lock"]:
            watch = backend.runtime["manager"].watches.get(watch_id)
            if watch is None:
                raise HTTPException(404, "Watch unavailable")
            recipient_hash = digest(watch["secret"])
        key = service + ":" + identity
        payload_hash = digest(json.dumps(value, sort_keys=True, separators=(",", ":")))
        async with backend.delivery_lock:
            old = backend.deliveries.get(key)
            if old:
                if old["payload_hash"] != payload_hash:
                    raise HTTPException(409, "Event ID payload changed")
                # A prior write failure must never turn an in-memory duplicate into
                # an acknowledgment of ownership that was not committed.
                await backend.persist_acceptance()
                return {"id": old["id"], "status": old["status"]}
            if len(backend.deliveries) >= 4096:
                raise HTTPException(503, "Delivery queue full")
            job = {"id": str(uuid.uuid4()), "service": service, "service_hash": backend.config["services"][service]["credential_hash"],
                   "watch_id": watch_id, "recipient_hash": recipient_hash, "payload_hash": payload_hash,
                   "expires": time.time() + ttl, "accepted_ms": int(time.time() * 1000), "status": "pending"}
            if kind == "notifications":
                destination = value.get("destination", "phone")
                if destination not in ("phone", "watch"):
                    raise ValueError("Invalid destination")
                job.update(title=notification_text(value.get("title", "BeanKit"), 200), message=notification_text(value.get("message"), 1500), destination=destination)
            elif kind == "data" and value.get("type") == "flights" and value.get("version") == 1:
                payload = flight_data(value.get("payload"))
                async with backend.admin_lock:
                    data = backend.state.setdefault("data", {}).setdefault(watch_id, {})
                    # Monotonic producer revisions prevent delayed updates reverting the tile.
                    revision = value.get("revision")
                    current_data = data.get("flights", {})
                    if type(revision) is not int or revision < 1 or revision <= current_data.get("revision", 0):
                        raise HTTPException(409, "Stale data revision")
                    data["flights"] = {"payload": payload, "expires": job["expires"], "revision": revision,
                                       "generation": max(current_data.get("generation", 0) + 1, job["accepted_ms"])}
                job["status"] = "stored"
                # The dirty flight category commits with the producer data so
                # a crash before APNs dispatch cannot lose this invalidation.
                watch.setdefault('refresh_versions', {})['flights'] = max(
                    watch.get('refresh_versions', {}).get('flights', 0) + 1, int(time.time() * 1000))
            else:
                raise ValueError("Unsupported delivery type")
            backend.deliveries[key] = job
            await backend.persist_acceptance()
        if job["status"] == "stored":
            backend.runtime["push"].queue(watch_id, "flights")
            backend.changed(topics=('flights', 'car_automations'), watch_id=watch_id)
        return JSONResponse({"id": job["id"], "status": job["status"]}, status_code=202)

    return app


def configured_app():
    config = json.loads(Path(os.environ["BEANKIT_CONFIG_FILE"]).read_text())
    return create_app(config)
