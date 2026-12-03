import Foundation
import CryptoKit

// Watch-local navigation history. Server configuration never selects a tile.
public final class DefaultWatchTile {
    private let defaults: UserDefaults
    private let key = "defaultWatchTile"
    public init(defaults: UserDefaults = .standard) { self.defaults = defaults }
    private func scope(_ connection: Connection) -> String {
        let data = Data((connection.url + "|" + connection.watch_id + "|" + connection.token).utf8)
        return SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }
    private func legacyScope(_ connection: Connection) -> String {
        var value = connection
        value.companion_settings = nil
        let encoder = JSONEncoder(); encoder.outputFormatting = .sortedKeys
        return SHA256.hash(data: (try? encoder.encode(value)) ?? Data()).map { String(format: "%02x", $0) }.joined()
    }
    public var unpairedOpening: String? { defaults.bool(forKey: "defaultWatchTileIsAlarms") ? AlarmTile.id : nil }
    public func saveAlarm() { defaults.set(true, forKey: "defaultWatchTileIsAlarms") }
    public func save(_ entity: String, connection: Connection) {
        if entity == AlarmTile.id { saveAlarm(); return }
        guard entity == PodcastTile.id || connection.devices.contains(where: { $0.entity == entity }) else { return }
        defaults.set(false, forKey: "defaultWatchTileIsAlarms")
        defaults.set(["scope": scope(connection), "entity": entity], forKey: key)
    }
    public func load(_ connection: Connection) -> String? {
        if unpairedOpening != nil { return AlarmTile.id }
        guard let saved = defaults.dictionary(forKey: key) as? [String: String] else { return nil }
        guard (saved["scope"] == scope(connection) || saved["scope"] == legacyScope(connection)), let entity = saved["entity"],
              (entity == PodcastTile.id || connection.devices.contains(where: { $0.entity == entity })) else {
            clear(); return nil
        }
        save(entity, connection: connection)
        return entity
    }
    public func opening(_ connection: Connection, podcastPlaying: Bool) -> String {
        if podcastPlaying { return PodcastTile.id }
        if let saved = load(connection) { return saved }
        return (connection.companion_settings ?? CompanionSettings()).ordered(connection.devices.map(\.entity)).first ?? PodcastTile.id
    }
    public static func afterStop(_ connection: Connection) -> String? {
        connection.devices.first { $0.entity == "panel.driving_blue" && $0.panel?.type == "driving" }?.entity
    }
    public func clear() { defaults.removeObject(forKey: key); defaults.removeObject(forKey: "defaultWatchTileIsAlarms") }
}
