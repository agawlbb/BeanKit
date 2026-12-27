import XCTest
@testable import BeanKitCore

final class ChargingRuleFieldTests: XCTestCase {
    private var settings: [String: [String: Double]] { [
        "pre_trip": ["hours_before": 11, "base_percent": 95, "cold_temperature_f": 50, "cold_percent": 100],
        "trip_end": ["base_percent": 90, "cool_temperature_f": 50, "cool_percent": 95, "cold_temperature_f": 40, "cold_percent": 100]] }
    func testBoundaryValuesAndWholePercentages() throws {
        let fields = ChargingRuleField.fields("pre_trip")
        let hours = fields[0], percent = fields[1], temperature = fields[2]
        XCTAssertNil(hours.error(for: 0.5)); XCTAssertNil(hours.error(for: 168))
        XCTAssertNotNil(hours.error(for: 0)); XCTAssertNotNil(hours.error(for: .infinity))
        XCTAssertNil(percent.error(for: 50)); XCTAssertNil(percent.error(for: 100))
        XCTAssertNotNil(percent.error(for: 95.5)); XCTAssertNotNil(percent.error(for: nil))
        XCTAssertNil(temperature.error(for: -20)); XCTAssertNotNil(temperature.error(for: -100)); XCTAssertNotNil(temperature.error(for: 150))
    }
    func testCrossFieldErrorsAndRecovery() {
        XCTAssertTrue(ChargingRuleField.validationErrors(settings, section: "pre_trip").isEmpty)
        XCTAssertTrue(ChargingRuleField.validationErrors(settings, section: "trip_end").isEmpty)
        var draft = settings
        draft["trip_end"]?["cold_temperature_f"] = 55
        draft["trip_end"]?["cold_percent"] = 90
        XCTAssertEqual(ChargingRuleField.validationErrors(draft, section: "trip_end").count, 2)
        XCTAssertFalse(ChargingRuleField.validationErrors([:], section: "pre_trip").isEmpty)
        XCTAssertTrue(ChargingRuleField.validationErrors(settings, section: "trip_end").isEmpty)
    }
    func testWorkFieldsContainOnlyChargeLimitsAndTemperatureThresholds() {
        XCTAssertEqual(ChargingRuleField.fields("trip_end").map(\.key),
                       ["base_percent", "cool_temperature_f", "cool_percent", "cold_temperature_f", "cold_percent"])
    }
}
