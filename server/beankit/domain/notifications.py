"""Notification content bounds shared by authenticated service publishers."""


def notification_text(value, limit):
    if (not isinstance(value, str) or not value.strip() or len(value.encode("utf-8")) > limit
            or any(ord(c) < 32 and c not in "\n\t" for c in value)):
        raise ValueError("Invalid notification text")
    return value
