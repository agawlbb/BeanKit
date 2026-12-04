import Foundation
import WatchConnectivity
import UserNotifications
import BeanKitCore
import OSLog

/// Message receipts have their own namespace; they never enter the alarm or command outboxes.
@MainActor final class WatchMessageReads {
    static let shared = WatchMessageReads()
    private let outbox = MessageReadOutbox(root: URL.applicationSupportDirectory.appendingPathComponent("MessageReads"))
    private let logger = Logger(subsystem: "dev.fancontrol.watch", category: "MessageReads")
    @discardableResult func markRead(_ notification: UNNotification) -> Bool {
        guard let c = Vault.load(), let (watch, message) = MessageNotifications.message(notification.request.content, deliveredAt: notification.date),
              watch == c.watch_id else { return false }
        let now = Int64(Date().timeIntervalSince1970 * 1000)
        do { try outbox.enqueue(MessageReadReceipt(watchID: watch, id: message.id, readAtMS: now)) }
        catch { logger.error("Read receipt could not be persisted"); return false }
        flush()
        return true
    }
    func acknowledge(_ data: Data) {
        guard let receipt = try? JSONDecoder().decode(MessageReadReceipt.self, from: data),
              receipt.matches(watchID: Vault.load()?.watch_id) else { return }
        do { try outbox.acknowledge(receipt) }
        catch { logger.error("Read receipt acknowledgment could not be persisted") }
    }
    func flush() {
        let watchID = Vault.load()?.watch_id
        guard let entries = try? outbox.pending(watchID: watchID) else {
            logger.error("Read receipts unavailable"); return
        }
        let session = WCSession.default
        guard session.activationState == .activated else { return }
        for receipt in entries {
            guard let data = try? JSONEncoder().encode(receipt) else { continue }
            if !session.outstandingUserInfoTransfers.contains(where: { ($0.userInfo["message_read"] as? Data) == data }) {
                session.transferUserInfo(["message_read": data])
            }
            if session.isReachable {
                session.sendMessage(["message_read": data], replyHandler: { reply in
                    guard let ack = reply["message_read_ack"] as? Data else { return }
                    Task { @MainActor in self.acknowledge(ack) }
                }, errorHandler: { _ in })
            }
        }
    }
}
