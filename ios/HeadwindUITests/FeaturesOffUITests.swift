import XCTest

/// End-to-end: a feature switched off in the server's Settings → Features leaves the app as it leaves the web. Needs a running server with
/// Nutrition and Live tracking off (and Steps and Friends on), and a device token:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5081 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_FEATURES_OFF=1 \
///         xcodebuild test -only-testing:HeadwindUITests/FeaturesOffUITests ...
///
/// Without them the test is skipped. Screenshots are kept in the .xcresult.
@MainActor
final class FeaturesOffUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testNutritionAndLiveTrackingOffLeaveTheApp() throws {
        let (server, token) = try liveServer()
        guard ProcessInfo.processInfo.environment["HW_FEATURES_OFF"] != nil else {
            throw XCTSkip("Set TEST_RUNNER_HW_FEATURES_OFF=1 with a server that has Nutrition and Live tracking switched off.")
        }
        let app = launchPaired(server: server, token: token)

        XCTAssertTrue(app.staticTexts["Steps"].waitForExistence(timeout: 10), "Steps is on: its card should stay")
        for food in ["Calories", "Macros", "Water", "Food diary"] {
            XCTAssertFalse(app.staticTexts[food].exists, "\(food) shows with Nutrition off")
        }
        for control in ["previous-day", "copy-yd", "add-food"] {
            XCTAssertFalse(app.buttons[control].exists, "\(control) shows with Nutrition off")
        }
        snapshot(app, "1-today-without-food")

        app.tabBars.buttons["Record"].tap()
        XCTAssertTrue(app.buttons["start-ride"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.switches["share-live"].exists, "The live link switch shows with Live tracking off")
        snapshot(app, "2-record-without-live-link")

        app.tabBars.buttons["Settings"].tap()
        XCTAssertTrue(scrollTo(app.buttons["Add a friend"], in: app).exists, "Friends is on: its section should stay")
        XCTAssertFalse(app.switches["settings-share-live"].exists, "Settings' live tracking section shows with it off")
        XCTAssertFalse(app.buttons["settings-live-contacts"].exists)
        snapshot(app, "3-settings-without-live-tracking")
    }
}
