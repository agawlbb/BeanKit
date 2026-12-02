"""Exercise the migrated worker, using the existing synthetic vehicle fixtures."""
import asyncio
import copy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from server.beankit.domain import vehicle_operations as worker
from .test_vehicle_operations import setup as legacy_setup, complete, PANEL, DRIVING


def setup(monkeypatch, panel=PANEL, command="start_exercise", asleep=False):
    values = legacy_setup(monkeypatch, panel, command, asleep)
    hass, watch, wid, states, clock, body = values
    hass.ready = True
    monkeypatch.setattr(worker, "now_ms", lambda: clock[0])
    return values


@pytest.mark.asyncio
@pytest.mark.parametrize("command", ["start_exercise", "stop_exercise"])
@pytest.mark.parametrize("status", ["complete", "failed", "unconfirmed"])
async def test_exercise_outcomes_use_watch_route_without_ha_notifications(monkeypatch, command, status):
    hass, watch, wid, states, clock, body = setup(monkeypatch, command=command)
    rt = hass.data["fan_control"]
    worker.handle(hass, rt, wid, watch, body)
    op = rt["vehicle_operations"][(wid, body["operation_id"])]
    op["task"].cancel()
    await asyncio.gather(op["task"], return_exceptions=True)
    monkeypatch.setattr(worker, "valid", AsyncMock(return_value=True))
    outcome = Mock()
    monkeypatch.setattr(worker, "queue_outcome", outcome)
    await worker.finish(hass, rt, op, status, "synthetic outcome")
    assert op["status"] == status
    outcome.assert_called_once_with(hass, rt, op)
    hass.services.async_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_superseding_exercise_does_not_dismiss_ha_notifications(monkeypatch):
    hass, watch, wid, states, clock, body = setup(monkeypatch)
    rt = hass.data["fan_control"]
    worker.handle(hass, rt, wid, watch, body)
    newer = {**body, "operation_id": "12345678-1234-1234-1234-123456789abd",
             "issued_at_ms": body["issued_at_ms"] + 1, "command": "stop_exercise"}
    worker.handle(hass, rt, wid, watch, newer)
    tasks = [op["task"] for op in rt["vehicle_operations"].values()]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    assert rt["vehicle_operations"][(wid, body["operation_id"])]["status"] == "cancelled"
    hass.services.async_call.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("action,panel", [("honk", DRIVING), ("trunk_open", DRIVING), ("garage_open", DRIVING), ("activate", None)])
async def test_ambiguous_one_shot_never_replays_after_restart(monkeypatch, action, panel):
    if action == "honk":
        panel = {**panel, "horn_entity": "button.example_horn"}
    hass, watch, wid, states, clock, body = setup(monkeypatch, panel or DRIVING, action)
    if action == "activate":
        watch["devices"] = [{"entity": "script.example", "title": "Script"}]
        states["script.example"] = SimpleNamespace(state="off", attributes={})
        body = {**body, "entity": "script.example"}
    rt = hass.data["fan_control"]
    store = rt["operation_store"] = SimpleNamespace(async_save=AsyncMock())
    hass.services.async_call.side_effect = RuntimeError("synthetic lost response")
    worker.handle(hass, rt, wid, watch, body)
    op = rt["vehicle_operations"][(wid, body["operation_id"])]
    await worker.persist(rt)
    op["gate"].set()
    await complete(hass, wid, body)
    assert op["status"] == "unconfirmed"
    assert hass.services.async_call.await_count == 1
    saved = copy.deepcopy(store.async_save.await_args.args[0])
    saved["operations"][0]["status"] = "delivering"
    clock[0] = body["issued_at_ms"] + 5000
    rt["vehicle_operations"], rt["vehicle_latest"] = {}, {}
    await worker.restore(hass, rt, saved)
    await complete(hass, wid, body)
    assert hass.services.async_call.await_count == 1


@pytest.mark.asyncio
async def test_retryable_stop_recovers_without_selecting_driving(monkeypatch):
    hass, watch, wid, states, clock, body = setup(monkeypatch, command="stop_exercise")
    states[PANEL["lock_entity"]].state = "locked"
    rt = hass.data["fan_control"]
    matching = {**DRIVING, **{key: PANEL[key] for key in ("climate_entity", "wake_entity", "awake_entity")}}
    watch["panels"].append(matching)
    attempts = []
    async def dispatch(domain, name, data, **kwargs):
        attempts.append(name)
        if len(attempts) == 1:
            raise RuntimeError("temporary provider delay")
        if name == "unlock":
            states[PANEL["lock_entity"]].state = "unlocked"
        if name == "turn_on":
            states[PANEL["climate_entity"]].state = "cool"
    hass.services.async_call.side_effect = dispatch
    worker.handle(hass, rt, wid, watch, body)
    op = await complete(hass, wid, body)
    assert op["status"] == "complete"
    assert "set_temperature" in attempts
    assert watch.get("active_panel", "") != matching["id"]
    watch["active_panel"] = PANEL["id"]
    worker.handle(hass, rt, wid, watch, {"action": "operation_status", "operation_id": op["id"]})
    assert watch["active_panel"] == PANEL["id"]


@pytest.mark.asyncio
async def test_superseded_speed_preserves_latest_quiet_window(monkeypatch):
    hass, watch, wid, states, clock, body = setup(monkeypatch)
    states["fan.example"] = SimpleNamespace(state="on", attributes={"percentage": 16})
    first = {**body, "entity": "fan.example", "command": "speed2", "not_before_ms": clock[0] + 1000}
    rt = hass.data["fan_control"]
    worker.handle(hass, rt, wid, watch, first)
    clock[0] += 1
    latest = {**first, "operation_id": "12345678-1234-1234-1234-123456789abd", "command": "speed3", "issued_at_ms": clock[0], "not_before_ms": clock[0]+1000}
    worker.handle(hass, rt, wid, watch, latest)
    async def dispatch(domain, name, data, **kwargs):
        states["fan.example"].attributes["percentage"] = data["percentage"]
    hass.services.async_call.side_effect = dispatch
    await complete(hass, wid, latest)
    await asyncio.gather(*(op["task"] for op in rt["vehicle_operations"].values()), return_exceptions=True)
    assert hass.services.async_call.await_count == 1
    assert hass.services.async_call.await_args.args[2]["percentage"] == 50


@pytest.mark.asyncio
async def test_late_grace_evidence_confirms_without_new_dispatch(monkeypatch):
    hass, watch, wid, states, clock, body = setup(monkeypatch)
    sleep = worker.asyncio.sleep
    async def observe(seconds):
        await sleep(seconds)
        if clock[0] >= body["issued_at_ms"] + 185000:
            states[PANEL["lock_entity"]].state = "locked"
    monkeypatch.setattr(worker.asyncio, "sleep", observe)
    calls = []
    async def dispatch(domain, name, data, **kwargs):
        if domain != "persistent_notification":
            calls.append(clock[0])
    hass.services.async_call.side_effect = dispatch
    worker.handle(hass, hass.data["fan_control"], wid, watch, body)
    assert (await complete(hass, wid, body))["status"] == "complete"
    assert all(at < body["issued_at_ms"] + 180000 for at in calls)
