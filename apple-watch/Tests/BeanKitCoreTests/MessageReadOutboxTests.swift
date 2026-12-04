import XCTest
@testable import BeanKitCore

final class MessageReadOutboxTests: XCTestCase {
    func testRestartAndRepeatedReadsPreserveEarliestTimestampUntilExactAcknowledgment() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let first = MessageReadReceipt(watchID: "watch", id: "message", readAtMS: 1000)
        let later = MessageReadReceipt(watchID: "watch", id: "message", readAtMS: 2000)
        try MessageReadOutbox(root: root).enqueue(first)
        let reopened = MessageReadOutbox(root: root)
        try reopened.enqueue(later)
        XCTAssertEqual(try reopened.pending(watchID: "watch"), [first])
        try reopened.acknowledge(later)
        XCTAssertEqual(try reopened.pending(watchID: "watch"), [first])
        try reopened.acknowledge(first)
        XCTAssertTrue(try MessageReadOutbox(root: root).pending(watchID: "watch").isEmpty)
    }
    func testPairingResetDropsReceiptsButCorruptJournalFailsClosed() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let outbox = MessageReadOutbox(root: root)
        try outbox.enqueue(MessageReadReceipt(watchID: "old", id: "message", readAtMS: 1000))
        XCTAssertTrue(try outbox.pending(watchID: "new").isEmpty)
        let file = root.appendingPathComponent("read-receipts.json")
        try Data("broken".utf8).write(to: file)
        XCTAssertThrowsError(try outbox.pending(watchID: "new"))
        XCTAssertThrowsError(try outbox.enqueue(MessageReadReceipt(watchID: "new", id: "two", readAtMS: 2000)))
        XCTAssertEqual(try String(contentsOf: file), "broken")
    }
}
