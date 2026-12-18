import Foundation

/// A device-local page; it never enters server configuration or command targeting.
public enum AlarmTile {
    public static let id = "local.alarms"
    public static let connectionPage = "local.connection"
    public static func order(_ existing: [String]) -> [String] {
        existing.filter { $0 != id }
    }
}

/// An explicit complication destination survives activation, but is never saved
/// as the default for a later launch from the app icon or Active Panel.
public struct AlarmOpening: Sendable {
    public private(set) var requested = false
    private var presented = false
    public init() {}
    public mutating func request() { requested = true; presented = false }
    public mutating func present() { if requested { presented = true } }
    public mutating func background() { if presented { clear() } }
    public mutating func clear() { requested = false; presented = false }
}
