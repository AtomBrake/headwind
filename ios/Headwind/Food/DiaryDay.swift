import Foundation

/// The diary's days, as the server writes them ("2026-12-24"): calendar days with no time zone, always Gregorian whatever calendar the phone shows.
enum DiaryDay {
    private static func gregorian(_ calendar: Calendar) -> Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = calendar.timeZone
        return c
    }

    static func text(_ date: Date, calendar: Calendar = .current) -> String {
        let c = gregorian(calendar).dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0)
    }

    /// Noon, so that no clock change moves it to another day.
    static func date(_ day: String, calendar: Calendar = .current) -> Date? {
        let parts = day.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3 else { return nil }
        return gregorian(calendar).date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2], hour: 12))
    }

    static func move(_ day: String, by days: Int, calendar: Calendar = .current) -> String {
        guard let date = date(day, calendar: calendar), let moved = gregorian(calendar).date(byAdding: .day, value: days, to: date) else { return day }
        return text(moved, calendar: calendar)
    }

    /// "Today", "Yesterday" or "22 Dec", as the Nutrition page names a day (nutrition.js, fmtDateLabel).
    static func label(_ day: String, today: String, calendar: Calendar = .current) -> String {
        if day == today { return "Today" }
        if day == move(today, by: -1, calendar: calendar) { return "Yesterday" }
        guard let date = date(day, calendar: calendar) else { return day }
        var style = Date.FormatStyle.dateTime.day().month(.abbreviated)
        style.timeZone = calendar.timeZone
        return date.formatted(style)
    }
}
