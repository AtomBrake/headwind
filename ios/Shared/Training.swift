import Foundation
import Observation

// The planned workouts of the server's Training page (GET /api/v1/training, api 29), and doing one during a recording, on the iPhone and the Watch
// alike. The server works out the targets for the day and writes the repeats out, thus a recording only goes from one step to the next.

/// One planned workout (services/phone_training.workout).
struct PlannedWorkout: Codable, Sendable, Identifiable, Equatable, Hashable {
    /// What to hold during a step. low and high are in unit (W, bpm or m/s); nil for an effort, and for a threshold the server does not know.
    struct Target: Codable, Sendable, Equatable, Hashable {
        var metric: String
        var text: String
        var low: Double?
        var high: Double?
        var unit: String?
    }

    /// One step in the sequence to do them. It has one of secs, metres and reps.
    struct Step: Codable, Sendable, Equatable, Hashable {
        var kind: String
        var label: String
        var text: String
        var secs: Double?
        var metres: Double?
        var reps: Int?
        var target: Target?
        /// From api 37: the text without the target, "Set 2 of 3", and how long the step takes, an estimate if it has no secs.
        var amount: String?
        var round: String?
        var aboutSecs: Double?
        /// Change sides in the middle of its time.
        var halfway: Bool?
        /// An id in the exercises of the workout.
        var exercise: String?

        var isRest: Bool { kind == "recovery" }
        var usualSecs: Double? { secs ?? aboutSecs }

        /// "Press-up, 10 repetitions, set 2 of 3".
        var words: String {
            let set = round.flatMap { $0.hasPrefix("Set") ? $0.lowercased() : nil }
            return [label, amount ?? text, set].compactMap(\.self).joined(separator: ", ")
        }
    }

    struct Exercise: Codable, Sendable, Equatable, Hashable, Identifiable {
        var id: String
        var name: String
        var muscles: String
        var how: String
    }

    /// A line of the workout to read: a repeat is one line, and its steps are inside it.
    struct Line: Codable, Sendable, Equatable, Hashable {
        var kind: String
        var label: String
        var text: String
        var inside: Bool
    }

    struct Done: Codable, Sendable, Equatable, Hashable {
        var id: String
        var name: String?
        var secs: Double
    }

    var id: Int
    /// yyyy-MM-dd.
    var day: String
    var sport: String
    var sportLabel: String
    var title: String
    var why: String?
    var important: Bool
    var hard: Bool
    var secs: Double
    var metres: Double?
    var load: Double
    /// done, partly, missed, skipped, today or planned.
    var status: String
    var statusText: String
    var skipped: Bool
    var changed: String?
    var canUndo: Bool
    var activity: Done?
    var outline: [Line]
    var steps: [Step]
    /// How to do each exercise in it. From api 37.
    var exercises: [Exercise]?

    /// It has repetitions with a usual time, thus the athlete can select a timer for them.
    var canTimeRepetitions: Bool { steps.contains { $0.reps != nil && $0.aboutSecs != nil } }
    /// What to record it as; nil for a sport that the apps do not record.
    var recordAs: Sport? { Sport(planned: sport) }
    /// Still to do: it can be started. A partly done one also, because a short commute of that day can look like it.
    var isOpen: Bool { status != "done" && !skipped && !steps.isEmpty }
}

extension Sport {
    /// The sport to record for a planned one: the same, or the nearest that the apps have.
    init?(planned sport: String) {
        if let same = Sport(listed: sport) ?? Sport(rawValue: sport) { self = same; return }
        switch sport {
        case "WeightTraining", "Crossfit": self = .strength
        case _ where sport.hasSuffix("Ride"): self = .ride
        case _ where sport.hasSuffix("Run"): self = .run
        default: return nil
        }
    }

    /// Near enough to a planned sport for its steps: a ride indoors for a ride outdoors, but not a run for a ride.
    func suits(_ planned: Sport) -> Bool {
        self == planned || (isRide && planned.isRide) || (isOnFoot && planned.isOnFoot) || (isSwim && planned.isSwim) || self == planned.onPhone
    }
}

/// A workout during a recording: which step it is, and what is left of it. It counts the recording's active time, thus a pause stops it.
struct WorkoutRun: Sendable, Equatable {
    enum Event: Sendable, Equatable {
        case step(PlannedWorkout.Step)
        case finished
    }

    enum Left: Sendable, Equatable {
        case time(TimeInterval)
        case distance(Double)
        /// Repetitions: the athlete says when the step is done.
        case byHand
    }

    /// What to tell in the middle of a step: its last three seconds, and the time to change sides.
    enum Cue: Sendable, Equatable { case tick, halfway }

    /// What "+1 min" adds.
    static let extraTime: TimeInterval = 60
    /// Back in the first seconds of a step goes to the one before it.
    static let again: TimeInterval = 3
    /// A shorter step has no countdown.
    static let ticksFrom: TimeInterval = 10

    let workout: PlannedWorkout
    private(set) var index = 0
    private(set) var elapsed: TimeInterval = 0
    private(set) var distance = 0.0
    /// Where the step started, and the time added to it.
    private(set) var startedAt: TimeInterval = 0
    private(set) var startedMetres = 0.0
    private(set) var extra: TimeInterval = 0

    /// Repetitions end by themselves after their usual time. Else the athlete says when they are done.
    let handsFree: Bool

    init(workout: PlannedWorkout, handsFree: Bool = false) {
        self.workout = workout
        self.handsFree = handsFree
    }

    var step: PlannedWorkout.Step? { workout.steps.indices.contains(index) ? workout.steps[index] : nil }
    var next: PlannedWorkout.Step? { workout.steps.indices.contains(index + 1) ? workout.steps[index + 1] : nil }
    var isFinished: Bool { step == nil }
    /// Seconds into the step.
    var into: TimeInterval { max(0, elapsed - startedAt) }

    var left: Left? {
        guard let step else { return nil }
        if let end = end(of: step) { return .time(max(0, end - elapsed)) }
        if let metres = step.metres { return .distance(max(0, startedMetres + metres - distance)) }
        return .byHand
    }

    /// How long a step takes, if it ends by its time.
    private func time(of step: PlannedWorkout.Step) -> TimeInterval? { step.secs ?? (handsFree && step.reps != nil ? step.aboutSecs : nil) }

    private func end(of step: PlannedWorkout.Step) -> TimeInterval? { time(of: step).map { startedAt + $0 + extra } }

    /// The usual time that is left for repetitions that end by hand; 0 when it is over.
    var usualLeft: TimeInterval? { left == .byHand ? step?.aboutSecs.map { max(0, $0 - into) } : nil }

    /// What is left of all the workout; nil if the server did not say how long each step takes (before api 37).
    var totalLeft: TimeInterval? {
        guard let step else { return 0 }
        let now: TimeInterval? = switch left {
        case .time(let s): s
        case .distance(let m): step.aboutSecs.map { $0 * m / max(step.metres ?? 1, 1) }
        case .byHand, nil: usualLeft
        }
        guard var sum = now else { return nil }
        for s in workout.steps.dropFirst(index + 1) {
            guard let secs = s.usualSecs else { return nil }
            sum += secs
        }
        return sum
    }

    /// totalLeft is an estimate: a step to come has no time of its own.
    var isEstimate: Bool { workout.steps.dropFirst(index).contains { $0.secs == nil } }

    /// How much of the workout is done, from 0 to 1.
    var progress: Double? { totalLeft.map { elapsed + $0 > 0 ? elapsed / (elapsed + $0) : 0 } }

    /// "12:40 left" of all the workout, or "about 12:40 left".
    var totalLeftText: String? { totalLeft.map { "\(isEstimate ? "about " : "")\(Units.clock(seconds: $0.rounded(.up))) left" } }

    /// What comes after a rest that is next: "Next: Rest, 40 s", then this.
    var afterRest: PlannedWorkout.Step? { next?.isRest == true && workout.steps.indices.contains(index + 2) ? workout.steps[index + 2] : nil }

    /// The exercise of the step. In a rest it is the one to come, thus the athlete can prepare.
    var exercise: PlannedWorkout.Exercise? {
        guard let id = (step?.isRest == true ? next : step)?.exercise else { return nil }
        return workout.exercises?.first { $0.id == id }
    }

    /// What to tell between `before` and now. A change of step has its own alert.
    func cue(since before: WorkoutRun) -> Cue? {
        guard let step, let end = end(of: step), before.index == index, before.startedAt == startedAt, before.extra == extra else { return nil }
        func passed(_ at: TimeInterval) -> Bool { before.elapsed < at && elapsed >= at }
        if step.halfway == true, passed((startedAt + end) / 2) { return .halfway }
        return end - startedAt >= Self.ticksFrom && (1...3).contains { passed(end - Double($0)) } ? .tick : nil
    }

    /// The recording is at `elapsed` active seconds and `distance` metres. Returns the change, if a step ended. After a time asleep it goes past
    /// each step that ended in it, from the moment that step ended, and returns only the last change.
    mutating func update(elapsed: TimeInterval, distance: Double) -> Event? {
        self.elapsed = elapsed
        self.distance = distance
        var event: Event?
        while let step {
            if let end = end(of: step) {
                guard elapsed >= end else { break }
                event = advance(at: end, metres: distance)
            } else if let metres = step.metres {
                guard distance >= startedMetres + metres else { break }
                event = advance(at: elapsed, metres: startedMetres + metres)
            } else {
                break
            }
        }
        return event
    }

    /// Go to the next step now.
    mutating func skip() -> Event? {
        guard !isFinished else { return nil }
        return advance(at: elapsed, metres: distance)
    }

    /// Start this step again, or go to the one before it if this one started just now or the workout is done.
    mutating func back() -> Event? {
        go(to: index > 0 && (isFinished || into < Self.again) ? index - 1 : index, at: elapsed, metres: distance)
    }

    /// More time in this step; only for a step that ends by its time.
    mutating func extend() {
        if case .time = left { extra += Self.extraTime }
    }

    private mutating func advance(at time: TimeInterval, metres: Double) -> Event { go(to: index + 1, at: time, metres: metres) }

    private mutating func go(to: Int, at time: TimeInterval, metres: Double) -> Event {
        index = to
        startedAt = time
        startedMetres = metres
        extra = 0
        return step.map(Event.step) ?? .finished
    }

    /// The changes to come and how long until each, as far as they depend on time only: for the notifications of an app that sleeps.
    func upcoming(limit: Int = 40) -> [(after: TimeInterval, event: Event)] {
        var out: [(after: TimeInterval, event: Event)] = []
        var end = startedAt + extra
        for i in index..<max(index, workout.steps.count) {
            guard out.count < limit, let secs = time(of: workout.steps[i]) else { break }
            end += secs
            out.append((end - elapsed, i + 1 < workout.steps.count ? .step(workout.steps[i + 1]) : .finished))
        }
        return out
    }
}

/// Whether the athlete holds the target of a step, and the warning when they do not.
struct TargetCheck: Sendable, Equatable {
    enum Side: Sendable, Equatable { case low, inside, high }

    /// Out of the range for this long before a warning, and no second warning before this.
    static let patience: TimeInterval = 10, again: TimeInterval = 30
    /// No warning so soon in a step. Heart rate follows the effort slowly.
    static let settle: TimeInterval = 15, settleHeart: TimeInterval = 60

    private(set) var side: Side?
    private var outSince: TimeInterval?
    private var told: TimeInterval?

    /// Where a value is, with the room that the server's page also gives (training_plan._in_range).
    static func side(of value: Double?, in target: PlannedWorkout.Target?) -> Side? {
        guard let value, let target, let low = target.low, let high = target.high else { return nil }
        let room = target.metric == "hr" ? 0.02 : 0.03
        return value < low * (1 - room) ? .low : value > high * (1 + room) ? .high : .inside
    }

    /// Where a value is on a gauge from 0 to 1, with the target from a third to two thirds of it.
    static func position(of value: Double, in target: PlannedWorkout.Target) -> Double? {
        guard let low = target.low, let high = target.high, high > 0 else { return nil }
        let width = max(high - low, high * 0.06), middle = (low + high) / 2
        return min(1, max(0, 0.5 + (value - middle) / (3 * width)))
    }

    /// `into` seconds in a step with this value. Returns the side to warn about, if a warning is due.
    mutating func update(value: Double?, target: PlannedWorkout.Target?, into: TimeInterval) -> Side? {
        side = Self.side(of: value, in: target)
        guard let side, side != .inside, let target else {
            outSince = nil
            return nil
        }
        let since = outSince ?? into
        outSince = since
        guard into >= (target.metric == "hr" ? Self.settleHeart : Self.settle), into - since >= Self.patience,
              told.map({ into - $0 >= Self.again }) ?? true else { return nil }
        told = into
        return side
    }
}

/// The chosen workout, and doing it through a recording. The recorder's figures come in each second (`read`), and the platform gives the
/// sounds and the haptics (`onEvent`, `onWarning`).
@MainActor
@Observable
final class WorkoutGuide {
    struct Reading: Sendable, Equatable {
        var elapsed: TimeInterval
        var distance: Double
        var running: Bool
        var heartRate: Int?
        var power: Int?
        /// m/s.
        var speed: Double?

        /// The figure that a target is about.
        func value(for metric: String?) -> Double? {
            switch metric {
            case "power": power.map(Double.init)
            case "hr": heartRate.map(Double.init)
            case "pace": speed
            default: nil
            }
        }
    }

    private struct Kept: Codable {
        var workout: PlannedWorkout
        var chosenAt: Date
    }

    private(set) var run: WorkoutRun?
    private(set) var recording: UUID?
    private(set) var reading: Reading?
    private(set) var check = TargetCheck()
    private var kept: Kept?
    /// Repetitions end by themselves after their usual time. The device keeps this selection.
    var handsFree: Bool { didSet { defaults.set(handsFree, forKey: Self.handsFreeKey) } }

    @ObservationIgnored var read: (() -> Reading?)?
    @ObservationIgnored var onEvent: ((WorkoutRun.Event) -> Void)?
    /// The last seconds of a step, or the time to change sides.
    @ObservationIgnored var onCue: ((WorkoutRun.Cue) -> Void)?
    @ObservationIgnored var onWarning: ((TargetCheck.Side, PlannedWorkout.Target) -> Void)?
    /// The times of the steps to come changed, or the recording paused or ended (run nil, or not running).
    @ObservationIgnored var onPlan: ((WorkoutRun?) -> Void)?
    @ObservationIgnored private var ticker: Task<Void, Never>?
    @ObservationIgnored private let defaults: UserDefaults
    private static let key = "workout-chosen", handsFreeKey = "workout-hands-free"

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        handsFree = defaults.bool(forKey: Self.handsFreeKey)
        kept = defaults.data(forKey: Self.key).flatMap { try? JSONDecoder().decode(Kept.self, from: $0) }
    }

    /// The workout for the next recording. It is for the day that it was chosen only: next week's ride is not last week's workout.
    var chosen: PlannedWorkout? { kept.flatMap { Calendar.current.isDateInToday($0.chosenAt) ? $0.workout : nil } }

    func choose(_ workout: PlannedWorkout?, at now: Date = .now) {
        kept = workout.map { Kept(workout: $0, chosenAt: now) }
        defaults.set(kept.flatMap { try? JSONEncoder().encode($0) }, forKey: Self.key)
    }

    /// The workout that a recording of this sport does.
    func workout(for sport: Sport) -> PlannedWorkout? {
        chosen.flatMap { w in w.recordAs.map(sport.suits) == true ? w : nil }
    }

    /// A recording started.
    func begin(recording id: UUID, sport: Sport) {
        recording = id
        check = TargetCheck()
        reading = nil
        run = workout(for: sport).map { WorkoutRun(workout: $0, handsFree: handsFree) }
        guard run != nil else { return }
        onPlan?(run)
        ticker?.cancel()
        ticker = Task { [weak self] in
            while !Task.isCancelled {
                self?.tick()
                try? await Task.sleep(for: .seconds(self?.untilTheNextSecond ?? 1))
            }
        }
    }

    /// The seconds of the step, and not of the clock: the countdown and its sounds then change together.
    private var untilTheNextSecond: TimeInterval {
        guard let run, reading?.running == true else { return 1 }
        return 1.01 - run.into.truncatingRemainder(dividingBy: 1)
    }

    func tick() {
        guard let now = read?() else { return }
        take(now)
    }

    func take(_ now: Reading) {
        guard var r = run else { return }
        let was = reading?.running ?? true
        reading = now
        let before = r
        let event = r.update(elapsed: now.elapsed, distance: now.distance)
        run = r
        if now.running != was { onPlan?(now.running ? r : nil) }
        if let event { changed(event) } else if let cue = r.cue(since: before) { onCue?(cue) }
        guard now.running, let target = r.step?.target else { return }
        if let side = check.update(value: now.value(for: target.metric), target: target, into: r.into) { onWarning?(side, target) }
    }

    func skip() { move { $0.skip() } }

    /// Start the step again, or go to the one before it.
    func back() { move { $0.back() } }

    private func move(_ how: (inout WorkoutRun) -> WorkoutRun.Event?) {
        guard var r = run, let event = how(&r) else { return }
        run = r
        changed(event)
        if reading?.running ?? true { onPlan?(r) }
    }

    func extend() {
        run?.extend()
        if reading?.running ?? true { onPlan?(run) }
    }

    private func changed(_ event: WorkoutRun.Event) {
        check = TargetCheck()
        onEvent?(event)
    }

    /// The recording ended, saved or not: the workout is not chosen for the next one.
    func end(recording id: UUID) {
        guard recording == id else { return }
        ticker?.cancel()
        ticker = nil
        let did = run != nil
        recording = nil
        run = nil
        reading = nil
        onPlan?(nil)
        if did { choose(nil) }
    }
}

/// GET /api/v1/training (services/phone_training.page), as each change to it also replies.
struct TrainingPage: Codable, Sendable, Equatable {
    struct Form: Codable, Sendable, Equatable {
        var fitness: Double
        var fatigue: Double
        var form: Double
        var words: String
    }

    struct Plan: Codable, Sendable, Equatable {
        var id: Int
        var name: String
        var daysLeft: Int
        var due: Int
        var done: Int
        /// From api 36.
        var goals: [Goal]?
    }

    /// A goal of the plan, with what the server says about it: the predicted time of an event, or a threshold against its target.
    struct Goal: Codable, Sendable, Equatable {
        struct Line: Codable, Sendable, Equatable {
            var label: String
            var text: String
            var hint: String?
            /// How much of the way from the start of the plan to the target is done, if it is known.
            var pct: Double?
        }

        var text: String
        /// Until its date; nil without one.
        var days: Int?
        var lines: [Line]

        /// "Autumn 10K · 28 days to go".
        var title: String {
            guard let days, days >= 0 else { return text }
            return text + (days == 0 ? " · today" : " · \(days) day\(days == 1 ? "" : "s") to go")
        }
    }

    /// The way to a plan when there is none (plan_progress.start). url is a path of the web.
    struct Start: Codable, Sendable, Equatable {
        struct Action: Codable, Sendable, Equatable {
            var label: String
            var url: String
        }

        /// new, writing, draft or failed.
        var state: String
        var title: String
        var text: String
        var actions: [Action]
    }

    struct Suggestion: Codable, Sendable, Equatable, Identifiable {
        var id: Int
        var title: String
        var reason: String
        var text: String
        /// move or ease.
        var action: String
        var to: String?
    }

    struct Week: Codable, Sendable, Equatable, Identifiable {
        var start: String
        var end: String
        var title: String
        var plannedLoad: Double
        var doneLoad: Double?
        /// A sentence about the training that was not planned, in this week only. From api 36.
        var other: String?
        var workouts: [PlannedWorkout]
        var id: String { start }
    }

    var pending: Bool
    var today: String
    var form: Form?
    var plan: Plan?
    /// nil with a plan. From api 38.
    var start: Start?
    var suggestions: [Suggestion]
    var weeks: [Week]

    var workouts: [PlannedWorkout] { weeks.flatMap(\.workouts) }

    /// The workouts of today, else of the first day after it that has one, without the skipped ones.
    var coming: [PlannedWorkout] {
        let next = workouts.filter { $0.day >= today && !$0.skipped }
        let first = next.map(\.day).min()
        return next.filter { $0.day == first }
    }

    func workout(_ id: Int) -> PlannedWorkout? { workouts.first { $0.id == id } }

    /// The workouts still to do on a day.
    static func open(_ workouts: [PlannedWorkout], on day: Date = .now) -> [PlannedWorkout] {
        workouts.filter { $0.day == key(of: day) && $0.isOpen }
    }

    static func key(of day: Date) -> String { day.formatted(.iso8601.year().month().day().timeSeparator(.omitted).dateSeparator(.dash)) }
}

extension WorkoutRun {
    /// The step ends by its time.
    var isTimed: Bool { if case .time = left { true } else { false } }

    var skipWords: String { next == nil ? "End the workout" : left == .byHand && step?.reps != nil ? "Done" : "Next step" }

    /// What is left of the step: "4:32", "350 m" or "8 repetitions".
    @MainActor
    func leftText(_ units: Units) -> String {
        switch left {
        case .time(let s): Units.clock(seconds: s.rounded(.up))
        case .distance(let m): units.nearby(metres: m)
        case .byHand: step.map { $0.amount ?? $0.text } ?? ""
        case nil: ""
        }
    }
}
