from server.beankit.domain.notifications import message_aps


def test_phone_messages_enable_background_badge_extension_and_mark_read():
    aps = message_aps("Message", "Body", phone=True)
    assert aps == {
        "alert": {"title": "Message", "body": "Body"},
        "sound": "default",
        "category": "BEANKIT_MESSAGE",
        "mutable-content": 1,
    }
    # Counts belong to the phone inbox, not attempted APNs deliveries.
    assert "badge" not in aps


def test_direct_watch_messages_have_actions_without_an_ios_extension():
    aps = message_aps("Message", "Body", phone=False)
    assert aps["category"] == "BEANKIT_MESSAGE"
    assert "mutable-content" not in aps
    assert "badge" not in aps
