"""Synthetic direction commands exercise the shared durable worker, never live HA."""
import asyncio
import copy
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from server.beankit.domain import command, companion, panels, vehicle_operations as worker
from .test_server_operations import setup, complete


def fan(monkeypatch, panel, direction="reverse"):
    hass, watch, wid, states, clock, body = setup(monkeypatch)
    states["fan.example"] = SimpleNamespace(state="on", attributes={"direction": "forward", "percentage": 50})
    body.update(action="operation_submit", command="direction_" + direction)
    if panel:
        config = {"id": "fan", "type": "fan", "fan_entity": "fan.example", "title": "Fan"}
        watch["panels"] = [config]
        body.update(panel_id="fan", panel_config=copy.deepcopy(config))
    else:
        body["entity"] = "fan.example"
    return hass, watch, wid, states, clock, body


@pytest.mark.asyncio
@pytest.mark.parametrize("panel", [False, True])
@pytest.mark.parametrize("direction", ["forward", "reverse"])
async def test_direction_persist_retry_duplicate_and_confirmation(monkeypatch, panel, direction):
    hass, watch, wid, states, clock, body = fan(monkeypatch, panel, direction)
    state = states["fan.example"]
    state.attributes["direction"] = "forward" if direction == "reverse" else "reverse"
    rt = hass.data["fan_control"]
    store = rt["operation_store"] = SimpleNamespace(async_save=AsyncMock())
    calls = []

    async def dispatch(domain, name, data, **kwargs):
        assert not rt["lock"].locked()
        assert store.async_save.await_count > 0
        assert (domain, name, data) == ("fan", "set_direction", {"entity_id": "fan.example", "direction": direction})
        calls.append(name)
        if len(calls) == 1:
            raise RuntimeError("temporary lost service response")
        state.attributes["direction"] = direction

    hass.services.async_call.side_effect = dispatch
    receipt = worker.handle(hass, rt, wid, watch, body)
    op = rt["vehicle_operations"][(wid, body["operation_id"])]
    assert receipt["operation_status"] == "pending"
    await asyncio.sleep(0)
    hass.services.async_call.assert_not_awaited()
    await worker.persist(rt)
    op["gate"].set()
    assert worker.handle(hass, rt, wid, watch, body)["operation_id"] == body["operation_id"]
    assert (await complete(hass, wid, body))["status"] == "complete"
    assert calls == ["set_direction", "set_direction"]
    assert state.attributes["percentage"] == 50 and state.state == "on"
    assert worker.handle(hass, rt, wid, watch, body)["operation_status"] == "complete"
    assert len(calls) == 2
    with pytest.raises(ValueError, match="Operation changed"):
        worker.handle(hass, rt, wid, watch, {**body, "command": "direction_" + ("forward" if direction == "reverse" else "reverse")})


@pytest.mark.asyncio
@pytest.mark.parametrize("panel", [False, True])
@pytest.mark.parametrize("evidence", ["missing", "mismatch", "stale", "unavailable"])
async def test_direction_never_confirms_without_fresh_matching_evidence(monkeypatch, panel, evidence):
    hass, watch, wid, states, clock, body = fan(monkeypatch, panel)
    state = states["fan.example"]
    if evidence == "missing":
        state.attributes.pop("direction")
    if evidence in ("stale", "unavailable"):
        state.attributes["direction"] = "reverse"
    if evidence == "stale":
        state.last_reported = datetime.fromtimestamp((clock[0] - 121000) / 1000, timezone.utc)
    if evidence == "unavailable":
        state.state = "unavailable"
    rt = hass.data["fan_control"]
    worker.handle(hass, rt, wid, watch, body)
    op = await complete(hass, wid, body)
    assert op["status"] == "unconfirmed"
    assert clock[0] >= body["issued_at_ms"] + 195000


@pytest.mark.asyncio
@pytest.mark.parametrize("panel", [False, True])
async def test_direction_survives_restart_with_original_intent_and_deadline(monkeypatch, panel):
    hass, watch, wid, states, clock, body = fan(monkeypatch, panel)
    rt = hass.data["fan_control"]
    rt["operation_store"] = SimpleNamespace(async_save=AsyncMock())
    worker.handle(hass, rt, wid, watch, body)
    original = rt["vehicle_operations"][(wid, body["operation_id"])]
    await worker.persist(rt)
    saved = copy.deepcopy(rt["operation_store"].async_save.await_args.args[0])
    original["task"].cancel()
    await asyncio.gather(original["task"], return_exceptions=True)
    rt["vehicle_operations"], rt["vehicle_latest"] = {}, {}
    clock[0] += 10000

    async def dispatch(domain, name, data, **kwargs):
        states["fan.example"].attributes["direction"] = data["direction"]

    hass.services.async_call.side_effect = dispatch
    await worker.restore(hass, rt, saved)
    op = await complete(hass, wid, body)
    assert op["status"] == "complete"
    assert op["issued"] == body["issued_at_ms"]
    assert op["one_shot"] is False
    hass.services.async_call.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("stop", ["cancel", "supersede", "revoke", "target", "expired"])
async def test_direction_stopped_work_cannot_dispatch(monkeypatch, stop):
    hass, watch, wid, states, clock, body = fan(monkeypatch, False)
    rt = hass.data["fan_control"]
    worker.handle(hass, rt, wid, watch, body)
    op = rt["vehicle_operations"][(wid, body["operation_id"])]
    if stop == "cancel":
        worker.handle(hass, rt, wid, watch, {"action": "operation_cancel", "operation_id": body["operation_id"]})
    elif stop == "supersede":
        clock[0] += 1
        newer = {**body, "operation_id": "12345678-1234-1234-1234-123456789abd", "issued_at_ms": clock[0], "command": "direction_forward"}
        worker.handle(hass, rt, wid, watch, newer)
        assert (await complete(hass, wid, newer))["status"] == "complete"
    elif stop == "revoke":
        watch["secret"] = "synthetic-revoked-secret"
    elif stop == "target":
        watch["devices"] = []
    else:
        clock[0] += 196000
    await asyncio.gather(op["task"], return_exceptions=True)
    assert op["status"] in ("cancelled", "unconfirmed")
    hass.services.async_call.assert_not_awaited()


def test_direction_snapshots_and_domain_restriction(monkeypatch):
    hass, watch, wid, states, clock, body = fan(monkeypatch, True)
    assert panels.panel_state(hass, watch["panels"][0])["attributes"]["direction"] == "forward"
    snapshot = companion.handle(hass, watch, {"action": "companion_snapshot"})
    assert snapshot["states"]["panel.fan"]["attributes"]["direction"] == "forward"
    assert snapshot["states"]["fan.example"]["attributes"]["direction"] == "forward"
    for entity in ("light.example", "switch.example", "script.example"):
        with pytest.raises(ValueError, match="Unsupported command"):
            command(entity, "direction_reverse")
