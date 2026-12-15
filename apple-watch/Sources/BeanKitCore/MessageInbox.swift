import Foundation

/// Phone-owned messages. Dismissal IDs prevent an in-flight banner import restoring a removed row.
public struct MessageInbox: Codable, Equatable, Sendable {
    public static let lifetimeMS: Int64 = 60 * 60 * 1000
    public private(set) var messages: [AppMessage]
    public private(set) var dismissed: [String: Int64]
    public private(set) var readAt: [String: Int64]

    public init(messages: [AppMessage] = [], dismissed: [String: Int64] = [:], readAt: [String: Int64] = [:]) {
        self.messages = messages
        self.dismissed = dismissed
        self.readAt = readAt
    }
    public var unreadCount: Int { messages.filter { isUnread($0.id) }.count }
    public func isUnread(_ id: String) -> Bool { readAt[id] == nil }
    public mutating func markAllRead(at now: Int64) {
        expire(now: now)
        for message in messages where isUnread(message.id) { readAt[message.id] = max(0, now) }
    }
    public mutating func markRead(_ id: String, at: Int64, now: Int64) {
        guard !id.isEmpty else { return }
        let time = min(now, max(0, at))
        readAt[id] = min(readAt[id] ?? time, time)
        expire(now: now)
    }
    @discardableResult public mutating func expire(now: Int64) -> [String] {
        let expired = messages.filter { readAt[$0.id].map { $0 <= now - Self.lifetimeMS } ?? false }.map(\.id)
        for id in expired { dismissed[id] = readAt[id] }
        messages.removeAll { expired.contains($0.id) }
        return expired
    }
    @discardableResult public mutating func receive(_ message: AppMessage, now: Int64) -> Bool {
        expire(now: now)
        guard dismissed[message.id] == nil,
              !(readAt[message.id].map { $0 <= now - Self.lifetimeMS } ?? false) else { return false }
        guard !messages.contains(where: { $0.id == message.id }) else { return true }
        messages.append(AppMessage(id: message.id, title: message.title, message: message.message, atMS: min(message.at_ms, now)))
        messages.sort { $0.at_ms > $1.at_ms }
        return true
    }
    public mutating func dismiss(_ id: String, now: Int64) {
        if let message = messages.first(where: { $0.id == id }) { dismissed[id] = message.at_ms }
        messages.removeAll { $0.id == id }
        expire(now: now)
    }
}
