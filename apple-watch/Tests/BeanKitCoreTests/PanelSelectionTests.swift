import XCTest
@testable import BeanKitCore

final class PanelSelectionTests: XCTestCase {
    private func connection() throws -> Connection {
        let json = """
        {"url":"https://beankit.example","token":"\(String(repeating: "a", count: 64))","watch_id":"\(String(repeating: "b", count: 32))","entity":"","devices":[
        {"entity":"panel.any_new_panel","title":"Renamable title","panel":{"id":"any_new_panel","type":"fan","name":"Renamable title","fan_entity":"fan.example"}},
        {"entity":"panel.other","title":"Other","panel":{"id":"other","type":"fan","name":"Other","fan_entity":"fan.other"}}]}
        """
        return try JSONDecoder().decode(Connection.self, from: Data(json.utf8)).validated()
    }
    private func hint(_ c: Connection, id: UUID = UUID(), panel: String = "any_new_panel", at: Int64 = 100) -> [String: Any] {
        ["update_id": id.uuidString, "watch_id": c.watch_id, "panel_id": panel, "sent_at_ms": at]
    }

    func testArbitraryApprovedIDAndNotificationValidation() throws {
        let c = try connection()
        let selection = try XCTUnwrap(PanelSelection(hint: hint(c), connection: c))
        XCTAssertEqual(selection.entity, "panel.any_new_panel")
        XCTAssertEqual(try JSONDecoder().decode(PanelSelection.self, from: JSONEncoder().encode(selection)), selection)
        XCTAssertNil(PanelSelection(hint: hint(c, panel: "missing"), connection: c))
        XCTAssertNil(PanelSelection(hint: hint(c, panel: "panel.any_new_panel"), connection: c))
        XCTAssertNil(PanelSelection(hint: hint(c, at: 0), connection: c))
        var wrongWatch = hint(c); wrongWatch["watch_id"] = String(repeating: "c", count: 32)
        XCTAssertNil(PanelSelection(hint: wrongWatch, connection: c))
        var malformed = hint(c); malformed["update_id"] = "invalid"
        XCTAssertNil(PanelSelection(hint: malformed, connection: c))
    }

    func testLocalReceiptSurvivesRestartAndDoesNotReapplyAfterManualSwipe() throws {
        let suite = "panel-selection-" + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let c = try connection()
        let store = PanelSelectionStore(key: "selection", defaults: defaults)
        let selection = try XCTUnwrap(PanelSelection(hint: hint(c), connection: c))
        let tile = DefaultWatchTile(defaults: defaults)
        XCTAssertTrue(store.save(selection, connection: c))
        tile.save(selection.entity, connection: c)
        tile.save("panel.other", connection: c) // The later manual swipe wins.
        let restored = PanelSelectionStore(key: "selection", defaults: defaults)
        XCTAssertEqual(restored.load(c), selection)
        XCTAssertFalse(restored.save(selection, connection: c))
        XCTAssertEqual(tile.opening(c, podcastPlaying: false), "panel.other")
        let anotherCall = try XCTUnwrap(PanelSelection(hint: hint(c, at: 101), connection: c))
        XCTAssertTrue(restored.save(anotherCall, connection: c)) // Same panel, new webhook call.
        XCTAssertFalse(restored.save(selection, connection: c)) // Older delayed transfer.
        restored.clear(); XCTAssertNil(restored.load(c))
    }

    func testReceiptCannotCrossPairingServerOrRemovedPanel() throws {
        let suite = "panel-scope-" + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let c = try connection(), store = PanelSelectionStore(key: "selection", defaults: defaults)
        let selection = try XCTUnwrap(PanelSelection(hint: hint(c), connection: c))
        XCTAssertTrue(store.save(selection, connection: c))
        var changed = c; changed.token = String(repeating: "d", count: 64)
        XCTAssertNil(store.load(changed))
        changed = c; changed.url = "https://other.example"
        XCTAssertNil(store.load(changed)); XCTAssertFalse(store.save(selection, connection: changed))
        changed = c; changed.watch_id = String(repeating: "e", count: 32)
        XCTAssertNil(store.load(changed)); XCTAssertFalse(store.save(selection, connection: changed))
        changed = c; changed.devices.removeFirst()
        XCTAssertNil(store.load(changed)); XCTAssertFalse(store.save(selection, connection: changed))
        changed = c; changed.revision = 99; changed.companion_settings = CompanionSettings(order: ["panel.other"])
        XCTAssertEqual(store.load(changed), selection)
    }

    func testLateSelectionCanNavigateUntilAnyManualNavigation() {
        var opening = PanelOpening()
        opening.begin()
        XCTAssertTrue(opening.canChangeScreen) // No elapsed-time cutoff.
        opening.navigate()
        XCTAssertFalse(opening.canChangeScreen)
        opening.begin(explicitNavigation: true)
        XCTAssertFalse(opening.canChangeScreen) // Explicit Alarms destination.
        opening.begin()
        XCTAssertTrue(opening.canChangeScreen) // A new opening resets protection.
    }

    @MainActor func testOpeningCompletesImmediatelyOnReplyOrFailureAndOnlyRequestsOnce() async {
        var requests = 0
        let began = ContinuousClock.now
        await PanelOpeningCheck().wait { finish in requests += 1; finish(); finish() }
        XCTAssertEqual(requests, 1)
        XCTAssertLessThan(began.duration(to: .now), .milliseconds(450))
    }

    @MainActor func testOpeningFallsBackAtDeadlineAndAcceptsLateCallback() async {
        var lateReply: (() -> Void)?
        var requests = 0
        let began = ContinuousClock.now
        await PanelOpeningCheck().wait { finish in requests += 1; lateReply = finish }
        XCTAssertEqual(requests, 1)
        XCTAssertGreaterThanOrEqual(began.duration(to: .now), .milliseconds(450))
        lateReply?(); lateReply?() // Must not resume the opening continuation twice.
    }
}
