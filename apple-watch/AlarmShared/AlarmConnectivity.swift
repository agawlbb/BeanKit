// SPDX-License-Identifier: MPL-2.0
import AlarmCore
import BeanKitCore
import Foundation
@preconcurrency import WatchConnectivity

/// Transport adapter only. PhoneModel/WatchCompanion remain the sole WCSession delegates.
@MainActor final class AlarmConnectivity: AlarmLink {
    static let shared = AlarmConnectivity()
    var onMessage: ((AlarmMessage) async -> AlarmReply)?
    var onReconnect: (() async -> Void)?
    private let session = WCSession.default

    func request(_ message: AlarmMessage) async throws -> AlarmReply {
        guard session.activationState == .activated else { throw AlarmError.unavailable }
        let data = try JSONEncoder().encode(message)
        return try await withCheckedThrowingContinuation { continuation in
            let pending = PendingReply(continuation)
            session.sendMessage(["alarmBeans": data], replyHandler: { payload in
                let replyData = payload["alarmBeans"] as? Data
                Task { @MainActor in
                    do {
                        guard let replyData else { throw AlarmError.unavailable }
                        pending.finish(.success(try JSONDecoder().decode(AlarmReply.self, from: replyData)))
                    } catch { pending.finish(.failure(error)) }
                }
            }, errorHandler: { error in
                Task { @MainActor in pending.finish(.failure(error)) }
            })
            Task { @MainActor in
                try? await Task.sleep(for: .seconds(12))
                pending.finish(.failure(AlarmError.timedOut))
            }
        }
    }

    func enqueue(_ message: AlarmMessage) {
        guard session.activationState == .activated,
              let data = try? JSONEncoder().encode(message) else { return }
        // Settings coalesce; cancellations use a durable ordered transfer.
        if message.kind == .settings {
            try? session.updateApplicationContext(CompanionContext.replacingAlarms(data, in: session.applicationContext))
        } else {
            session.transferUserInfo(["alarmBeans": data])
        }
    }

    func receive(_ payload: [String: Any]) async -> [String: Any] {
        guard let data = payload[CompanionContext.alarmKey] as? Data,
              let message = try? JSONDecoder().decode(AlarmMessage.self, from: data),
              let onMessage else {
            return [CompanionContext.alarmKey: (try? JSONEncoder().encode(AlarmReply(success: false, detail: "Invalid alarm message"))) ?? Data()]
        }
        let reply = await onMessage(message)
        return [CompanionContext.alarmKey: (try? JSONEncoder().encode(reply)) ?? Data()]
    }

    func reconnect() async { await onReconnect?() }
}

@MainActor private final class PendingReply {
    private var continuation: CheckedContinuation<AlarmReply, Error>?
    init(_ continuation: CheckedContinuation<AlarmReply, Error>) { self.continuation = continuation }
    func finish(_ result: Result<AlarmReply, Error>) {
        guard let continuation else { return }
        self.continuation = nil
        continuation.resume(with: result)
    }
}

