// SPDX-License-Identifier: MPL-2.0
import AlarmCore
import BeanKitCore
import Foundation
import OSLog
@preconcurrency import WatchConnectivity

/// Transport adapter only. PhoneModel/WatchCompanion remain the sole WCSession delegates.
@MainActor final class AlarmConnectivity: AlarmLink {
    static let shared = AlarmConnectivity()
    var onMessage: ((AlarmMessage) async -> AlarmReply)?
    var onReconnect: (() async -> Void)?
    private let session = WCSession.default
    private let outbox = AlarmMessageOutbox()
    private let logger = Logger(subsystem: "dev.fancontrol.watch", category: "AlarmDelivery")

    private func trace(_ event: String, _ message: AlarmMessage) {
        let id = (message.id ?? message.occurrence?.id ?? message.record?.occurrence.id)?.uuidString ?? "none"
        logger.info("alarm event=\(event, privacy: .public) occurrence=\(id, privacy: .public)")
    }

    func request(_ message: AlarmMessage) async throws -> AlarmReply {
        // Cold AlarmKit intents and watch system Stop can run before WC activates.
        // Wait only for the local session, without requiring a foreground app.
        try await AlarmActivation.wait { session.activationState == .activated }
        flush()
        let data = try JSONEncoder().encode(message)
        let pending = AlarmReplyWaiter()
        return try await pending.wait {
            trace("live_send", message)
            session.sendMessage(["alarmBeans": data], replyHandler: { payload in
                let replyData = payload["alarmBeans"] as? Data
                Task { @MainActor in
                    do {
                        guard let replyData else { throw AlarmError.unavailable }
                        let reply = try JSONDecoder().decode(AlarmReply.self, from: replyData)
                        if pending.resolve(.success(reply)) {
                            self.trace(reply.success ? "live_ack" : "live_rejected", message)
                        }
                    } catch { pending.resolve(.failure(error)) }
                }
            }, errorHandler: { error in
                Task { @MainActor in
                    if pending.resolve(.failure(error)) {
                        let code = (error as NSError).code
                        self.logger.info("alarm transport_error=\(code)")
                    }
                }
            })
        }
    }

    func enqueue(_ message: AlarmMessage) {
        outbox.enqueue(message)
        if message.kind == .cancel { trace("cancel_queued", message) }
        flush()
    }

    private func flush() {
        try? outbox.flush { message in
            guard session.activationState == .activated else { throw AlarmError.unavailable }
            let data = try JSONEncoder().encode(message)
            if message.kind == .settings {
                try session.updateApplicationContext(CompanionContext.replacingAlarms(data, in: session.applicationContext))
            } else {
                session.transferUserInfo(["alarmBeans": data])
                trace("os_queued", message)
            }
        }
    }

    func receive(_ payload: [String: Any]) async -> [String: Any] {
        guard let data = payload[CompanionContext.alarmKey] as? Data,
              let message = try? JSONDecoder().decode(AlarmMessage.self, from: data),
              let onMessage else {
            return [CompanionContext.alarmKey: (try? JSONEncoder().encode(AlarmReply(success: false, detail: "Invalid alarm message"))) ?? Data()]
        }
        trace("received", message)
        let reply = await onMessage(message)
        return [CompanionContext.alarmKey: (try? JSONEncoder().encode(reply)) ?? Data()]
    }

    func reconnect() async {
        // Submit saved OS handoffs before any live reconciliation can suspend.
        flush()
        await onReconnect?()
    }
}

