import XCTest

/// End-to-end: an activity whose climb looks wrong against the map (api 9's findings) has the web page's question at the top, fixing the
/// stretch puts the ground's heights there and changes the climb, and Undo in Changes puts it back, so the activity ends as it began.
/// Needs a running server with the climb check done (Settings → Sharing → Check climbs against the map), an activity flagged with one
/// stretch where the recording left the ground, and a device token:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5151 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_CLIMB_ACTIVITY="Newborough Forest Parkrun" \
///         xcodebuild test -only-testing:HeadwindUITests/ClimbCheckUITests -parallel-testing-enabled NO ...
///
/// Without them the test is skipped. Screenshots are kept in the .xcresult.
@MainActor
final class ClimbCheckUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testFixTheStretchThenGoBack() throws {
        let (server, token) = try liveServer()
        guard let activity = ProcessInfo.processInfo.environment["HW_CLIMB_ACTIVITY"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_CLIMB_ACTIVITY to the name of an activity whose climb is flagged with one stretch.")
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

        XCTAssertTrue(app.staticTexts["This climb looks wrong"].waitForExistence(timeout: 10), "No question about the climb")
        XCTAssertTrue(app.staticTexts["Recorded climb"].exists && app.staticTexts["The map's"].exists, "The two climbs aren't shown")
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label BEGINSWITH 'The recording leaves the ground from'")).firstMatch.exists,
                      "The stretch isn't listed")
        let climbing = climbingValue(app)
        XCTAssertNotNil(climbing, "No Climbing stat")
        snapshot(app, "1-climb-question")

        app.buttons["finding-answer-stretches"].tap()
        let confirm = app.buttons["Fix that stretch"].firstMatch                 // the confirmation's button, the card's being behind it
        XCTAssertTrue(confirm.waitForExistence(timeout: 5), "No confirmation")
        app.sheets.buttons["Fix that stretch"].exists ? app.sheets.buttons["Fix that stretch"].tap() : confirm.tap()

        let fixed = scrollTo(app.staticTexts["Heights from the map where the recording left the ground"].firstMatch, in: app, swipes: 8)
        XCTAssertTrue(fixed.waitForExistence(timeout: 10), "The change isn't in Changes")
        XCTAssertFalse(app.staticTexts["This climb looks wrong"].exists, "The question is still there")
        XCTAssertTrue(waitUntil { climbingValue(app).map { $0 != climbing } ?? false }, "The Climbing stat didn't change")
        snapshot(app, "2-fixed")

        let back = app.buttons["change-undo-climb"]
        XCTAssertTrue(back.waitForExistence(timeout: 5), "No Undo")
        back.tap()
        for _ in 0..<8 where !app.staticTexts["This climb looks wrong"].exists { app.swipeDown() }
        XCTAssertTrue(app.staticTexts["This climb looks wrong"].waitForExistence(timeout: 10), "The question didn't come back")
        XCTAssertTrue(waitUntil { climbingValue(app) == climbing }, "The climb isn't as recorded again: \(climbingValue(app) ?? "none")")
        snapshot(app, "3-back")
    }

    private func waitUntil(timeout: TimeInterval = 10, _ condition: () -> Bool) -> Bool {
        let end = Date().addingTimeInterval(timeout)
        while Date() < end {
            if condition() { return true }
            RunLoop.current.run(until: Date().addingTimeInterval(0.25))
        }
        return condition()
    }

    /// The Climbing stat as the screen reads it out ("255 m, Climbing"), nil when there's none.
    private func climbingValue(_ app: XCUIApplication) -> String? {
        let stat = app.descendants(matching: .any)["stat-Climbing"]
        return stat.waitForExistence(timeout: 1) ? stat.label : nil
    }
}
