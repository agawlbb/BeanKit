"""A persistent native HA WebSocket client; no Home Assistant Python dependency."""
import asyncio
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit, urlunsplit

import aiohttp


class HomeAssistantError(Exception):
    pass


class ServiceValidationError(HomeAssistantError):
    pass


@dataclass
class Context:
    user_id: str | None = None


@dataclass
class State:
    state: str
    attributes: dict
    last_updated: datetime
    last_reported: datetime | None = None

    @classmethod
    def parse(cls, raw):
        return cls(raw["state"], raw.get("attributes", {}),
                   datetime.fromisoformat(raw["last_updated"]),
                   datetime.fromisoformat(raw["last_reported"]) if raw.get("last_reported") else None)


def async_dispatcher_send(hass, signal):
    changed = hass.data.get("fan_control", {}).get("changed")
    if changed:
        changed()
    push = hass.data.get("fan_control", {}).get("push")
    if push:
        push.updated()


class HA:
    def __init__(self, url, token, private_dir, owner_id="owner"):
        parts = urlsplit(url)
        if parts.scheme not in ("https", "http") or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("Invalid HA URL")
        self.url = urlunsplit(("wss" if parts.scheme == "https" else "ws", parts.netloc,
                              parts.path.rstrip("/") + "/api/websocket", "", ""))
        self.token, self.owner_id = token, owner_id
        self.data, self._states, self.pending = {}, {}, {}
        self.ready, self.closed, self.ws, self.sequence = False, False, None, 0
        self.states = SimpleNamespace(get=lambda entity: self._states.get(entity) if self.ready else None)
        self.services = SimpleNamespace(async_call=self.call_service)
        self.auth = SimpleNamespace(async_get_user=self.owner)
        self.config = SimpleNamespace(path=lambda name: str(Path(private_dir) / name),
                                      units=SimpleNamespace(temperature_unit="°C"))
        self.task = None
        self.refresh_lock = asyncio.Lock()
        self.last_refresh = 0
        self.event_sequence, self.entity_events = 0, {}

    async def owner(self, identity):
        return SimpleNamespace(id=identity, is_active=True, is_admin=True) if identity == self.owner_id else None

    async def async_add_executor_job(self, function, *args):
        return await asyncio.to_thread(function, *args)

    def async_create_task(self, coroutine, name=None):
        return asyncio.create_task(coroutine, name=name)

    async_create_background_task = async_create_task

    async def start(self):
        self.task = asyncio.create_task(self.reconnect())

    async def close(self):
        self.closed = True
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def request(self, kind, **fields):
        ws = self.ws
        if ws is None or ws.closed:
            raise HomeAssistantError("HA disconnected")
        self.sequence += 1
        identity = self.sequence
        future = asyncio.get_running_loop().create_future()
        self.pending[identity] = future
        try:
            await ws.send_json({"id": identity, "type": kind, **fields})
            async with asyncio.timeout(20):
                return await future
        except (TimeoutError, aiohttp.ClientError, OSError) as error:
            raise HomeAssistantError("HA response unavailable") from error
        finally:
            self.pending.pop(identity, None)

    async def call_service(self, domain, service, data, **kwargs):
        if not self.ready:
            raise HomeAssistantError("HA reconnecting")
        fields = {'return_response': True} if kwargs.get('return_response') else {}
        return await self.request("call_service", domain=domain, service=service, service_data=data, **fields)

    async def refresh_active(self, deadline_ms):
        """Bounded reads only while accepted work needs fresh evidence, never a wake."""
        if not self.ready or self.ws is None or time.monotonic() - self.last_refresh < 5:
            return
        try:
            async with asyncio.timeout(max(.01, min(5, deadline_ms / 1000 - time.time()))):
                async with self.refresh_lock:
                    if not self.ready or time.monotonic() - self.last_refresh < 5:
                        return
                    generation = self.event_sequence
                    raw_states = await self.request("get_states")
                    latest = {raw["entity_id"]: State.parse(raw) for raw in raw_states}
                    # Events received during this read take precedence over the snapshot.
                    for entity in set(self._states) | set(latest):
                        if self.entity_events.get(entity, 0) <= generation:
                            if entity in latest:
                                self._states[entity] = latest[entity]
                            else:
                                self._states.pop(entity, None)
                    self.last_refresh = time.monotonic()
        except (HomeAssistantError, TimeoutError):
            pass

    def state_event(self, event):
        data = event.get("data", {})
        entity = data.get("entity_id")
        if not entity:
            return
        self.event_sequence += 1
        self.entity_events[entity] = self.event_sequence
        raw = data.get("new_state")
        if raw:
            self._states[entity] = State.parse(raw)
        else:
            self._states.pop(entity, None)
        changed = self.data.get("fan_control", {}).get("changed")
        if changed and self.ready:
            changed(entity=entity)
        push = self.data.get("fan_control", {}).get("push")
        if push and self.ready:
            push.state_changed(SimpleNamespace(data=data))

    async def read(self, ws, buffer):
        async for message in ws:
            if message.type != aiohttp.WSMsgType.TEXT:
                break
            packet = message.json()
            if packet.get("type") == "result":
                future = self.pending.get(packet.get("id"))
                if future and not future.done():
                    if packet.get("success"):
                        future.set_result(packet.get("result"))
                    else:
                        code = packet.get("error", {}).get("code")
                        error = ServiceValidationError if code in ("invalid_format", "service_not_found", "unauthorized") else HomeAssistantError
                        future.set_exception(error("HA rejected request"))
            elif packet.get("type") == "event":
                event = packet.get("event", {})
                if self.ready:
                    self.state_event(event)
                else:
                    if len(buffer) >= 10000:
                        raise HomeAssistantError("HA synchronization overflow")
                    buffer.append(event)
        raise HomeAssistantError("HA disconnected")

    async def reconnect(self):
        delay = 1
        while not self.closed:
            reader = None
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.ws_connect(self.url, heartbeat=25, timeout=aiohttp.ClientWSTimeout(ws_receive=65),
                                                  max_msg_size=8 * 1024 * 1024) as ws:
                        async with asyncio.timeout(15):
                            if (await ws.receive_json()).get("type") != "auth_required":
                                raise HomeAssistantError("HA handshake rejected")
                            await ws.send_json({"type": "auth", "access_token": self.token})
                            if (await ws.receive_json()).get("type") != "auth_ok":
                                raise HomeAssistantError("HA authentication rejected")
                        self.ws = ws
                        buffer = []
                        reader = asyncio.create_task(self.read(ws, buffer))
                        # A disconnected reader must fail startup requests immediately too.
                        def disconnected(task):
                            for future in list(self.pending.values()):
                                if not future.done():
                                    future.set_exception(HomeAssistantError("HA disconnected"))
                        reader.add_done_callback(disconnected)
                        await self.request("subscribe_events", event_type="state_changed")
                        raw_states = await self.request("get_states")
                        self._states = {raw["entity_id"]: State.parse(raw) for raw in raw_states}
                        config = await self.request("get_config")
                        self.config.units.temperature_unit = config.get("unit_system", {}).get("temperature", "°C")
                        # Include events received while get_config was in flight.
                        for event in buffer:
                            self.state_event(event)
                        self.ready, delay = True, 1
                        self.last_refresh = time.monotonic()
                        async_dispatcher_send(self, "updated")
                        await reader
            except asyncio.CancelledError:
                raise
            except Exception:
                pass  # Never log HA URLs, access tokens, or incoming state bodies.
            finally:
                self.ready, self.ws, self._states = False, None, {}
                async_dispatcher_send(self, "updated")
                self.entity_events.clear()
                if reader:
                    reader.cancel()
                    await asyncio.gather(reader, return_exceptions=True)
                for future in list(self.pending.values()):
                    if not future.done():
                        future.set_exception(HomeAssistantError("HA disconnected"))
            if not self.closed:
                await asyncio.sleep(delay)
                delay = min(30, delay * 2)
