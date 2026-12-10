import Foundation

public enum ChargingStartTime {
    public static func string(_ date: Date, locale: Locale = .autoupdatingCurrent,
                              timeZone: TimeZone = .autoupdatingCurrent) -> String {
        let formatter = DateFormatter()
        formatter.locale = locale
        formatter.timeZone = timeZone
        formatter.setLocalizedDateFormatFromTemplate("EEEEjmz")
        return formatter.string(from: date)
    }
}
