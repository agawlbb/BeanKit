import XCTest
@testable import BeanKitCore

final class WatchTilesTests: XCTestCase {
    private func connection() throws -> Connection {
        let raw = """
        {"url":"https://example.invalid","token":"\(String(repeating: "a", count: 64))","watch_id":"\(String(repeating: "b", count: 32))","entity":"","devices":[{"entity":"fan.bedroom","title":"Bedroom fan"},{"entity":"panel.driving","title":"Driving","panel":{"id":"driving","name":"Driving","type":"fan","fan_entity":"fan.other"}}]}
        """
        return try JSONDecoder().decode(Connection.self, from: Data(raw.utf8)).validated()
    }
    func testIDsResolveWithoutChangingCommandBindings() throws {
        let c = try connection()
        XCTAssertEqual(WatchTiles.id(for: c.devices[0]), "bedroom_fan")
        XCTAssertEqual(WatchTiles.entity(for: "bedroom_fan", connection: c), "fan.bedroom")
        XCTAssertEqual(WatchTiles.entity(for: "podcast", connection: c), PodcastTile.id)
        XCTAssertEqual(WatchTiles.entity(for: "driving", connection: c), "panel.driving")
        XCTAssertNil(WatchTiles.entity(for: "unknown", connection: c))
        let selected = try XCTUnwrap(PanelSelection(entity: "fan.bedroom", connection: c, source: "phone"))
        XCTAssertTrue(selected.defaultOnly); XCTAssertTrue(selected.matches(c))
        XCTAssertEqual(selected.entity, c.devices[0].entity)
    }
    func testVisibilityIsScopedDurableAndDoesNotChangeOpening() throws {
        let suite = UUID().uuidString, defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let c = try connection(), store = TileVisibilityStore(key: "tiles", defaults: defaults)
        let tiles = ["fan.bedroom", PodcastTile.id, "panel.driving"]
        let value = TileVisibility(connection: c, hidden: [PodcastTile.id], revision: 2)
        XCTAssertTrue(store.save(value, connection: c))
        XCTAssertFalse(store.save(TileVisibility(connection: c, hidden: [], revision: 1), connection: c))
        XCTAssertEqual(TileVisibilityStore(key: "tiles", defaults: defaults).load(c), value)
        XCTAssertEqual(WatchTiles.included(tiles, hidden: value.hidden), ["fan.bedroom", "panel.driving"])
        XCTAssertTrue(WatchTiles.included(tiles, hidden: Set(tiles)).isEmpty)
        let opening = DefaultWatchTile(defaults: defaults)
        opening.save(PodcastTile.id, connection: c)
        XCTAssertEqual(opening.opening(c, podcastPlaying: false), PodcastTile.id)
        var other = c; other.token = String(repeating: "c", count: 64)
        XCTAssertNil(store.load(other))
        other = c; other.url = "https://other.invalid"; XCTAssertNil(store.load(other))
        XCTAssertFalse(store.save(value, connection: other))
    }
    func testAlarmsAndHiddenCurrentTileExitAtSequenceBoundary() {
        let tiles = ["fan.a", PodcastTile.id]
        XCTAssertEqual(WatchPage.next(.alarms, entities: tiles, direction: 1), .device("fan.a"))
        XCTAssertEqual(WatchPage.next(.alarms, entities: tiles, direction: -1), .podcast)
        XCTAssertEqual(WatchPage.next(.device("hidden"), entities: tiles, direction: 1), .device("fan.a"))
        XCTAssertEqual(WatchPage.next(.podcast, entities: [], direction: 1), .podcast)
        XCTAssertEqual(WatchPage.next(.podcast, entities: tiles + [AlarmTile.id], direction: 1), .podcast)
    }
    func testNewerWatchChoiceSupersedesPhoneWithoutDuplicateReapplication() throws {
        let suite = UUID().uuidString, defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let c = try connection(), store = PanelSelectionStore(key: "opening", defaults: defaults)
        let phone = try XCTUnwrap(PanelSelection(entity: "fan.bedroom", connection: c, source: "phone"))
        let watch = try XCTUnwrap(PanelSelection(entity: PodcastTile.id, connection: c, source: "watch", after: phone.sentAtMS))
        XCTAssertTrue(store.save(phone, connection: c)); XCTAssertTrue(store.save(watch, connection: c))
        XCTAssertFalse(store.save(phone, connection: c)); XCTAssertFalse(store.save(watch, connection: c))
        XCTAssertEqual(store.load(c)?.entity, PodcastTile.id)
        var removed = c; removed.devices.removeFirst()
        XCTAssertFalse(phone.matches(removed))
    }
}
