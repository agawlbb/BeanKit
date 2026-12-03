import Foundation

/// Each feature replaces only its own application-context namespace.
public enum CompanionContext {
    public static let alarmKey = "alarmBeans"
    public static func replacingBeanKit(_ value: [String: Any], in previous: [String: Any]) -> [String: Any] {
        var next = value
        if let alarm = previous[alarmKey] as? Data { next[alarmKey] = alarm }
        return next
    }
    public static func replacingAlarms(_ value: Data, in previous: [String: Any]) -> [String: Any] {
        var next = previous
        next[alarmKey] = value
        return next
    }
    public static func isAlarm(_ value: [String: Any]) -> Bool { value[alarmKey] != nil }
}
