import XCTest
@testable import BeanKitCore

final class MessageStoreTests: XCTestCase {
    func testIndependentProcessesMergeInsteadOfOverwritingAndPreserveReadMarkers() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let first = MessageStore(root: root), second = MessageStore(root: root)
        try first.transaction { $0.watchID = "watch-a" }
        DispatchQueue.concurrentPerform(iterations: 40) { index in
            let store = index.isMultiple(of: 2) ? first : second
            // A transaction failing here must fail the test, rather than drop a received message.
            do {
                try store.transaction { state in
                    let id = "message-\(index)"
                    state.inbox.receive(AppMessage(id: id, title: "Title", message: "Body", atMS: 1000), now: 1000)
                    if index.isMultiple(of: 2) { state.inbox.markRead(id, at: 1000, now: 1000) }
                }
            } catch { XCTFail("Shared inbox transaction failed: \(error)") }
        }
        let state = try first.transaction { $0 }
        XCTAssertEqual(state.inbox.messages.count, 40)
        XCTAssertEqual(state.inbox.unreadCount, 20)
        try second.transaction { $0.inbox.expire(now: 1000 + MessageInbox.lifetimeMS) }
        XCTAssertEqual(try first.transaction { $0.inbox.messages.count }, 20)
        XCTAssertEqual(try first.transaction { $0.inbox.dismissed.count }, 20)
    }
    func testCorruptStoreIsNotSilentlyResetAndPairingResetDropsOldMessages() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let store = MessageStore(root: root)
        try store.transaction { state in
            state.watchID = "old"
            state.inbox.markRead("one", at: 1000, now: 1000)
        }
        try store.transaction { state in state = MessageStore.State(); state.watchID = "new" }
        XCTAssertTrue(try store.transaction { $0.inbox.readAt.isEmpty })
        let url = root.appendingPathComponent("messages.json")
        try Data("broken".utf8).write(to: url)
        XCTAssertThrowsError(try store.transaction { $0 })
        XCTAssertEqual(try String(contentsOf: url), "broken")
    }
}
