import XCTest
@testable import BeanKitCore

final class MessageInboxTests: XCTestCase {
    let now: Int64 = 100_000_000
    func item(_ id: String, at: Int64) -> AppMessage { AppMessage(id: id, title: "Delay", message: "Full notification text", atMS: at) }
    func testBulkReadPreservesEarlierTimesAndReadsLaterArrivals() throws {
        var inbox = MessageInbox()
        inbox.receive(item("old", at: now - 2000), now: now)
        inbox.markRead("old", at: now - 1000, now: now)
        inbox.receive(item("new", at: now), now: now)
        inbox.markAllRead(at: now)
        XCTAssertEqual(inbox.unreadCount, 0)
        XCTAssertEqual(inbox.readAt["old"], now - 1000)
        XCTAssertEqual(inbox.readAt["new"], now)
        inbox.receive(item("later", at: now + 1000), now: now + 1000)
        inbox.markAllRead(at: now + 1000)
        XCTAssertEqual(inbox.readAt["new"], now)
        XCTAssertEqual(inbox.readAt["later"], now + 1000)
        let restored = try JSONDecoder().decode(MessageInbox.self, from: JSONEncoder().encode(inbox))
        XCTAssertEqual(restored, inbox)
        XCTAssertEqual(inbox.expire(now: now + MessageInbox.lifetimeMS), ["new", "old"])
        XCTAssertFalse(inbox.receive(item("old", at: now), now: now + MessageInbox.lifetimeMS))
        var empty = MessageInbox(); empty.markAllRead(at: now); XCTAssertTrue(empty.readAt.isEmpty)
    }

    func testReceivedMessagesSurviveLocalStorageAndDuplicates() throws {
        var inbox = MessageInbox()
        XCTAssertTrue(inbox.receive(item("one", at: now - 1000), now: now))
        XCTAssertTrue(inbox.receive(item("two", at: now), now: now))
        XCTAssertTrue(inbox.receive(item("one", at: now), now: now))
        XCTAssertEqual(inbox.messages.map(\.id), ["two", "one"])
        XCTAssertEqual(inbox.messages.last?.at_ms, now - 1000)
        let saved = try JSONDecoder().decode([AppMessage].self, from: JSONEncoder().encode(inbox.messages))
        XCTAssertEqual(MessageInbox(messages: saved).messages, inbox.messages)
    }
    func testDismissalRemovesContentAndRejectsLateBannerImportAfterReopening() {
        var inbox = MessageInbox()
        inbox.receive(item("one", at: now), now: now)
        inbox.dismiss("one", now: now)
        XCTAssertTrue(inbox.messages.isEmpty)
        var reopened = MessageInbox(messages: inbox.messages, dismissed: inbox.dismissed)
        XCTAssertFalse(reopened.receive(item("one", at: now), now: now + 1000))
        XCTAssertTrue(reopened.receive(item("two", at: now + 1000), now: now + 1000))
    }
    func testUnreadSurvivesAndReadExpiresExactlyOneHourAfterFirstRead() {
        var inbox = MessageInbox()
        let original = item("one", at: now)
        inbox.receive(original, now: now)
        let readTime = now + 3 * 24 * MessageInbox.lifetimeMS
        XCTAssertTrue(inbox.expire(now: readTime).isEmpty)
        XCTAssertEqual(inbox.unreadCount, 1)
        inbox.markRead("one", at: readTime, now: readTime)
        XCTAssertEqual(inbox.unreadCount, 0)
        inbox.markRead("one", at: readTime + 1000, now: readTime + 1000)
        XCTAssertTrue(inbox.expire(now: readTime + MessageInbox.lifetimeMS - 1).isEmpty)
        XCTAssertEqual(inbox.expire(now: readTime + MessageInbox.lifetimeMS), ["one"])
        XCTAssertFalse(inbox.receive(original, now: readTime + MessageInbox.lifetimeMS + 1))
        XCTAssertTrue(inbox.messages.isEmpty)
    }
    func testDeletionMarkersSurviveAndFutureClockCannotExtendRetention() {
        var inbox = MessageInbox()
        inbox.receive(item("one", at: now + 100_000), now: now)
        XCTAssertEqual(inbox.messages.first?.at_ms, now)
        inbox.dismiss("one", now: now)
        inbox.expire(now: now + MessageInbox.lifetimeMS)
        XCTAssertFalse(inbox.dismissed.isEmpty)
        XCTAssertFalse(inbox.receive(item("one", at: now), now: now + MessageInbox.lifetimeMS * 100))
    }
    func testNotificationCenterImportPreservesOriginalAge() {
        var inbox = MessageInbox()
        let old = item("old", at: now - MessageInbox.lifetimeMS - 1)
        XCTAssertTrue(inbox.receive(old, now: now))
        XCTAssertTrue(inbox.receive(item("recent", at: now - 6000), now: now))
        XCTAssertEqual(inbox.messages.first?.at_ms, now - 6000)
    }
    func testReadBeforeImportAndDelayedWatchReceiptUseOriginalReadTime() throws {
        var inbox = MessageInbox()
        inbox.markRead("one", at: now - 2000, now: now)
        XCTAssertTrue(inbox.receive(item("one", at: now - 10000), now: now))
        XCTAssertEqual(inbox.unreadCount, 0)
        inbox.markRead("one", at: now - 5000, now: now)
        inbox.markRead("one", at: now + 10000, now: now)
        XCTAssertEqual(inbox.readAt["one"], now - 5000)
        let restored = try JSONDecoder().decode(MessageInbox.self, from: JSONEncoder().encode(inbox))
        XCTAssertEqual(restored, inbox)
        inbox.markRead("late", at: now - MessageInbox.lifetimeMS, now: now)
        XCTAssertFalse(inbox.receive(item("late", at: now - 10000000), now: now))
        XCTAssertFalse(inbox.isUnread("late"))
    }
    func testReadReceiptRequiresExactPairingAndValidIdentifier() {
        XCTAssertTrue(MessageReadReceipt(watchID: "watch-a", id: "one", readAtMS: now).matches(watchID: "watch-a"))
        XCTAssertFalse(MessageReadReceipt(watchID: "watch-a", id: "one", readAtMS: now).matches(watchID: "watch-b"))
        XCTAssertFalse(MessageReadReceipt(watchID: "watch-a", id: "", readAtMS: now).matches(watchID: "watch-a"))
    }
}
