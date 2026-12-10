import XCTest
@testable import BeanKitCore

final class ChargingStartTimeTests: XCTestCase {
    func testWeekdayAndDeviceZoneCrossDateBoundary() throws {
        let date = try XCTUnwrap(ISO8601DateFormatter().date(from: "2026-12-11T01:35:00Z"))
        let zone = try XCTUnwrap(TimeZone(identifier: "America/New_York"))
        let value = ChargingStartTime.string(date, locale: Locale(identifier: "en_US"), timeZone: zone)
        XCTAssertTrue(value.contains("Thursday"))
        XCTAssertTrue(value.contains("8:35"))
        XCTAssertTrue(value.contains("PM"))
        XCTAssertTrue(value.contains("EST"))
        XCTAssertFalse(value.contains("December"))
    }

    func testDeviceZoneAndDaylightSavingAtScheduledTime() throws {
        let date = try XCTUnwrap(ISO8601DateFormatter().date(from: "2026-07-10T11:35:00Z"))
        let eastern = ChargingStartTime.string(date, locale: Locale(identifier: "en_US"),
                                              timeZone: try XCTUnwrap(TimeZone(identifier: "America/New_York")))
        let pacific = ChargingStartTime.string(date, locale: Locale(identifier: "en_US"),
                                              timeZone: try XCTUnwrap(TimeZone(identifier: "America/Los_Angeles")))
        XCTAssertTrue(eastern.contains("7:35"))
        XCTAssertTrue(eastern.contains("EDT"))
        XCTAssertTrue(pacific.contains("4:35"))
        XCTAssertTrue(pacific.contains("PDT"))
    }

    func testTwentyFourHourLocale() throws {
        let date = try XCTUnwrap(ISO8601DateFormatter().date(from: "2026-12-11T18:35:00Z"))
        let value = ChargingStartTime.string(date, locale: Locale(identifier: "en_GB"),
                                            timeZone: try XCTUnwrap(TimeZone(identifier: "Europe/London")))
        XCTAssertTrue(value.contains("Friday"))
        XCTAssertTrue(value.contains("18:35"))
        XCTAssertFalse(value.contains("PM"))
        XCTAssertTrue(value.contains("GMT"))
    }
}
