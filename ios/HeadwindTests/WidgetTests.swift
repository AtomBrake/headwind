import Foundation
import Security
import Testing
@testable import Headwind

private let server = URL(string: "https://bike.example.com")!
private let pairing = Pairing(server: server, token: "hw_TestOnlyNotARealToken0123456789abcdefghij")
private let noon = Date(timeIntervalSince1970: 1_798_113_600)       // 24 December 2026, 12:00 UTC

private var utc: Calendar {
    var c = Calendar(identifier: .gregorian)
    c.timeZone = TimeZone(identifier: "UTC")!
    return c
}

private func makeStore() -> WidgetStore {
    WidgetStore(folder: FileManager.default.temporaryDirectory.appending(path: "widgets \(UUID().uuidString)", directoryHint: .isDirectory))
}

private let today = #"{"date":"2026-12-24","eaten":{"calories":1380},"goals":{"cal":2200,"water":2000},"remaining":{"calories":820},"water_ml":1250,"water_goal_ml":2000,"entries":[]}"#
private let overview = """
{"groups":[{"key":"ride","label":"Cycling","style":"speed","has_distance":true,"totals":{"week":{"count":2,"distance_m":80000,"moving_s":10800,"elev_m":1,"calories":1}}},
{"key":"swim","label":"Swimming","has_distance":true,"totals":{"week":{"count":1,"distance_m":1500,"moving_s":1800,"elev_m":0,"calories":1}}},
{"key":"Yoga","label":"Yoga","has_distance":false,"totals":{"week":{"count":0,"distance_m":0,"moving_s":0,"elev_m":0,"calories":0}}}],
"weekly_all":[],"periods":{"week":{"label":"Past 7 days","short":"7 days","dates":"18–24 Dec","from":"x","to":"y"}}}
"""

private func loader(_ store: WidgetStore, reading: KeychainPairingStore.Reading = .paired(pairing), units: String = "metric", off: String = "[]", api: Int = 24,
                    at: Date = noon, fail: AppError? = nil) -> WidgetLoader {
    let box = Failure(error: fail)
    return WidgetLoader(store: store, pairing: { reading }, fetch: { _, path async throws(AppError) in
        if let error = box.error { throw error }
        switch path {
        case "ping": return Data(#"{"api":\#(api),"units":"\#(units)","features_off":\#(off)}"#.utf8)
        case "today": return Data(today.utf8)
        default: return Data(overview.utf8)
        }
    }, now: { at })
}

private struct Failure: @unchecked Sendable { var error: AppError? }
private let offline = AppError.networkError(underlying: URLError(.notConnectedToInternet))

struct WidgetLoaderTests {
    private let food = FoodFigures(eaten: 1380, goal: 2200, left: 820, waterMl: 1250, waterGoalMl: 2000)

    @Test func showsTodaysFigures() async {
        let content = await loader(makeStore()).food()
        #expect(content == .figures(food, at: noon, old: false, units: "metric"))
        #expect(food.waterLine == "\(1250.formatted()) / \(2000.formatted()) ml")
        #expect(food.caloriesLine == "820 kcal left")
        #expect(FoodFigures(eaten: 2320, goal: 2200, left: -120, waterMl: 0, waterGoalMl: nil).caloriesLine == "120 kcal over")
    }

    @Test func offlineShowsTheLastFiguresWithTheirTime() async {
        let store = makeStore()
        _ = await loader(store).food()
        let later = await loader(store, at: noon.addingTimeInterval(7200), fail: offline).food()
        #expect(later == .figures(food, at: noon, old: true, units: "metric"))
        // Also for a proxy's error, or a login page
        let proxy = await loader(store, at: noon.addingTimeInterval(7200), fail: .serverError(status: 502, message: nil)).food()
        #expect(proxy == later)
    }

    @Test func offlineWithNothingKeptSaysSo() async {
        #expect(await loader(makeStore(), fail: offline).food() == .message(.unreachable))
        #expect(await loader(makeStore(), fail: offline).week() == .message(.unreachable))
    }

    @Test func anotherServersFiguresArentShown() async {
        let store = makeStore()
        store.save(food, as: WidgetStore.food, server: URL(string: "https://other.example.com")!, at: noon)
        #expect(await loader(store, fail: offline).food() == .message(.unreachable))
    }

    @Test func unpairedRevokedLockedAndNotYetOpened() async {
        let store = makeStore()
        #expect(await loader(store, reading: .none).food() == .message(.openApp))
        store.markOpened()
        #expect(await loader(store, reading: .none).food() == .message(.notPaired))
        #expect(await loader(store, fail: .unauthorised).food() == .message(.revoked))
        #expect(await loader(store, reading: .locked).food() == .message(.locked))
        _ = await loader(store).food()
        #expect(await loader(store, reading: .locked).food() == .figures(food, at: noon, old: true, units: "metric"))
    }

    @Test func nutritionSwitchedOffHidesTheFoodAndNotTheWeek() async {
        let store = makeStore(), off = #"["nutrition"]"#
        #expect(await loader(store, off: off).food() == .message(.nutritionOff))
        #expect(await loader(store, off: off, fail: offline).food() == .message(.nutritionOff))
        guard case .figures = await loader(store, off: off).week() else { Issue.record("no week"); return }
    }

    @Test func anOldServerSaysSo() async {
        #expect(await loader(makeStore(), api: 2).week() == .message(.serverTooOld))
    }

    @Test func theWeekHasEachSportsTotalsInTheServersUnits() async throws {
        guard case .figures(let week, _, let old, let units) = await loader(makeStore(), units: "imperial").week() else {
            Issue.record("no figures"); return
        }
        #expect(!old)
        #expect(week.title == "Past 7 days")
        #expect(week.groups.map(\.key) == ["ride", "swim"])          // nothing done, no row
        #expect(week.movingS == 12600 && week.count == 3)
        #expect(week.groups.map { $0.amount(Units(system: units)) } == ["49.7 mi", Units(system: "imperial").distance(metres: 1500, sport: .poolSwim)])
        #expect(week.groups[0].amount(Units(system: "metric")) == "80.0 km")
    }

    @Test func figuresTheAppHasJustWrittenAreUsedAsTheyAre() async {
        let store = makeStore()
        store.save(WidgetStore.Look(units: "metric", featuresOff: []), as: WidgetStore.look, server: server, at: noon)
        store.save(food, as: WidgetStore.food, server: server, at: noon.addingTimeInterval(-30))
        // The server isn't asked: it would have failed
        #expect(await loader(store, fail: offline).food() == .figures(food, at: noon.addingTimeInterval(-30), old: false, units: "metric"))
    }

    @Test func readsTheAppsOwnFixtures() throws {
        func fixture(_ name: String) throws -> Data {
            try Data(contentsOf: #require(Bundle(for: BundleToken.self).url(forResource: name, withExtension: "json")))
        }
        let decoder = JSONDecoder.headwind
        let food = try decoder.decode(WidgetReply.Today.self, from: fixture("today")).figures
        let app = try decoder.decode(Today.self, from: fixture("today")).figures
        #expect(food == app)
        let week = try decoder.decode(WidgetReply.Overview.self, from: fixture("overview")).figures
        #expect(week.groups.map(\.key) == ["ride", "foot"])
        #expect(week.title == "This week")                  // from a server that doesn't say what its week is
    }

    @Test func asksAgainInHalfAnHourSoonerAfterAMissAndAtMidnight() {
        #expect(WidgetLoader.next(after: noon, current: true, calendar: utc) == noon.addingTimeInterval(1800))
        #expect(WidgetLoader.next(after: noon, current: false, calendar: utc) == noon.addingTimeInterval(900))
        let late = noon.addingTimeInterval(11.9 * 3600)
        #expect(WidgetLoader.next(after: late, current: true, calendar: utc) == noon.addingTimeInterval(12 * 3600 + 60))
    }

    @Test func theTimeHasItsDayOnceItIsntToday() {
        let gb = Locale(identifier: "en_GB")
        func time(_ hoursLater: Double) -> String { WidgetLoader.time(of: noon, now: noon.addingTimeInterval(hoursLater * 3600), calendar: utc, locale: gb) }
        #expect(time(2) == "12:00")
        #expect(time(13).contains("Thu") && time(13).contains("12:00"))
        #expect(time(24 * 8) == "24 Dec")
    }
}

private final class BundleToken {}

@MainActor
struct WidgetFeedTests {
    private func diary(_ water: Int) throws -> Today {
        try JSONDecoder.headwind.decode(Today.self, from: Data(today.replacingOccurrences(of: #""water_ml":1250"#, with: #""water_ml":\#(water)"#).utf8))
    }

    @Test func theLatestFoodIsKeptUnlessTheWidgetsIsNewer() throws {
        let store = makeStore()
        var reloads: [String] = []
        let feed = WidgetFeed(store: store, isLocked: { false }) { reloads.append($0) }
        func water() -> Double? { store.kept(WidgetStore.food, as: FoodFigures.self, server: server)?.value.waterMl }
        feed.food(try diary(500), at: noon, waiting: false, server: server)
        #expect(water() == 500 && reloads == [WidgetKind.food])
        feed.food(try diary(500), at: noon, waiting: false, server: server)
        #expect(reloads.count == 1)
        feed.food(try diary(250), at: noon.addingTimeInterval(-60), waiting: false, server: server)
        #expect(water() == 500)                                                             // the widget has asked since
        feed.food(try diary(750), at: noon.addingTimeInterval(-60), waiting: true, server: server)
        #expect(water() == 750)                                                             // logged with no signal
    }

    @Test func unpairingClearsTheFigures() throws {
        let store = makeStore(), feed = WidgetFeed(store: store, isLocked: { false }) { _ in }
        feed.food(try diary(500), at: noon, waiting: false, server: server)
        WidgetFeed(store: store, isLocked: { true }) { _ in }.use(nil, info: nil)
        #expect(store.kept(WidgetStore.food, as: FoodFigures.self, server: server) != nil)
        feed.use(nil, info: nil)
        #expect(store.kept(WidgetStore.food, as: FoodFigures.self, server: nil) == nil)
        #expect(store.isOpened)
    }

    @Test func aWidgetsLinkOpensItsTabAndAPairingLinkNone() {
        #expect(AppTab(link: AppLink.today) == .today)
        #expect(AppTab(link: AppLink.overview) == .overview)
        #expect(AppTab(link: URL(string: "headwind://record")!) == nil)
        #expect(AppTab(link: URL(string: "headwind://pair?u=https%3A%2F%2Fa.example&t=hw_x")!) == nil)
    }
}

/// On the simulator's real Keychain, under names of their own.
@Suite(.serialized)
struct SharedKeychainTests {
    private let service = "io.github.atombrake.headwind.tests.\(UUID().uuidString)"
    private var old: KeychainPairingStore { KeychainPairingStore(service: service) }
    private var shared: KeychainPairingStore { KeychainPairingStore(service: service, group: AppGroup.id) }

    @Test func theAppGroupIsThere() { #expect(AppGroup.folder != nil) }

    @Test func aPhonePairedBeforeStaysPairedAndTheWidgetsCanReadIt() {
        defer { shared.clear() }
        old.save(pairing)
        #expect(shared.read() == .none)                     // what a widget sees before the updated app is opened
        #expect(shared.load() == pairing)
        #expect(shared.read() == .paired(pairing))
        #expect(shared.load() == pairing)
        #expect(copies() == 1)                              // moved, not copied
    }

    @Test func withoutTheAppGroupThePairingStaysWhereItIs() {
        let unsigned = KeychainPairingStore(service: service, group: "group.not.in.the.entitlements")
        defer { old.clear() }
        old.save(pairing)
        #expect(unsigned.load() == pairing)
        #expect(old.load() == pairing)
        let other = Pairing(server: URL(string: "https://new.example.com")!, token: pairing.token)
        unsigned.save(other)
        #expect(unsigned.load() == other)
    }

    @Test func pairingAgainReplacesItAndUnpairingRemovesEveryCopy() {
        old.save(pairing)
        let other = Pairing(server: URL(string: "https://new.example.com")!, token: pairing.token)
        shared.save(other)
        #expect(shared.load() == other && copies() == 1)
        shared.clear()
        #expect(shared.load() == nil && copies() == 0)
    }

    private func copies() -> Int {
        var result: CFTypeRef?
        SecItemCopyMatching([kSecClass: kSecClassGenericPassword, kSecAttrService: service, kSecReturnAttributes: true, kSecMatchLimit: kSecMatchLimitAll] as CFDictionary,
                            &result)
        return (result as? [Any])?.count ?? 0
    }
}

struct ComplicationTests {
    @Test func theTimeOfTheWeekIsShort() {
        let week = { (s: Double) in WeekFigures(title: "This week", groups: [.init(key: "ride", label: "Cycling", hasDistance: true, count: 1, distanceM: 0, movingS: s)]) }
        #expect(week(16_200).hours == "4:30" && week(59).hours == "0:00" && week(40_140).hours == "11:09")
        #expect(WeekFigures(title: "This week", groups: []).hours == "0:00")
    }

    /// The Watch app was updated: its token moves to where the complications can read it, and the Watch keeps it.
    @Test func theWatchHasATokenStoreOfItsOwn() {
        #expect(KeychainPairingStore.watch.service != KeychainPairingStore.shared.service && KeychainPairingStore.watch.group == AppGroup.id)
    }
}
