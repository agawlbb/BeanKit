import Foundation

public struct WorkChargingTrip: Decodable, Equatable, Sendable {
    public let trip_id: String
    public let revision: Int
    public let disabled: Bool
    public let phase: String
    public let source: String?
    public let test_at: String?
    public let planned_at: String?
    public let offset_minutes: Double?

    public var showsTest: Bool { !disabled && test_at != nil }
    public var showsChargeChange: Bool { !disabled && test_at == nil && planned_at != nil }
    public var canEditOffset: Bool { showsChargeChange && source != "initial_charge" && offset_minutes != nil }
}
