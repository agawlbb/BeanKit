import Foundation
import UserNotifications
import BeanKitCore

final class NotificationService: UNNotificationServiceExtension {
    private let lock = NSLock()
    private var completion: ((UNNotificationContent) -> Void)?
    private var best: UNNotificationContent?

    override func didReceive(_ request: UNNotificationRequest, withContentHandler contentHandler: @escaping (UNNotificationContent) -> Void) {
        lock.lock(); completion = contentHandler; best = request.content; lock.unlock()
        if let content = request.content.mutableCopy() as? UNMutableNotificationContent,
           let (watch, message) = MessageNotifications.message(content), let store = MessageNotifications.store {
            do {
                try store.transaction { state in
                    let now = Int64(Date().timeIntervalSince1970 * 1000)
                    state.inbox.expire(now: now)
                    guard state.watchID == watch, message.at_ms >= state.acceptAfterMS else { return }
                    _ = state.inbox.receive(message, now: now)
                    content.badge = NSNumber(value: state.inbox.unreadCount)
                    content.categoryIdentifier = MessageNotifications.category
                }
                lock.lock(); best = content; lock.unlock()
            } catch { /* Deliver the original alert; app reconciles storage on its next execution. */ }
        }
        finish()
    }
    override func serviceExtensionTimeWillExpire() { finish() }
    private func finish() {
        lock.lock()
        let callback = completion; let content = best
        completion = nil
        lock.unlock()
        if let callback, let content { callback(content) }
    }
}
