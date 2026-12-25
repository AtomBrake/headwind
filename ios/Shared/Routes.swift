import Foundation
import Observation

/// The route calls, for the phone and the Watch alike (api 7).
extension APIClient {
    /// The rider's routes that suit the sport, newest first.
    func routes(for sport: Sport) async throws(AppError) -> [RouteSummary] {
        try await get("routes", query: [URLQueryItem(name: "sport", value: sport.rawValue)], as: RouteList.self).routes
    }

    /// One route to follow, with the athlete's pace for the sport being recorded.
    func route(_ id: Int, for sport: Sport) async throws(AppError) -> FollowRoute {
        var route = try await get("routes/\(id)", query: [URLQueryItem(name: "sport", value: sport.rawValue)], as: FollowRoute.self)
        route.fetchedAt = .now
        guard route.isUsable else { throw .unexpectedResponse }
        return route
    }
}

/// The routes this device keeps, so one can be followed with no signal (normal mid-ride): the one chosen for the next recording (or the
/// one being followed), every route fetched to follow (on the Watch, the routes the phone sent too), and the last list for each sport.
/// Files in Application Support/Routes, one per route, and the choice in UserDefaults.
@MainActor
@Observable
final class RouteStore {
    /// The route the next recording follows, or the one being followed now.
    private(set) var chosen: FollowRoute?
    /// The last list fetched for each sport (Sport rawValue), shown while a new one loads or with no signal.
    private(set) var lists: [String: [RouteSummary]] = [:]
    /// Off-route alerts: whether to give them, and how far off counts. Set in the phone's Settings; the Watch has them from the phone.
    var alerts: Bool {
        didSet { defaults.set(alerts, forKey: Self.alertsKey) }
    }
    var offMetres: Double {
        didSet { defaults.set(offMetres, forKey: Self.offKey) }
    }

    /// The alerts before each turn.
    var turnAlerts: Bool {
        didSet { defaults.set(turnAlerts, forKey: Self.turnsKey) }
    }

    @ObservationIgnored private let defaults: UserDefaults
    @ObservationIgnored let directory: URL
    private static let chosenKey = "route-chosen", alertsKey = "route-alerts", offKey = "route-off-metres", turnsKey = "route-turn-alerts", listsFile = "lists.json"
    /// Routes kept on the device besides the chosen one, newest first: older ones go.
    static let keep = 30

    nonisolated static var standardDirectory: URL {
        let dir = (try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))
            ?? FileManager.default.temporaryDirectory
        return dir.appending(path: "Routes", directoryHint: .isDirectory)
    }

    init(defaults: UserDefaults = .standard, directory: URL = RouteStore.standardDirectory) {
        self.defaults = defaults
        self.directory = directory
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        alerts = defaults.object(forKey: Self.alertsKey) as? Bool ?? true
        turnAlerts = defaults.object(forKey: Self.turnsKey) as? Bool ?? true
        let off = defaults.double(forKey: Self.offKey)
        offMetres = off > 0 ? off : OffRouteAlarm.standard
        let id = defaults.integer(forKey: Self.chosenKey)
        chosen = id > 0 ? stored(id) : nil
        lists = (try? Data(contentsOf: directory.appending(path: Self.listsFile)))
            .flatMap { try? JSONDecoder().decode([String: [RouteSummary]].self, from: $0) } ?? [:]
    }

    /// Follow this route next (nil: none). It's kept on the device.
    func choose(_ route: FollowRoute?) {
        if let route { keep(route) }
        chosen = route
        defaults.set(route?.id ?? 0, forKey: Self.chosenKey)
    }

    /// A route on this device, by id.
    func stored(_ id: Int) -> FollowRoute? {
        (try? Data(contentsOf: file(id))).flatMap { try? JSONDecoder().decode(FollowRoute.self, from: $0) }
    }

    /// Every route on this device, newest fetched first.
    func storedRoutes() -> [FollowRoute] {
        let files = (try? FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)) ?? []
        return files.filter { $0.lastPathComponent.hasPrefix("route-") }
            .compactMap { (try? Data(contentsOf: $0)).flatMap { try? JSONDecoder().decode(FollowRoute.self, from: $0) } }
            .sorted { ($0.fetchedAt ?? .distantPast) > ($1.fetchedAt ?? .distantPast) }
    }

    /// Keep a route on the device (fetched, or sent by the phone), and let the oldest go past `keep`.
    func keep(_ route: FollowRoute) {
        guard let data = try? JSONEncoder().encode(route) else { return }
        try? data.write(to: file(route.id), options: .atomic)
        if chosen?.id == route.id { chosen = route }
        for old in storedRoutes().dropFirst(Self.keep) where old.id != chosen?.id {
            try? FileManager.default.removeItem(at: file(old.id))
        }
    }

    func remember(list: [RouteSummary], for sport: Sport) {
        lists[sport.rawValue] = list
        if let data = try? JSONEncoder().encode(lists) { try? data.write(to: directory.appending(path: Self.listsFile), options: .atomic) }
    }

    /// The file a route is kept in: also where the Watch puts one the phone sent.
    func file(_ id: Int) -> URL { directory.appending(path: "route-\(id).json") }
}

/// Following the chosen route through a recording: the follower, the moving so far for the finish time, and the off-route alarm. The recorder
/// (the phone's PhoneRideRecorder, the Watch's WorkoutManager) hands it each fix; the platform gives the alerts (`onAlarm`).
@MainActor
@Observable
final class RouteGuide {
    let store: RouteStore
    /// The route being followed, and where along it; nil when the recording follows none.
    private(set) var follower: RouteFollower?
    /// The recording it's for.
    private(set) var recording: UUID?
    /// Off the route now (by more than the alarm's distance, for a few seconds), whether or not alerts are on.
    private(set) var isOff = false
    /// When the athlete should reach the end, at the pace so far (RouteFollower.secondsLeft).
    private(set) var finishAt: Date?
    /// The route's line for the map, worked out once per recording.
    private(set) var drawn: [MapTrack.Coordinate] = []
    /// Off the route, or back on it, with alerts on: for the haptic, the sound or the notification.
    @ObservationIgnored var onAlarm: ((OffRouteAlarm.Event, FollowRoute) -> Void)?
    /// A turn is near, with turn alerts on.
    @ObservationIgnored var onTurn: ((TurnAlarm.Event) -> Void)?
    @ObservationIgnored private var moving = MovingSoFar()
    @ObservationIgnored private var alarm = OffRouteAlarm()
    @ObservationIgnored private var turnAlarm = TurnAlarm()
    /// The last fix on the route, and the speed along it, for the time to the next turn.
    @ObservationIgnored private var lastDone: (metres: Double, time: Date)?
    @ObservationIgnored private var speed = 0.0

    init(store: RouteStore) {
        self.store = store
    }

    var route: FollowRoute? { follower?.route }
    /// Before the route is joined: how far away it is.
    var toJoin: Double? { follower.flatMap { $0.at == nil ? $0.offBy : nil } }
    /// The next turn and the metres to it; none before the route is joined, off it, or after the last turn.
    var nextTurn: (turn: RouteTurn, metres: Double)? {
        guard !isOff, let f = follower, let done = f.done, let turn = TurnAlarm.next(in: f.route.turns ?? [], after: done) else { return nil }
        return (turn, turn.at - done)
    }

    /// A new recording: it follows the chosen route, if it has GPS.
    func begin(recording id: UUID, sport: Sport) {
        recording = id
        moving = MovingSoFar()
        alarm = OffRouteAlarm(metres: store.offMetres)
        turnAlarm = TurnAlarm()
        lastDone = nil
        speed = 0
        isOff = false
        finishAt = nil
        follower = sport.usesGPS ? store.chosen.map(RouteFollower.init(route:)) : nil
        drawn = follower?.route.coordinates ?? []
    }

    /// A fix of the recording `id`: one the guide hasn't begun is begun first.
    func fix(lat: Double, lon: Double, at time: Date, recording id: UUID, sport: Sport) {
        if recording != id { begin(recording: id, sport: sport) }
        guard var f = follower else { return }
        let matched = f.update(lat: lat, lon: lon)
        moving.add(lat: lat, lon: lon, time: time)
        follower = f
        finishAt = f.secondsLeft(moving: moving.moving).map { time.addingTimeInterval($0) }
        if let event = alarm.update(offBy: f.offBy, joined: f.at != nil, at: time) {
            isOff = event == .off
            if store.alerts { onAlarm?(event, f.route) }
        }
        if matched, !isOff, let done = f.done { turn(done: done, at: time, on: f.route) }
    }

    private func turn(done: Double, at time: Date, on route: FollowRoute) {
        if let last = lastDone {
            let seconds = time.timeIntervalSince(last.time)
            // Half the new speed and half the old, because one fix can jump. A gap of a minute (a pause) starts again.
            if seconds > 60 { speed = 0 } else if seconds > 0 { speed = (speed + max(0, done - last.metres) / seconds) / 2 }
        }
        lastDone = (done, time)
        guard let event = turnAlarm.update(turns: route.turns ?? [], done: done, speed: speed) else { return }
        if store.turnAlerts { onTurn?(event) }
    }

    /// The recording has ended: a route it followed isn't chosen for the next one, which would otherwise start off it. A recording that
    /// never had a fix (a timed session) leaves the choice alone.
    func end(recording id: UUID) {
        guard recording == id else { return }
        let followed = follower != nil
        recording = nil
        follower = nil
        drawn = []
        isOff = false
        finishAt = nil
        if followed { store.choose(nil) }
    }
}
