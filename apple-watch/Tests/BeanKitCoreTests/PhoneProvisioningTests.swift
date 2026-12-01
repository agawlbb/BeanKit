import XCTest
@testable import BeanKitCore

final class PhoneProvisioningTests: XCTestCase {
    func connection() throws -> Connection {
        let value: [String: Any] = ["url": "https://old.example.invalid", "remote_url": "https://old.example.invalid",
            "token": String(repeating: "b", count: 64), "watch_id": String(repeating: "a", count: 32),
            "entity": "panel.office", "devices": [
                ["entity": "fan.office", "title": "Office"],
                ["entity": "panel.office", "title": "Fan tile", "panel": ["id": "office", "type": "fan", "name": "Fan tile", "fan_entity": "fan.office"]]],
            "companion_settings": ["order": ["panel.office", "fan.office"], "headset": "Headset"]]
        return try JSONDecoder().decode(Connection.self, from: JSONSerialization.data(withJSONObject: value)).validated()
    }
    func testMigrationCarriesConfigurationAndIdentityWithoutEitherCredential() throws {
        let old = try connection()
        let bootstrap = try ServerBootstrap(id: UUID().uuidString, url: "https://new.example.invalid/")
        let enrollment = try PhoneEnrollment(bootstrap: bootstrap, code: "12345678", fingerprint: "ABCDEF012345", installationID: old.watch_id, connection: old)
        let raw = try JSONEncoder().encode(enrollment)
        XCTAssertFalse(String(decoding: raw, as: UTF8.self).contains(old.token))
        XCTAssertFalse(String(decoding: raw, as: UTF8.self).contains("old.example.invalid"))
        let decoded = try JSONDecoder().decode(PhoneEnrollment.self, from: raw).validated(for: bootstrap)
        XCTAssertEqual(decoded.installation_id, old.watch_id)
        XCTAssertEqual(decoded.configuration.active, old.entity)
        XCTAssertEqual(decoded.configuration.entities, ["fan.office"])
        XCTAssertEqual(decoded.configuration.panels, old.devices.compactMap(\.panel))
        XCTAssertEqual(decoded.configuration.settings, old.companion_settings)
    }
    func testStalePhoneServerOrTicketCannotApproveCurrentWatch() throws {
        let ticket = UUID().uuidString
        let current = try ServerBootstrap(id: ticket, url: "https://new.example.invalid")
        let request = try PhoneEnrollment(bootstrap: current, code: "12345678", fingerprint: "ABCDEF012345", installationID: String(repeating: "a", count: 32), connection: nil)
        XCTAssertThrowsError(try request.validated(for: ServerBootstrap(id: UUID().uuidString, url: current.url)))
        XCTAssertThrowsError(try request.validated(for: ServerBootstrap(id: ticket, url: "https://other.example.invalid")))
        XCTAssertTrue(request.configuration.entities.isEmpty)
        XCTAssertEqual(request.configuration.active, "")
    }
    func testUntrustedAddressAndMalformedEnrollmentAreRejected() throws {
        XCTAssertThrowsError(try ServerBootstrap(id: UUID().uuidString, url: "http://ha.local"))
        XCTAssertThrowsError(try ServerBootstrap(id: "invalid", url: "https://new.example.invalid"))
        let bootstrap = try ServerBootstrap(id: UUID().uuidString, url: "https://new.example.invalid")
        XCTAssertThrowsError(try PhoneEnrollment(bootstrap: bootstrap, code: "123", fingerprint: "ABCDEF012345", installationID: String(repeating: "a", count: 32), connection: nil))
        XCTAssertThrowsError(try PhoneEnrollment(bootstrap: bootstrap, code: "12345678", fingerprint: "wrong", installationID: String(repeating: "a", count: 32), connection: nil))
    }
    func testMigrationWaitsForExecutionAndAlertGraceWithoutRebindingIntent() throws {
        let old = try connection(), now = Date()
        let record = CommandRecord(id: UUID().uuidString, connection: old, entity: old.entity,
                                   body: Data(), issued: now)
        XCTAssertFalse(ServerMigrationSafety.mayInstall(recentCommands: [record], now: now.addingTimeInterval(10)))
        XCTAssertFalse(ServerMigrationSafety.mayInstall(recentCommands: [record], now: now.addingTimeInterval(195)))
        XCTAssertFalse(ServerMigrationSafety.mayInstall(recentCommands: [record], now: now.addingTimeInterval(224.9)))
        XCTAssertTrue(ServerMigrationSafety.mayInstall(recentCommands: [record], now: now.addingTimeInterval(225)))
        XCTAssertEqual(record.connection, old)
    }
}
