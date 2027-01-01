import XCTest

/// End-to-end: a segment on an activity's page opens the app's segment screen (GET /api/v1/segments/<id>), an effort there opens its
/// own screen and then its activity, and Back goes back the same way. Needs a running server with segments, a device token, and the name of an activity that rode
/// one, as PairAndBrowseUITests does:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5001 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_SEGMENT_ACTIVITY="Morning ride" \
///         xcodebuild test -only-testing:HeadwindUITests/SegmentScreenUITests ...
///
/// The test of the paused time needs an activity whose name no other has, and a segment on it where the athlete stopped
/// (TEST_RUNNER_HW_PAUSED_ACTIVITY, TEST_RUNNER_HW_PAUSED_SEGMENT).
///
/// Without them the test is skipped. Screenshots are kept in the .xcresult.
@MainActor
final class SegmentScreenUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testASegmentOpensInTheApp() throws {
        let (server, token) = try liveServer()
        guard let activity = ProcessInfo.processInfo.environment["HW_SEGMENT_ACTIVITY"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_SEGMENT_ACTIVITY to the name of an activity with segments.")
        }
        let app = launchPaired(server: server, token: token)

        app.tabBars.buttons["Activities"].tap()
        let search = app.searchFields.firstMatch
        if !search.waitForExistence(timeout: 3) { app.swipeDown() }
        search.tap()
        search.typeText(activity)
        let row = app.buttons.containing(NSPredicate(format: "label CONTAINS %@", activity)).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10), "No activity called \(activity)")
        row.tap()

        let segment = scrollTo(app.buttons["segment-row"].firstMatch, in: app, swipes: 10)
        XCTAssertTrue(segment.exists, "The activity has no segments, or the server is older than api 6")
        snapshot(app, "1-activity-segments")
        segment.tap()

        XCTAssertTrue(app.staticTexts["Your PR"].waitForExistence(timeout: 10), "The segment screen didn't load")
        XCTAssertFalse(app.navigationBars.buttons["Done"].exists, "The segment opened in Safari")
        let title = app.navigationBars.firstMatch.identifier             // the segment's name
        snapshot(app, "2-segment")
        if app.segmentedControls.firstMatch.exists {            // All / Bike / E-bike, on a ride segment with both
            app.segmentedControls.buttons.element(boundBy: 2).tap()
            sleep(1)
            snapshot(app, "3-segment-ebike")
            app.segmentedControls.buttons.element(boundBy: 0).tap()
            sleep(1)
        }

        app.swipeUp()
        snapshot(app, "4-segment-times")
        app.swipeUp()
        snapshot(app, "5-segment-efforts")
        let effort = app.buttons["effort-row"].firstMatch
        XCTAssertTrue(effort.exists, "No efforts of yours on the segment")
        tapInTheOpen(effort, in: app)
        let analysis = app.scrollViews["effort-screen"]
        XCTAssertTrue(analysis.waitForExistence(timeout: 10), "The effort didn't open, or the server is older than api 40")
        sleep(2)                                                // the map
        snapshot(app, "6-effort")
        let activityRow = app.buttons["effort-activity"].firstMatch
        XCTAssertTrue(activityRow.exists, "No link to the effort's activity")
        for n in 1...4 {
            app.swipeUp()
            snapshot(app, "6-effort-charts-\(n)")
        }
        for _ in 0..<6 { app.swipeDown(velocity: .slow) }
        tapInTheOpen(activityRow, in: app)
        XCTAssertTrue(app.buttons["More"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.navigationBars[title].exists, "The effort's activity didn't open")
        snapshot(app, "7-effort-activity")

        app.navigationBars.buttons.firstMatch.tap()             // Back to the effort
        XCTAssertTrue(analysis.waitForExistence(timeout: 5), "Back didn't return to the effort")
        app.navigationBars.buttons.firstMatch.tap()             // Back to the segment
        XCTAssertTrue(app.buttons["effort-row"].firstMatch.waitForExistence(timeout: 5), "Back didn't return to the segment")
        app.navigationBars.buttons.firstMatch.tap()             // Back to the activity
        XCTAssertTrue(scrollTo(app.buttons["segment-row"].firstMatch, in: app, swipes: 10).exists, "Back didn't return to the activity")
        snapshot(app, "8-back-on-the-activity")
    }

    func testAStopShowsBelowTheTime() throws {
        let (server, token) = try liveServer()
        let env = ProcessInfo.processInfo.environment
        guard let activity = env["HW_PAUSED_ACTIVITY"], let name = env["HW_PAUSED_SEGMENT"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_PAUSED_ACTIVITY and TEST_RUNNER_HW_PAUSED_SEGMENT to an effort with a stop in it.")
        }
        let app = launchPaired(server: server, token: token)

        app.tabBars.buttons["Activities"].tap()
        let search = app.searchFields.firstMatch
        if !search.waitForExistence(timeout: 3) { app.swipeDown() }
        search.tap()
        search.typeText(activity)
        let row = app.buttons.containing(NSPredicate(format: "label CONTAINS %@", activity)).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10), "No activity called \(activity)")
        row.tap()

        let segment = app.buttons.matching(identifier: "segment-row").containing(NSPredicate(format: "label CONTAINS %@", name)).firstMatch
        XCTAssertTrue(scrollTo(segment, in: app, swipes: 10).exists, "The activity has no segment called \(name)")
        tapInTheOpen(segment, in: app)
        XCTAssertTrue(app.staticTexts["Your PR"].waitForExistence(timeout: 10), "The segment screen didn't load")

        let all = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Show all'")).firstMatch
        if scrollTo(all, in: app, swipes: 5).exists { tapInTheOpen(all, in: app) }
        let effort = app.buttons.matching(identifier: "effort-row").containing(NSPredicate(format: "label CONTAINS %@", activity)).firstMatch
        XCTAssertTrue(scrollTo(effort, in: app, swipes: 10).exists, "The effort isn't in the list")
        XCTAssertTrue(effort.label.contains(" paused"), "No paused time on the effort: \(effort.label)")
        snapshot(app, "paused-effort")
    }
}
