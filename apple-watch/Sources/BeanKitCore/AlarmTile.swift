import Foundation

/// A device-local page; it never enters server configuration or command targeting.
public enum AlarmTile {
    public static let id = "local.alarms"
    public static let connectionPage = "local.connection"
    public static func order(_ existing: [String]) -> [String] {
        existing.filter { $0 != id } + [id]
    }
}
