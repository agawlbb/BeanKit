"""Native HA protocol test against a local synthetic WebSocket server."""
import asyncio
from datetime import datetime, timezone

from aiohttp import web
import pytest

from server.beankit.ha import HA, HomeAssistantError


@pytest.mark.asyncio
async def test_handshake_subscription_snapshot_race_reconnect_and_service(tmp_path):
    sockets, calls = [], []
    stamp = datetime.now(timezone.utc).isoformat()
    def state(value):
        return {"entity_id": "fan.test", "state": value, "attributes": {}, "last_updated": stamp}
    async def endpoint(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        sockets.append(ws)
        await ws.send_json({"type": "auth_required"})
        auth = await ws.receive_json()
        assert auth == {"type": "auth", "access_token": "synthetic"}
        await ws.send_json({"type": "auth_ok"})
        async for message in ws:
            packet = message.json()
            kind = packet["type"]
            calls.append(kind)
            result = None
            if kind == "get_states":
                result = [state("off")]
            if kind == "get_config":
                # Arrives after the initial snapshot: this event must not be lost.
                await ws.send_json({"type": "event", "event": {"data": {"entity_id": "fan.test", "new_state": state("on")}}})
                result = {"unit_system": {"temperature": "°F"}}
            if kind == "call_service":
                assert packet["domain"] == "fan"
            await ws.send_json({"id": packet["id"], "type": "result", "success": True, "result": result})
        return ws
    app = web.Application()
    app.router.add_get("/api/websocket", endpoint)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    ha = HA(f"http://127.0.0.1:{port}", "synthetic", tmp_path)
    try:
        await ha.start()
        async with asyncio.timeout(5):
            while not ha.ready:
                await asyncio.sleep(.01)
        assert ha.states.get("fan.test").state == "on"
        assert ha.config.units.temperature_unit == "°F"
        await ha.call_service("fan", "turn_on", {"entity_id": "fan.test"})
        assert calls.count("call_service") == 1
        await sockets[0].close()
        async with asyncio.timeout(5):
            while ha.ready:
                await asyncio.sleep(.01)
        assert ha.states.get("fan.test") is None
        with pytest.raises(HomeAssistantError):
            await ha.call_service("fan", "turn_on", {"entity_id": "fan.test"})
        async with asyncio.timeout(5):
            while not ha.ready or len(sockets) < 2:
                await asyncio.sleep(.01)
        assert calls.count("subscribe_events") == 2
        assert ha.states.get("fan.test").state == "on"
        assert calls.count("call_service") == 1
    finally:
        await ha.close()
        await runner.cleanup()
