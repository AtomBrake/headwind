import Foundation
import Testing
@testable import Headwind

/// Following a route (Shared/RouteFollow.swift, Shared/Routes.swift): matched forward as the live page does, the finish time as the live page
/// works it out, and the off-route alarm.
@MainActor
struct RouteFollowTests {
    private static let m = 111_320.0
    private static let home = (lat: 51.5, lon: -0.1)

    /// [lat, lng, along, climbed] every 100 m through these (north, east) metres, with `climb(along)` metres climbed so far.
    private func line(_ corners: [(Double, Double)], climb: ((Double) -> Double)? = nil) -> [[Double]] {
        var out: [[Double]] = []
        var along = 0.0
        for (a, b) in zip(corners, corners.dropFirst()) {
            let d = hypot(b.0 - a.0, b.1 - a.1)
            let n = max(1, Int(d / 100))
            for k in 0..<n {
                let t = Double(k) / Double(n)
                out.append(point(a.0 + (b.0 - a.0) * t, a.1 + (b.1 - a.1) * t, along + d * t, climb))
            }
            along += d
        }
        let last = corners[corners.count - 1]
        out.append(point(last.0, last.1, along, climb))
        return out
    }

    private func point(_ north: Double, _ east: Double, _ along: Double, _ climb: ((Double) -> Double)?) -> [Double] {
        let lat = Self.home.lat + north / Self.m, lon = Self.home.lon + east / (Self.m * cos(Self.home.lat * .pi / 180))
        return [lat, lon, along] + (climb.map { [$0(along)] } ?? [])
    }

    private func route(_ line: [[Double]], pace: RoutePace? = nil) -> FollowRoute {
        FollowRoute(id: 1, name: "Test", sport: "Ride", distanceM: line.last![2], climbM: nil, line: line, pace: pace, predictedS: nil)
    }

    private func at(_ north: Double, _ east: Double) -> (lat: Double, lon: Double) {
        (Self.home.lat + north / Self.m, Self.home.lon + east / (Self.m * cos(Self.home.lat * .pi / 180)))
    }

    @Test func anOutAndBackDoesntJumpAheadOrBack() {
        var f = RouteFollower(route: route(line([(0, 0), (3000, 0), (0, 0)])))
        for north in stride(from: 0.0, through: 3000, by: 100) {
            let p = at(north, 5)
            let matched = f.update(lat: p.lat, lon: p.lon)
            #expect(matched)
            #expect(abs(f.done! - north) < 15)                     // on the way out, not the way back
        }
        for south in stride(from: 2900.0, through: 1000, by: -100) {
            let p = at(south, -5)
            f.update(lat: p.lat, lon: p.lon)
            #expect(abs(f.done! - (6000 - south)) < 15)            // on the way back, not the way out
        }
        #expect(abs(f.left! - 1000) < 15)
    }

    @Test func offTheLineTheProgressStaysAndSaysHowFar() {
        var f = RouteFollower(route: route(line([(0, 0), (3000, 0)])))
        let on = at(1000, 0)
        f.update(lat: on.lat, lon: on.lon)
        let off = at(1100, 200)
        let matched = f.update(lat: off.lat, lon: off.lon)
        #expect(!matched)
        #expect(abs(f.done! - 1000) < 1)
        #expect(abs(f.offBy! - 200) < 5)
    }

    /// A loop that ends 60 m east of its start.
    private var loop: [[Double]] { line([(0, 0), (2000, 0), (2000, 2000), (0, 2000), (0, 60)]) }

    @Test func aLoopReachedNearItsEndFirstIsFollowedFromItsStart() {
        var f = RouteFollower(route: route(loop))
        let door = at(-20, 130)                                    // near the end of the loop only
        var matched = f.update(lat: door.lat, lon: door.lon)
        #expect(!matched && f.done == nil)
        #expect(abs(f.offBy! - 131.5) < 2)                         // metres to the start
        var before = 0.0
        for p in loop {
            matched = f.update(lat: p[0], lon: p[1])
            #expect(matched && f.done! >= before - 60)
            before = f.done!
        }
        #expect(f.left! < 1)
        for east in [60.0, 20, 0] {                                // the way home, over the start
            let p = at(200, east)
            f.update(lat: p.lat, lon: p.lon)
        }
        #expect(f.left! < 1)
    }

    @Test func nearTheStartOfALoopAStrayFixDoesntJumpToItsEnd() {
        var f = RouteFollower(route: route(loop))
        for (north, east) in [(0.0, 0.0), (40, 0), (20, 90)] {     // the last is on the end of the loop only
            let p = at(north, east)
            f.update(lat: p.lat, lon: p.lon)
        }
        #expect(abs(f.done! - 40) < 2)
        let p = at(200, 0)
        let matched = f.update(lat: p.lat, lon: p.lon)
        #expect(matched && abs(f.done! - 200) < 2)
    }

    @Test func aWrongJumpAheadIsPutRight() {
        // North 3 km, 200 m east, back south 2 km, and away; 10 m up each km
        var f = RouteFollower(route: route(line([(0, 0), (3000, 0), (3000, 200), (1000, 200), (1000, 3000)], climb: { $0 / 100 })))
        for north in stride(from: 0.0, through: 1000, by: 100) {
            let p = at(north, 0)
            f.update(lat: p.lat, lon: p.lon)
        }
        let over = at(1000, 200)
        f.update(lat: over.lat, lon: over.lon)
        #expect(f.done! > 5000)                                    // taken for a short cut
        for north in stride(from: 1100.0, through: 2500, by: 100) {
            let p = at(north, 0)
            let matched = f.update(lat: p.lat, lon: p.lon)
            #expect(matched && abs(f.done! - north) < 15)
        }
        #expect(abs(f.climbedSoFar - 25) < 1)                      // without the climb of the part in between
    }

    @Test func beforeTheRouteIsReachedItSaysHowFarAway() {
        var f = RouteFollower(route: route(line([(0, 0), (3000, 0)])))
        let p = at(-800, 0)
        f.update(lat: p.lat, lon: p.lon)
        #expect(f.done == nil)
        #expect(abs(f.offBy! - 800) < 5)
    }

    @Test func theFinishIsAtTheRecentPaceWithTheClimbLeftAllowedFor() {
        // 10 km: flat for 5, then 100 m up over the last 5. A metre climbed counts as 10 on the flat.
        let hill = line([(0, 0), (10_000, 0)], climb: { max(0, ($0 - 5000) / 50) })
        var f = RouteFollower(route: route(hill, pace: RoutePace(flatSPerM: 0.2, climbSPerM: 2)))
        let p = at(4000, 0)
        f.update(lat: p.lat, lon: p.lon)
        // 2 km on the flat in 400 s: 6 km and 100 m up to go, (6000 + 10 × 100) × 0.2.
        let secs = f.secondsLeft(moving: (2000, 400))!
        #expect(abs(secs - 1400) < 5)
        // With no pace of the day's yet, the athlete's usual one: 6000 × 0.2 + 100 × 2.
        #expect(abs(f.secondsLeft(moving: nil)! - 1400) < 5)
        // Up the hill to 7.5 km, 50 m climbed: that climbing counts against the pace so far, as the live page does it.
        for along in stride(from: 4100.0, through: 7500, by: 100) {
            let q = at(along, 0)
            f.update(lat: q.lat, lon: q.lon)
        }
        #expect(abs(f.climbedSoFar - 50) < 1)
        // 7.5 km and 50 m up in 2,000 s: (2500 + 10 × 50) × 2000 / (7500 + 10 × 50).
        #expect(abs(f.secondsLeft(moving: (7500, 2000))! - 750) < 5)
        // Without a pace either, nothing to say.
        var bare = RouteFollower(route: route(hill))
        bare.update(lat: p.lat, lon: p.lon)
        #expect(bare.secondsLeft(moving: nil) == nil)
    }

    @Test func theMovingSoFarLeavesOutStops() {
        var recent = MovingSoFar()
        let t0 = Date(timeIntervalSince1970: 1_000_000)
        for i in 0...30 {                                            // 5 m/s for 300 s, a fix every 10 s
            let p = at(Double(i) * 50, 0)
            recent.add(lat: p.lat, lon: p.lon, time: t0.addingTimeInterval(Double(i) * 10))
        }
        let stopped = at(1500, 0)
        for i in 31...60 { recent.add(lat: stopped.lat, lon: stopped.lon, time: t0.addingTimeInterval(Double(i) * 10)) }   // a café
        let moving = recent.moving!
        #expect(abs(moving.seconds - 300) < 1)
        #expect(abs(moving.metres - 1500) < 10)
        var short = MovingSoFar()
        short.add(lat: 51, lon: 0, time: t0)
        short.add(lat: 51.0002, lon: 0, time: t0.addingTimeInterval(30))
        #expect(short.moving == nil)                                  // under a minute of it
    }

    @Test func theMovingSoFarIsThinnedLikeTheLivePage() {
        var still = MovingSoFar()
        let t0 = Date(timeIntervalSince1970: 1_000_000)
        for i in 0..<600 {                                           // ten minutes standing still, GPS wandering 3 m each way at 1 Hz
            let p = at(i % 2 == 0 ? 0 : 3, 0)
            still.add(lat: p.lat, lon: p.lon, time: t0.addingTimeInterval(Double(i)))
        }
        #expect(still.moving == nil)
        var riding = MovingSoFar()
        for i in 0...300 {                                           // 5 m/s at 1 Hz: kept every 25 m, all of it moving
            let p = at(Double(i) * 5, 0)
            riding.add(lat: p.lat, lon: p.lon, time: t0.addingTimeInterval(Double(i)))
        }
        let moving = riding.moving!
        #expect(abs(moving.seconds - 300) < 1)
        #expect(abs(moving.metres - 1500) < 10)
    }

    @Test func theAlarmWaitsAFewSecondsThenSaysOffAndBack() {
        var alarm = OffRouteAlarm(metres: 30)
        let t0 = Date(timeIntervalSince1970: 0)
        #expect(alarm.update(offBy: 500, joined: false, at: t0) == nil)                        // riding out to the start
        #expect(alarm.update(offBy: 40, joined: true, at: t0) == nil)
        #expect(alarm.update(offBy: 45, joined: true, at: t0.addingTimeInterval(3)) == nil)    // GPS wandering
        #expect(alarm.update(offBy: 10, joined: true, at: t0.addingTimeInterval(4)) == nil)
        #expect(alarm.update(offBy: 60, joined: true, at: t0.addingTimeInterval(10)) == nil)
        #expect(alarm.update(offBy: 70, joined: true, at: t0.addingTimeInterval(15)) == .off)
        #expect(alarm.update(offBy: 90, joined: true, at: t0.addingTimeInterval(20)) == nil)   // once
        #expect(alarm.update(offBy: 20, joined: true, at: t0.addingTimeInterval(25)) == .back)
    }

    @Test func theGuideFollowsTheChosenRouteAndLetsItGoAtTheEnd() throws {
        let dir = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        let defaults = try #require(UserDefaults(suiteName: UUID().uuidString))
        let store = RouteStore(defaults: defaults, directory: dir)
        var r = route(line([(0, 0), (3000, 0)]))
        r.fetchedAt = .now
        store.choose(r)
        #expect(RouteStore(defaults: defaults, directory: dir).chosen == r)       // kept for the next launch, and offline
        let guide = RouteGuide(store: store)
        var alarms: [OffRouteAlarm.Event] = []
        guide.onAlarm = { event, _ in alarms.append(event) }
        let id = UUID(), t0 = Date()
        for (i, north) in [0.0, 100, 200, 300].enumerated() {
            let p = at(north, 0)
            guide.fix(lat: p.lat, lon: p.lon, at: t0.addingTimeInterval(Double(i) * 20), recording: id, sport: .ride)
        }
        #expect(abs((guide.follower?.done ?? 0) - 300) < 2)
        for i in 4...8 {
            let p = at(300, 200)
            guide.fix(lat: p.lat, lon: p.lon, at: t0.addingTimeInterval(Double(i) * 20), recording: id, sport: .ride)
        }
        #expect(guide.isOff && alarms == [.off])
        guide.end(recording: id)
        #expect(guide.follower == nil && store.chosen == nil)
        #expect(store.stored(1) == r)                                              // still on the phone, to pick again
    }

    private static let turns = [RouteTurn(at: 1000, way: "left", text: "Turn left"), RouteTurn(at: 1030, way: "right", text: "Turn right"), RouteTurn(at: 2000, way: "around", text: "Turn around")]

    @Test func aTurnHasOneAlertAtTheDistanceForTheSpeed() {
        var alarm = TurnAlarm()
        #expect(alarm.update(turns: Self.turns, done: 800, speed: 8) == nil)
        let event = alarm.update(turns: Self.turns, done: 925, speed: 8)
        #expect(event?.metres == 75 && event?.words == "Turn left, then turn right")
        #expect(alarm.update(turns: Self.turns, done: 990, speed: 8) == nil)              // one time
        #expect(alarm.update(turns: Self.turns, done: 1010, speed: 8) == nil)             // the second turn was in the first alert
        #expect(alarm.update(turns: Self.turns, done: 1960, speed: 1) == nil)             // on foot: only from 30 m
        #expect(alarm.update(turns: Self.turns, done: 1975, speed: 1)?.words == "Turn around")
        #expect(alarm.update(turns: Self.turns, done: 990, speed: 1)?.words == "Turn left, then turn right")   // back on an earlier part
        var fast = TurnAlarm()
        #expect(fast.update(turns: Self.turns, done: 840, speed: 25) == nil)              // never farther than 150 m
        #expect(fast.update(turns: Self.turns, done: 851, speed: 25) != nil)
    }

    @Test func aTurnsDistanceIsInMetresOrYardsWhenNear() {
        let metric = Units(system: "metric"), imperial = Units(system: "imperial")
        #expect(metric.nearby(metres: 83) == "80 m" && metric.nearby(metres: 1500) == metric.distance(metres: 1500))
        #expect(imperial.nearby(metres: 83) == "90 yd" && imperial.nearby(metres: 1609.344) == imperial.distance(metres: 1609.344))
    }

    @Test func aRouteFromAnOlderServerHasNoTurnsAndANewKindHasNoDirection() throws {
        let old = try JSONDecoder().decode(FollowRoute.self, from: Data(#"{"id":1,"name":"A","distanceM":5,"line":[[1,2,0],[1,3,5]]}"#.utf8))
        #expect(old.turns == nil && old.isUsable)
        let new = RouteTurn(at: 1, way: "roundabout", text: "Take the roundabout")
        #expect(!new.isLeft && !new.isRight && !new.symbol.isEmpty)
    }

    @Test func theGuideTellsTheNextTurnOnlyOnTheRouteAndObeysTheSwitch() throws {
        for on in [true, false] {
            let store = RouteStore(defaults: try #require(UserDefaults(suiteName: UUID().uuidString)),
                                   directory: FileManager.default.temporaryDirectory.appending(path: UUID().uuidString))
            #expect(store.turnAlerts)
            store.turnAlerts = on
            var r = route(line([(0, 0), (1000, 0), (1000, -500)]))
            r.turns = [RouteTurn(at: 1000, way: "left", text: "Turn left")]
            store.choose(r)
            let guide = RouteGuide(store: store)
            var told: [String] = []
            guide.onTurn = { told.append($0.words) }
            let id = UUID(), t0 = Date()
            func fix(_ second: Double, _ north: Double, _ east: Double) {
                let p = at(north, east)
                guide.fix(lat: p.lat, lon: p.lon, at: t0.addingTimeInterval(second), recording: id, sport: .ride)
            }
            fix(0, 300, 200)
            #expect(guide.nextTurn == nil)                                                 // not on the route yet
            for i in 0...60 { fix(Double(i) + 1, 500 + Double(i) * 8, 0) }                 // to 980 m, at 8 m/s
            #expect(guide.nextTurn.map { abs($0.metres - 20) < 3 } == true)
            #expect(told == (on ? ["Turn left"] : []))
            fix(65, 1000, -50)
            #expect(guide.nextTurn == nil)                                                 // it was the last one
        }
    }

    @Test func aTimedSessionFollowsNothingAndKeepsTheChoice() throws {
        let store = RouteStore(defaults: try #require(UserDefaults(suiteName: UUID().uuidString)),
                               directory: FileManager.default.temporaryDirectory.appending(path: UUID().uuidString))
        store.choose(route(line([(0, 0), (3000, 0)])))
        let guide = RouteGuide(store: store)
        let id = UUID()
        guide.begin(recording: id, sport: .indoorRide)
        #expect(guide.follower == nil)
        guide.end(recording: id)
        #expect(store.chosen != nil)
    }

    @Test func theRouteDecodesAsTheServerSendsIt() throws {
        let json = """
        {"id": 7, "name": "Hill loop", "sport": "Ride", "distance_m": 1000, "climb_m": 12, "created_at": "2026-12-01 10:00:00",
         "line": [[51.5, -0.1, 0, 0], [51.509, -0.1, 1000, 12]], "pace": {"flat_s_per_m": 0.1565, "climb_s_per_m": 5.538},
         "predicted_s": 240}
        """
        let r = try JSONDecoder.headwind.decode(FollowRoute.self, from: Data(json.utf8))
        #expect(r.id == 7 && r.isUsable && r.pace?.flatSPerM == 0.1565 && r.predictedS == 240)
        #expect(abs(r.pace!.climbCost - 35.4) < 0.1)
        let start = LiveShareStart.make(recording: UUID(), sport: .ride, track: [], route: 7, showRoute: true)
        let body = try JSONSerialization.jsonObject(with: JSONEncoder().encode(start)) as? [String: Any]
        #expect(body?["route"] as? Int == 7 && body?["show_route"] as? Bool == true)
    }
}
