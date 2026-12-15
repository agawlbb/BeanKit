import Foundation

public struct ChargingRuleField: Identifiable, Equatable, Sendable {
    public let section: String
    public let key: String
    public let title: String
    public var id: String { section + "." + key }
    public var unit: String {
        if key.contains("hours") { return "hours" }
        if key.contains("temperature") { return "°F" }
        if key.contains("percent") { return "%" }
        return "A"
    }
    public func error(for value: Double?) -> String? {
        guard let value, value.isFinite else { return "Enter a number." }
        if key.contains("percent"), value.rounded() != value || !(50...100).contains(value) { return "Enter a whole percentage from 50 to 100." }
        if key.contains("hours"), value <= 0 || value > 168 { return "Enter more than 0 and no more than 168 hours." }
        if key.contains("temperature"), value <= -100 || value >= 150 { return "Enter a temperature above −100°F and below 150°F." }
        if key == "low_amps_threshold", value <= 0 || value > 100 { return "Enter more than 0 and no more than 100 A." }
        return nil
    }
    public static func fields(_ section: String) -> [Self] {
        let common = [("hours_before", "Start before trip"), ("base_percent", "Normal charge limit")]
        let definitions = section == "pre_trip" ? common + [("cold_temperature_f", "Cold at or below"), ("cold_percent", "Cold charge limit")] : [
            ("hours_before", "Start before trip ends"), ("low_amps_threshold", "Low current at or below"),
            ("low_amps_hours_before", "Start earlier with low current"), ("base_percent", "Normal charge limit"),
            ("cool_temperature_f", "Cool at or below"), ("cool_percent", "Cool charge limit"),
            ("cold_temperature_f", "Cold at or below"), ("cold_percent", "Cold charge limit")]
        return definitions.map { Self(section: section, key: $0.0, title: $0.1) }
    }
    public static func validationErrors(_ settings: [String: [String: Double]], section: String) -> [String] {
        let fields = fields(section), values = settings[section] ?? [:]
        var errors = fields.compactMap { field in field.error(for: values[field.key]).map { field.title + ": " + $0 } }
        guard errors.isEmpty else { return errors }
        let targets = section == "pre_trip" ? ["base_percent", "cold_percent"] : ["base_percent", "cool_percent", "cold_percent"]
        let limits = targets.compactMap { values[$0] }
        if limits != limits.sorted() { errors.append("Colder conditions must use the same or a higher charge limit.") }
        if section == "trip_end" {
            if values["cold_temperature_f"]! >= values["cool_temperature_f"]! { errors.append("Cold temperature must be below cool temperature.") }
            if values["low_amps_hours_before"]! < values["hours_before"]! { errors.append("Low-current charging must start at least as early as normal charging.") }
        }
        return errors
    }
}
