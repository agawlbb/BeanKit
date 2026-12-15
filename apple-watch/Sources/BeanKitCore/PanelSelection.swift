import Foundation
import CryptoKit

/// The same notification is carried by live replies and application context.
public struct PanelSelection: Codable, Equatable, Sendable {
    public let updateID: UUID
    public let panelID: String
    public let watchID: String
    public let server: String
    public let sentAtMS: Int64
    public let targetEntity: String?
    public let source: String?
    public var entity: String { targetEntity ?? "panel." + panelID }
    public var defaultOnly: Bool { source == "phone" || source == "watch" }

    public init?(hint: [String: Any], connection: Connection) {
        guard let raw = hint["update_id"] as? String, let id = UUID(uuidString: raw),
              let panel = hint["panel_id"] as? String,
              hint["watch_id"] as? String == connection.watch_id,
              let sent = hint["sent_at_ms"] as? Int64, sent > 0 else { return nil }
        updateID = id; panelID = panel; watchID = connection.watch_id
        server = connection.url; sentAtMS = sent
        targetEntity = WatchTiles.entity(for: panel, connection: connection)
        source = nil
        guard matches(connection) else { return nil }
    }

    public init?(entity: String, connection: Connection, source: String, after: Int64 = 0) {
        guard let id = WatchTiles.id(for: entity, connection: connection), ["phone", "watch"].contains(source) else { return nil }
        updateID = UUID(); panelID = id; watchID = connection.watch_id; server = connection.url
        sentAtMS = max(Int64(Date().timeIntervalSince1970 * 1000), after + 1)
        targetEntity = entity; self.source = source
    }

    public func matches(_ connection: Connection) -> Bool {
        watchID == connection.watch_id && server == connection.url && sentAtMS > 0 &&
        WatchTiles.entity(for: panelID, connection: connection) == entity
    }
}

/// One local received selection; never a queue or a server-side preference.
public final class PanelSelectionStore {
    private let defaults: UserDefaults
    private let key: String
    private struct Saved: Codable { let scope: String; let selection: PanelSelection }
    public init(key: String, defaults: UserDefaults = .standard) { self.key = key; self.defaults = defaults }
    private func scope(_ connection: Connection) -> String {
        SHA256.hash(data: Data((connection.url + "|" + connection.watch_id + "|" + connection.token).utf8))
            .map { String(format: "%02x", $0) }.joined()
    }
    public func load(_ connection: Connection) -> PanelSelection? {
        guard let data = defaults.data(forKey: key), let saved = try? JSONDecoder().decode(Saved.self, from: data),
              saved.scope == scope(connection), saved.selection.matches(connection) else { return nil }
        return saved.selection
    }
    @discardableResult public func save(_ selection: PanelSelection, connection: Connection) -> Bool {
        guard selection.matches(connection) else { return false }
        if let old = load(connection), old.updateID == selection.updateID || old.sentAtMS > selection.sentAtMS ||
            (old.sentAtMS == selection.sentAtMS && old.updateID.uuidString >= selection.updateID.uuidString) { return false }
        guard let data = try? JSONEncoder().encode(Saved(scope: scope(connection), selection: selection)) else { return false }
        defaults.set(data, forKey: key)
        return true
    }
    public func clear() { defaults.removeObject(forKey: key) }
}

/// Navigation protection lasts for one visible opening, regardless of reply time.
public struct PanelOpening: Sendable {
    public private(set) var manuallyNavigated = false
    public init() {}
    public mutating func begin(explicitNavigation: Bool = false) { manuallyNavigated = explicitNavigation }
    public mutating func navigate() { manuallyNavigated = true }
    public var canChangeScreen: Bool { !manuallyNavigated }
}

/// One phone request and one deadline. Late replies still run their receive path.
@MainActor public final class PanelOpeningCheck {
    private var continuation: CheckedContinuation<Void, Never>?
    private var timeout: Task<Void, Never>?
    public init() {}
    public func wait(request: (@escaping () -> Void) -> Void) async {
        await withCheckedContinuation { continuation in
            self.continuation = continuation
            timeout = Task {
                do { try await Task.sleep(for: .milliseconds(500)) } catch { return }
                finish()
            }
            request { self.finish() }
        }
    }
    private func finish() {
        timeout?.cancel(); timeout = nil
        let pending = continuation; continuation = nil
        pending?.resume()
    }
}
