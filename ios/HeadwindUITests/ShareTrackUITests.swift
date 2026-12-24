import XCTest

/// End-to-end: Share on an activity and on a saved route makes a link only when Make a link is tapped, the link opens and, switched off, has
/// ended; the GPX file goes to the share sheet; and what the sheet says with no outside address. Needs a server at api 20 with an https outside
/// address, and none for the test that wants it missing:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5471 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_SHARE_ACTIVITY="Lanhydrock Parkrun" \
///         TEST_RUNNER_HW_FRIEND_ACTIVITY="Up to the castle" TEST_RUNNER_HW_WITH_FRIEND=Sam TEST_RUNNER_HW_SHARE=links|no-address|older \
///         xcodebuild test -only-testing:HeadwindUITests/ShareTrackUITests -parallel-testing-enabled NO ...
///
/// HW_SHARE says how the server is set up: links (with an address), no-address, or older (before api 20). Location permission granted
/// beforehand, for the Record screen. Screenshots are kept in the .xcresult.
@MainActor
final class ShareTrackUITests: XCTestCase {
    private var server = "", token = ""

    override func setUp() {
        continueAfterFailure = false
    }

    private func start(_ setup: String) throws -> (XCUIApplication, String) {
        (server, token) = try liveServer()
        let env = ProcessInfo.processInfo.environment
        guard env["HW_SHARE"] == setup, let activity = env["HW_SHARE_ACTIVITY"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_SHARE=\(setup) and TEST_RUNNER_HW_SHARE_ACTIVITY, with the server set up for it.")
        }
        let app = launchPaired(server: server, token: token)
        let later = app.buttons["Not now"]                      // the server's outside address isn't the one paired with
        if later.waitForExistence(timeout: 3) { later.tap() }
        app.tabBars.buttons["Activities"].tap()                 // your own list, whatever an earlier run left it on
        pick("Me", in: app)
        return (app, activity)
    }

    func testALinkToAnActivityMadeOpenedAndSwitchedOff() throws {
        let (app, activity) = try start("links")
        let path = "shares/activity/\(try activityId(activity))"
        try switchOffAll(path)
        try openActivity(activity, in: app)
        app.buttons["share-track"].tap()
        XCTAssertTrue(app.buttons["share-make"].waitForExistence(timeout: 15), "No Make a link")
        XCTAssertTrue(app.descendants(matching: .any)["share-anyone"].exists, "It doesn't say anyone with the link can open it")
        XCTAssertEqual(try links(path), [], "Opening Share made a link")
        snapshot(app, "s1-before")

        let name = app.textFields["share-name"]
        name.tap()
        name.typeText("For Jo\n")
        scrollTo(app.buttons["share-make"], in: app).tap()
        closeShareSheet(app, "s2-link-sheet")
        let made = try links(path)
        XCTAssertEqual(made.map(\.name), ["For Jo"])
        let page = try XCTUnwrap(made.first?.url?.path())
        XCTAssertEqual(try fetch(page).status, 200, "The link doesn't open")
        XCTAssertTrue(scrollTo(app.staticTexts["For Jo"], in: app).exists, "The link isn't listed")
        snapshot(app, "s3-listed")

        tapInTheOpen(app.buttons["share-file"], in: app)
        closeShareSheet(app, "s4-file-sheet")
        XCTAssertEqual(try links(path).count, 1, "The GPX file made a link")

        let off = app.buttons["share-off-\(made[0].id)"]
        tapInTheOpen(off, in: app)
        XCTAssertTrue(app.alerts.buttons["Cancel"].waitForExistence(timeout: 5))
        snapshot(app, "s5-switch-off")
        app.alerts.buttons["Cancel"].tap()
        XCTAssertEqual(try fetch(page).status, 200, "Cancel switched it off")
        off.tap()
        app.alerts.buttons["Switch off"].tap()
        XCTAssertTrue(off.waitForNonExistence(timeout: 10), "The link is still listed")
        XCTAssertEqual(try fetch(page).status, 404, "The link still opens")
        snapshot(app, "s6-after")
    }

    func testARouteFromThePicker() throws {
        let (app, _) = try start("links")
        app.tabBars.buttons["Record"].tap()
        app.buttons["sport-picker"].tap()
        app.buttons["Ride"].tap()
        if app.buttons["route-clear"].exists { app.buttons["route-clear"].tap() }
        app.buttons["route-picker"].tap()
        let share = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH 'share-route-'")).firstMatch
        XCTAssertTrue(share.waitForExistence(timeout: 10), "No Share on a route")
        let path = "shares/route/" + share.identifier.dropFirst("share-route-".count)
        snapshot(app, "r1-picker")
        try switchOffAll(path)
        share.tap()
        XCTAssertTrue(app.buttons["share-make"].waitForExistence(timeout: 15), "Share didn't open (or the tap chose the route)")
        XCTAssertEqual(try links(path), [])
        XCTAssertNotEqual(app.textFields["share-name"].value as? String, "Shared route", "The route's own name isn't offered")
        snapshot(app, "r2-share")
        scrollTo(app.buttons["share-make"], in: app).tap()
        closeShareSheet(app, "r3-link-sheet")
        let made = try links(path)
        XCTAssertEqual(made.count, 1)
        let off = app.buttons["share-off-\(made[0].id)"]
        tapInTheOpen(off, in: app)
        app.alerts.buttons["Switch off"].tap()
        XCTAssertTrue(off.waitForNonExistence(timeout: 10))
        XCTAssertEqual(try links(path), [])
        app.navigationBars.buttons["Close"].firstMatch.tap()
        XCTAssertTrue(app.navigationBars["Follow a route"].waitForExistence(timeout: 5), "The picker went too")
        app.buttons["route-" + share.identifier.dropFirst("share-route-".count)].tap()          // and the row still chooses it
        XCTAssertTrue(app.buttons["route-clear"].waitForExistence(timeout: 15), "Tapping the route didn't choose it")
    }

    func testAFriendsActivityHasNoShare() throws {
        let (app, _) = try start("links")
        let env = ProcessInfo.processInfo.environment
        guard let activity = env["HW_FRIEND_ACTIVITY"], let friend = env["HW_WITH_FRIEND"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_FRIEND_ACTIVITY and TEST_RUNNER_HW_WITH_FRIEND.")
        }
        app.tabBars.buttons["Activities"].tap()
        pick(friend, in: app)
        try openActivity(activity, in: app)
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label CONTAINS 'synced from their instance'")).firstMatch.waitForExistence(timeout: 15))
        XCTAssertFalse(app.buttons["share-track"].exists, "Share is offered on a friend's activity")
        snapshot(app, "n1-friends")
    }

    func testWithNoOutsideAddressItSaysWhatIsNeeded() throws {
        let (app, activity) = try start("no-address")
        try openActivity(activity, in: app)
        app.buttons["share-track"].tap()
        let why = app.descendants(matching: .any)["share-why"].firstMatch
        XCTAssertTrue(scrollTo(why, in: app).waitForExistence(timeout: 10), "It doesn't say why")
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label CONTAINS 'no outside address' OR label CONTAINS 'only works at home'")).firstMatch.exists)
        XCTAssertFalse(app.buttons["share-make"].exists, "Make a link is offered")
        snapshot(app, "a1-no-address")
        tapInTheOpen(app.buttons["share-file"], in: app)                        // the file needs none
        closeShareSheet(app, "a2-file-sheet")
    }

    func testAnOlderServerHasNoShare() throws {
        let (app, activity) = try start("older")
        try openActivity(activity, in: app)
        XCTAssertTrue(app.switches["commute-toggle"].waitForExistence(timeout: 15), "The activity didn't load")
        XCTAssertFalse(app.buttons["share-track"].exists, "Share is offered with an older server")
        app.tabBars.buttons["Record"].tap()
        app.buttons["sport-picker"].tap()
        app.buttons["Ride"].tap()
        app.buttons["route-picker"].tap()
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH 'route-' AND identifier != 'route-picker' AND identifier != 'route-clear'"))
            .firstMatch.waitForExistence(timeout: 10), "No routes listed")
        XCTAssertFalse(app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH 'share-route-'")).firstMatch.exists)
        snapshot(app, "o1-older")
    }

    // MARK: Getting there

    private func openActivity(_ activity: String, in app: XCUIApplication) throws {
        app.tabBars.buttons["Activities"].tap()
        let search = app.searchFields.firstMatch
        if !search.waitForExistence(timeout: 3) { app.swipeDown() }
        search.tap()
        search.typeText(activity)
        let row = app.buttons.containing(NSPredicate(format: "label CONTAINS %@", activity)).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10), "No activity called \(activity)")
        row.tap()
        if ProcessInfo.processInfo.environment["HW_SHARE"] != "older", activity == ProcessInfo.processInfo.environment["HW_SHARE_ACTIVITY"] {
            XCTAssertTrue(app.buttons["share-track"].waitForExistence(timeout: 15), "No Share on the activity")
        }
    }

    private func pick(_ whose: String, in app: XCUIApplication) {
        XCTAssertTrue(app.navigationBars.buttons["Whose"].waitForExistence(timeout: 10))
        app.navigationBars.buttons["Whose"].tap()
        let entry = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", whose)).firstMatch
        XCTAssertTrue(entry.waitForExistence(timeout: 5))
        entry.tap()
    }

    /// The system's share sheet: another process draws it, so its Close can't be found by name, only tapped where it's drawn, top right of a
    /// half-height sheet. That it goes shows it was there, and not just its empty frame.
    private func closeShareSheet(_ app: XCUIApplication, _ name: String) {
        let sheet = app.otherElements["ActivityListView"]
        XCTAssertTrue(sheet.waitForExistence(timeout: 15), "The share sheet didn't open")
        let end = Date().addingTimeInterval(45)
        repeat {
            Thread.sleep(forTimeInterval: 2)
            snapshot(app, name)
            app.coordinate(withNormalizedOffset: CGVector(dx: 0.885, dy: 0.523)).tap()
            if sheet.waitForNonExistence(timeout: 4) { return }
        } while Date() < end
        XCTFail("The share sheet stayed empty, or didn't close")
    }

    // MARK: What the server has

    private struct Link: Decodable, Equatable { var id: Int, name: String, url: URL? }
    private struct Shares: Decodable { var links: [Link] }
    private struct Page: Decodable { struct Row: Decodable { var id: String }; var items: [Row] }

    private func links(_ path: String) throws -> [Link] {
        try JSONDecoder().decode(Shares.self, from: fetch("/api/v1/" + path).data).links
    }

    private func activityId(_ name: String) throws -> String {
        let q = try XCTUnwrap(name.addingPercentEncoding(withAllowedCharacters: .alphanumerics))
        return try XCTUnwrap(JSONDecoder().decode(Page.self, from: fetch("/api/v1/activities?q=\(q)").data).items.first?.id)
    }

    /// What a run that stopped halfway left.
    private func switchOffAll(_ path: String) throws {
        for link in try links(path) { XCTAssertEqual(try fetch("/api/v1/shares/\(link.id)", method: "DELETE").status, 200) }
    }

    private func fetch(_ path: String, method: String = "GET") throws -> (data: Data, status: Int) {
        var request = URLRequest(url: try XCTUnwrap(URL(string: server + path)), cachePolicy: .reloadIgnoringLocalCacheData)
        request.httpMethod = method
        if path.hasPrefix("/api/") { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        var got: (Data, Int)?
        let done = expectation(description: path)
        URLSession.shared.dataTask(with: request) { data, response, _ in
            if let data, let http = response as? HTTPURLResponse { got = (data, http.statusCode) }
            done.fulfill()
        }.resume()
        wait(for: [done], timeout: 20)
        return try XCTUnwrap(got)
    }
}
