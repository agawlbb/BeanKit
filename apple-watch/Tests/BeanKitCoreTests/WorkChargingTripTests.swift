import XCTest
@testable import BeanKitCore

final class WorkChargingTripTests: XCTestCase {
    private func decode(_ fields: String) throws -> WorkChargingTrip {
        let json = """
        {"trip_id":"synthetic","revision":1,"disabled":false,"phase":"scheduled",\(fields)}
        """
        return try JSONDecoder().decode(WorkChargingTrip.self, from: Data(json.utf8))
    }

    func testBeforeTestShowsOnlyTestTime() throws {
        let value = try decode("\"test_at\":\"2026-12-28T12:00:00Z\"")
        XCTAssertTrue(value.showsTest)
        XCTAssertFalse(value.showsChargeChange)
        XCTAssertFalse(value.canEditOffset)
        XCTAssertNil(value.offset_minutes)
    }

    func testCompletedAndFallbackTestsExposeEditableOffset() throws {
        for source in ["measured", "fallback", "manual"] {
            let value = try decode("\"planned_at\":\"2026-12-29T12:00:00Z\",\"offset_minutes\":720,\"source\":\"\(source)\"")
            XCTAssertFalse(value.showsTest)
            XCTAssertTrue(value.showsChargeChange)
            XCTAssertTrue(value.canEditOffset)
        }
    }

    func testSkippedTestHasNoEditableOffset() throws {
        let value = try decode("\"planned_at\":\"2026-12-29T12:00:00Z\",\"source\":\"initial_charge\"")
        XCTAssertTrue(value.showsChargeChange)
        XCTAssertFalse(value.canEditOffset)
    }

    func testDisabledTripHidesScheduledActions() throws {
        let json = """
        {"trip_id":"synthetic","revision":2,"disabled":true,"phase":"disabled"}
        """
        let value = try JSONDecoder().decode(WorkChargingTrip.self, from: Data(json.utf8))
        XCTAssertFalse(value.showsTest)
        XCTAssertFalse(value.showsChargeChange)
        XCTAssertFalse(value.canEditOffset)
    }
}
