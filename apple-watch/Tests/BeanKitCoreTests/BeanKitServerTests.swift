import XCTest
@testable import BeanKitCore

final class BeanKitServerTests: XCTestCase {
    @MainActor func testStaleServerObservationRemainsGray() throws {
        let device = try JSONDecoder().decode(Device.self, from: Data(#"{"entity":"fan.office","title":"Office"}"#.utf8))
        XCTAssertFalse(VisibleStateRefresh.available(["state": "on", "observation_fresh": false], for: device))
        XCTAssertTrue(VisibleStateRefresh.available(["state": "on", "observation_fresh": true], for: device))
    }
    func testFlightPanelDoesNotRequireHAFlightSensors() throws {
        let json = """
        {"url":"https://beankit.example","remote_url":"https://beankit.example","token":"\(String(repeating: "a", count: 64))","watch_id":"\(String(repeating: "b", count: 32))","entity":"panel.flights","devices":[{"entity":"panel.flights","title":"Flights","panel":{"id":"flights","name":"Flights","type":"on_duty"}}]}
        """
        let connection = try JSONDecoder().decode(Connection.self, from: Data(json.utf8)).validated()
        XCTAssertEqual(connection.active?.panel?.type, "on_duty")
        XCTAssertNil(connection.active?.panel?.city_pair_entity)
        XCTAssertEqual(try connection.remoteAddress().absoluteString, "https://beankit.example")
    }
}
