import Foundation
import Network
import Observation

/// A diary entry the phone is talking about: one the server has, or one still in the queue, known by its operation's id until then.
enum EntryRef: Codable, Hashable, Sendable {
    case server(Int)
    case queued(UUID)
}

/// One change to the food diary on its way to the server. Its id is the client_id of what it logs, the same at every try, so an entry whose
/// reply was lost isn't logged twice (routes/nutrition._claim_client_op).
struct FoodOp: Codable, Identifiable, Equatable, Sendable {
    enum Kind: Codable, Equatable, Sendable {
        case log(FoodLogBody)
        /// A saved meal; `entries` is what it comes to, for the diary to show meanwhile.
        case meal(id: Int, name: String, scale: Double, meal: String, date: String, entries: [FoodLogBody])
        /// What came of an estimate (MealReview): its entries and the drinks counted as water, logged together or not at all.
        case batch(name: String, entries: [FoodLogBody], waterMl: Double, date: String)
        /// The day before's entries, all of them or one meal's (`meal`, called `label`), which the server copies as they are when it gets this;
        /// `entries` is what the phone knows of them, for the diary to show meanwhile.
        case copy(from: String, date: String, meal: String?, label: String, entries: [FoodLogBody])
        case edit(EntryRef, FoodLogBody)
        /// `date` is nil in one queued by an app from before the diary had other days than today.
        case delete(EntryRef, name: String, date: String?)
        case water(ml: Double, date: String)
        case undoWater(EntryRef, ml: Double, date: String)
    }

    var id = UUID()
    /// The server it was made for: it goes nowhere else, as recordings do (SavedRide.server).
    var server: URL
    var kind: Kind
    /// Sent at least once with no answer, so the server may have it already.
    var attempted = false
    /// The entry's id once the server has it. Such an operation stays until /today has been loaded again, so the diary doesn't lose it between.
    var serverID: Int?
    var done = false

    /// The entry it changes, for one that isn't new.
    var target: EntryRef? {
        switch kind {
        case .edit(let ref, _), .delete(let ref, _, _), .undoWater(let ref, _, _): ref
        case .log, .meal, .batch, .copy, .water: nil
        }
    }

    /// The day it changes.
    var date: String? {
        switch kind {
        case .log(let body), .edit(_, let body): body.date
        case .meal(_, _, _, _, let date, _), .batch(_, _, _, let date), .copy(_, let date, _, _, _), .water(_, let date), .undoWater(_, _, let date): date
        case .delete(_, _, let date): date
        }
    }

    mutating func retarget(_ ref: EntryRef) {
        switch kind {
        case .edit(_, let body): kind = .edit(ref, body)
        case .delete(_, let name, let date): kind = .delete(ref, name: name, date: date)
        case .undoWater(_, let ml, let date): kind = .undoWater(ref, ml: ml, date: date)
        case .log, .meal, .batch, .copy, .water: break
        }
    }

    /// What it was doing, for the message when the server refuses it.
    var what: String {
        switch kind {
        case .log(let body): "log \(body.name)"
        case .meal(_, let name, _, _, _, _): "log \(name)"
        case .batch(let name, _, _, _): "log \(name)"
        case .edit(_, let body): "change \(body.name)"
        case .copy(_, _, _, let label, _): "copy \(label)"
        case .delete(_, let name, _): "delete \(name)"
        case .water: "log your water"
        case .undoWater: "undo your water"
        }
    }
}

/// A request to one of the nutrition endpoints or /today: what FoodDiary sends through, so the tests can answer for the server.
struct FoodCall: Equatable, Sendable {
    var method = "GET"
    var path: String
    var query: [URLQueryItem] = []
    var body: Data?
    var contentType = "application/json"
    /// Longer than usual for a reply that takes a while.
    var timeout: TimeInterval?
    /// The diary's server: the request goes to no other, also if the phone was paired with one meanwhile.
    var server: URL?
}

/// One row of the diary on screen.
struct DiaryRow: Identifiable, Equatable {
    /// nil for a food of a saved meal that isn't on the server yet: it has no entry of its own to change.
    var ref: EntryRef?
    var entry: FoodEntry
    /// Not on the server yet.
    var waiting: Bool
    var id: String
}

/// The Today screen's data, and the food diary's changes to it. Every change is kept on the phone first and shown at once, then sent in
/// order; one made offline waits, and goes when the app is next open with a connection. The last /today is kept too, so there's a diary to
/// add to with no connection. Another day's diary (`go`) is /today with its date, kept the same way. Each change carries its own day, so it
/// lands there whenever it's sent.
///
/// Sending and loading take turns (`refresh`), so a /today never comes back while an entry is in flight and shows it twice.
@MainActor
@Observable
final class FoodDiary {
    typealias Transport = @MainActor (FoodCall) async throws(AppError) -> Data

    private(set) var ops: [FoodOp] = []
    /// The photos and the note of a meal still to be estimated.
    let mealDraft: MealDraft
    private(set) var error: AppError?
    /// The last try didn't reach the server, so what's shown is from `loadedAt`.
    private(set) var offline = false
    private var loadedAt: Date?
    /// A change the server refused, or that the phone couldn't keep: said once, by TodayView.
    var problem: String?
    private var loaded: Today?
    /// Other days' diaries, as they were last loaded.
    private var others: [String: (diary: Today, at: Date)] = [:]
    /// The day on screen when it isn't today, and what today was when it was picked: the next day, the app is back on today, so that breakfast
    /// doesn't go on the day looked at the night before.
    private var picked: (day: String, on: String)?
    private var server: URL?

    private let directory: URL
    private let carry: Transport
    private let canSend: @MainActor () -> Bool
    private let canPickDay: @MainActor () -> Bool
    private let now: () -> Date
    private let calendar: Calendar
    /// Entries sent this session, for a card still open on one by its queue id after the queue has let go of it.
    @ObservationIgnored private var sentIDs: [UUID: Int] = [:]
    @ObservationIgnored private var running: Task<Void, Never>?
    @ObservationIgnored private var again = false
    @ObservationIgnored private var wantsToday = false
    /// The ids of requests that make something and whose reply hasn't come: the same one asked for again is the same one (FoodShelf.make).
    @ObservationIgnored var making: [String: UUID] = [:]
    @ObservationIgnored private let network = NWPathMonitor()

    convenience init(session: Session) {
        self.init(transport: { call async throws(AppError) in
            try await session.call(on: call.server) { client async throws(AppError) in
                try await client.data(call.path, method: call.method, query: call.query, body: call.body, contentType: call.contentType,
                                      timeout: call.timeout)
            }
        }, canSend: { session.info?.canLogFood == true }, canPickDay: { session.info?.hasWholeDiary == true })
        server = session.pairing?.server
        loadSaved()
        network.pathUpdateHandler = { [weak self] path in
            guard path.status == .satisfied else { return }
            Task { @MainActor in
                guard let self, self.offline || self.waitingCount > 0 else { return }
                await self.refresh()
            }
        }
        network.start(queue: .main)
    }

    init(directory: URL? = nil, now: @escaping () -> Date = { .now }, calendar: Calendar = .current, transport: @escaping Transport,
         canSend: @escaping @MainActor () -> Bool = { true }, canPickDay: @escaping @MainActor () -> Bool = { true }) {
        let base = (try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))
            ?? FileManager.default.temporaryDirectory
        self.directory = directory ?? base.appending(path: "Food", directoryHint: .isDirectory)
        mealDraft = MealDraft(folder: self.directory.appending(path: "Draft", directoryHint: .isDirectory))
        carry = transport
        self.canSend = canSend
        self.canPickDay = canPickDay
        self.now = now
        self.calendar = calendar
        try? FileManager.default.createDirectory(at: self.directory, withIntermediateDirectories: true)
        if let data = try? Data(contentsOf: queueURL), let saved = try? JSONDecoder().decode([FoodOp].self, from: data) { ops = saved }
    }

    func transport(_ call: FoodCall) async throws(AppError) -> Data {
        var call = call
        call.server = server
        return try await carry(call)
    }

    // MARK: - Which server

    /// The paired server, or nil when unpaired. What was kept from another one is thrown away, but its unsent changes wait for it.
    func use(_ server: URL?) {
        if let server, let mine = self.server, mine.isSameServer(as: server) { return }
        self.server = server
        mealDraft.clear()
        loaded = nil
        loadedAt = nil
        others = [:]
        picked = nil
        making = [:]
        error = nil
        offline = false
        loadSaved()
        if server != nil { Task { await refresh() } }
    }

    private func loadSaved() {
        guard let server, let saved = readSaved("today"), saved.server.isSameServer(as: server) else {
            try? FileManager.default.removeItem(at: savedFolder)
            return
        }
        loaded = try? JSONDecoder.headwind.decode(Today.self, from: saved.data)
        loadedAt = saved.at
    }

    /// The server answers at a new address (Session.move): its waiting changes follow it there.
    func serverMoved(from old: URL, to new: URL) {
        for i in ops.indices where ops[i].server.isSameServer(as: old) { ops[i].server = new }
        if server?.isSameServer(as: old) == true { server = new }
        keep()
    }

    func waitingCount(for server: URL) -> Int { ops.filter { !$0.done && $0.server.isSameServer(as: server) }.count }
    var waitingCount: Int { server.map(waitingCount) ?? 0 }

    private var mine: [FoodOp] { ops.filter { op in server.map { op.server.isSameServer(as: $0) } ?? false } }

    // MARK: - Which day

    /// The server's today, unless that was loaded on an earlier day.
    var todayDate: String {
        if let loaded, let loadedAt, calendar.isDate(loadedAt, inSameDayAs: now()) { return loaded.date }
        return DiaryDay.text(now(), calendar: calendar)
    }

    /// The day on screen, which new entries go on. A screen that adds or changes one keeps the day it was opened for.
    var day: String { picked.flatMap { $0.on == todayDate && canPickDay() ? $0.day : nil } ?? todayDate }

    var isToday: Bool { day == todayDate }

    /// As far as tomorrow, as on the web.
    var hasNextDay: Bool { day <= todayDate }

    func step(_ days: Int) { go(to: DiaryDay.move(day, by: days, calendar: calendar)) }

    /// Another day's diary on screen, or with nil today's.
    func go(to day: String?) {
        guard canPickDay() else { return }
        picked = day.flatMap { $0 == todayDate ? nil : ($0, todayDate) }
        bringBack(self.day)
        Task { await refresh(today: false) }
    }

    func label(_ day: String) -> String { DiaryDay.label(day, today: todayDate, calendar: calendar) }

    /// The day on screen has been loaded, now or before; otherwise only what this phone has put on it is known.
    var isLoaded: Bool { reply(for: day) != nil }

    /// When what's shown was loaded.
    var shownAt: Date? { reply(for: day)?.at }
    /// When `today` is from; nil until today itself has been loaded, as on a new day with no connection.
    var todayAt: Date? { reply(for: todayDate)?.at }

    private func reply(for day: String) -> (diary: Today, at: Date)? {
        if let loaded, let loadedAt, loaded.date == day { return (loaded, loadedAt) }
        return others[day]
    }

    /// The copy of a day kept on the phone from before.
    private func bringBack(_ day: String) {
        guard reply(for: day) == nil, let server, let saved = readSaved(Self.name(of: day)), saved.server.isSameServer(as: server),
              let diary = try? JSONDecoder.headwind.decode(Today.self, from: saved.data) else { return }
        others[day] = (diary, saved.at)
    }

    private static let dayPrefix = "day-"
    private static func name(of day: String) -> String { dayPrefix + day.filter { $0.isNumber || $0 == "-" } }

    // MARK: - What the screen shows

    /// Today, whichever day is on screen.
    var today: Today? { diary(on: todayDate) }
    /// The day on screen.
    var shown: Today? { diary(on: day) }

    /// /today, or a day's, with this phone's own changes on it. One that hasn't been loaded has the goals and meals and nothing in it.
    private func diary(on day: String) -> Today? {
        guard let any = reply(for: day)?.diary ?? loaded else { return nil }
        var t = any.date == day ? any : any.emptied(for: day)
        if day != todayDate { t = t.withoutWhatIsAboutToday }
        let changes = changes(on: day)
        guard !changes.isEmpty else { return t }
        t.entries = rows(on: day).map(\.entry)
        t.waterMl = max(0, changes.reduce(t.waterMl ?? 0) { sum, op in
            switch op.kind {
            case .water(let ml, _), .batch(_, _, let ml, _): sum + ml
            case .undoWater(_, let ml, _): sum - ml
            default: sum
            }
        })
        t.countUp()
        return t
    }

    private func changes(on day: String) -> [FoodOp] { mine.filter { $0.date == nil || $0.date == day } }

    /// The entries of the day on screen, with the waiting ones after the server's.
    var rows: [DiaryRow] { rows(on: day) }

    func rows(on day: String) -> [DiaryRow] {
        var rows: [DiaryRow] = (reply(for: day)?.diary.entries ?? []).map {
            DiaryRow(ref: .server($0.id), entry: $0, waiting: false, id: "s\($0.id)")
        }
        for op in changes(on: day) {
            switch op.kind {
            case .log(let body):
                rows.append(DiaryRow(ref: .queued(op.id), entry: body.entry, waiting: !op.done, id: op.id.uuidString))
            case .meal(_, _, _, _, _, let entries), .copy(_, _, _, _, let entries):
                for (n, body) in entries.enumerated() {
                    rows.append(DiaryRow(ref: nil, entry: body.entry, waiting: !op.done, id: "\(op.id.uuidString)-\(n)"))
                }
            case .batch(_, let entries, let water, _):
                for (n, body) in entries.enumerated() {
                    // Alone, it can be changed or deleted while it waits; the server answers with the first entry's id only
                    let ref = entries.count == 1 && water == 0 ? EntryRef.queued(op.id) : nil
                    rows.append(DiaryRow(ref: ref, entry: body.entry, waiting: !op.done, id: "\(op.id.uuidString)-\(n)"))
                }
            case .edit(let ref, let body):
                guard let i = index(of: ref, in: rows) else { continue }
                var entry = body.entry
                (entry.id, entry.nutriScoreLabel, entry.tags) = (rows[i].entry.id, rows[i].entry.nutriScoreLabel, rows[i].entry.tags)
                rows[i].entry = entry
                rows[i].waiting = !op.done
            case .delete(let ref, _, _):
                if let i = index(of: ref, in: rows) { rows.remove(at: i) }
            case .water, .undoWater: break
            }
        }
        return rows
    }

    private func index(of ref: EntryRef, in rows: [DiaryRow]) -> Int? {
        rows.firstIndex { $0.ref == ref || $0.ref.map(settled) == settled(ref) }
    }

    /// A queued entry's place on the server once it has one.
    private func settled(_ ref: EntryRef) -> EntryRef {
        guard case .queued(let id) = ref else { return ref }
        return (sentIDs[id] ?? ops.first { $0.id == id }?.serverID).map(EntryRef.server) ?? ref
    }

    /// The water Undo takes away: the last one added on the day on screen, here or on the web. nil when there's none, or it isn't known until the
    /// next load.
    var lastWater: (ref: EntryRef, ml: Double)? {
        let changes = changes(on: day)
        let undone = Set(changes.compactMap { op -> EntryRef? in if case .undoWater(let ref, _, _) = op.kind { settled(ref) } else { nil } })
        for op in changes.reversed() {
            if case .water(let ml, _) = op.kind, !undone.contains(settled(.queued(op.id))) { return (.queued(op.id), ml) }
            if case .batch(_, _, let ml, _) = op.kind, ml > 0 { return nil }                                // its water has no id here yet
        }
        guard let last = reply(for: day)?.diary.lastWater, !undone.contains(.server(last.id)) else { return nil }
        return (.server(last.id), last.ml)
    }

    // MARK: - Changes

    func log(_ body: FoodLogBody) { add(.log(body)) }

    func log(_ meal: SavedMeal, scale: Double, for mealKey: String, on date: String) {
        let entries = meal.items.map {
            FoodLogBody(date: date, name: $0.foodName, nutrients: $0.nutrients.scaled(by: scale), grams: $0.servingG.map { $0 * scale }, meal: mealKey,
                        source: "saved_meal")
        }
        add(.meal(id: meal.id, name: meal.name, scale: scale, meal: mealKey, date: date, entries: entries))
    }

    /// An estimate as it was checked, kept for next time too if that was chosen.
    func log(_ review: MealReview, for mealKey: String, on date: String) {
        let entries = review.entries(date: date, meal: mealKey), water = review.waterMl
        guard !entries.isEmpty || water > 0 else { return }
        add(.batch(name: entries.isEmpty ? "your water" : review.isNamed && !review.name.isEmpty ? review.name : review.aiName, entries: entries, waterMl: water,
                   date: date))
        guard let call = review.saveCall(entries) else { return }
        Task {
            do throws(AppError) {
                _ = try await transport(call)
            } catch {
                problem = "Headwind logged it, but could not save it for the next time."
            }
        }
    }

    /// Copy yd: the day before `date`'s entries for a meal, or with nil all of them, put on `date` too.
    func copy(_ meal: Today.Meal?, to date: String) {
        let from = DiaryDay.move(date, by: -1, calendar: calendar)
        bringBack(from)
        let entries = rows(on: from).map(\.entry).filter { meal == nil || ($0.mealType ?? "uncategorised") == meal?.key }.map { entry in
            var body = FoodLogBody(again: entry, date: date)
            body.source = "copied"
            return body
        }
        add(.copy(from: from, date: date, meal: meal?.key, label: meal?.label ?? "whole day", entries: entries))
    }

    func change(_ ref: EntryRef, to body: FoodLogBody) { add(.edit(settled(ref), body)) }

    func delete(_ ref: EntryRef, name: String, on date: String) {
        if !takeBack(ref) { add(.delete(settled(ref), name: name, date: date)) }
    }

    func addWater(ml: Double) { add(.water(ml: ml, date: day)) }

    func undoWater() {
        guard let last = lastWater else { return }
        if !takeBack(last.ref) { add(.undoWater(settled(last.ref), ml: last.ml, date: day)) }
    }

    /// An entry that has never been sent just leaves the queue, with whatever was done to it since.
    private func takeBack(_ ref: EntryRef) -> Bool {
        guard case .queued(let id) = ref, let op = ops.first(where: { $0.id == id }), !op.attempted, !op.done else { return false }
        ops.removeAll { $0.id == id || $0.target == ref }
        keep()
        return true
    }

    private func add(_ kind: FoodOp.Kind) {
        guard let server else { return }
        ops.append(FoodOp(server: server, kind: kind))
        keep()
        Task { await refresh() }
    }

    // MARK: - Sending and loading

    /// Send what's waiting, then load the day on screen, and today too unless it's only the day that changed. A call made meanwhile has the
    /// running one go round again, and waits for it.
    func refresh(today: Bool = true) async {
        wantsToday = wantsToday || today
        if let running {
            again = true
            await running.value
            return
        }
        guard server != nil else { return }
        let work = Task {
            repeat {
                again = false
                let today = wantsToday
                wantsToday = false
                let reached = await send()
                await load(today: today, quietly: !reached)
            } while again
            running = nil                       // nothing is awaited since `again` was read, so no call is missed
        }
        running = work
        await work.value
    }

    /// In order, oldest first. False when the server couldn't be reached. One the server fails over (a 500) waits for the next time, with
    /// whatever else is about its entry; the others go on.
    private func send() async -> Bool {
        var held = Set<EntryRef>()
        for queued in mine where !queued.done {
            guard canSend() else { return true }            // Nutrition is off, or the server is too old: they wait
            guard var op = mine.first(where: { $0.id == queued.id }) else { continue }      // taken back, or the pairing changed meanwhile
            if let target = op.target {
                let now = settled(target)
                if held.contains(now) { continue }
                if case .queued = now { continue }          // its entry hasn't got there
                op.retarget(now)
            }
            let before = op.attempted
            op.attempted = true
            put(op)                                         // before it goes: if the app dies now, the server may have it
            do throws(AppError) {
                let data = try await transport(call(for: op))
                // A login page or a hotel's Wi-Fi answers 200 too: only Headwind's own ok counts.
                guard let reply = try? JSONDecoder().decode(Reply.self, from: data), reply.ok else { throw AppError.unexpectedResponse }
                op.serverID = reply.id
                op.done = true
                if let id = op.serverID, op.target == nil { sentIDs[op.id] = id }
                if reply.count == 0, case .copy(let from, let date, let meal, let label, _) = op.kind {
                    op.kind = .copy(from: from, date: date, meal: meal, label: label, entries: [])
                    problem = "Nothing logged for \(label) on \(self.label(from))."
                }
                put(op)
            } catch {
                AppLog.sync.error("A food diary change wasn't taken: \(why: error)")
                switch Self.outcome(of: error) {
                case .unreachable:
                    op.attempted = before || !error.neverArrived
                    put(op)
                    return false
                case .stop:
                    return true
                case .later:
                    held.insert(op.target ?? .queued(op.id))
                case .refused:
                    ops.removeAll { $0.id == op.id || $0.target == .queued(op.id) }
                    keep()
                    problem = "Headwind could not \(op.what): \(error.localizedDescription)"
                }
            }
        }
        return true
    }

    enum Outcome {
        /// No answer from Headwind: the rest would get none either.
        case unreachable
        /// It answered, but isn't taking anything now (Nutrition switched off, too many requests).
        case stop
        /// It failed over this one.
        case later
        /// It won't have this one, now or ever.
        case refused
    }

    /// Only the server's own word ({"error": …}) drops a change. A status alone may be a proxy's, with Headwind down behind it.
    nonisolated static func outcome(of error: AppError) -> Outcome {
        guard case .serverError(let status, let message) = error else { return .unreachable }
        switch status {
        case 403, 429: return .stop
        case 408, 502, 503, 504: return .unreachable
        case 400..<500 where message != nil: return .refused
        default: return .later
        }
    }

    private struct Reply: Decodable { var ok: Bool; var id: Int?; var count: Int? }
    private struct MealBody: Encodable { var client_id: String; var date: String; var meal_type: String; var scale: Double }
    private struct BatchBody: Encodable { var client_id: String; var date: String; var items: [FoodLogBody]; var water_ml: Double? }
    private struct CopyBody: Encodable { var client_id: String; var from_date: String; var to_date: String; var meal_type: String? }
    private struct WaterBody: Encodable { var client_id: String; var date: String; var ml: Double }

    private func call(for op: FoodOp) throws(AppError) -> FoodCall {
        func post(_ path: String, _ body: some Encodable) throws(AppError) -> FoodCall {
            do {
                return FoodCall(method: "POST", path: "/nutrition/api/\(path)", body: try JSONEncoder().encode(body))
            } catch {
                throw .validationError(message: "The app could not make the request: \(error.localizedDescription)")
            }
        }
        func id(_ ref: EntryRef) -> Int { if case .server(let id) = ref { id } else { 0 } }     // send() has settled it
        switch op.kind {
        case .log(var body):
            body.client_id = op.id.uuidString
            return try post("log", body)
        case .edit(let ref, var body):
            body.id = id(ref)
            return try post("log", body)
        case .meal(let mealID, _, let scale, let meal, let date, _):
            return try post("saved-meals/\(mealID)/log", MealBody(client_id: op.id.uuidString, date: date, meal_type: meal, scale: scale))
        case .batch(_, let entries, let water, let date):
            return try post("log-batch", BatchBody(client_id: op.id.uuidString, date: date, items: entries, water_ml: water > 0 ? water : nil))
        case .copy(let from, let date, let meal, _, _):
            return try post("copy-day", CopyBody(client_id: op.id.uuidString, from_date: from, to_date: date, meal_type: meal))
        case .water(let ml, let date):
            return try post("water", WaterBody(client_id: op.id.uuidString, date: date, ml: ml))
        case .delete(let ref, _, _):
            return FoodCall(method: "DELETE", path: "/nutrition/api/log/\(id(ref))")
        case .undoWater(let ref, _, _):
            return FoodCall(method: "DELETE", path: "/nutrition/api/water/\(id(ref))")
        }
    }

    private func load(today: Bool, quietly: Bool) async {
        guard let server else { return }
        if quietly {                                        // it has just not answered: no second wait for the same
            offline = true
            if loaded != nil { return }
        }
        // A day's reply has everything sent for it before it was asked for, so what was sent is let go of once its day is loaded again. That's the
        // day on screen and today, and any other the phone keeps a copy of, which would be out of date. The rest nobody is looking at.
        let current = todayDate, shown = day
        let sent = Set(mine.filter(\.done).map { $0.date ?? current })
        let days = canPickDay() ? Set([shown]).union(sent.filter { reply(for: $0) != nil || readSaved(Self.name(of: $0)) != nil }).subtracting([current]) : []
        var settledDays = sent.subtracting(days).subtracting([current])
        var failed: AppError?
        for day in days.sorted(by: { a, b in a == shown || (b != shown && a < b) }) where failed?.isNetworkError != true {
            do throws(AppError) {
                let (diary, data) = try await fetchDay(day)
                guard self.server == server else { return }                 // paired with another meanwhile
                if diary.date == day {
                    others[day] = (diary, now())
                    save(SavedReply(server: server, at: now(), data: data), as: Self.name(of: day))
                }
                settledDays.insert(day)
            } catch {
                guard self.server == server else { return }
                failed = error
            }
        }
        if (today || sent.contains(current) || loaded?.date != current), failed?.isNetworkError != true {
            do throws(AppError) {
                let (fresh, data) = try await fetchDay(nil)
                guard self.server == server else { return }
                if let old = loaded, old.date != fresh.date, others[old.date] == nil, !sent.contains(old.date), let saved = readSaved("today") {
                    others[old.date] = (old, saved.at)                      // yesterday, for looking back and Copy yd with no connection
                    save(saved, as: Self.name(of: old.date))
                }
                loaded = fresh
                loadedAt = now()
                save(SavedReply(server: server, at: now(), data: data), as: "today")
                settledDays.formUnion([fresh.date, current])
            } catch {
                guard self.server == server else { return }
                failed = error
            }
        }
        error = failed
        offline = failed?.isNetworkError == true
        // What's still waiting may be about an entry that's let go of here.
        for i in ops.indices where !ops[i].done { if let ref = ops[i].target { ops[i].retarget(settled(ref)) } }
        ops.removeAll { $0.done && $0.server.isSameServer(as: server) && settledDays.contains($0.date ?? current) }
        keep()
    }

    /// /today, or another day's.
    private func fetchDay(_ day: String?) async throws(AppError) -> (Today, Data) {
        let data = try await transport(FoodCall(path: "today", query: day.map { [URLQueryItem(name: "date", value: $0)] } ?? []))
        return (try Self.decode(data), data)
    }

    // MARK: - The add screen's lists

    /// A list as it was last loaded, for the add screen to show at once and with no connection.
    func saved<T: Decodable>(_ list: FoodList, as type: T.Type = T.self) -> T? {
        guard let server, let reply = readSaved(list.name), reply.server.isSameServer(as: server) else { return nil }
        return try? JSONDecoder.headwind.decode(T.self, from: reply.data)
    }

    func fetch<T: Decodable>(_ list: FoodList, as type: T.Type = T.self) async throws(AppError) -> T {
        guard let server else { throw .notPaired }
        let data = try await transport(list.call)
        let value: T = try Self.decode(data)
        if list.isKept { save(SavedReply(server: server, at: now(), data: data), as: list.name) }
        return value
    }

    func search(_ text: String) async throws(AppError) -> [Food] {
        try Self.decode(try await transport(FoodCall(path: "/nutrition/api/search", query: [URLQueryItem(name: "q", value: text)])))
    }

    /// The product with this barcode, or nil when Open Food Facts doesn't know it.
    func lookUp(barcode: String) async throws(AppError) -> Food? {
        do throws(AppError) {
            var food: Food = try Self.decode(try await transport(FoodCall(path: "/nutrition/api/lookup/\(barcode)")))
            food.barcode = barcode
            return food
        } catch {
            if case .serverError(404, _) = error { return nil }
            throw error
        }
    }

    /// A food with this barcode among those kept on the phone, for a scan with no connection.
    func kept(barcode: String) -> Food? {
        let foods = (loaded?.favourites ?? []) + (loaded?.recent ?? []) + (rows(on: todayDate) + rows).map { Food(entry: $0.entry) }
        return foods.first { $0.barcode == barcode }
    }

    /// What the AI makes of the photos and the note, either of which may be missing. It can take a while, on a local model minutes.
    func estimate(photos: [Data], note: String) async throws(AppError) -> MealEstimate {
        let form = APIClient.form(fields: ["hint": note], files: photos.enumerated().map {
            APIClient.FormFile(field: "photo", name: "photo-\($0.offset + 1).jpg", mimeType: "image/jpeg", data: $0.element)
        })
        let data = try await transport(FoodCall(method: "POST", path: "/nutrition/api/estimate-meal", body: form.body, contentType: form.contentType, timeout: 300))
        return try Self.decode(data)
    }

    func addToGoTos(_ serving: Serving) async throws(AppError) {
        struct Body: Encodable {
            var foodName: String, barcode: String?, brand: String?, calories: Double?, protein: Double?, carbs: Double?, fat: Double?, satFat: Double?,
                salt: Double?, servingG: Double?, imageUrl: String?
        }
        let food = serving.food, total = serving.total, n = total.nutrients
        let data: Data
        do {
            data = try JSONEncoder().encode(Body(foodName: food.name, barcode: food.barcode, brand: food.brand, calories: n.calories, protein: n.protein,
                                                 carbs: n.carbs, fat: n.fat, satFat: n.satFat, salt: n.salt, servingG: total.grams, imageUrl: food.imageUrl))
        } catch {
            throw .unexpectedResponse
        }
        _ = try await transport(FoodCall(method: "POST", path: "/nutrition/api/favourites", body: data))
    }

    static func decode<T: Decodable>(_ data: Data) throws(AppError) -> T {
        do {
            return try JSONDecoder.headwind.decode(T.self, from: data)
        } catch {
            throw .unexpectedResponse
        }
    }

    // MARK: - Files

    private struct SavedReply: Codable { var server: URL; var at: Date; var data: Data }

    private var queueURL: URL { directory.appending(path: "queue.json") }
    /// Copies of the server's replies; the queue isn't in it, so clearing it loses nothing.
    private var savedFolder: URL { directory.appending(path: "Saved", directoryHint: .isDirectory) }

    private func put(_ op: FoodOp) {
        guard let i = ops.firstIndex(where: { $0.id == op.id }) else { return }
        ops[i] = op
        keep()
    }

    private func keep() {
        do {
            try JSONEncoder().encode(ops).write(to: queueURL, options: .atomic)
        } catch {
            problem = AppError.storage(underlying: error).localizedDescription
        }
    }

    private func save(_ reply: SavedReply, as name: String) {
        try? FileManager.default.createDirectory(at: savedFolder, withIntermediateDirectories: true)
        try? JSONEncoder().encode(reply).write(to: savedFolder.appending(path: "\(name).json"), options: .atomic)
        guard name.hasPrefix(Self.dayPrefix), let files = try? FileManager.default.contentsOfDirectory(atPath: savedFolder.path(percentEncoded: false)) else { return }
        for old in files.filter({ $0.hasPrefix(Self.dayPrefix) && $0 != "\(name).json" }).sorted().dropLast(Self.daysKept - 1) {
            try? FileManager.default.removeItem(at: savedFolder.appending(path: old))
        }
    }

    /// How many other days' diaries are kept for opening with no connection, the latest first.
    private static let daysKept = 14

    private func readSaved(_ name: String) -> SavedReply? {
        (try? Data(contentsOf: savedFolder.appending(path: "\(name).json"))).flatMap { try? JSONDecoder().decode(SavedReply.self, from: $0) }
    }
}

/// The add screen's lists, and where each comes from.
enum FoodList: Equatable, Sendable {
    case recent(meal: String, offset: Int = 0)
    case goTos, savedMeals, myFoods

    static let page = 20

    var call: FoodCall {
        switch self {
        case .recent(let meal, let offset):
            FoodCall(path: "/nutrition/api/recent", query: [URLQueryItem(name: "meal_type", value: meal), URLQueryItem(name: "offset", value: String(offset)),
                                                            URLQueryItem(name: "limit", value: String(Self.page))])
        case .goTos: FoodCall(path: "/nutrition/api/favourites")
        case .savedMeals: FoodCall(path: "/nutrition/api/saved-meals")
        case .myFoods: FoodCall(path: "/nutrition/api/my-foods")
        }
    }

    var name: String {
        switch self {
        case .recent(let meal, _): "recent-\(meal.filter { $0.isLetter || $0 == "_" })"
        case .goTos: "gotos"
        case .savedMeals: "saved-meals"
        case .myFoods: "my-foods"
        }
    }

    /// A list's first page is kept on the phone.
    var isKept: Bool { if case .recent(_, let offset) = self { offset == 0 } else { true } }
}

extension Today {
    /// The same screen at the start of another day: the goals, meals and foods to pick from stay, and nothing is eaten yet.
    func emptied(for day: String) -> Today {
        var t = self
        t.date = day
        (t.entries, t.waterMl, t.lastWater, t.workouts, t.steps, t.burned, t.burnSource, t.weight) = ([], 0, nil, [], nil, nil, nil, nil)
        t.countUp()
        return t
    }

    /// Another day's screen is the food diary: these are about now. (The server leaves them out of one it's asked for; the last /today has them.)
    var withoutWhatIsAboutToday: Today {
        var t = self
        (t.workouts, t.steps, t.activityGoals, t.challenges) = (nil, nil, nil, nil)
        return t
    }

    /// The day's totals from its entries, as the server adds them (routes/api_v1.today).
    mutating func countUp() {
        let entries = entries ?? []
        func sum(_ v: (FoodEntry) -> Double?) -> Double { (entries.reduce(0) { $0 + (v($1) ?? 0) } * 10).rounded() / 10 }
        let eaten = Macros(calories: sum(\.calories), protein: sum(\.protein), carbs: sum(\.carbs), fat: sum(\.fat), fibre: sum(\.fibre), satFat: sum(\.satFat),
                           salt: sum(\.salt))
        self.eaten = eaten
        remaining = Remaining(calories: goals?.cal.map { ($0 - (eaten.calories ?? 0)).rounded() }, protein: goals?.protein.map { ($0 - (eaten.protein ?? 0)).rounded() })
    }
}

private extension AppError {
    /// The request can't have reached the server: there was no connection, or no one to connect to.
    var neverArrived: Bool {
        if case .notPaired = self { return true }           // or it's paired with another one now
        guard case .networkError(let error) = self, let code = (error as? URLError)?.code else { return false }
        return [.notConnectedToInternet, .cannotFindHost, .cannotConnectToHost, .dnsLookupFailed, .dataNotAllowed, .internationalRoamingOff].contains(code)
    }
}
