import XCTest

/// End-to-end: an activity that the AI coach analysed shows the text in the AI Coaching Analysis card. Needs a running server with such an
/// activity of your own, and a device token:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5099 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_ANALYSED_ACTIVITY="Morning ride" \
///         TEST_RUNNER_HW_ANALYSIS_ENDS="words at the end of it" xcodebuild test -only-testing:HeadwindUITests/AnalysisUITests ...
///
/// Without them the test is skipped. Screenshots are kept in the .xcresult.
@MainActor
final class AnalysisUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testAnAnalysedActivityShowsTheText() throws {
        let (server, token) = try liveServer()
        let env = ProcessInfo.processInfo.environment
        guard let activity = env["HW_ANALYSED_ACTIVITY"], let ending = env["HW_ANALYSIS_ENDS"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_ANALYSED_ACTIVITY and TEST_RUNNER_HW_ANALYSIS_ENDS.")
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

        let text = app.staticTexts["ai-analysis"]
        XCTAssertTrue(app.switches["commute-toggle"].waitForExistence(timeout: 10), "The activity did not load")
        for _ in 0..<12 where !(text.exists && text.isHittable) { app.swipeUp() }
        XCTAssertTrue(text.exists, "No analysis")
        XCTAssertTrue(app.staticTexts["AI Coaching Analysis"].exists, "No title on the card")
        XCTAssertTrue(text.label.hasSuffix(ending), "The text is cut off: \(text.label)")
        snapshot(app, "1-analysis")
        app.swipeUp()
        snapshot(app, "2-analysis-end")
    }
}
