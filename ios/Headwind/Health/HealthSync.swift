import CoreLocation
import Foundation
import HealthKit
import Observation

/// What Headwind can read from Apple Health, each turned on by itself or all at once: HealthKit asks for each permission only when it's
/// turned on, and the user can refuse some and keep the rest. (HealthKit never says whether read access was granted; a refused type simply has no data.)
enum HealthMetric: String, CaseIterable, Identifiable, Codable, Sendable {
    case steps, restingHeartRate, hrv, sleep, vitals, weight, bodyFat, activeEnergy, restingEnergy, workouts

    var id: Self { self }

    var title: String {
        switch self {
        case .steps: "Steps"
        case .restingHeartRate: "Resting heart rate"
        case .hrv: "Heart rate variability"
        case .sleep: "Sleep"
        case .vitals: "Vitals in the night"
        case .weight: "Weight"
        case .bodyFat: "Body fat"
        case .activeEnergy: "Active calories"
        case .restingEnergy: "Resting calories"
        case .workouts: "Workouts from other apps"
        }
    }

    var detail: String {
        switch self {
        case .steps: "The total for the day. iPhone and Watch count the same step only one time. Headwind uses only one source for the steps, which you can select on the Steps page on the web."
        case .restingHeartRate: "For the recovery card and the AI coach."
        case .hrv: "The readings of your night, for your readiness, and the average of the day. Headwind also reads your sleep, to know when the night was. Apple measures SDNN, and Garmin measures RMSSD. Thus Headwind keeps the two figures separate."
        case .sleep: "The time asleep each night, with the date of the morning when it ends. If the Watch recorded them, also deep, core and REM sleep and the time awake."
        case .vitals: "Breathing rate, blood oxygen, wrist temperature and breathing disturbances, if your Watch records them. Headwind also reads your sleep, to know when the night was."
        case .weight: "Weigh-ins from a smart scale. They never replace a manual or Garmin entry for the same day."
        case .bodyFat: "From a smart scale, on days with no other reading."
        case .activeEnergy: "With resting calories, this gives the calories burned on a day with no Garmin data."
        case .restingEnergy: "With active calories, this gives the calories burned on a day with no Garmin data."
        case .workouts: "Rides, runs, swims and sessions recorded by Apple's Workout app, Peloton and others, with their route and heart rate."
        }
    }

    var objectTypes: Set<HKObjectType> {
        switch self {
        case .steps: [HKQuantityType(.stepCount)]
        case .restingHeartRate: [HKQuantityType(.restingHeartRate)]
        case .hrv: [HKQuantityType(.heartRateVariabilitySDNN), HKCategoryType(.sleepAnalysis)]
        case .sleep: [HKCategoryType(.sleepAnalysis)]
        case .vitals: Set(Self.vitalTypes).union([HKCategoryType(.sleepAnalysis)])
        case .weight: [HKQuantityType(.bodyMass)]
        case .bodyFat: [HKQuantityType(.bodyFatPercentage)]
        case .activeEnergy: [HKQuantityType(.activeEnergyBurned)]
        case .restingEnergy: [HKQuantityType(.basalEnergyBurned)]
        case .workouts: [HKObjectType.workoutType(), HKSeriesType.workoutRoute(), HKQuantityType(.heartRate),
                         HKQuantityType(.distanceCycling), HKQuantityType(.distanceWalkingRunning), HKQuantityType(.distanceSwimming),
                         HKQuantityType(.activeEnergyBurned)]
        }
    }

    /// The switches in the server's Settings → Features the figure is for: Settings shows it while one of them is on. None for workouts,
    /// which are activities and always go up.
    var features: [Feature] {
        switch self {
        case .steps: [.steps]
        case .restingHeartRate, .hrv, .sleep, .vitals: [.recovery]
        case .weight, .bodyFat: [.weight, .nutrition]           // Nutrition's page logs weigh-ins too
        case .activeEnergy, .restingEnergy: [.nutrition]        // the day's burn, for the calorie goals
        case .workouts: []
        }
    }

    /// What the server takes the daily figures for (POST /api/v1/health/days, services/features.ENDPOINTS).
    static let dayFeatures: [Feature] = [.steps, .weight, .recovery, .nutrition]

    /// The type of its samples.
    var sampleType: HKSampleType {
        switch self {
        case .steps: HKQuantityType(.stepCount)
        case .restingHeartRate: HKQuantityType(.restingHeartRate)
        case .hrv: HKQuantityType(.heartRateVariabilitySDNN)
        case .sleep: HKCategoryType(.sleepAnalysis)
        case .vitals: HKQuantityType(.respiratoryRate)
        case .weight: HKQuantityType(.bodyMass)
        case .bodyFat: HKQuantityType(.bodyFatPercentage)
        case .activeEnergy: HKQuantityType(.activeEnergyBurned)
        case .restingEnergy: HKQuantityType(.basalEnergyBurned)
        case .workouts: HKObjectType.workoutType()
        }
    }

    /// Everything observed for it. A workout's route is saved after the workout itself, sometimes long after, and can't be seen in the workout.
    /// The figures of the night also need its sleep, which the Watch can send after them.
    var observedTypes: [HKSampleType] {
        switch self {
        case .workouts: [sampleType, HKSeriesType.workoutRoute()]
        case .hrv: [sampleType, HKCategoryType(.sleepAnalysis)]
        case .vitals: Self.vitalTypes + [HKCategoryType(.sleepAnalysis)]
        default: [sampleType]
        }
    }

    /// What the Watch measures during sleep. Breathing disturbances came with iOS 18.
    static var vitalTypes: [HKSampleType] {
        var out: [HKSampleType] = [HKQuantityType(.respiratoryRate), HKQuantityType(.oxygenSaturation), HKQuantityType(.appleSleepingWristTemperature)]
        if #available(iOS 18.0, *) { out.append(HKQuantityType(.appleSleepingBreathingDisturbances)) }
        return out
    }
}

/// One day's figure for POST /api/v1/health/days (services/health.py METRICS).
struct HealthDay: Encodable, Equatable, Sendable {
    var date: String
    var metric: String
    var value: Double
}

/// What a look at Apple Health's workouts found, for Settings. HealthKit hides data it isn't allowed to share rather than saying so, so a full
/// look (the first, or after going further back) that finds no other app's workouts gets a warning.
struct WorkoutCheck: Equatable, Sendable {
    var full = false
    /// Headwind's own, left out: already on the server.
    var own = 0
    /// Other apps' workouts, by the app's name.
    var sources: [String: Int] = [:]
    var sent = 0
    /// On the server already (sent before, set aside behind another recording of it, or deleted there): their routes weren't read.
    var already = 0
    /// On the server already with no track, and given the route Apple Health has had since.
    var routes = 0
    var unsupported = 0
    var tooShort = 0
    var refused = 0
    var refusal: String?

    var others: Int { sources.values.reduce(0, +) }

    var summary: String {
        guard others > 0 else { return "None from other apps" + (own > 0 ? " (\(own) of Headwind's own)" : "") }
        let from = sources.sorted { ($0.value, $1.key) > ($1.value, $0.key) }.map { "\($0.key) \($0.value)" }.joined(separator: ", ")
        let outcomes = [(sent, "sent"), (routes, "got a route that came later"), (already, "already on the server"), (unsupported, "of a sport that Headwind does not have"), (tooShort, "shorter than one minute"),
                        (refused, "not accepted by the server")].filter { $0.0 > 0 }.map { "\($0.0) \($0.1)" }
        return from + (outcomes.isEmpty ? "" : ": " + outcomes.joined(separator: ", "))
    }

    /// Something the user should look at, or nil.
    func warning(backfillDays days: Int) -> String? {
        if refused > 0 {
            return "Your server did not accept \(refused) workout\(refused == 1 ? "" : "s") from Apple Health" + (refusal.map { ": \($0)" } ?? ".")
        }
        guard full, others == 0 else { return nil }
        let span = days >= 365 ? "\(days / 365) year\(days >= 730 ? "s" : "")" : "\(days) days"
        return "Apple Health gave Headwind no workouts from other apps in the last \(span). If you have some, look in the Health app: "
            + "Sharing → Apps → Headwind, and set Workouts to on."
    }
}

/// A workout as plain values, for choosing which to look at again for a route (`HealthSync.worthARouteCheck`).
struct WorkoutFacts: Sendable {
    var id: String              // its client id
    var source: String          // the bundle id of the app that saved it
    var sport: Sport?
    var end: Date
    var duration: TimeInterval
}

/// What the server says of some client ids: those it has, and those of them it has with no track and would take one for (nil from a server
/// before api 15, which can't add one).
struct SentWorkouts: Decodable, Equatable, Sendable {
    var known: Set<String> = []
    var trackless: Set<String>?

    private enum CodingKeys: String, CodingKey { case known, trackless = "noTrack" }     // no_track, as JSONDecoder.headwind reads it
}

/// A sleep analysis sample as plain values, for `HealthSync.stages`: its HKCategoryValueSleepAnalysis, the source that wrote it, and whether
/// that's an Apple Watch.
struct SleepSample: Equatable, Sendable {
    var start: Date
    var end: Date
    var value: Int
    var source: String
    var watch: Bool
}

/// Reads Apple Health on the iPhone and sends it to the server: daily steps, resting heart rate, HRV, sleep, weight, body fat and calories
/// (POST /api/v1/health/days, safe to send twice), and, if turned on, workouts recorded by other apps (uploaded as Headwind's own
/// recordings are, with an `ah_` client id so a second sync can't add one twice). Headwind's own workouts (the Watch saves every one to
/// Health) are left out.
///
/// An app saves a workout before its route, so a workout can go up with none and its route turn up here later. Each sync looks again at the
/// last `routeWindow` of outdoor workouts not yet known to have a track on the server (`recheckRoutes`), and new routes are observed as
/// workouts are, so where HealthKit wakes the app for them that happens in the background. The route goes up under the same client id, and
/// the server adds it to the activity it has.
///
/// Fresh data arrives through observer queries with background delivery (set up at launch, as HealthKit requires), plus a sync whenever the
/// app comes to the foreground. The first sync goes back `backfillDays`; later ones from two days before the last, to catch late Watch data.
@MainActor
@Observable
final class HealthSync {
    private(set) var enabled: Set<HealthMetric>
    private(set) var syncing = false
    private(set) var lastSync: Date?
    private(set) var lastError: String?
    /// Workouts from other apps sent so far, and what the last look that found any (or looked at everything) made of them.
    private(set) var workoutsSent: Int
    private(set) var workoutCheck: WorkoutCheck?
    /// How far back the first sync goes. Going further back later sends the extra days (and looks at every workout again; the server
    /// keeps one copy of each).
    var backfillDays: Int {
        didSet {
            defaults.set(backfillDays, forKey: Keys.backfill)
            if backfillDays > oldValue { lookAgain() }
        }
    }

    static let backfillChoices = [30, 90, 365, 1095]
    static var isAvailable: Bool { HKHealthStore.isHealthDataAvailable() }

    @ObservationIgnored private let store = HKHealthStore()
    @ObservationIgnored private let defaults: UserDefaults
    @ObservationIgnored private var observers: [HKSampleType: HKObserverQuery] = [:]
    @ObservationIgnored private var syncAgain = false
    @ObservationIgnored private let calendar = Calendar.current

    private enum Keys {
        static let enabled = "health-enabled", backfill = "health-backfill", through = "health-synced-through",
                   lastSync = "health-last-sync", anchor = "health-workout-anchor", sent = "health-workouts-sent",
                   settled = "health-routes-settled", dayRules = "health-day-rules"
    }

    /// Goes up when the app calculates the daily figures in a different way, so that it sends all of them again one time. 2: the figures of the
    /// night, and sleep before midnight counts for the night that it is part of. Readiness compares a night with at least 14 of the same kind.
    static let dayRules = 2

    /// Batches for POST /health/days, well under the server's 5,000.
    static let batchSize = 2000
    /// Workouts fetched per anchored query, so a long backfill goes up a few at a time and resumes where it stopped.
    static let workoutBatch = 20
    /// How long after a workout ended its route is still looked for. Apple's Workout app saves it within minutes, a Watch out of reach of its
    /// phone or another app within days; after that a workout without one is taken to have none.
    nonisolated static let routeWindow: TimeInterval = 30 * 86_400
    /// Headwind's own apps: their workouts are already on the server.
    nonisolated static let ownBundlePrefix = "io.github.atombrake.headwind"

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        enabled = Set((defaults.stringArray(forKey: Keys.enabled) ?? []).compactMap(HealthMetric.init(rawValue:)))
        backfillDays = (defaults.object(forKey: Keys.backfill) as? Int) ?? 90
        lastSync = defaults.object(forKey: Keys.lastSync) as? Date
        if defaults.integer(forKey: Keys.dayRules) < Self.dayRules {
            defaults.removeObject(forKey: Keys.through)
            defaults.set(Self.dayRules, forKey: Keys.dayRules)
        }
        workoutsSent = defaults.integer(forKey: Keys.sent)
    }

    /// Turn metrics on (asking HealthKit for them in one sheet, then sending them) or off. Off stops sending; what the server has stays
    /// until "Remove".
    func set(_ metrics: Set<HealthMetric>, on: Bool, using session: Session) async {
        guard Self.isAvailable else { return }
        if on {
            do {
                try await store.requestAuthorization(toShare: [], read: metrics.reduce(into: []) { $0.formUnion($1.objectTypes) })
            } catch {
                lastError = error.localizedDescription
                return
            }
            enabled.formUnion(metrics)
            lookAgain()
        } else {
            enabled.subtract(metrics)
        }
        defaults.set(enabled.map(\.rawValue), forKey: Keys.enabled)
        observe(using: session)
        if on { await sync(using: session) }
    }

    /// Send what's new, first asking HealthKit again for anything switched on that it has no answer for: Health's permissions were reset, or
    /// the app was moved to another signing team. Otherwise HealthKit hides that data without saying so, and the switch here still looks on.
    /// For the foreground only, since HealthKit's sheet needs the app on screen; it shows nothing when every type has been asked about.
    func syncAskingFirst(using session: Session) async {
        if Self.isAvailable, !enabled.isEmpty, session.pairing != nil {
            let types = enabled.reduce(into: Set<HKObjectType>()) { $0.formUnion($1.objectTypes) }
            if (try? await store.statusForAuthorizationRequest(toShare: [], read: types)) == .shouldRequest {
                do {
                    try await store.requestAuthorization(toShare: [], read: types)
                    lookAgain()
                } catch {
                    lastError = error.localizedDescription
                }
            }
        }
        await sync(using: session)
    }

    /// Start again from `backfillDays`: data HealthKit couldn't share before is behind where the last sync stopped. The server keeps one copy.
    private func lookAgain() {
        defaults.removeObject(forKey: Keys.through)
        defaults.removeObject(forKey: Keys.anchor)
        defaults.removeObject(forKey: Keys.settled)
    }

    /// Forget everything sent from Apple Health, on the server (DELETE /api/v1/health) and here, and stop sending.
    func removeAll(using session: Session) async throws(AppError) {
        _ = try await session.call { client async throws(AppError) in try await client.delete("health", as: Ignored.self) }
        enabled = []
        for key in [Keys.enabled, Keys.through, Keys.lastSync, Keys.anchor, Keys.sent, Keys.settled] { defaults.removeObject(forKey: key) }
        lastSync = nil
        workoutsSent = 0
        workoutCheck = nil
        observe(using: session)
    }

    // MARK: - Keeping it fresh

    /// An observer query for each type of the metrics that are on, with background delivery, so new data wakes the app. HealthKit needs these
    /// set up at every launch for background delivery to keep working.
    func observe(using session: Session) {
        guard Self.isAvailable else { return }
        let hourly = Set([HealthMetric.steps, .activeEnergy, .restingEnergy].map(\.sampleType))
        let wanted = Set(enabled.flatMap(\.observedTypes))
        for (type, query) in observers where !wanted.contains(type) {
            store.stop(query)
            observers[type] = nil
            store.disableBackgroundDelivery(for: type) { _, _ in }
        }
        for type in wanted where observers[type] == nil {
            let query = HKObserverQuery(sampleType: type, predicate: nil) { [weak self] _, done, error in
                let finish = Completion(done)
                guard error == nil else { finish.call(); return }
                Task { @MainActor in
                    await self?.sync(using: session)
                    finish.call()       // tells HealthKit this update is dealt with, so it keeps waking the app
                }
            }
            observers[type] = query
            store.execute(query)
            // Steps and calories change all day: hourly is plenty. The rest arrive once a day or at a weigh-in. Apple's documentation doesn't say
            // whether routes wake an app; where they don't, a late one goes up with the next sync, whatever started it.
            let metric = HealthMetric.allCases.first { $0.observedTypes.contains(type) } ?? .workouts
            store.enableBackgroundDelivery(for: type, frequency: hourly.contains(type) ? .hourly : .immediate) { on, error in
                guard !on else { return }
                if let error {
                    AppLog.sync.error("No background delivery from Apple Health for \(word: metric): \(why: error)")
                } else {
                    AppLog.sync.error("No background delivery from Apple Health for \(word: metric)")
                }
            }
        }
    }

    /// Send what's new. Safe to call often: a call made mid-sync makes the running one go round again.
    func sync(using session: Session) async {
        guard Self.isAvailable, !enabled.isEmpty, session.pairing != nil else { return }
        guard !syncing else { syncAgain = true; return }
        syncing = true
        defer { syncing = false }
        repeat {
            syncAgain = false
            do throws(AppError) {
                try await syncDays(using: session)
                if enabled.contains(.workouts) {
                    try await syncWorkouts(using: session)
                    try await recheckRoutes(using: session)
                }
                AppLog.sync.info("Apple Health sent")
                lastSync = .now
                defaults.set(lastSync, forKey: Keys.lastSync)
                lastError = nil
            } catch {
                AppLog.sync.error("Sending Apple Health: \(why: error)")
                // A server older than the phone's Apple Health has no /health/days.
                lastError = error.isNotFound ? "Your Headwind server is too old to get Apple Health data. Update it, then tap Send now."
                                             : error.localizedDescription
                return
            }
        } while syncAgain
    }

    // MARK: - Daily figures

    /// Nothing is sent while the server's Settings → Features has nothing on that takes the daily figures (it would refuse them), and where
    /// it got to stays put, so they're all sent once one is back on. Workouts go up either way.
    private func syncDays(using session: Session) async throws(AppError) {
        guard HealthMetric.dayFeatures.contains(where: session.isOn) else { return }
        let now = Date()
        let today = calendar.startOfDay(for: now)
        let first = calendar.date(byAdding: .day, value: -backfillDays, to: today) ?? today
        let through = (defaults.object(forKey: Keys.through) as? Date).flatMap { calendar.date(byAdding: .day, value: -2, to: $0) }
        let start = max(first, through ?? first)
        var days: [HealthDay] = []
        do {
            for metric in enabled {
                days += try await read(metric, from: start, to: now)
            }
        } catch {
            throw .health(underlying: error)
        }
        for batch in stride(from: 0, to: days.count, by: Self.batchSize).map({ Array(days[$0..<min($0 + Self.batchSize, days.count)]) }) {
            do throws(AppError) {
                _ = try await session.call { client async throws(AppError) in
                    try await client.post("health/days", json: ["days": batch], as: Ignored.self)
                }
            } catch .serverError(status: 403, _) {
                return          // switched off on the server since the app last asked (/ping): sent once it's back on, as above
            }
        }
        defaults.set(today, forKey: Keys.through)
    }

    private func read(_ metric: HealthMetric, from start: Date, to end: Date) async throws -> [HealthDay] {
        let perMinute = HKUnit.count().unitDivided(by: .minute())
        switch metric {
        case .steps:
            return try await daily(.stepCount, .cumulativeSum, from: start, to: end, metric: "steps") { $0.sumQuantity()?.doubleValue(for: .count()) }
        case .activeEnergy:
            return try await daily(.activeEnergyBurned, .cumulativeSum, from: start, to: end, metric: "active_kcal") {
                $0.sumQuantity()?.doubleValue(for: .kilocalorie())
            }
        case .restingEnergy:
            return try await daily(.basalEnergyBurned, .cumulativeSum, from: start, to: end, metric: "basal_kcal") {
                $0.sumQuantity()?.doubleValue(for: .kilocalorie())
            }
        case .restingHeartRate:
            return try await daily(.restingHeartRate, .discreteAverage, from: start, to: end, metric: "resting_hr") {
                $0.averageQuantity()?.doubleValue(for: perMinute)
            }
        case .hrv:
            let days = try await daily(.heartRateVariabilitySDNN, .discreteAverage, from: start, to: end, metric: "hrv_sdnn") {
                $0.averageQuantity()?.doubleValue(for: .secondUnit(with: .milli))
            }
            let night = try await nightly(.heartRateVariabilitySDNN, .secondUnit(with: .milli), in: try await nightWindows(from: start, to: end),
                                          metric: "hrv_sdnn_night")
            return days + night
        case .weight:
            return try await daily(.bodyMass, .mostRecent, from: start, to: end, metric: "weight_kg") {
                $0.mostRecentQuantity()?.doubleValue(for: .gramUnit(with: .kilo))
            }
        case .bodyFat:
            return try await daily(.bodyFatPercentage, .mostRecent, from: start, to: end, metric: "body_fat") {
                $0.mostRecentQuantity().map { $0.doubleValue(for: .percent()) * 100 }
            }
        case .sleep:
            return try await sleep(from: start, to: end)
        case .vitals:
            return try await vitals(from: start, to: end)
        case .workouts:
            return []
        }
    }

    /// One figure per local calendar day, from a statistics collection query: HealthKit merges iPhone, Watch and other apps' samples itself.
    private func daily(_ id: HKQuantityTypeIdentifier, _ options: HKStatisticsOptions, from start: Date, to end: Date, metric: String,
                       value: (HKStatistics) -> Double?) async throws -> [HealthDay] {
        let type = HKQuantityType(id)
        let query = HKStatisticsCollectionQueryDescriptor(
            predicate: .quantitySample(type: type, predicate: HKQuery.predicateForSamples(withStart: start, end: end)),
            options: options, anchorDate: calendar.startOfDay(for: start), intervalComponents: DateComponents(day: 1))
        let collection = try await query.result(for: store)
        // statistics() holds only the days with data.
        return collection.statistics().compactMap { stats in
            guard stats.startDate >= calendar.startOfDay(for: start), let v = value(stats), v > 0 else { return nil }
            return HealthDay(date: Self.day(stats.startDate, calendar), metric: metric, value: v)
        }
    }

    /// Hours asleep per night: every asleep stage from every source (Watch, iPhone, a sleep app), overlaps counted once, dated to the day the
    /// night ends, as Garmin's are. Then the night's stages, from one source (see `stages`).
    private func sleep(from start: Date, to end: Date) async throws -> [HealthDay] {
        let samples = try await sleepSamples(from: start, to: end)
        return (Self.nights(Self.asleep(samples), calendar: calendar) + Self.stages(samples, calendar: calendar))
            .filter { $0.date >= Self.day(start, calendar) }
    }

    private func sleepSamples(from start: Date, to end: Date) async throws -> [SleepSample] {
        // A night that ends on the first day began the evening before.
        let from = calendar.date(byAdding: .hour, value: -18, to: start) ?? start
        let query = HKSampleQueryDescriptor(
            predicates: [.categorySample(type: HKCategoryType(.sleepAnalysis), predicate: HKQuery.predicateForSamples(withStart: from, end: end))],
            sortDescriptors: [SortDescriptor(\.startDate)])
        return try await query.result(for: store).map {
            SleepSample(start: $0.startDate, end: $0.endDate, value: $0.value, source: $0.sourceRevision.source.bundleIdentifier,
                        watch: $0.sourceRevision.productType?.hasPrefix("Watch") ?? false)
        }
    }

    nonisolated private static func asleep(_ samples: [SleepSample]) -> [(Date, Date)] {
        let asleep = Set(HKCategoryValueSleepAnalysis.allAsleepValues.map(\.rawValue))
        return samples.filter { asleep.contains($0.value) }.map { ($0.start, $0.end) }
    }

    /// A longer time without sleep than this starts a new block: a nap and the night after it are two.
    nonisolated static let sleepGap: TimeInterval = 2 * 3600

    /// Sleep in blocks, each with the day on which it ends. The Watch writes a sample for each stage, thus a night has many, and those before
    /// midnight must get the date of the morning, as the others do.
    nonisolated private static func blocks<T>(_ items: [T], span: (T) -> (start: Date, end: Date), calendar: Calendar) -> [(day: String, items: [T])] {
        var out: [(end: Date, items: [T])] = []
        for item in items.filter({ span($0).end > span($0).start }).sorted(by: { span($0).start < span($1).start }) {
            let s = span(item)
            if let last = out.last, s.start.timeIntervalSince(last.end) <= sleepGap {
                out[out.count - 1] = (max(last.end, s.end), last.items + [item])
            } else {
                out.append((s.end, [item]))
            }
        }
        return out.map { (day($0.end, calendar), $0.items) }
    }

    nonisolated private static func byDay<T>(_ items: [T], span: (T) -> (start: Date, end: Date), calendar: Calendar) -> [String: [T]] {
        blocks(items, span: span, calendar: calendar).reduce(into: [:]) { $0[$1.day, default: []] += $1.items }
    }

    // MARK: - The figures of the night

    /// A block of sleep shorter than this is a nap, and its readings are not those of a night.
    nonisolated static let shortestNight: TimeInterval = 3 * 3600

    /// From when to when each night was, by the date of its morning: the longest block of sleep that ends that day. Exposed for the tests.
    nonisolated static func nightWindows(_ asleep: [(Date, Date)], calendar: Calendar) -> [String: DateInterval] {
        var out: [String: (asleep: TimeInterval, window: DateInterval)] = [:]
        for block in blocks(asleep, span: { (start: $0.0, end: $0.1) }, calendar: calendar) {
            let time = merged(block.items)
            guard time >= shortestNight, time > (out[block.day]?.asleep ?? 0),
                  let start = block.items.map(\.0).min(), let end = block.items.map(\.1).max() else { continue }
            out[block.day] = (time, DateInterval(start: start, end: end))
        }
        return out.mapValues(\.window)
    }

    /// The average of the readings in each night. Exposed for the tests.
    nonisolated static func averages(_ readings: [(Date, Double)], in nights: [String: DateInterval], metric: String) -> [HealthDay] {
        let sorted = readings.sorted { $0.0 < $1.0 }
        var i = 0
        return nights.sorted { $0.value.start < $1.value.start }.compactMap { date, window in
            while i < sorted.count, sorted[i].0 < window.start { i += 1 }
            var sum = 0.0, n = 0
            while i < sorted.count, sorted[i].0 <= window.end { sum += sorted[i].1; n += 1; i += 1 }
            return n > 0 ? HealthDay(date: date, metric: metric, value: (sum / Double(n) * 100).rounded() / 100) : nil
        }
    }

    /// Apple gives the temperature of the wrist, and Headwind keeps the change from the usual one: the median of the 30 days before, if there
    /// are at least five nights in them. Exposed for the tests.
    nonisolated static func wristChanges(_ nights: [String: Double], calendar: Calendar) -> [HealthDay] {
        nights.keys.sorted().compactMap { date in
            let parts = date.split(separator: "-").compactMap { Int($0) }
            guard parts.count == 3, let morning = calendar.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2], hour: 12)),
                  let since = calendar.date(byAdding: .day, value: -30, to: morning) else { return nil }
            let first = day(since, calendar)
            let before = nights.filter { $0.key >= first && $0.key < date }.map(\.value).sorted()
            guard before.count >= 5 else { return nil }
            let mid = before.count / 2
            let usual = before.count.isMultiple(of: 2) ? (before[mid - 1] + before[mid]) / 2 : before[mid]
            return HealthDay(date: date, metric: "wrist_temp_delta", value: ((nights[date]! - usual) * 100).rounded() / 100)
        }
    }

    private func nightWindows(from start: Date, to end: Date) async throws -> [String: DateInterval] {
        let first = Self.day(start, calendar)
        return Self.nightWindows(Self.asleep(try await sleepSamples(from: start, to: end)), calendar: calendar).filter { $0.key >= first }
    }

    private func samples(_ id: HKQuantityTypeIdentifier, from start: Date, to end: Date) async throws -> [HKQuantitySample] {
        try await HKSampleQueryDescriptor(
            predicates: [.quantitySample(type: HKQuantityType(id), predicate: HKQuery.predicateForSamples(withStart: start, end: end))],
            sortDescriptors: [SortDescriptor(\.startDate)]).result(for: store)
    }

    private func nightly(_ id: HKQuantityTypeIdentifier, _ unit: HKUnit, scale: Double = 1, in nights: [String: DateInterval],
                         metric: String) async throws -> [HealthDay] {
        guard let start = nights.values.map(\.start).min(), let end = nights.values.map(\.end).max() else { return [] }
        let readings = try await samples(id, from: start, to: end).map { ($0.startDate, $0.quantity.doubleValue(for: unit) * scale) }
        return Self.averages(readings, in: nights, metric: metric)
    }

    /// One figure that Apple gives for each night, by the date of its morning. The last one counts if there are more.
    private func nightFigure(_ id: HKQuantityTypeIdentifier, _ unit: HKUnit, from start: Date, to end: Date) async throws -> [String: Double] {
        try await samples(id, from: start, to: end).reduce(into: [:]) { $0[Self.day($1.endDate, calendar)] = $1.quantity.doubleValue(for: unit) }
    }

    private func vitals(from start: Date, to end: Date) async throws -> [HealthDay] {
        let nights = try await nightWindows(from: start, to: end)
        var out = try await nightly(.respiratoryRate, .count().unitDivided(by: .minute()), in: nights, metric: "respiratory_rate")
        out += try await nightly(.oxygenSaturation, .percent(), scale: 100, in: nights, metric: "spo2_night")
        let first = Self.day(start, calendar)
        let before = calendar.date(byAdding: .day, value: -31, to: start) ?? start          // the usual temperature comes from the days before
        out += Self.wristChanges(try await nightFigure(.appleSleepingWristTemperature, .degreeCelsius(), from: before, to: end), calendar: calendar)
        if #available(iOS 18.0, *) {
            out += try await nightFigure(.appleSleepingBreathingDisturbances, .count(), from: start, to: end)
                .map { HealthDay(date: $0.key, metric: "breathing_disturbances", value: $0.value) }
        }
        return out.filter { $0.date >= first }
    }

    /// Asleep intervals merged where they overlap, totalled per day on which the sleep ends. Exposed for the tests.
    nonisolated static func nights(_ intervals: [(Date, Date)], calendar: Calendar) -> [HealthDay] {
        let byDay = byDay(intervals, span: { (start: $0.0, end: $0.1) }, calendar: calendar)
        return byDay.keys.sorted().compactMap { key in
            let hours = Self.hours(merged(byDay[key]!))
            return hours > 0 ? HealthDay(date: key, metric: "sleep_hours", value: hours) : nil
        }
    }

    /// Each night's deep, core and REM sleep, time awake and time in bed, from one source, since two sources' stages for the same minutes
    /// disagree: the Watch where it recorded the night, else the source with the most staged sleep. A night with no staged sleep from any source
    /// (only "asleep", from an iPhone, a sleep app or an older Watch) has none. Time in bed is that source's samples merged, gaps left out, so a
    /// nap the next afternoon doesn't stretch the night. Exposed for the tests.
    nonisolated static func stages(_ samples: [SleepSample], calendar: Calendar) -> [HealthDay] {
        let deep = HKCategoryValueSleepAnalysis.asleepDeep.rawValue, rem = HKCategoryValueSleepAnalysis.asleepREM.rawValue,
            core = HKCategoryValueSleepAnalysis.asleepCore.rawValue, awake = HKCategoryValueSleepAnalysis.awake.rawValue
        let byDay = byDay(samples, span: { (start: $0.start, end: $0.end) }, calendar: calendar)
        return byDay.keys.sorted().flatMap { key -> [HealthDay] in
            let night = byDay[key]!
            var staged: [String: TimeInterval] = [:]
            for s in night where [deep, rem, core].contains(s.value) { staged[s.source, default: 0] += s.end.timeIntervalSince(s.start) }
            let watches = Set(night.filter(\.watch).map(\.source))
            let rank = { (source: String) in (watches.contains(source) ? 1 : 0, staged[source]!) }
            guard let source = staged.keys.max(by: { rank($0) < rank($1) }) else { return [] }
            let mine = night.filter { $0.source == source }
            let hours = { (value: Int?) in Self.hours(merged(mine.filter { value == nil || $0.value == value }.map { ($0.start, $0.end) })) }
            return [("sleep_deep", hours(deep)), ("sleep_rem", hours(rem)), ("sleep_core", hours(core)), ("sleep_awake", hours(awake)),
                    ("sleep_in_bed", hours(nil))].map { HealthDay(date: key, metric: $0.0, value: $0.1) }
        }
    }

    /// The time covered by some intervals, counting overlaps once.
    nonisolated private static func merged(_ intervals: [(Date, Date)]) -> TimeInterval {
        var total: TimeInterval = 0
        var current: (Date, Date)?
        for (s, e) in intervals.sorted(by: { $0.0 < $1.0 }) {
            if let c = current, s <= c.1 {
                current = (c.0, max(c.1, e))
            } else {
                if let c = current { total += c.1.timeIntervalSince(c.0) }
                current = (s, e)
            }
        }
        if let c = current { total += c.1.timeIntervalSince(c.0) }
        return total
    }

    /// Seconds as hours to two places, at most a day.
    nonisolated private static func hours(_ seconds: TimeInterval) -> Double { min((seconds / 3600 * 100).rounded() / 100, 24) }

    nonisolated static func day(_ date: Date, _ calendar: Calendar) -> String {
        let c = calendar.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0)
    }

    // MARK: - Workouts from other apps

    private func syncWorkouts(using session: Session) async throws(AppError) {
        let first = calendar.date(byAdding: .day, value: -backfillDays, to: calendar.startOfDay(for: .now)) ?? .now
        var anchor = (defaults.data(forKey: Keys.anchor)).flatMap { try? NSKeyedUnarchiver.unarchivedObject(ofClass: HKQueryAnchor.self, from: $0) }
        var check = WorkoutCheck(full: anchor == nil)
        // Shown even when a failure stops the pass part way. A pass that found nothing new keeps the last one that did on screen.
        defer { if check.full || check.others > 0 { workoutCheck = check } }
        while true {
            let query = HKAnchoredObjectQueryDescriptor(predicates: [.workout(HKQuery.predicateForSamples(withStart: first, end: nil))],
                                                        anchor: anchor, limit: Self.workoutBatch)
            let result: HKAnchoredObjectQueryDescriptor<HKWorkout>.Result
            do {
                result = try await query.result(for: store)
            } catch {
                throw .health(underlying: error)
            }
            let had = try await alreadySent(result.addedSamples, using: session)
            for workout in result.addedSamples {
                try await send(workout, skipping: had, into: &check, using: session)     // a failure stops here, before the anchor moves: the batch is read again next time
            }
            anchor = result.newAnchor
            if let data = try? NSKeyedArchiver.archivedData(withRootObject: result.newAnchor, requiringSecureCoding: true) {
                defaults.set(data, forKey: Keys.anchor)
            }
            // Deletions are left alone: the server's copy may be the one it kept of several (a Garmin ride), so deleting it would lose that.
            if result.addedSamples.count < Self.workoutBatch { break }
        }
    }

    /// Which of these workouts the server has already (POST /api/v1/activities/known), so their routes and heart rate aren't read again: a full
    /// look goes over years of them. Those it has with no track are the exception (`send`). A server too old for this app
    /// (Session.serverTooOld) stops the sync here, with its reason.
    private func alreadySent(_ workouts: [HKWorkout], using session: Session) async throws(AppError) -> SentWorkouts {
        guard !session.serverTooOld else { throw .serverTooOld }
        let ids = workouts.filter { !$0.sourceRevision.source.bundleIdentifier.hasPrefix(Self.ownBundlePrefix) }.map { Self.clientID($0.uuid) }
        guard !ids.isEmpty else { return SentWorkouts() }
        return try await session.call { client async throws(AppError) in
            try await client.post("activities/known", json: KnownRequest(client_ids: ids), as: SentWorkouts.self)
        }
    }

    private struct KnownRequest: Encodable, Sendable {
        var client_ids: [String]
        var no_track = true         // ignored by a server before api 15
    }

    private func send(_ workout: HKWorkout, skipping had: SentWorkouts, into check: inout WorkoutCheck,
                      using session: Session) async throws(AppError) {
        let source = workout.sourceRevision.source
        guard !source.bundleIdentifier.hasPrefix(Self.ownBundlePrefix) else { check.own += 1; return }
        check.sources[source.name, default: 0] += 1
        let id = Self.clientID(workout.uuid)
        let late = had.trackless?.contains(id) ?? false     // there without a track: sent again if it has a route by now
        guard late || !had.known.contains(id) else { check.already += 1; return }
        guard workout.duration >= RideSummary.minimumSession else { check.tooShort += 1; return }
        guard let sport = Self.sport(of: workout) else {
            check.unsupported += 1
            return
        }
        guard !late || sport.usesGPS else { check.already += 1; return }
        let points: [RidePoint]
        do {
            points = try await track(of: workout)
        } catch {
            throw .health(underlying: error)
        }
        let route = Self.isRoute(points) ? points : []
        guard !late || !route.isEmpty else { check.already += 1; return }
        let distance = sport.distanceType.flatMap { workout.statistics(for: $0)?.sumQuantity()?.doubleValue(for: .meter()) } ?? 0
        let kcal = workout.statistics(for: HKQuantityType(.activeEnergyBurned))?.sumQuantity()?.doubleValue(for: .kilocalorie())
        let hrs = route.compactMap(\.hr)
        let perMinute = HKUnit.count().unitDivided(by: .minute())
        let workoutHR = workout.statistics(for: HKQuantityType(.heartRate))?.averageQuantity()?.doubleValue(for: perMinute)
        // Without a route it goes up timed, as the sport it is (a run with the phone left at home is still a run), with Health's own figures.
        let summary = RideSummary(start: workout.startDate, distance: distance, movingTime: workout.duration, elapsedTime: workout.duration,
                                  elevationGain: 0, averageHeartRate: hrs.isEmpty ? workoutHR.map { Int($0.rounded()) } : hrs.reduce(0, +) / hrs.count,
                                  sport: sport, calories: kcal)
        let name = GPXWriter.rideName(summary)
        let gpx = route.isEmpty ? nil : GPXWriter.gpx(segments: [route], name: name, type: sport.gpxType, creator: "Apple Health", wholeSeconds: true)
        do throws(AppError) {
            _ = try await session.call { client async throws(AppError) in
                try await Uploader.upload(summary: summary, id: workout.uuid, name: name, gpx: gpx, clientID: id, with: client)
            }
            if late {
                check.routes += 1
            } else {
                workoutsSent += 1
                check.sent += 1
                defaults.set(workoutsSent, forKey: Keys.sent)
            }
            if !route.isEmpty { settle([id]) }
        } catch {
            guard error.isRejection else { throw error }     // one the server can't read is skipped, not retried for ever
            AppLog.sync.error("A workout from Apple Health, not tried again: \(why: error)")
            check.refused += 1
            check.refusal = error.localizedDescription
            if late { settle([id]) }
        }
    }

    // MARK: - Routes that arrive after their workout

    /// Looks again at the last `routeWindow` of workouts for a route that wasn't there when they were sent, by this version or an earlier one, and
    /// sends it. HealthKit is asked first whether a workout has a route now, and only those that do are asked about on the server, so once
    /// they're settled a sync costs no request. After a server says it has a track, was deleted there or can't take this one, a workout is
    /// settled and not looked at again.
    private func recheckRoutes(using session: Session) async throws(AppError) {
        if let api = session.info?.api, api < Self.lateRouteAPI { return }
        let now = Date()
        let recent: [HKWorkout], waiting: [HKWorkout]
        do {
            recent = try await HKSampleQueryDescriptor(
                predicates: [.workout(HKQuery.predicateForSamples(withStart: now.addingTimeInterval(-Self.routeWindow), end: nil))],
                sortDescriptors: [SortDescriptor(\.startDate, order: .reverse)]).result(for: store)
            let ids = Set(recent.map { Self.clientID($0.uuid) })
            let settled = Set(defaults.stringArray(forKey: Keys.settled) ?? []).intersection(ids)       // those gone out of the window are dropped
            defaults.set(settled.sorted(), forKey: Keys.settled)
            var found: [HKWorkout] = []
            for workout in recent where Self.worthARouteCheck(Self.facts(of: workout), settled: settled, now: now) {
                if try await hasRoute(workout) { found.append(workout) }
            }
            waiting = Array(found.prefix(Self.knownLimit))
        } catch {
            throw .health(underlying: error)
        }
        guard !waiting.isEmpty else { return }
        let had = try await alreadySent(waiting, using: session)
        guard let trackless = had.trackless else { return }         // an older server: asked again once it's updated
        settle(Self.settledRoutes(had))
        var check = WorkoutCheck()
        defer {
            if check.routes + check.refused > 0 {                   // told with what this sync, or the last that found any, said
                var shown = workoutCheck ?? WorkoutCheck(sources: check.sources)
                shown.routes += check.routes
                shown.refused += check.refused
                shown.refusal = check.refusal ?? shown.refusal
                workoutCheck = shown
            }
        }
        for workout in waiting where trackless.contains(Self.clientID(workout.uuid)) {
            try await send(workout, skipping: had, into: &check, using: session)
        }
    }

    /// The server's api that adds a track to an activity it has without one (routes/api_v1.py ping).
    nonisolated static let lateRouteAPI = 15
    /// The most ids one request may ask about (services/uploads.MAX_KNOWN).
    nonisolated static let knownLimit = 500

    /// Whether a workout may still get a route the server hasn't got: another app's, of a sport recorded outdoors with a track, long enough to
    /// have been sent, ended within `routeWindow`, and not settled. Exposed for the tests.
    nonisolated static func worthARouteCheck(_ w: WorkoutFacts, settled: Set<String>, now: Date) -> Bool {
        guard let sport = w.sport, sport.usesGPS, !w.source.hasPrefix(ownBundlePrefix), w.duration >= RideSummary.minimumSession else { return false }
        return now.timeIntervalSince(w.end) <= routeWindow && !settled.contains(w.id)
    }

    /// The ids there's nothing more to send for: the server has them, and wouldn't take a track (it has one, or the activity was deleted). One it
    /// doesn't have isn't settled: it may have been saved a moment ago, and goes up with the next pass. Exposed for the tests.
    nonisolated static func settledRoutes(_ had: SentWorkouts) -> Set<String> {
        had.trackless.map { had.known.subtracting($0) } ?? []
    }

    private func settle(_ ids: Set<String>) {
        guard !ids.isEmpty else { return }
        defaults.set(ids.union(defaults.stringArray(forKey: Keys.settled) ?? []).sorted(), forKey: Keys.settled)
    }

    private static func sport(of workout: HKWorkout) -> Sport? {
        Sport(health: workout.workoutActivityType, indoor: workout.metadata?[HKMetadataKeyIndoorWorkout] as? Bool ?? false)
    }

    private static func facts(of workout: HKWorkout) -> WorkoutFacts {
        WorkoutFacts(id: clientID(workout.uuid), source: workout.sourceRevision.source.bundleIdentifier, sport: sport(of: workout),
                     end: workout.endDate, duration: workout.duration)
    }

    /// Whether Apple Health has any route for the workout, without reading its points.
    private func hasRoute(_ workout: HKWorkout) async throws -> Bool {
        try await !HKSampleQueryDescriptor(
            predicates: [.sample(type: HKSeriesType.workoutRoute(), predicate: HKQuery.predicateForObjects(from: workout))],
            sortDescriptors: [], limit: 1).result(for: store).isEmpty
    }

    /// The same id for a workout every time it's sent: `ah_` and its HealthKit UUID, so the server finds it again by it (services/uploads.py)
    /// and can say it has it (`alreadySent`).
    nonisolated static func clientID(_ uuid: UUID) -> String { "ah_" + uuid.uuidString.lowercased() }

    /// Whether a workout's locations, in time order, are a route worth sending: over a minute and `minimumRoute` along. Some apps save one stale
    /// location with a workout, its points all at one instant, which the server would read as an activity with no distance and no time; that
    /// workout goes up timed instead. Exposed for the tests.
    nonisolated static func isRoute(_ points: [RidePoint]) -> Bool {
        guard let first = points.first, let last = points.last,
              last.time.timeIntervalSince(first.time) >= RideSummary.minimumSession else { return false }
        return zip(points, points.dropFirst()).reduce(0) { $0 + $1.0.distance(to: $1.1) } >= minimumRoute
    }

    /// Metres a route must cover to be sent as one.
    nonisolated static let minimumRoute = 100.0

    /// The workout's route with the heart rate nearest each point, or nothing for one without a route.
    private func track(of workout: HKWorkout) async throws -> [RidePoint] {
        let routes = try await HKSampleQueryDescriptor(
            predicates: [.sample(type: HKSeriesType.workoutRoute(), predicate: HKQuery.predicateForObjects(from: workout))],
            sortDescriptors: [SortDescriptor(\.startDate)]).result(for: store)
        var locations: [CLLocationSnapshot] = []
        for case let route as HKWorkoutRoute in routes {
            locations += try await Self.locations(of: route, in: store)
        }
        guard locations.count >= 2 else { return [] }
        let hr = try await HKSampleQueryDescriptor(
            predicates: [.quantitySample(type: HKQuantityType(.heartRate),
                                         predicate: HKQuery.predicateForSamples(withStart: workout.startDate, end: workout.endDate))],
            sortDescriptors: [SortDescriptor(\.startDate)]).result(for: store)
        let perMinute = HKUnit.count().unitDivided(by: .minute())
        let beats = hr.map { ($0.startDate, Int($0.quantity.doubleValue(for: perMinute).rounded())) }
        var i = 0
        return locations.sorted { $0.time < $1.time }.map { loc in
            while i + 1 < beats.count, beats[i + 1].0 <= loc.time { i += 1 }
            let near = beats.isEmpty ? nil : (abs(beats[i].0.timeIntervalSince(loc.time)) < 60 ? beats[i].1 : nil)
            return RidePoint(time: loc.time, lat: loc.lat, lon: loc.lon, ele: loc.ele, accuracy: loc.accuracy, speed: loc.speed, hr: near)
        }
    }

    /// A route's locations, which HealthKit hands over in batches through a callback.
    nonisolated private static func locations(of route: HKWorkoutRoute, in store: HKHealthStore) async throws -> [CLLocationSnapshot] {
        try await withCheckedThrowingContinuation { continuation in
            let collected = LocationBox()
            let query = HKWorkoutRouteQuery(route: route) { _, batch, done, error in
                if let error {
                    continuation.resume(throwing: error)
                    return
                }
                collected.append(batch ?? [])
                if done { continuation.resume(returning: collected.items) }
            }
            store.execute(query)
        }
    }
}

/// What's kept of a route point: plain values, so they cross from HealthKit's queue.
struct CLLocationSnapshot: Sendable {
    var time: Date
    var lat: Double
    var lon: Double
    var ele: Double?
    var accuracy: Double?
    var speed: Double?
}

/// Collects a route query's batches; HealthKit calls the handler serially on its own queue.
private final class LocationBox: @unchecked Sendable {
    private(set) var items: [CLLocationSnapshot] = []
    func append(_ batch: [CLLocation]) {
        items += batch.map {
            CLLocationSnapshot(time: $0.timestamp, lat: $0.coordinate.latitude, lon: $0.coordinate.longitude,
                               ele: $0.verticalAccuracy >= 0 ? $0.altitude : nil, accuracy: $0.horizontalAccuracy,
                               speed: $0.speed >= 0 ? $0.speed : nil)
        }
    }
}

/// HealthKit's completion handler, carried into the main actor. It's safe to call from anywhere.
private struct Completion: @unchecked Sendable {
    let call: () -> Void
    init(_ call: @escaping () -> Void) { self.call = call }
}

extension Sport {
    /// The sport Headwind records a HealthKit workout as, or nil for one it has none for (an elliptical, a dance class).
    init?(health type: HKWorkoutActivityType, indoor: Bool) {
        switch type {
        case .cycling: self = indoor ? .indoorRide : .ride
        case .running: self = indoor ? .treadmill : .run
        case .walking: self = .walk
        case .hiking: self = .hike
        case .swimming: self = indoor ? .poolSwim : .openWaterSwim
        case .traditionalStrengthTraining, .functionalStrengthTraining, .coreTraining, .crossTraining: self = .strength
        case .highIntensityIntervalTraining: self = .hiit
        case .yoga: self = .yoga
        default: return nil
        }
    }
}
