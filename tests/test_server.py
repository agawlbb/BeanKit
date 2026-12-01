"""Standalone service acceptance, recovery, permissions, and notification boundaries."""
import asyncio
import copy
from datetime import datetime, timezone, timedelta
import secrets
from types import SimpleNamespace
from unittest.mock import AsyncMock
import uuid

import httpx
import pytest
import pytest_asyncio

from server.beankit.app import create_app, digest
from server.beankit.ha import HA, State, HomeAssistantError
from server.beankit.domain import vehicle_operations as operations
from server.beankit.domain.protocol import open_request
from .test_protocol import packet


class FakeHA(HA):
    def __init__(self, directory):
        super().__init__("http://ha.test", "synthetic", directory)
        self.ready = True
        self._states = {"fan.example": State("off", {"friendly_name": "Fan", "percentage": 0}, datetime.now(timezone.utc))}
        self.services.async_call = AsyncMock()

    async def start(self):
        pass

    async def close(self):
        pass


@pytest_asyncio.fixture
async def service(tmp_path):
    ha = FakeHA(tmp_path)
    config = {"public_url": "https://beankit.test", "private_dir": str(tmp_path),
              "setup_credential_hash": digest("setup-synthetic"), "services": {
                  "flightsync": {"credential_hash": digest("service-synthetic"), "capabilities": ["data:flights", "notifications"], "watch_ids": ["a"*32]}}}
    app = create_app(config, ha)
    async with app.router.lifespan_context(app):
        backend = app.state.backend
        backend.runtime["manager"].watches["a"*32] = {
            "name": "Watch", "owner_id": "owner", "secret": "b"*64, "platform": "watch_os", "revision": 1,
            "url": config["public_url"], "remote_url": config["public_url"], "entity": "fan.example",
            "devices": [{"entity": "fan.example", "title": "Fan"}], "panels": [],
            "companion": {"secret": "c"*64}}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://beankit.test") as client:
            result = await client.post("/v1/owner/setup", json={"credential": "setup-synthetic"})
            assert result.status_code == 200
            owner = {"Authorization": "Bearer " + result.json()["token"]}
            yield backend, client, owner


def command(**changes):
    return {"action": "operation_submit", "operation_id": str(uuid.uuid4()), "issued_at_ms": operations.now_ms(),
            "entity": "fan.example", "command": "turn_on", **changes}


async def submit(client, value, companion=False):
    request = packet("a"*32, "c"*64 if companion else "b"*64, value)
    if companion:
        request["credential"] = "companion"
    return await client.post("/v1/watch/request", json=request)


@pytest.mark.asyncio
async def test_setup_single_use_and_owner_scope(service):
    backend, client, owner = service
    assert (await client.post("/v1/owner/setup", json={"credential": "setup-synthetic"})).status_code == 403
    assert (await client.post("/v1/owner/watches", json={})).status_code == 401
    assert (await client.post("/v1/owner/watches", json={}, headers=owner)).json()["watches"][0]["name"] == "Watch"
    assert (await client.post("/v1/watch/request", content=b"{}", headers={"Content-Type": "text/plain"})).status_code == 415
    assert (await client.post("/v1/watch/request", json={"oversized": "x"*25000})).status_code == 413


@pytest.mark.asyncio
async def test_acceptance_persisted_before_dispatch_and_duplicate_id(service):
    backend, client, _ = service
    value = command()
    async def dispatch(*args, **kwargs):
        saved = await backend.runtime["operation_store"].async_load()
        assert saved["operations"][0]["id"] == value["operation_id"]
    backend.ha.services.async_call.side_effect = dispatch
    assert (await submit(client, value)).status_code == 200
    assert (await submit(client, value)).status_code == 200
    assert (await submit(client, {**value, "command": "turn_off"})).status_code == 403
    assert len(backend.runtime["vehicle_operations"]) == 1
    saved = await backend.runtime["operation_store"].async_load()
    assert saved["operations"][0]["timing"]["accepted_ms"] >= saved["operations"][0]["timing"]["received_ms"]


@pytest.mark.asyncio
async def test_unavailable_ha_does_not_block_durable_acceptance(service):
    backend, client, _ = service
    backend.ha.ready = False
    assert (await submit(client, command())).status_code == 200
    backend.ha.services.async_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_storage_never_dispatches(service, monkeypatch):
    backend, client, _ = service
    monkeypatch.setattr(backend.runtime["operation_store"], "async_save", AsyncMock(side_effect=OSError("synthetic disk error")))
    with pytest.raises(OSError):
        await submit(client, command())
    await asyncio.sleep(0)
    backend.ha.services.async_call.assert_not_awaited()
    monkeypatch.undo()


@pytest.mark.asyncio
async def test_cancel_before_submit_and_recovery(service):
    backend, client, _ = service
    value = command()
    await submit(client, {"action": "operation_cancel", "operation_id": value["operation_id"]})
    saved = await backend.runtime["operation_store"].async_load()
    backend.runtime["operation_cancellations"] = {}
    await operations.restore(backend.ha, backend.runtime, saved)
    await submit(client, value)
    assert not backend.runtime["vehicle_operations"]
    backend.ha.services.async_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_phone_observation_key_cannot_submit_commands(service):
    _, client, _ = service
    assert (await submit(client, command(), companion=True)).status_code == 403
    assert (await submit(client, {"action": "flight_snapshot"}, companion=True)).status_code == 200


@pytest.mark.asyncio
async def test_configuration_revision_and_target_revocation(service):
    backend, client, owner = service
    update = {"watch_id": "a"*32, "revision": 1, "entities": ["fan.example"], "panels": [], "active": "fan.example"}
    assert (await client.post("/v1/owner/configure", json=update, headers=owner)).status_code == 200
    assert (await client.post("/v1/owner/configure", json=update, headers=owner)).status_code == 409
    await submit(client, command())
    op = next(iter(backend.runtime["vehicle_operations"].values()))
    assert (await client.post("/v1/owner/revoke", json={"watch_id": "a"*32}, headers=owner)).status_code == 200
    assert not await operations.valid(backend.ha, backend.runtime, op)
    assert (await submit(client, {"action": "config"})).status_code == 403


@pytest.mark.asyncio
async def test_freshness_and_disconnected_cache_cannot_confirm(service):
    backend, _, _ = service
    op = {"panel": {"type": "device", "entity": "fan.example"}, "command": "turn_on"}
    backend.ha._states["fan.example"] = State("on", {}, datetime.now(timezone.utc) - timedelta(minutes=5))
    assert not operations.matches(backend.ha, op)
    backend.ha._states["fan.example"].last_updated = datetime.now(timezone.utc)
    assert operations.matches(backend.ha, op)
    backend.ha.ready = False
    assert not operations.matches(backend.ha, op)


@pytest.mark.asyncio
async def test_flight_publish_idempotency_scope_and_expiry(service):
    backend, client, _ = service
    value = {"event_id": "flights:1", "watch_id": "a"*32, "type": "flights", "version": 1, "revision": 1,
             "payload": {"version": 1, "available": False, "flights": []}}
    headers = {"Authorization": "Bearer service-synthetic"}
    assert (await client.post("/v1/services/data", json=value)).status_code == 401
    assert (await client.post("/v1/services/data", json={**value, "watch_id": "d"*32}, headers=headers)).status_code == 403
    first = await client.post("/v1/services/data", json=value, headers=headers)
    assert first.status_code == 202
    assert (await client.post("/v1/services/data", json=value, headers=headers)).json()["id"] == first.json()["id"]
    assert (await client.post("/v1/services/data", json={**value, "revision": 2}, headers=headers)).status_code == 409
    assert (await client.post("/v1/services/data", json={**value, "event_id": "flights:0"}, headers=headers)).status_code == 409
    backend.state["data"]["a"*32]["flights"]["expires"] = 0
    assert backend.flight_snapshot("a"*32)["available"] is False
    assert backend.flight_snapshot("a"*32)["beankit_configured"] is True


@pytest.mark.asyncio
async def test_notification_saved_and_watch_route_is_separate(service):
    backend, client, _ = service
    value = {"event_id": "alert:1", "watch_id": "a"*32, "destination": "watch", "message": "Synthetic failure"}
    result = await client.post("/v1/services/notifications", json=value, headers={"Authorization": "Bearer service-synthetic"})
    assert result.status_code == 202
    saved = await backend.db.store("deliveries").async_load()
    assert saved["flightsync:alert:1"]["destination"] == "watch"
    assert saved["flightsync:alert:1"]["status"] == "pending"
    assert (await submit(client, {"action": "push_register", "purpose": "command_outcomes", "device_token": "e"*64, "environment": "sandbox"})).status_code == 200
    assert (await submit(client, {"action": "companion_push_register", "device_token": "f"*64, "environment": "sandbox"}, companion=True)).status_code == 200
    watch = backend.runtime["manager"].watches["a"*32]
    assert watch["command_push_registration"]["device_token"] == "e"*64
    assert watch["push_registration"]["device_token"] == "f"*64


@pytest.mark.asyncio
async def test_websocket_failure_clears_pending_without_retry(tmp_path):
    ha = HA("https://ha.test", "synthetic", tmp_path)
    ha.ws = SimpleNamespace(closed=False, send_json=AsyncMock(side_effect=OSError("lost")))
    with pytest.raises(HomeAssistantError):
        await ha.request("get_states")
    assert not ha.pending
    ha.ws.send_json.assert_awaited_once()
