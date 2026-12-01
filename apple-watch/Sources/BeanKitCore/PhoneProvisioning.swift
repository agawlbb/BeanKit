import Foundation

/// Only nonsecret enrollment metadata travels to the paired phone. The existing
/// RSA envelope keeps the watch command credential on the watch.
public struct ServerBootstrap: Codable, Equatable, Sendable {
    public let id: String
    public let url: String
    public init(id: String, url: String) throws {
        guard UUID(uuidString: id) != nil else { throw ControlError.invalidConfiguration }
        self.id = id
        self.url = try Connection.remoteAddress(url).absoluteString.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
    }
    public func validated() throws -> Self { try Self(id: id, url: url) }
}

public enum ServerMigrationSafety {
    public static func mayInstall(recentCommands: [CommandRecord], now: Date = Date()) -> Bool {
        !recentCommands.contains { now.timeIntervalSince($0.issued) < 225 }
    }
}

public struct MigratedConfiguration: Codable, Sendable {
    public let entities: [String]
    public let panels: [Panel]
    public let active: String
    public var settings: CompanionSettings?
    public init(connection: Connection?) {
        entities = connection?.devices.filter { $0.panel == nil }.map(\.entity) ?? []
        panels = connection?.devices.compactMap(\.panel) ?? []
        active = connection?.entity ?? ""
        settings = connection?.companion_settings
    }
}

public struct PhoneEnrollment: Codable, Sendable {
    public let bootstrap: ServerBootstrap
    public let code: String
    public let fingerprint: String
    public let installation_id: String
    public var configuration: MigratedConfiguration
    public init(bootstrap: ServerBootstrap, code: String, fingerprint: String, installationID: String, connection: Connection?) throws {
        self.bootstrap = try bootstrap.validated()
        guard code.range(of: "^[0-9]{8}$", options: .regularExpression) != nil,
              fingerprint.range(of: "^[A-F0-9]{12}$", options: .regularExpression) != nil,
              installationID.range(of: "^[a-f0-9]{32}$", options: .regularExpression) != nil else { throw ControlError.invalidConfiguration }
        self.code = code; self.fingerprint = fingerprint; installation_id = installationID
        configuration = MigratedConfiguration(connection: connection)
    }
    public func validated(for expected: ServerBootstrap) throws -> Self {
        guard bootstrap == expected else { throw ControlError.invalidConfiguration }
        _ = try Self(bootstrap: bootstrap, code: code, fingerprint: fingerprint, installationID: installation_id, connection: nil)
        return self
    }
}
