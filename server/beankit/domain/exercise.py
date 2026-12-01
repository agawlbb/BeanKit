"""Pure Exercise-mode command preparation; no service calls or configured targets.

The authenticated panel dispatcher must validate readiness before executing a plan.
Watch-local Spotify launch and the still-unresolved pause target are not HA commands.
"""
from dataclasses import dataclass
import math
import re
from .panel_color import add_color


@dataclass(frozen=True)
class ExerciseTargets:
    lock_entity: str
    climate_entity: str
    wake_entity: str
    awake_entity: str

    def __post_init__(self):
        for value, domain in ((self.lock_entity, "lock"), (self.climate_entity, "climate"),
                              (self.wake_entity, "button"), (self.awake_entity, "binary_sensor")):
            if not isinstance(value, str) or len(value) > 160 or not re.fullmatch(domain + r"\.[a-z0-9_]+", value):
                raise ValueError("Invalid Exercise entity role")

    def __repr__(self):
        return "ExerciseTargets[redacted]"


def target_temperature(unit, minimum, maximum):
    """63 F in HA's exposed climate units; reject unknown units or invalid limits.

    Never silently clamp or round to a different requested temperature. Device
    precision must be inspected by the eventual dispatcher and reported honestly.
    """
    if unit == "°F":
        target = 63.0
    elif unit == "°C":
        target = (63.0 - 32.0) * 5.0 / 9.0
    else:
        raise ValueError("Unsupported climate temperature unit")
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
           for value in (minimum, maximum)) or not minimum <= target <= maximum:
        raise ValueError("Exercise temperature outside supported limits")
    return target


def command_plan(targets, action, *, ready, unit=None, minimum=None, maximum=None, climate_on=False):
    """Return only fixed allowlisted actions; never execute or retry a plan.

    Callers must preflight every required capability before sending any action,
    recheck online status, and report per-step results without replaying completed
    steps after cancellation, partial failure, or an ambiguous response.
    """
    if not isinstance(targets, ExerciseTargets) or ready is not True:
        raise ValueError("Exercise vehicle not ready")
    if action == "start_exercise":
        return [("lock", "lock", {"entity_id": targets.lock_entity})]
    if action == "stop_exercise":
        temperature = target_temperature(unit, minimum, maximum)
        plan = [("lock", "unlock", {"entity_id": targets.lock_entity})]
        if not climate_on:
            plan.append(("climate", "turn_on", {"entity_id": targets.climate_entity}))
        plan.append(("climate", "set_temperature", {"entity_id": targets.climate_entity, "temperature": temperature}))
        return plan
    raise ValueError("Unsupported Exercise action")


def validate_exercise(value):
    targets = ExerciseTargets(*(value.get(role) for role in ("lock_entity", "climate_entity", "wake_entity", "awake_entity")))
    result = {"type": "exercise"}
    for key, default in (("id", "exercise"), ("name", "Exercise")):
        text = value.get(key, default)
        if not isinstance(text, str) or not text.strip() or len(text.strip()) > 40:
            raise ValueError("Invalid Exercise label")
        result[key] = text.strip()
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", result["id"]) or result["id"] == "devices":
        raise ValueError("Invalid Exercise ID")
    result.update(vars(targets))
    player, playlist = value.get("spotify_entity", ""), value.get("spotify_playlist", "")
    if player or playlist:
        if not isinstance(player, str) or not re.fullmatch(r"media_player\.[a-z0-9_]+", player):
            raise ValueError("Select a Spotify player")
        from urllib.parse import urlparse
        if not isinstance(playlist, str):
            raise ValueError("Invalid playlist")
        if playlist.startswith("https://open.spotify.com/"):
            playlist = "spotify:" + urlparse(playlist).path.strip("/").replace("/", ":")
        if not re.fullmatch(r"spotify:playlist:[A-Za-z0-9]{22}", playlist):
            raise ValueError("Invalid playlist")
        source = value.get("spotify_source", "")
        if not isinstance(source, str) or len(source) > 160:
            raise ValueError("Invalid Spotify source")
        result.update(spotify_entity=player, spotify_playlist=playlist, spotify_source=source.strip())
    return add_color(result, value)


def climate_unit(hass, attributes):
    return attributes.get("temperature_unit") or getattr(getattr(getattr(hass, "config", None), "units", None), "temperature_unit", None)


def exercise_state(hass, panel, *, relaxed_temperature=True):
    online = hass.states.get(panel["awake_entity"])
    lock = hass.states.get(panel["lock_entity"])
    climate = hass.states.get(panel["climate_entity"])
    ready = (online is not None and online.state == "on" and lock is not None
             and lock.state in ("locked", "unlocked") and climate is not None
             and climate.state in ("off", "heat", "cool", "heat_cool", "auto", "dry", "fan_only"))
    stop = ready
    try:
        if not climate or not (climate.attributes.get("supported_features", 0) & 1):
            raise ValueError("Temperature unsupported")
        if climate.state == "off" and not climate.attributes.get("supported_features", 0) & 256:
            raise ValueError("Climate power unsupported")
        attrs = climate.attributes
        target = target_temperature(climate_unit(hass, attrs), attrs.get("min_temp"), attrs.get("max_temp"))
        step = attrs.get("target_temp_step")
        if not relaxed_temperature and step is not None and (isinstance(step, bool) or not isinstance(step, (int, float))
                or not math.isfinite(step) or step <= 0 or not math.isclose(target / step, round(target / step), abs_tol=1e-6)):
            raise ValueError("Exact temperature unsupported")
    except (ValueError, TypeError):
        stop = False
    return {"vehicle_ready": ready, "start_available": ready, "stop_available": stop,
            "locked": ready and lock.state == "locked", "spotify_pause": "watch_local"}


async def select_driving_after_stop(hass, runtime, panel, key, operation, result):
    """Select only this watch's uniquely matching car after confirmed Stop.

    Caller holds runtime's lock. Location exclusions intentionally do not apply.
    This changes configuration only; it never sends vehicle commands or wakes.
    """
    if result.get("operation_status") != "complete" or not operation or operation.get("driving_selected"):
        return
    if runtime.get("exercise_operations", {}).get(key) is not operation:
        return
    watch = runtime["manager"].watches.get(key[0])
    if watch is None or next((p for p in watch.get("panels", []) if p.get("id") == key[1]), None) != panel:
        return
    roles = ("climate_entity", "wake_entity", "awake_entity")
    matches = [p for p in watch.get("panels", []) if p.get("type") == "driving"
               and all(panel.get(role) and p.get(role) == panel[role] for role in roles)]
    if len(matches) != 1:
        return  # Missing/ambiguous car mapping must never select another vehicle.
    selected = matches[0]["id"]
    if watch.get("active_panel") != selected:
        previous, revision = watch.get("active_panel", ""), watch["revision"]
        watch["active_panel"], watch["revision"] = selected, revision + 1
        try:
            await runtime["store"].async_save({"watches": runtime["manager"].watches,
                                               "nonces": runtime["manager"].nonces,
                                               "push_settings": runtime.get("push_settings", {})})
        except Exception:
            watch["active_panel"], watch["revision"] = previous, revision
            import logging
            logging.getLogger(__name__).warning("Stop confirmed but Driving panel selection could not be saved")
            return
        from ..ha import async_dispatcher_send
        from .const import DOMAIN
        async_dispatcher_send(hass, f"{DOMAIN}_updated")
    operation["driving_selected"] = selected
