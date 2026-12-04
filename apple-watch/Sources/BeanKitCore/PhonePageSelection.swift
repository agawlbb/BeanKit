import Foundation

public enum PhonePage: String, CaseIterable, Codable, Sendable {
    case messages, tiles, podcasts, music, alarms, carAutomations, settings

    public var title: String {
        switch self {
        case .settings: return "Settings"
        case .carAutomations: return "Car Automations"
        case .alarms: return "Alarms"
        case .messages: return "Messages"
        case .tiles: return "Watch Tiles"
        case .podcasts: return "Podcasts"
        case .music: return "Exercise Music"
        }
    }
    public var symbol: String {
        switch self {
        case .settings: return "gearshape"
        case .carAutomations: return "car.side"
        case .alarms: return "alarm"
        case .messages: return "message"
        case .tiles: return "applewatch"
        case .podcasts: return "podcasts"
        case .music: return "music.note.list"
        }
    }
}

/// Local presentation history only; never changes watch selection or playback.
public struct PhonePageSelection: Codable, Equatable, Sendable {
    public var page: PhonePage = .messages
    public private(set) var pairing: String?
    public private(set) var presented: Set<String> = []

    public init() {}

    public mutating func updatePairing(_ value: String?) {
        guard value != pairing else { return }
        let showingAlarms = page == .alarms
        self = Self()
        if showingAlarms { page = .alarms }
        pairing = value
    }

    public mutating func route(messageIDs: Set<String>, playing: Bool, opening: Bool) {
        if !messageIDs.subtracting(presented).isEmpty { page = .messages }
        else if opening && playing { page = .podcasts }
        presented.formIntersection(messageIDs)
    }

    public mutating func present(_ messageIDs: Set<String>) {
        guard page == .messages else { return }
        presented = messageIDs
    }
}
