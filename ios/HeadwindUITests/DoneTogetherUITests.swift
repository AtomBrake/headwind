import XCTest

/// End-to-end: an activity done with friends says who on its screen ("With Sam", and how long together when it was only part of it), its
/// Compare shows the two side by side (api 11), a row opens the friend's activity, which says it was done with you, and the list says "with Sam" (api 10). Needs a running server with a friend's
/// activity found together with one of yours for only part of it, and a device token:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5161 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_WITH_ACTIVITY="Saved by Rob" \
///         TEST_RUNNER_HW_WITH_FRIEND="Sam Test" xcodebuild test -only-testing:HeadwindUITests/DoneTogetherUITests ...
///
/// Without them the test is skipped. Screenshots are kept in the .xcresult.
@MainActor
final class DoneTogetherUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testAnActivitySaysWhoItWasDoneWith() throws {
        let (server, token) = try liveServer()
        let env = ProcessInfo.processInfo.environment
        guard let activity = env["HW_WITH_ACTIVITY"], let friend = env["HW_WITH_FRIEND"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_WITH_ACTIVITY and TEST_RUNNER_HW_WITH_FRIEND: an activity done with that friend for part of it.")
        }
        let app = launchPaired(server: server, token: token)
        app.tabBars.buttons["Activities"].tap()
        let search = app.searchFields.firstMatch
        if !search.waitForExistence(timeout: 3) { app.swipeDown() }
        search.tap()
        search.typeText(activity)
        let row = app.buttons.containing(NSPredicate(format: "label CONTAINS %@", activity)).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10), "No activity called \(activity)")
        XCTAssertTrue(row.label.contains("with ") && row.label.contains(friend),                // "with Carol and Sam"
                      "The list doesn't say it was done with \(friend): \(row.label)")
        snapshot(app, "1-list")
        row.tap()

        let with = app.staticTexts["With \(friend)"]
        XCTAssertTrue(with.waitForExistence(timeout: 10), "The activity doesn't say it was done with \(friend)")
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label BEGINSWITH 'Together for'")).firstMatch.exists,
                      "No 'Together for … of …' for an activity done together for part of it")
        snapshot(app, "2-with")

        // Compare (api 11): the two side by side, the time together and their numbers
        let compare = app.buttons.containing(NSPredicate(format: "label BEGINSWITH 'Compare'")).firstMatch
        XCTAssertTrue(compare.exists, "No Compare under who it was done with")
        compare.tap()
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label BEGINSWITH 'Together for'")).firstMatch.waitForExistence(timeout: 10),
                      "The compare screen didn't open")
        XCTAssertTrue(app.staticTexts["Avg heart rate"].exists && app.staticTexts["Distance"].exists, "The compare screen has no numbers")
        snapshot(app, "3-compare")
        app.navigationBars.buttons.element(boundBy: 0).tap()

        with.tap()
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label CONTAINS 'synced from their instance'")).firstMatch.waitForExistence(timeout: 10),
                      "\(friend)'s activity didn't open")
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label BEGINSWITH 'With '")).firstMatch.exists,
                      "\(friend)'s activity doesn't say who it was done with")
        snapshot(app, "4-theirs")
    }
}
