import CoreLocation
import XCTest

/// End-to-end: choose one of the server's routes on the Record screen, ride along its real line from simulated GPS, see the distance to go
/// and the finish time, then leave it and see the off-route warning. Needs a server with a ride route for the athlete (TEST_RUNNER_HW_SERVER,
/// TEST_RUNNER_HW_TOKEN), and location permission granted beforehand (xcrun simctl privacy <device> grant location <bundle id>).
@MainActor
final class RouteFollowUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testFollowARouteThenLeaveIt() throws {
        let (server, token) = try liveServer()
        let route = try firstRideRoute(server: server, token: token)
        let device = XCUIDevice.shared
        device.location = XCUILocation(location: fix(along: 0, of: route.line))

        let app = launchPaired(server: server, token: token)
        app.tabBars.buttons["Record"].tap()
        XCTAssertTrue(app.staticTexts["GPS ready"].waitForExistence(timeout: 15), "No GPS fix")
        app.buttons["sport-picker"].tap()
        app.buttons["Ride"].tap()
        if app.buttons["route-clear"].exists { app.buttons["route-clear"].tap() }      // a route left chosen by an earlier run

        app.buttons["route-picker"].tap()
        let row = app.buttons["route-\(route.id)"]
        XCTAssertTrue(row.waitForExistence(timeout: 10), "The route isn't in the picker")
        snapshot(app, "f1-picker")
        row.tap()
        allowNotifications()
        XCTAssertTrue(app.staticTexts[route.name].waitForExistence(timeout: 10), "The chosen route isn't on the Record screen")
        snapshot(app, "f2-chosen")

        app.buttons["start-ride"].tap()
        XCTAssertTrue(app.buttons["finish-ride"].waitForExistence(timeout: 5))
        allowNotifications()                    // the prompt can come a moment after the sheet closes
        // Along the route at 8 m/s, a fix a second.
        for second in 1...50 {
            device.location = XCUILocation(location: fix(along: Double(second) * 8, of: route.line))
            Thread.sleep(forTimeInterval: 1)
        }
        XCTAssertTrue(app.otherElements["route-progress"].waitForExistence(timeout: 5) || app.staticTexts["To go"].exists,
                      "No distance to go")
        XCTAssertTrue(app.staticTexts["Finish"].exists, "No finish time")
        XCTAssertFalse(app.staticTexts.matching(identifier: "route-off").firstMatch.exists)
        snapshot(app, "f3-following")

        // Off it: 150 m away, for a while, in the direction that is farthest from all of the route. A fixed direction can stay on it.
        let here = fix(along: 400, of: route.line).coordinate
        let (north, east) = try wayOff(from: here, line: route.line)
        for second in 1...12 {
            let off = move(here, north: north * (150 + Double(second)), east: east * (150 + Double(second)))
            device.location = XCUILocation(location: CLLocation(coordinate: off, altitude: 20, horizontalAccuracy: 5, verticalAccuracy: 5,
                                                                course: -1, speed: 2, timestamp: Date()))
            Thread.sleep(forTimeInterval: 1)
        }
        XCTAssertTrue(app.staticTexts.matching(identifier: "route-off").firstMatch.waitForExistence(timeout: 5), "No off-route warning")
        snapshot(app, "f4-off-route")

        app.buttons["finish-ride"].tap()
        app.buttons["Discard ride"].tap()
        XCTAssertTrue(app.buttons["start-ride"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts[route.name].exists, "The route stays chosen after the recording")
    }

    /// The next turn shows with its distance, and the one after it when it is passed. Settings has the switch for the alerts.
    func testTheNextTurnShows() throws {
        let (server, token) = try liveServer()
        let route = try firstRideRoute(server: server, token: token)
        guard let turns = route.turns, let first = turns.first(where: { $0.at > 150 }), let second = turns.first(where: { $0.at > first.at + 60 }) else {
            throw XCTSkip("The first ride route has no two turns.")
        }
        let device = XCUIDevice.shared
        device.location = XCUILocation(location: fix(along: first.at - 120, of: route.line))
        let app = launchPaired(server: server, token: token)
        app.tabBars.buttons["Settings"].tap()
        let turnSwitch = app.switches["settings-turn-alerts"]
        for _ in 0..<8 where !turnSwitch.isHittable { app.swipeUp() }
        XCTAssertEqual(turnSwitch.value as? String, "1", "Turn alerts are not on at first")
        snapshot(app, "t1-settings")

        app.tabBars.buttons["Record"].tap()
        app.buttons["sport-picker"].tap()
        app.buttons["Ride"].tap()
        if app.buttons["route-clear"].exists { app.buttons["route-clear"].tap() }
        app.buttons["route-picker"].tap()
        let row = app.buttons["route-\(route.id)"]
        XCTAssertTrue(row.waitForExistence(timeout: 10), "The route isn't in the picker")
        row.tap()
        allowNotifications()
        app.buttons["start-ride"].tap()
        XCTAssertTrue(app.buttons["finish-ride"].waitForExistence(timeout: 5))
        allowNotifications()

        let shown = app.descendants(matching: .any).matching(identifier: "route-turn").firstMatch
        ride(from: first.at - 120, to: first.at - 40, on: route.line)
        XCTAssertTrue(shown.waitForExistence(timeout: 5), "No next turn")
        XCTAssertTrue(shown.label.hasPrefix(first.text), shown.label)
        snapshot(app, "t2-next-turn")
        ride(from: first.at - 40, to: first.at + 30, on: route.line)
        let next = try XCTUnwrap(turns.first { $0.at > first.at + 30 })
        XCTAssertTrue(shown.label.hasPrefix(next.text), "After the turn: \(shown.label)")
        snapshot(app, "t3-turn-after")

        app.buttons["finish-ride"].tap()
        app.buttons["Discard ride"].tap()
        XCTAssertTrue(app.buttons["start-ride"].waitForExistence(timeout: 5))
    }

    /// A fix each second at 8 m/s.
    private func ride(from: Double, to: Double, on line: [[Double]]) {
        for along in stride(from: from, through: to, by: 8) {
            XCUIDevice.shared.location = XCUILocation(location: fix(along: along, of: line))
            Thread.sleep(forTimeInterval: 1)
        }
    }

    /// The system's notification prompt, when choosing a route asks for it the first time.
    private func allowNotifications() {
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let allow = springboard.buttons["Allow"]
        if allow.waitForExistence(timeout: 3) { allow.tap() }
    }

    private struct Route: Decodable {
        var id: Int
        var name: String
        var line: [[Double]]
        var turns: [Turn]?
    }

    private struct Turn: Decodable {
        var at: Double
        var text: String
    }

    private struct RouteList: Decodable {
        struct Row: Decodable { var id: Int }
        var routes: [Row]
    }

    /// The athlete's first ride route, with its line, straight from the server.
    private func firstRideRoute(server: String, token: String) throws -> Route {
        func get<T: Decodable>(_ path: String) throws -> T {
            var request = URLRequest(url: try XCTUnwrap(URL(string: server + "/api/v1/" + path)))
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
            var got: Data?
            let done = expectation(description: path)
            URLSession.shared.dataTask(with: request) { data, _, _ in
                got = data
                done.fulfill()
            }.resume()
            wait(for: [done], timeout: 20)
            return try JSONDecoder().decode(T.self, from: try XCTUnwrap(got))
        }
        let list: RouteList = try get("routes?sport=Ride")
        guard let first = list.routes.first else { throw XCTSkip("The server has no ride route for the athlete.") }
        return try get("routes/\(first.id)?sport=Ride")
    }

    private func move(_ c: CLLocationCoordinate2D, north: Double, east: Double) -> CLLocationCoordinate2D {
        CLLocationCoordinate2D(latitude: c.latitude + north / 111_320, longitude: c.longitude + east / (111_320 * cos(c.latitude * .pi / 180)))
    }

    /// North, east, south or west (1 m of each): the one that is farthest from the route 150 m from here. It must be 100 m or more from it.
    private func wayOff(from here: CLLocationCoordinate2D, line: [[Double]]) throws -> (north: Double, east: Double) {
        func gap(_ way: (north: Double, east: Double)) -> Double {
            let p = move(here, north: way.north * 150, east: way.east * 150)
            let at = CLLocation(latitude: p.latitude, longitude: p.longitude)
            return stride(from: 0, through: line.last?[2] ?? 0, by: 10).map { at.distance(from: fix(along: $0, of: line)) }.min() ?? 0
        }
        let ways: [(north: Double, east: Double)] = [(1, 0), (-1, 0), (0, 1), (0, -1)]
        let best = try XCTUnwrap(ways.max { gap($0) < gap($1) })
        XCTAssertGreaterThan(gap(best), 100, "No direction leaves the route here")
        return best
    }

    /// A fix `metres` along the route's line ([lat, lng, metres along, ...]).
    private func fix(along metres: Double, of line: [[Double]]) -> CLLocation {
        var i = 1
        while i < line.count - 1, line[i][2] < metres { i += 1 }
        let a = line[i - 1], b = line[i]
        let t = b[2] > a[2] ? max(0, min(1, (metres - a[2]) / (b[2] - a[2]))) : 0
        let c = CLLocationCoordinate2D(latitude: a[0] + t * (b[0] - a[0]), longitude: a[1] + t * (b[1] - a[1]))
        return CLLocation(coordinate: c, altitude: 100, horizontalAccuracy: 5, verticalAccuracy: 5, course: -1, speed: 8, timestamp: Date())
    }
}
