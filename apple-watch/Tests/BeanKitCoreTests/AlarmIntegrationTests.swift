import XCTest
import AlarmCore
@testable import BeanKitCore

final class AlarmIntegrationTests: XCTestCase {
    func testSnapshotsAndAlarmSettingsSurviveAlternatingContextWritersAndUnlink() throws {
        let update = SettingsUpdate(value: AlarmSettings(), timestamp: Date())
        let alarm = try JSONEncoder().encode(AlarmMessage(.settings, settings: update))
        let snapshot = Data("snapshot".utf8)
        let playlist = Data("playlist".utf8)
        var context = CompanionContext.replacingAlarms(alarm, in: [:])
        context = CompanionContext.replacingBeanKit(["snapshot": snapshot, "playlist": playlist], in: context)
        XCTAssertEqual(context["alarmBeans"] as? Data, alarm)
        let newUpdate = SettingsUpdate(value: AlarmSettings(hour: 8), timestamp: Date().addingTimeInterval(1))
        let newer = try JSONEncoder().encode(AlarmMessage(.settings, settings: newUpdate))
        context = CompanionContext.replacingAlarms(newer, in: context)
        XCTAssertEqual(context["snapshot"] as? Data, snapshot)
        XCTAssertEqual(context["playlist"] as? Data, playlist)
        context = CompanionContext.replacingBeanKit(["server_bootstrap": Data()], in: context)
        XCTAssertNil(context["snapshot"]) // Replaced credentials must not retain old server content.
        context = CompanionContext.replacingBeanKit([:], in: context)
        XCTAssertEqual(context.count, 1)
        let restored = try JSONDecoder().decode(AlarmMessage.self, from: XCTUnwrap(context["alarmBeans"] as? Data))
        XCTAssertEqual(restored.settings?.id, newUpdate.id)
    }

    func testCancellationTransfersRemainIdentifiableDuringServerUnlink() throws {
        let id = UUID()
        let pending: [[String: Any]] = [
            ["alarmBeans": try JSONEncoder().encode(AlarmMessage(.cancel, id: id))],
            ["watch_id": "old", "snapshot": Data()],
            ["alarmBeans": try JSONEncoder().encode(AlarmMessage(.cancellationAcknowledged, id: id))],
        ]
        let preserved = pending.filter(CompanionContext.isAlarm)
        XCTAssertEqual(preserved.count, 2)
        let cancel = try JSONDecoder().decode(AlarmMessage.self, from: XCTUnwrap(preserved[0]["alarmBeans"] as? Data))
        XCTAssertEqual(cancel.id, id)
        XCTAssertEqual(cancel.kind, .cancel)
    }

    func testBackgroundWakeWaitsForSuspendedAlarmDeliveryAndMedia() {
        let drain = ConnectivityDrain()
        drain.begin() // An alarm scheduler is awaiting OS acknowledgment.
        drain.begin() // A music receipt is persisting.
        XCTAssertFalse(drain.canComplete(activated: true, hasContentPending: false))
        drain.end()
        XCTAssertFalse(drain.canComplete(activated: true, hasContentPending: false))
        drain.end()
        XCTAssertFalse(drain.canComplete(activated: true, hasContentPending: true))
        XCTAssertTrue(drain.canComplete(activated: true, hasContentPending: false))
    }

    func testAlarmTileAndPhoneTabAreAvailableWithoutServerPairing() throws {
        let order = AlarmTile.order([AlarmTile.connectionPage])
        XCTAssertEqual(WatchPage.next(.device(AlarmTile.connectionPage), entities: order, direction: 1), .device(AlarmTile.connectionPage))
        XCTAssertEqual(WatchPage.next(.alarms, entities: order, direction: -1), .device(AlarmTile.connectionPage))
        XCTAssertEqual(AlarmTile.order(["fan.a", PodcastTile.id, AlarmTile.id]), ["fan.a", PodcastTile.id])
        var phone = PhonePageSelection()
        phone.page = .alarms
        phone.updatePairing("new-server")
        phone.updatePairing(nil)
        XCTAssertEqual(phone.page, .alarms)
        XCTAssertEqual(try JSONDecoder().decode(PhonePageSelection.self, from: JSONEncoder().encode(phone)).page, .alarms)
        XCTAssertEqual(PhonePage.alarms.title, "Alarms")
    }

    func testLegacyAlarmSelectionDoesNotReplaceOrdinaryOpening() throws {
        let suite = UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let selector = DefaultWatchTile(defaults: defaults)
        let json = """
        {"url":"https://example.invalid","token":"\(String(repeating:"a",count:64))","watch_id":"\(String(repeating:"b",count:32))","entity":"fan.a","devices":[{"entity":"fan.a","title":"Fan"}]}
        """
        let connection = try JSONDecoder().decode(Connection.self, from: Data(json.utf8)).validated()
        selector.save("fan.a", connection: connection)
        defaults.set(true, forKey: "defaultWatchTileIsAlarms") // Legacy installation.
        XCTAssertNil(selector.unpairedOpening)
        XCTAssertEqual(selector.opening(connection, podcastPlaying: false), "fan.a")
        XCTAssertEqual(selector.opening(connection, podcastPlaying: true), PodcastTile.id)
        XCTAssertEqual(selector.load(connection), "fan.a")
        selector.save("fan.a", connection: connection)
        XCTAssertNil(selector.unpairedOpening)
        XCTAssertEqual(selector.load(connection), "fan.a")
    }
}
