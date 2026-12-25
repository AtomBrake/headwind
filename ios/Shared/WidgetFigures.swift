import Foundation

// What the Home and Lock Screen widgets show (HeadwindWidgets), and where the app and the widgets keep it for each other. The widgets ask the
// server themselves, with the app's pairing; the last figures stay in the App Group, to show with their time when it can't be reached.

enum WidgetKind {
    static let food = "food", week = "week"
    /// The Watch only: opens the app to start a recording.
    static let start = "start"
}

/// The links a widget opens the app with, each to a tab. They only show a screen: any page or message can open one.
enum AppLink {
    static let today = URL(string: "headwind://today")!
    static let overview = URL(string: "headwind://overview")!
}

/// Today's calories and water, from GET /api/v1/today.
struct FoodFigures: Codable, Equatable, Sendable {
    var eaten: Double
    var goal: Double?
    var left: Double?
    var waterMl: Double
    var waterGoalMl: Double?

    /// How far round the calories ring goes; full with no goal once something is eaten, as on the Today screen.
    var caloriesShare: Double { min(max(eaten / max(goal ?? eaten, 1), 0), 1) }
    var waterShare: Double { min(max(waterMl / max(waterGoalMl ?? waterMl, 1), 0), 1) }
    var isOver: Bool { (left ?? 0) < 0 }
    /// "820 left" or "120 over"; with no goal, what's been eaten.
    var caloriesLine: String {
        guard let left else { return "\(Units.whole(eaten)) kcal" }
        return "\(Units.whole(abs(left))) kcal \(isOver ? "over" : "left")"
    }
    /// "1,250 / 2,000 ml", in millilitres whatever the units, as in the app.
    var waterLine: String { waterGoalMl.map { "\(Units.whole(waterMl)) / \(Units.whole($0)) ml" } ?? "\(Units.whole(waterMl)) ml" }
}

/// The week's totals for each sport group that has any, from GET /api/v1/overview: the past 7 days or the calendar week, as the server counts it.
struct WeekFigures: Codable, Equatable, Sendable {
    struct Group: Codable, Equatable, Identifiable, Sendable {
        var key: String
        var label: String
        var hasDistance: Bool
        var count: Int
        var distanceM: Double
        var movingS: Double
        var id: String { key }

        /// The distance, or the time for a sport without one. A swim's in metres or yards, as in the app.
        func amount(_ units: Units) -> String {
            guard hasDistance else { return Units.duration(seconds: movingS) }
            return key == "swim" ? units.distance(metres: distanceM, sport: .poolSwim) : units.distance(metres: distanceM)
        }
    }

    var title: String
    var groups: [Group]

    /// Time and activities add up across sports; a swim's metres and a ride's miles don't.
    var movingS: Double { groups.reduce(0) { $0 + $1.movingS } }
    var count: Int { groups.reduce(0) { $0 + $1.count } }
    /// "4:30", for a complication.
    var hours: String { String(format: "%d:%02d", Int(movingS) / 3600, Int(movingS) % 3600 / 60) }
    var countLine: String { count == 1 ? "1 activity" : "\(count) activities" }
}

/// The parts of the server's replies the widgets read (the app's own models have the rest).
enum WidgetReply {
    struct Ping: Decodable { var api: Int?; var units: String?; var featuresOff: [String]? }

    struct Today: Decodable {
        struct Eaten: Decodable { var calories: Double? }
        struct Goals: Decodable { var cal: Double?; var water: Double? }
        struct Remaining: Decodable { var calories: Double? }
        var date: String
        var eaten: Eaten?
        var goals: Goals?
        var remaining: Remaining?
        var waterMl: Double?
        var waterGoalMl: Double?

        var figures: FoodFigures {
            let eaten = eaten?.calories ?? 0
            return FoodFigures(eaten: eaten, goal: goals?.cal, left: remaining?.calories ?? goals?.cal.map { $0 - eaten }, waterMl: waterMl ?? 0,
                               waterGoalMl: waterGoalMl ?? goals?.water)
        }
    }

    struct Overview: Decodable {
        struct Period: Decodable { var label: String }
        struct Totals: Decodable { var count: Int; var distanceM: Double; var movingS: Double }
        struct Group: Decodable { var key: String; var label: String; var hasDistance: Bool?; var totals: [String: Totals] }
        var groups: [Group]
        var periods: [String: Period]?

        var figures: WeekFigures {
            WeekFigures(title: periods?["week"]?.label ?? "This week", groups: groups.compactMap { g in
                guard let t = g.totals["week"], t.count > 0 else { return nil }
                return .init(key: g.key, label: g.label, hasDistance: g.hasDistance ?? true, count: t.count, distanceM: t.distanceM, movingS: t.movingS)
            })
        }
    }
}

/// The App Group's folder: a small file for each kind of figure, and one for the server's settings, each with the server it came from. The app
/// and the widgets both write them, whole and in one go, so the later one stands.
struct WidgetStore: Sendable {
    struct Kept<Value: Codable & Sendable>: Codable, Sendable {
        var server: URL
        var at: Date
        var value: Value
    }
    /// How the figures are shown: the server's units, and what's switched off in its Settings → Features.
    struct Look: Codable, Equatable, Sendable {
        var units: String?
        var featuresOff: [String]
        var nutritionOff: Bool { featuresOff.contains("nutrition") }
    }

    var folder: URL?
    static var shared: WidgetStore { WidgetStore(folder: AppGroup.folder?.appending(path: "Widgets", directoryHint: .isDirectory)) }

    private func url(_ name: String) -> URL? { folder?.appending(path: "\(name).json") }

    private func write(_ value: some Encodable, as name: String) {
        guard let folder, let url = url(name) else { return }
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try? JSONEncoder().encode(value).write(to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    }

    private func readFile<T: Decodable>(_ name: String, as type: T.Type = T.self) -> T? {
        url(name).flatMap { try? Data(contentsOf: $0) }.flatMap { try? JSONDecoder().decode(T.self, from: $0) }
    }

    func save<V: Codable & Sendable>(_ value: V, as name: String, server: URL, at: Date) { write(Kept(server: server, at: at, value: value), as: name) }

    /// What was kept from this server; with nil (the pairing can't be read yet), from whichever it was.
    func kept<V: Codable & Sendable>(_ name: String, as type: V.Type = V.self, server: URL?) -> Kept<V>? {
        guard let kept: Kept<V> = readFile(name), server.map(kept.server.isSameServer) ?? true else { return nil }
        return kept
    }

    /// Whether this version of the app has been opened: until it has, a phone paired before looks unpaired to the widgets
    /// (KeychainPairingStore.load moves the pairing).
    var isOpened: Bool { url("opened").map { FileManager.default.fileExists(atPath: $0.path(percentEncoded: false)) } ?? false }
    func markOpened() { if !isOpened { write([true], as: "opened") } }

    func clear() {
        for name in [Self.food, Self.week, Self.look] { url(name).map { try? FileManager.default.removeItem(at: $0) } }
    }

    static let food = "food", week = "week", look = "look"
}

/// Why a widget has no figures to show.
enum WidgetMessage: Equatable, Sendable {
    case openApp, notPaired, revoked, nutritionOff, serverTooOld, locked, unreachable

    var title: String {
        switch self {
        case .openApp: "Open Headwind"
        case .notPaired, .revoked: "Not paired"
        case .nutritionOff: "Nutrition is off"
        case .serverTooOld: "Server too old"
        case .locked: "Locked"
        case .unreachable: "No connection"
        }
    }

    #if os(watchOS)
    /// The Watch gets its token from the iPhone app.
    var detail: String {
        switch self {
        case .openApp, .notPaired, .revoked: "Open Headwind on your iPhone."
        case .nutritionOff: "It is off on your server."
        case .serverTooOld: "Update Headwind on your server."
        case .locked: "Unlock your Watch."
        case .unreachable: "Headwind does not reply."
        }
    }
    #else
    var detail: String {
        switch self {
        case .openApp: "Open the app one time. Your figures then show here."
        case .notPaired: "Open Headwind to pair this phone with your server."
        case .revoked: "Your server does not accept this phone now. Open Headwind to pair it again."
        case .nutritionOff: "It is off in the Settings of your server, in Features."
        case .serverTooOld: "Update Headwind on your server."
        case .locked: "To see your figures, unlock your phone."
        case .unreachable: "Your figures show here when Headwind replies."
        }
    }
    #endif

    var symbol: String {
        switch self {
        case .openApp: "hand.tap"
        case .notPaired, .revoked: "link.badge.plus"
        case .nutritionOff: "fork.knife"
        case .serverTooOld: "exclamationmark.triangle"
        case .locked: "lock"
        case .unreachable: "wifi.slash"
        }
    }
}

enum WidgetContent<Figures: Equatable & Sendable>: Equatable, Sendable {
    /// `old`: the server couldn't be reached this time, so they show the time they're from.
    case figures(Figures, at: Date, old: Bool, units: String?)
    case message(WidgetMessage)

    /// The same later on, when figures that were up to date no longer are.
    var aged: Self {
        if case .figures(let f, let at, _, let units) = self { .figures(f, at: at, old: true, units: units) } else { self }
    }

    var isCurrent: Bool { if case .figures(_, _, old: false, _) = self { true } else { false } }
}

/// Works out what a widget shows: the server's answer, the last figures when it doesn't answer, or a message.
struct WidgetLoader: Sendable {
    /// Figures this new (the app has just been open) are shown without asking the server again.
    static let fresh: TimeInterval = 60
    /// iOS allows a widget a few dozen refreshes a day.
    static let every: TimeInterval = 30 * 60
    static let retry: TimeInterval = 15 * 60

    var store: WidgetStore = .shared
    var pairing: @Sendable () -> KeychainPairingStore.Reading = { KeychainPairingStore.shared.read() }
    var fetch: @Sendable (Pairing, String) async throws(AppError) -> Data = { pairing, path async throws(AppError) in
        try await APIClient(pairing: pairing).data(path)
    }
    var now: @Sendable () -> Date = { .now }

    func food() async -> WidgetContent<FoodFigures> {
        await load(WidgetStore.food, path: "today", needsNutrition: true) { (reply: WidgetReply.Today) in reply.figures }
    }

    func week() async -> WidgetContent<WeekFigures> {
        await load(WidgetStore.week, path: "overview", needsNutrition: false) { (reply: WidgetReply.Overview) in reply.figures }
    }

    private func load<Reply: Decodable, F: Codable & Equatable & Sendable>(_ name: String, path: String, needsNutrition: Bool,
                                                                          figures: (Reply) -> F) async -> WidgetContent<F> {
        let paired: Pairing
        switch pairing() {
        case .paired(let p): paired = p
        case .none: return .message(store.isOpened ? .notPaired : .openApp)
        case .locked: return last(name, server: nil, needsNutrition: needsNutrition, or: .locked)
        }
        let server = paired.server, now = now()
        if let kept = store.kept(name, as: F.self, server: server), abs(now.timeIntervalSince(kept.at)) < Self.fresh {
            return last(name, server: server, needsNutrition: needsNutrition, or: .unreachable, old: false)
        }
        do throws(AppError) {
            async let pingData = fetched(paired, "ping")
            async let data = fetched(paired, path)
            let ping: WidgetReply.Ping = try Self.decode(try await pingData.get())
            guard (ping.api ?? 0) >= APIClient.minimumAPI else { return .message(.serverTooOld) }
            let look = WidgetStore.Look(units: ping.units, featuresOff: ping.featuresOff ?? [])
            store.save(look, as: WidgetStore.look, server: server, at: now)
            if needsNutrition, look.nutritionOff { return .message(.nutritionOff) }
            let value = figures(try Self.decode(try await data.get()))
            store.save(value, as: name, server: server, at: now)
            return .figures(value, at: now, old: false, units: look.units)
        } catch {
            if case .unauthorised = error { return .message(.revoked) }
            return last(name, server: server, needsNutrition: needsNutrition, or: .unreachable)
        }
    }

    /// As a Result, since `async let` loses a typed error.
    private func fetched(_ pairing: Pairing, _ path: String) async -> Result<Data, AppError> {
        do throws(AppError) { return .success(try await fetch(pairing, path)) } catch { return .failure(error) }
    }

    private static func decode<T: Decodable>(_ data: Data) throws(AppError) -> T {
        do { return try JSONDecoder.headwind.decode(T.self, from: data) } catch { throw .unexpectedResponse }
    }

    private func last<F: Codable & Equatable & Sendable>(_ name: String, server: URL?, needsNutrition: Bool, or message: WidgetMessage,
                                                         old: Bool = true) -> WidgetContent<F> {
        let look = store.kept(WidgetStore.look, as: WidgetStore.Look.self, server: server)?.value
        if needsNutrition, look?.nutritionOff == true { return .message(.nutritionOff) }
        guard let kept = store.kept(name, as: F.self, server: server) else { return .message(message) }
        return .figures(kept.value, at: kept.at, old: old, units: look?.units)
    }

    /// When to ask again: sooner after a miss, and just after midnight, when the day's figures start again.
    static func next(after now: Date, current: Bool, calendar: Calendar = .current) -> Date {
        let later = now.addingTimeInterval(current ? every : retry)
        return midnight(after: now, calendar: calendar).map { min(later, $0.addingTimeInterval(60)) } ?? later
    }

    static func midnight(after now: Date, calendar: Calendar = .current) -> Date? {
        calendar.date(byAdding: .day, value: 1, to: calendar.startOfDay(for: now))
    }

    /// The time old figures are from: "at 21:40", with the day once it isn't today ("Wed 21:40"), or the date after a week.
    static func time(of at: Date, now: Date, calendar: Calendar = .current, locale: Locale = .current) -> String {
        var style = Date.FormatStyle(locale: locale, calendar: calendar, timeZone: calendar.timeZone)
        if calendar.isDate(at, inSameDayAs: now) { return at.formatted(style.hour().minute()) }
        let days = calendar.dateComponents([.day], from: calendar.startOfDay(for: at), to: calendar.startOfDay(for: now)).day ?? 0
        style = days < 7 ? style.weekday(.abbreviated).hour().minute() : style.day().month(.abbreviated)
        return at.formatted(style)
    }
}
