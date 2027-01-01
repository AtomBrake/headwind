import Foundation

// Following a saved route while recording, on the iPhone and the Watch alike: where along it the athlete is, how far is done and to go, when
// they should finish, and whether they've left it. The server's live link does the same with the same line (services/live_share.py _follow,
// _finish_s), so the recording screen and the page the athlete's contacts watch agree.

/// One of the rider's saved routes in a list (GET /api/v1/routes): enough for a picker row and its thumbnail.
struct RouteSummary: Codable, Sendable, Identifiable, Equatable {
    var id: Int
    var name: String
    /// The server's sport name (Ride, MountainBikeRide, Run ...), nil for a route with none.
    var sport: String?
    var distanceM: Double
    var climbM: Double?
    var createdAt: String?
    /// [[lat, lng], ...], a few dozen points.
    var outline: [[Double]]

    var start: MapTrack.Coordinate? {
        outline.first.flatMap { $0.count >= 2 ? MapTrack.Coordinate(lat: $0[0], lon: $0[1]) : nil }
    }
}

struct RouteList: Decodable, Sendable {
    var routes: [RouteSummary]
}

/// The athlete's pace for the finish time before the day has a pace of its own: seconds a metre on the flat, and for each metre climbed
/// (services/route_time.rates).
struct RoutePace: Codable, Sendable, Equatable {
    var flatSPerM: Double
    var climbSPerM: Double

    /// How many metres on the flat a metre climbed takes as long as (live_share._climb_cost).
    var climbCost: Double { flatSPerM > 0 ? climbSPerM / flatSPerM : 0 }
}

/// A route to follow (GET /api/v1/routes/<id>): its line as a live link keeps it, [[lat, lng, metres along, metres climbed so far], ...],
/// the climb left out when the route has no heights.
struct FollowRoute: Codable, Sendable, Identifiable, Equatable {
    var id: Int
    var name: String
    var sport: String?
    var distanceM: Double
    var climbM: Double?
    var line: [[Double]]
    var pace: RoutePace?
    /// The route's page's predicted time, seconds.
    var predictedS: Double?
    /// Its turns in sequence (api 28); nil from an older server.
    var turns: [RouteTurn]?
    /// When this copy was fetched (set by the app, not the server).
    var fetchedAt: Date?

    var summary: RouteSummary {
        let step = max(1, line.count / 60)
        let outline = stride(from: 0, to: line.count, by: step).map { [line[$0][0], line[$0][1]] } + (line.last.map { [[$0[0], $0[1]]] } ?? [])
        return RouteSummary(id: id, name: name, sport: sport, distanceM: distanceM, climbM: climbM, createdAt: nil, outline: outline)
    }

    /// For drawing: the line's positions.
    var coordinates: [MapTrack.Coordinate] { line.compactMap { $0.count >= 2 ? MapTrack.Coordinate(lat: $0[0], lon: $0[1]) : nil } }

    var isUsable: Bool { line.count >= 2 && line.allSatisfy { $0.count >= 3 } }
}

/// A turn of the route (services/route_turns.py): the metres along the line, and which way. The server finds them from the bends of the line.
struct RouteTurn: Codable, Sendable, Equatable {
    var at: Double
    /// left, right, sharp_left, sharp_right or around. A different word, from a newer server, is a turn with no direction.
    var way: String
    /// Its words from the server: "Turn left".
    var text: String

    var isLeft: Bool { way.hasSuffix("left") }
    var isRight: Bool { way.hasSuffix("right") }

    var symbol: String {
        switch way {
        case "left": "arrow.turn.up.left"
        case "right": "arrow.turn.up.right"
        case "sharp_left": "arrow.down.left"
        case "sharp_right": "arrow.down.right"
        case "around": "arrow.uturn.down"
        default: "arrow.triangle.turn.up.right.diamond"
        }
    }
}

/// The next turn, and the alert before it: one time for each turn, `notice` seconds before it at the speed so far. Turns near each other are
/// one alert, because a second alert would come too late.
struct TurnAlarm: Sendable, Equatable {
    struct Event: Sendable, Equatable {
        var turn: RouteTurn
        /// The turn immediately after it, if it is near.
        var then: RouteTurn?
        /// Metres to the turn.
        var metres: Double

        /// "Turn left, then turn right".
        var words: String {
            then.map { "\(turn.text), then \($0.text.prefix(1).lowercased())\($0.text.dropFirst())" } ?? turn.text
        }
    }

    static let notice: TimeInterval = 10
    /// The alert is never nearer or farther than this.
    static let nearest = 30.0, farthest = 150.0
    /// A turn this near after another is in the same alert.
    static let together = 40.0

    /// The metres along the line up to which the turns had their alert.
    private var told = -1.0
    /// Farther back than this from there, the athlete is on an earlier part of the route, and its turns get their alerts.
    static let back = 400.0

    /// The first turn after `done` metres along the line.
    static func next(in turns: [RouteTurn], after done: Double) -> RouteTurn? {
        turns.first { $0.at > done }
    }

    /// The athlete is `done` metres along the line, at `speed` m/s. Returns the alert, if one is due now.
    mutating func update(turns: [RouteTurn], done: Double, speed: Double) -> Event? {
        let ahead = min(Self.farthest, max(Self.nearest, speed * Self.notice))
        if told > done + Self.back { told = done }
        guard let i = turns.firstIndex(where: { $0.at > max(done, told) }), turns[i].at - done <= ahead else { return nil }
        let turn = turns[i]
        let then = i + 1 < turns.count && turns[i + 1].at - turn.at <= Self.together ? turns[i + 1] : nil
        told = then?.at ?? turn.at
        return Event(turn: turn, then: then, metres: turn.at - done)
    }
}

/// Where along the route the athlete is, matched forward from the last match, as the live page does (live_share._follow): a loop or an
/// out-and-back that passes the same road twice doesn't jump ahead or back.
struct RouteFollower: Sendable, Equatable {
    /// A fix this close to the line is on it, for the progress along it (live_share.ON_ROUTE_M).
    static let onRoute = 50.0
    /// A fix is matched first within this far ahead of the last match, and this far behind it (live_share.AHEAD_M, BEHIND_M).
    static let ahead = 2_000.0
    static let behind = 100.0
    /// This close to the start of a route, a place in its second half isn't where the athlete is: a loop ends near its start
    /// (live_share.NEAR_START_M).
    static let nearStart = 200.0

    let route: FollowRoute
    /// Metres along the line of the last fix on it, and the part of the line it was on; nil until the athlete first reaches the line.
    private(set) var at: Double?
    private(set) var seg: Int?
    private var lastLat: Double?
    private var lastLon: Double?
    /// Metres from the last fix to the nearest of the line searched (the stretch near the last match, else everything ahead, else everything).
    /// Near the start, with only the end of the loop in reach: metres to the start.
    private(set) var offBy: Double?
    /// Metres the line climbs over the parts of it matched so far (live_share's routeUp): what the pace so far is taken to have climbed.
    private(set) var climbedSoFar = 0.0

    init(route: FollowRoute) {
        self.route = route
    }

    var total: Double { route.line.last?[2] ?? 0 }
    var done: Double? { at }
    var left: Double? { at.map { max(0, total - $0) } }
    var hasClimb: Bool { route.line.first.map { $0.count > 3 } ?? false }

    /// Metres climbed from the line's start to `along` metres along it (live_share._climbed_at); 0 for a line with no heights.
    func climbed(at along: Double) -> Double {
        let line = route.line
        guard hasClimb, along > 0 else { return 0 }
        var lo = 0, hi = line.count             // the first point further along than `along`
        while lo < hi {
            let mid = (lo + hi) / 2
            if line[mid][2] <= along { lo = mid + 1 } else { hi = mid }
        }
        guard lo < line.count else { return line[line.count - 1][3] }
        let a = line[lo - 1], b = line[lo]
        return b[2] > a[2] ? a[3] + (b[3] - a[3]) * (along - a[2]) / (b[2] - a[2]) : a[3]
    }

    /// Take a fix. Returns whether it was matched to the line (within `onRoute`).
    @discardableResult
    mutating func update(lat: Double, lon: Double) -> Bool {
        let line = route.line
        let parts = line.count - 1
        guard parts >= 1 else { return false }
        var nearest = Double.infinity
        var got: (Int, Double)?
        let toStart = Self.metres(line[0][0], line[0][1], lat, lon)
        let atStart = toStart <= Self.nearStart
        if let at, let seg {
            let s = min(seg, parts - 1)
            let was = Self.point(line, s, at)
            let expect = at + Self.metres(was.lat, was.lon, lat, lon)
            var first = s
            while first > 0, line[first][2] > at - Self.behind { first -= 1 }
            var last = s
            while last < parts - 1, line[last + 1][2] < at + Self.ahead { last += 1 }
            got = Self.match(line, lat, lon, first, last, expect, &nearest)
            if got == nil, last < parts - 1 {
                got = Self.match(line, lat, lon, last + 1, parts - 1, expect, &nearest)
                // Near the start, the end of the loop isn't a short cut.
                if let found = got, atStart, at < total / 2, found.1 > total / 2 { got = nil }
            }
            // Neither near nor ahead: the match was wrong, so look at the part behind. Not from the end of the route, because the way home
            // often crosses it.
            if got == nil, first > 0, total - at > Self.onRoute {
                got = Self.match(line, lat, lon, 0, first - 1, expect, &nearest)
            }
        } else {
            got = Self.match(line, lat, lon, 0, parts - 1, nil, &nearest)
            if let found = got, atStart, found.1 > total / 2 {          // the end of the loop: the route isn't joined yet
                got = nil
                nearest = toStart
            }
        }
        offBy = nearest
        lastLat = lat
        lastLon = lon
        guard let got else { return false }
        let was = at
        seg = got.0
        at = (got.1 * 10).rounded() / 10
        if hasClimb, let was, let now = at {
            if now > was {
                climbedSoFar += max(0, climbed(at: now) - climbed(at: was))
            } else if now < was - 2 * Self.behind {                     // back to an earlier part: that climbing wasn't done
                climbedSoFar = max(0, climbedSoFar - max(0, climbed(at: was) - climbed(at: now)))
            }
        }
        return true
    }

    /// Seconds still to go (live_share._finish_s): the distance left plus its climbing, each metre climbed counted as `climbCost` metres on the
    /// flat, at the moving pace so far (`moving`), with the climbing done along the route (`climbedSoFar`) counted the same way. Before there's
    /// a minute of moving, at the athlete's usual pace for the sport (`route.pace`; the live page uses the reading's own average then). Nil
    /// before the line is reached, or with neither.
    func secondsLeft(moving: (metres: Double, seconds: Double)?) -> Double? {
        guard let at, let left = left else { return nil }
        let k = route.pace?.climbCost ?? 0
        let upLeft = max(0, climbed(at: total) - climbed(at: at))
        if let moving, moving.metres > 0, moving.seconds > 0 {
            return moving.seconds * (left + k * upLeft) / (moving.metres + k * climbedSoFar)
        }
        guard let pace = route.pace else { return nil }
        return left * pace.flatSPerM + upLeft * pace.climbSPerM
    }

    // MARK: - Geometry, as live_share.py has it

    /// The place on parts first...last within `onRoute` of the position that is nearest `expect` metres along, or with no expect the first
    /// along. `nearest` is lowered to the closest any part came.
    private static func match(_ line: [[Double]], _ lat: Double, _ lon: Double, _ first: Int, _ last: Int, _ expect: Double?,
                              _ nearest: inout Double) -> (Int, Double)? {
        guard first <= last else { return nil }
        var best: (key: Double, d: Double, part: Int, along: Double)?
        for i in first...last {
            let (d, along) = near(line, i, lat, lon)
            nearest = min(nearest, d)
            guard d <= onRoute else { continue }
            let key = expect.map { abs(along - $0) } ?? along
            if best == nil || key < best!.key || (key == best!.key && d < best!.d) { best = (key, d, i, along) }
        }
        return best.map { ($0.part, $0.along) }
    }

    /// (metres from the position to part i of the line, metres along the line of the nearest point of it).
    private static func near(_ line: [[Double]], _ i: Int, _ lat: Double, _ lon: Double) -> (Double, Double) {
        let a = line[i], b = line[i + 1]
        let kx = 111_320.0 * cos(lat * .pi / 180)
        let ax = (a[1] - lon) * kx, ay = (a[0] - lat) * 111_320.0
        let bx = (b[1] - lon) * kx, by = (b[0] - lat) * 111_320.0
        let dx = bx - ax, dy = by - ay
        let ll = dx * dx + dy * dy
        let t = ll == 0 ? 0 : max(0, min(1, -(ax * dx + ay * dy) / ll))
        let x = ax + t * dx, y = ay + t * dy
        return ((x * x + y * y).squareRoot(), a[2] + t * (b[2] - a[2]))
    }

    private static func point(_ line: [[Double]], _ seg: Int, _ at: Double) -> (lat: Double, lon: Double) {
        let a = line[seg], b = line[seg + 1]
        let t = b[2] == a[2] ? 0 : max(0, min(1, (at - a[2]) / (b[2] - a[2])))
        return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
    }

    static func metres(_ aLat: Double, _ aLon: Double, _ bLat: Double, _ bLon: Double) -> Double {
        RidePoint(time: .distantPast, lat: aLat, lon: aLon).distance(to: RidePoint(time: .distantPast, lat: bLat, lon: bLon))
    }
}

/// The moving so far, for the finish time (live_share._moving): only the steps between fixes moving at 0.5 m/s or more, so a stop at a café
/// doesn't slow it. Under a minute of that is too little to go on.
struct MovingSoFar: Sendable, Equatable {
    static let movingSpeed = 0.5
    static let minimum: TimeInterval = 60
    /// Thinned like the live page's track (live_share THIN_S, THIN_M, MIN_MOVE_M): a fix counts only once it is MIN_MOVE_M from the last
    /// kept one and THIN_M from it or THIN_S later, so GPS wander while standing still at 1 Hz isn't counted as moving.
    static let thinSeconds: TimeInterval = 10
    static let thinMetres = 25.0
    static let minMove = 5.0

    private var last: (time: Date, lat: Double, lon: Double)?
    private(set) var metres = 0.0
    private(set) var seconds: TimeInterval = 0

    mutating func add(lat: Double, lon: Double, time: Date) {
        guard let last else {
            self.last = (time, lat, lon)
            return
        }
        guard time > last.time else { return }
        let dt = time.timeIntervalSince(last.time)
        let d = RouteFollower.metres(last.lat, last.lon, lat, lon)
        if d < Self.minMove || (d < Self.thinMetres && dt < Self.thinSeconds) { return }
        self.last = (time, lat, lon)
        if d / dt >= Self.movingSpeed {
            metres += d
            seconds += dt
        }
    }

    /// (metres, seconds) moving so far, or nil with under a minute of it.
    var moving: (metres: Double, seconds: Double)? {
        seconds >= Self.minimum && metres > 0 ? (metres, seconds) : nil
    }

    static func == (a: MovingSoFar, b: MovingSoFar) -> Bool { a.metres == b.metres && a.seconds == b.seconds }
}

/// Off the route by more than `metres` for `after` seconds: an alert, and another once back on. Only once the route has been joined, so
/// riding out to its start says nothing.
struct OffRouteAlarm: Sendable, Equatable {
    enum Event: Sendable, Equatable { case off, back }

    /// Settings' choices for how far off counts, and its default.
    static let choices: [Double] = [20, 30, 50, 100]
    static let standard = 30.0
    /// How long off before the alert: GPS wanders for a fix or two.
    static let after: TimeInterval = 5

    var metres: Double
    private(set) var isOff = false
    private var offSince: Date?

    init(metres: Double = standard) {
        self.metres = metres
    }

    /// The fix's distance from the route (RouteFollower.offBy) at `time`; `joined` once the athlete has been on the route.
    mutating func update(offBy: Double?, joined: Bool, at time: Date) -> Event? {
        guard joined, let offBy else { return nil }
        if offBy <= metres {
            offSince = nil
            guard isOff else { return nil }
            isOff = false
            return .back
        }
        let since = offSince ?? time
        offSince = since
        guard !isOff, time.timeIntervalSince(since) >= Self.after else { return nil }
        isOff = true
        return .off
    }

    mutating func reset() {
        isOff = false
        offSince = nil
    }
}
