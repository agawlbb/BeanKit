"""Notification content bounds shared by authenticated service publishers."""


def message_aps(title, message, *, phone):
    """Message actions are distinct from command outcomes; only iOS has a service extension."""
    aps = {"alert": {"title": title, "body": message}, "sound": "default", "category": "BEANKIT_MESSAGE"}
    if phone:
        aps["mutable-content"] = 1
    return aps


def notification_text(value, limit):
    if (not isinstance(value, str) or not value.strip() or len(value.encode("utf-8")) > limit
            or any(ord(c) < 32 and c not in "\n\t" for c in value)):
        raise ValueError("Invalid notification text")
    return value
