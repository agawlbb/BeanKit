// SPDX-License-Identifier: MPL-2.0
import Foundation

/// Retains OS handoffs during session activation. The coordinator's tombstones
/// remain the durable source of truth across process termination.
@MainActor public final class AlarmMessageOutbox {
    private var messages: [AlarmMessage] = []
    public init() {}
    public var count: Int { messages.count }
    public func enqueue(_ message: AlarmMessage) {
        if message.kind == .settings {
            messages.removeAll { $0.kind == .settings }
        } else if let id = message.id {
            messages.removeAll { $0.kind == message.kind && $0.id == id }
        }
        // A coalesced settings-context write must never block durable Stop.
        if message.kind != .settings, let index = messages.firstIndex(where: { $0.kind == .settings }) {
            messages.insert(message, at: index)
        } else {
            messages.append(message)
        }
    }
    public func flush(deliver: (AlarmMessage) throws -> Void) rethrows {
        while let message = messages.first {
            try deliver(message)
            messages.removeFirst()
        }
    }
}

@MainActor public enum AlarmActivation {
    public static func wait(timeout: Duration = .seconds(5),
                            pollInterval: Duration = .milliseconds(25),
                            isActive: () -> Bool) async throws {
        let clock = ContinuousClock()
        let deadline = clock.now.advanced(by: timeout)
        while true {
            try Task.checkCancellation()
            if isActive() { return }
            let remaining = clock.now.duration(to: deadline)
            guard remaining > .zero else { throw AlarmError.unavailable }
            try await Task.sleep(for: min(pollInterval, remaining))
        }
    }
}
