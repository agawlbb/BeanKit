import Foundation
import CryptoKit

/// Navigation identifiers never change command bindings or approval.
public enum WatchTiles {
    public static func id(for device: Device) -> String {
        if let panel = device.panel { return panel.id }
        if let id = device.tile_id { return id }
        let parts = device.entity.split(separator: ".", maxSplits: 1).map(String.init)
        let domain = parts.first ?? "device", name = parts.last ?? "device"
        let bedroom = name.split(separator: "_").contains("bedroom") || ["bedroom", "bedroom fan"].contains(device.title.lowercased())
        let raw = domain == "fan" ? (bedroom ? "bedroom_fan" : (name.hasSuffix("_fan") ? name : name + "_fan")) : domain + "_" + name
        let value = raw.first?.isLetter == true ? raw : "tile_" + raw
        if value.count <= 40 { return value }
        let hash = SHA256.hash(data: Data(device.entity.utf8)).map { String(format: "%02x", $0) }.joined()
        return String(value.prefix(27)) + "_" + hash.prefix(12)
    }
    public static func entity(for id: String, connection: Connection) -> String? {
        if let panel = connection.devices.first(where: { $0.panel?.id == id }) { return panel.entity }
        if id == "podcast" { return PodcastTile.id }
        let candidates = connection.devices.filter { self.id(for: $0) == id }
        return candidates.count == 1 ? candidates.first?.entity : nil
    }
    public static func id(for entity: String, connection: Connection) -> String? {
        if entity == PodcastTile.id { return "podcast" }
        return connection.devices.first(where: { $0.entity == entity }).map { id(for: $0) }
    }
    public static func included(_ tiles: [String], hidden: Set<String>) -> [String] {
        tiles.filter { $0 != AlarmTile.id && !hidden.contains($0) }
    }
}

public struct TileVisibility: Codable, Equatable, Sendable {
    public let watchID: String
    public let server: String
    public let hidden: Set<String>
    public let revision: Int64
    public init(connection: Connection, hidden: Set<String>, revision: Int64) {
        watchID = connection.watch_id; server = connection.url; self.hidden = hidden; self.revision = revision
    }
    public func matches(_ connection: Connection) -> Bool { watchID == connection.watch_id && server == connection.url }
}

public final class TileVisibilityStore {
    private let defaults: UserDefaults
    private let key: String
    private struct Saved: Codable { let scope: String; let value: TileVisibility }
    public init(key: String, defaults: UserDefaults = .standard) { self.key = key; self.defaults = defaults }
    private func scope(_ c: Connection) -> String {
        SHA256.hash(data: Data((c.url + "|" + c.watch_id + "|" + c.token).utf8)).map { String(format: "%02x", $0) }.joined()
    }
    public func load(_ c: Connection) -> TileVisibility? {
        guard let raw = defaults.data(forKey: key), let saved = try? JSONDecoder().decode(Saved.self, from: raw), saved.scope == scope(c) else { return nil }
        return saved.value.matches(c) ? saved.value : nil
    }
    @discardableResult public func save(_ value: TileVisibility, connection c: Connection) -> Bool {
        guard value.matches(c), value.revision > (load(c)?.revision ?? -1),
              let raw = try? JSONEncoder().encode(Saved(scope: scope(c), value: value)) else { return false }
        defaults.set(raw, forKey: key); return true
    }
    public func clear() { defaults.removeObject(forKey: key) }
}
