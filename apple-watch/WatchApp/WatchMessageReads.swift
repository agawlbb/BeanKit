import Foundation
import WatchConnectivity
import UserNotifications
import BeanKitCore

/// Message receipts have their own namespace; they never enter the alarm or command outboxes.
@MainActor final class WatchMessageReads {
    static let shared = WatchMessageReads()
    private let defaults = UserDefaults.standard
    private let key = "messageReadOutbox"
    private var pending: [MessageReadReceipt] {
        get { (defaults.data(forKey: key).flatMap { try? JSONDecoder().decode([MessageReadReceipt].self, from: $0) }) ?? [] }
        set { defaults.set(try? JSONEncoder().encode(newValue), forKey: key) }
    }
    func markRead(_ notification: UNNotification) {
        guard let c = Vault.load(), let (watch, message) = MessageNotifications.message(notification.request.content, deliveredAt: notification.date),
              watch == c.watch_id else { return }
        var entries = pending.filter { $0.watchID == watch }
        let now = Int64(Date().timeIntervalSince1970 * 1000)
        let previous = entries.first { $0.id == message.id }?.readAtMS ?? now
        entries.removeAll { $0.id == message.id }
        entries.append(MessageReadReceipt(watchID: watch, id: message.id, readAtMS: min(now, previous)))
        pending = entries // Durable before handing control back to watchOS.
        flush()
    }
    func acknowledge(_ data: Data) {
        guard let receipt = try? JSONDecoder().decode(MessageReadReceipt.self, from: data),
              receipt.matches(watchID: Vault.load()?.watch_id) else { return }
        pending = pending.filter { $0 != receipt }
    }
    func flush() {
        let watchID = Vault.load()?.watch_id
        let entries = pending.filter { $0.matches(watchID: watchID) }
        pending = entries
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
