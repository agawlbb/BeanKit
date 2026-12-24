"""Portable command domain, executed by BeanKit rather than an HA integration."""

async def save(runtime):
    await runtime["store"].async_save({"watches": runtime["manager"].watches, "nonces": runtime["manager"].nonces, "push_settings": runtime.get("push_settings", {})})

def command(entity, action):
    domain = entity.split(".")[0]
    data = {"entity_id": entity}
    if domain == "fan" and action in ("direction_forward", "direction_reverse"):
        return domain, "set_direction", {**data, "direction": action.removeprefix("direction_")}
    if domain == "fan" and isinstance(action, str) and action in [f"speed{i}" for i in range(1, 7)]:
        return domain, "set_percentage", {**data, "percentage": int(action[5:]) * 100 // 6}
    if domain in ("fan", "light", "switch", "input_boolean") and action in ("turn_on", "turn_off", "toggle"):
        return domain, action, data
    if domain in ("script", "scene") and action == "activate":
        return domain, "turn_on", data
    raise ValueError("Unsupported command")
