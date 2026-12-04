import Foundation
import UserNotifications
import BeanKitCore

enum MessageNotifications {
    static let category = "BEANKIT_MESSAGE"
    static let markRead = "BEANKIT_MARK_READ"
    static let group = "group.dev.fancontrol.watch.alarms"
    static func register() {
        let center = UNUserNotificationCenter.current()
        let action = UNNotificationAction(identifier: markRead, title: "Mark Read", options: [])
        let category = UNNotificationCategory(identifier: category, actions: [action], intentIdentifiers: [], options: [])
        center.getNotificationCategories { existing in
            center.setNotificationCategories(Set(existing.filter { $0.identifier != category.identifier }).union([category]))
        }
    }
    static func message(_ content: UNNotificationContent, deliveredAt: Date = Date()) -> (String, AppMessage)? {
        guard let hint = content.userInfo["fancontrol"] as? [String: Any],
              hint["notification"] as? Bool == true,
              let watch = hint["watch_id"] as? String,
              let id = hint["update_id"] as? String, !id.isEmpty, id.utf8.count <= 256 else { return nil }
        let received = Int64(deliveredAt.timeIntervalSince1970 * 1000)
        let sent = (hint["sent_at_ms"] as? NSNumber)?.int64Value ?? received
        return (watch, AppMessage(id: id, title: content.title, message: content.body, atMS: min(sent, received)))
    }
    #if os(iOS)
    static var store: MessageStore? {
        #if DEBUG && targetEnvironment(simulator)
        if ProcessInfo.processInfo.arguments.contains("--preview-companion") {
            return MessageStore(root: FileManager.default.temporaryDirectory.appendingPathComponent("BeanKitPreviewMessages"))
        }
        #endif
        return FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: group)
            .map { MessageStore(root: $0.appendingPathComponent("Messages", isDirectory: true)) }
    }
    #endif
}
