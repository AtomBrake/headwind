import CoreLocation
import Foundation
import HealthKit
import Observation

/// What Headwind can read from Apple Health, each turned on by itself or all at once: HealthKit asks for each permission only when it's
/// turned on, and the user can refuse some and keep the rest. (HealthKit never says whether read access was granted; a refused type simply has no data.)
enum HealthMetric: String, CaseIterable, Identifiable, Codable, Sendable {
    case steps, restingHeartRate, hrv, sleep, weight, bodyFat, activeEnergy, restingEnergy, workouts

    var id: Self { self }

    var title: String {
        switch self {
        case .steps: "Steps"
        case .restingHeartRate: "Resting heart rate"
        case .hrv: "Heart rate variability"
        case .sleep: "Sleep"
        case .weight: "Weight"
        case .bodyFat: "Body fat"
        case .activeEnergy: "Active calories"
        case .restingEnergy: "Resting calories"
        case .workouts: "Workouts from other apps"
        }
    }

    var detail: String {
        switch self {
        case .steps: "The day's total, counted once across iPhone and Watch. Headwind takes the highest of every source."
        case .restingHeartRate: "For the recovery card and the AI coach."
        case .hrv: "Apple's is SDNN through the day, not Garmin's overnight figure, so it's kept apart from Garmin's."
        case .sleep: "Time asleep each night, dated to the morning it ends, with its deep, core and REM sleep and time awake where the Watch recorded them."
        case .weight: "Weigh-ins from a smart scale. A manual or Garmin entry for the same day is never replaced."
        case .bodyFat: "From a smart scale, on days with no other reading."
        case .activeEnergy: "With resting calories, the day's burn where there's no Garmin."
        case .restingEnergy: "With active calories, the day's burn where there's no Garmin."
        case .workouts: "Rides, runs, swims and sessions recorded by Apple's Workout app, Peloton and others, with their route and heart rate."
        }
    }

    var objectTypes: Set<HKObjectType> {
        switch self {
        case .steps: [HKQuantityType(.stepCount)]
        case .restingHeartRate: [HKQuantityType(.restingHeartRate)]
        case .hrv: [HKQuantityType(.heartRateVariabilitySDNN)]
        case .sleep: [HKCategoryType(.sleepAnalysis)]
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
        case .restingHeartRate, .hrv, .sleep: [.recovery]
        case .weight, .bodyFat: [.weight, .nutrition]           // Nutrition's page logs weigh-ins too
        case .activeEnergy, .restingEnergy: [.nutrition]        // the day's burn, for the calorie goals
        case .workouts: []
        }
    }

    /// What the server takes the daily figures for (POST /api/v1/health/days, services/features.ENDPOINTS).
    static let dayFeatures: [Feature] = [.steps, .weight, .recovery, .nutrition]

    /// The type an observer query watches for new data.
    var sampleType: HKSampleType {
        switch self {
        case .steps: HKQuantityType(.stepCount)
        case .restingHeartRate: HKQuantityType(.restingHeartRate)
        case .hrv: HKQuantityType(.heartRateVariabilitySDNN)
        case .sleep: HKCategoryType(.sleepAnalysis)
        case .weight: HKQuantityType(.bodyMass)
        case .bodyFat: HKQuantityType(.bodyFatPercentage)
        case .activeEnergy: HKQuantityType(.activeEnergyBurned)
        case .restingEnergy: HKQuantityType(.basalEnergyBurned)
        case .workouts: HKObjectType.workoutType()
        }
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
    var unsupported = 0
    var tooShort = 0
    var refused = 0
    var refusal: String?

    var others: Int { sources.values.reduce(0, +) }

    var summary: String {
        guard others > 0 else { return "None from other apps" + (own > 0 ? " (\(own) of Headwind's own)" : "") }
        let from = sources.sorted { ($0.value, $1.key) > ($1.value, $0.key) }.map { "\($0.key) \($0.value)" }.joined(separator: ", ")
        let outcomes = [(sent, "sent"), (already, "already on the server"), (unsupported, "of a sport Headwind doesn't have"), (tooShort, "under a minute"),
                        (refused, "refused by the server")].filter { $0.0 > 0 }.map { "\($0.0) \($0.1)" }
        return from + (outcomes.isEmpty ? "" : ": " + outcomes.joined(separator: ", "))
    }

    /// Something the user should look at, or nil.
    func warning(backfillDays days: Int) -> String? {
        if refused > 0 {
            return "Your server refused \(refused) workout\(refused == 1 ? "" : "s") from Apple Health" + (refusal.map { ": \($0)" } ?? ".")
        }
        guard full, others == 0 else { return nil }
        let span = days >= 365 ? "\(days / 365) year\(days >= 730 ? "s" : "")" : "\(days) days"
        return "Apple Health gave Headwind no workouts from other apps in the last \(span). If you have some, check the Health app: "
            + "Sharing → Apps → Headwind, and turn on Workouts."
    }
}

/// A sleep analysis sample as plain values, for `HealthSync.stages`: its HKCategoryValueSleepAnalysis, the source that wrote it, and whether
/// that's an Apple Watch.
struct SleepSample: Sendable {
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
    @ObservationIgnored private var observers: [HealthMetric: HKObserverQuery] = [:]
    @ObservationIgnored private var syncAgain = false
    @ObservationIgnored private let calendar = Calendar.current

    private enum Keys {
        static let enabled = "health-enabled", backfill = "health-backfill", through = "health-synced-through",
                   lastSync = "health-last-sync", anchor = "health-workout-anchor", sent = "health-workouts-sent"
    }

    /// Batches for POST /health/days, well under the server's 5,000.
    static let batchSize = 2000
    /// Workouts fetched per anchored query, so a long backfill goes up a few at a time and resumes where it stopped.
    static let workoutBatch = 20
    /// Headwind's own apps: their workouts are already on the server.
    static let ownBundlePrefix = "io.github.atombrake.headwind"

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        enabled = Set((defaults.stringArray(forKey: Keys.enabled) ?? []).compactMap(HealthMetric.init(rawValue:)))
        backfillDays = (defaults.object(forKey: Keys.backfill) as? Int) ?? 90
        lastSync = defaults.object(forKey: Keys.lastSync) as? Date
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
    }

    /// Forget everything sent from Apple Health, on the server (DELETE /api/v1/health) and here, and stop sending.
    func removeAll(using session: Session) async throws(AppError) {
        _ = try await session.call { client async throws(AppError) in try await client.delete("health", as: Ignored.self) }
        enabled = []
        for key in [Keys.enabled, Keys.through, Keys.lastSync, Keys.anchor, Keys.sent] { defaults.removeObject(forKey: key) }
        lastSync = nil
        workoutsSent = 0
        workoutCheck = nil
        observe(using: session)
    }

    // MARK: - Keeping it fresh

    /// One observer query per metric that's on, with background delivery, so new data wakes the app. HealthKit needs these set up at
    /// every launch for background delivery to keep working.
    func observe(using session: Session) {
        guard Self.isAvailable else { return }
        for (metric, query) in observers where !enabled.contains(metric) {
            store.stop(query)
            observers[metric] = nil
            store.disableBackgroundDelivery(for: metric.sampleType) { _, _ in }
        }
        for metric in enabled where observers[metric] == nil {
            let query = HKObserverQuery(sampleType: metric.sampleType, predicate: nil) { [weak self] _, done, error in
                let finish = Completion(done)
                guard error == nil else { finish.call(); return }
                Task { @MainActor in
                    await self?.sync(using: session)
                    finish.call()       // tells HealthKit this update is dealt with, so it keeps waking the app
                }
            }
            observers[metric] = query
            store.execute(query)
            // Steps and calories change all day: hourly is plenty. The rest arrive once a day or at a weigh-in.
            store.enableBackgroundDelivery(for: metric.sampleType, frequency: [.steps, .activeEnergy, .restingEnergy].contains(metric) ? .hourly : .immediate) { _, _ in }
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
                if enabled.contains(.workouts) { try await syncWorkouts(using: session) }
                lastSync = .now
                defaults.set(lastSync, forKey: Keys.lastSync)
                lastError = nil
            } catch {
                // A server older than the phone's Apple Health has no /health/days.
                lastError = error.isNotFound ? "Your Headwind server doesn't take Apple Health data yet. Update it, then Send now."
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
            return try await daily(.heartRateVariabilitySDNN, .discreteAverage, from: start, to: end, metric: "hrv_sdnn") {
                $0.averageQuantity()?.doubleValue(for: .secondUnit(with: .milli))
            }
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
        // A night that ends on the first day began the evening before.
        let from = calendar.date(byAdding: .hour, value: -18, to: start) ?? start
        let query = HKSampleQueryDescriptor(
            predicates: [.categorySample(type: HKCategoryType(.sleepAnalysis), predicate: HKQuery.predicateForSamples(withStart: from, end: end))],
            sortDescriptors: [SortDescriptor(\.startDate)])
        let samples = try await query.result(for: store)
        let asleep = Set(HKCategoryValueSleepAnalysis.allAsleepValues.map(\.rawValue))
        let intervals = samples.filter { asleep.contains($0.value) }.map { ($0.startDate, $0.endDate) }
        let stageSamples = samples.map {
            SleepSample(start: $0.startDate, end: $0.endDate, value: $0.value, source: $0.sourceRevision.source.bundleIdentifier,
                        watch: $0.sourceRevision.productType?.hasPrefix("Watch") ?? false)
        }
        return (Self.nights(intervals, calendar: calendar) + Self.stages(stageSamples, calendar: calendar))
            .filter { $0.date >= Self.day(start, calendar) }
    }

    /// Asleep intervals merged where they overlap, totalled per day of their end. Exposed for the tests.
    nonisolated static func nights(_ intervals: [(Date, Date)], calendar: Calendar) -> [HealthDay] {
        var byDay: [String: [(Date, Date)]] = [:]
        for (s, e) in intervals where e > s { byDay[day(e, calendar), default: []].append((s, e)) }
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
        var byDay: [String: [SleepSample]] = [:]
        for s in samples where s.end > s.start { byDay[day(s.end, calendar), default: []].append(s) }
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
            let known = try await alreadySent(result.addedSamples, using: session)
            for workout in result.addedSamples {
                try await send(workout, skipping: known, into: &check, using: session)     // a failure stops here, before the anchor moves: the batch is read again next time
            }
            anchor = result.newAnchor
            if let data = try? NSKeyedArchiver.archivedData(withRootObject: result.newAnchor, requiringSecureCoding: true) {
                defaults.set(data, forKey: Keys.anchor)
            }
            // Deletions are left alone: the server's copy may be the one it kept of several (a Garmin ride), so deleting it would lose that.
            if result.addedSamples.count < Self.workoutBatch { break }
        }
    }

    /// The client ids of these workouts the server has already (POST /api/v1/activities/known), so their routes and heart rate aren't read
    /// again: a full look goes over years of them. A server too old for this app (Session.serverTooOld) stops the sync here, with its reason.
    private func alreadySent(_ workouts: [HKWorkout], using session: Session) async throws(AppError) -> Set<String> {
        guard !session.serverTooOld else { throw .serverTooOld }
        let ids = workouts.filter { !$0.sourceRevision.source.bundleIdentifier.hasPrefix(Self.ownBundlePrefix) }.map { Self.clientID($0.uuid) }
        guard !ids.isEmpty else { return [] }
        let reply = try await session.call { client async throws(AppError) in
            try await client.post("activities/known", json: KnownRequest(client_ids: ids), as: KnownReply.self)
        }
        return Set(reply.known)
    }

    private struct KnownRequest: Encodable, Sendable { var client_ids: [String] }
    private struct KnownReply: Decodable, Sendable { var known: [String] }

    private func send(_ workout: HKWorkout, skipping known: Set<String>, into check: inout WorkoutCheck,
                      using session: Session) async throws(AppError) {
        let source = workout.sourceRevision.source
        guard !source.bundleIdentifier.hasPrefix(Self.ownBundlePrefix) else { check.own += 1; return }
        check.sources[source.name, default: 0] += 1
        guard !known.contains(Self.clientID(workout.uuid)) else { check.already += 1; return }
        guard workout.duration >= RideSummary.minimumSession else { check.tooShort += 1; return }
        guard let sport = Sport(health: workout.workoutActivityType, indoor: workout.metadata?[HKMetadataKeyIndoorWorkout] as? Bool ?? false) else {
            check.unsupported += 1
            return
        }
        let distance = sport.distanceType.flatMap { workout.statistics(for: $0)?.sumQuantity()?.doubleValue(for: .meter()) } ?? 0
        let kcal = workout.statistics(for: HKQuantityType(.activeEnergyBurned))?.sumQuantity()?.doubleValue(for: .kilocalorie())
        let points: [RidePoint]
        do {
            points = try await track(of: workout)
        } catch {
            throw .health(underlying: error)
        }
        let route = Self.isRoute(points) ? points : []
        let hrs = route.compactMap(\.hr)
        let perMinute = HKUnit.count().unitDivided(by: .minute())
        let workoutHR = workout.statistics(for: HKQuantityType(.heartRate))?.averageQuantity()?.doubleValue(for: perMinute)
        // Without a route it goes up timed, as the sport it is (a run with the phone left at home is still a run), with Health's own figures.
        let summary = RideSummary(start: workout.startDate, distance: distance, movingTime: workout.duration, elapsedTime: workout.duration,
                                  elevationGain: 0, averageHeartRate: hrs.isEmpty ? workoutHR.map { Int($0.rounded()) } : hrs.reduce(0, +) / hrs.count,
                                  sport: sport, calories: kcal)
        let name = GPXWriter.rideName(summary)
        let gpx = route.isEmpty ? nil : GPXWriter.gpx(segments: [route], name: name, type: sport.gpxType, creator: "Apple Health")
        do throws(AppError) {
            _ = try await session.call { client async throws(AppError) in
                try await Uploader.upload(summary: summary, id: workout.uuid, name: name, gpx: gpx, clientID: Self.clientID(workout.uuid),
                                          with: client)
            }
            workoutsSent += 1
            check.sent += 1
            defaults.set(workoutsSent, forKey: Keys.sent)
        } catch {
            guard error.isRejection else { throw error }     // one the server can't read is skipped, not retried for ever
            check.refused += 1
            check.refusal = error.localizedDescription
        }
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
