import XCTest

/// End-to-end: the Today screen's Weight card opens the weight trend, and every period loads. Needs a running server with weigh-ins and a
/// device token, as PairAndBrowseUITests does:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5001 TEST_RUNNER_HW_TOKEN=hw_... xcodebuild test -only-testing:HeadwindUITests/WeightTrendUITests ...
///
/// Without them the test is skipped. Screenshots are kept in the .xcresult.
@MainActor
final class WeightTrendUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testTheWeightCardOpensTheTrend() throws {
        let (server, token) = try liveServer()
        let app = launchPaired(server: server, token: token)

        let card = scrollTo(app.buttons["weight-card"], in: app)
        XCTAssertTrue(card.exists, "No Weight card on Today: does the server have weigh-ins?")
        snapshot(app, "1-today-weight-card")
        card.tap()

        XCTAssertTrue(app.navigationBars["Weight"].waitForExistence(timeout: 5), "The Weight screen didn't open")
        XCTAssertTrue(app.staticTexts["This period"].waitForExistence(timeout: 10), "The trend didn't load")
        snapshot(app, "2-weight-month")

        // A server with a weigh-in in the last week also says what it means: TEST_RUNNER_HW_VERDICT=1
        if ProcessInfo.processInfo.environment["HW_VERDICT"] != nil {
            XCTAssertTrue(scrollTo(app.staticTexts["weigh-in-verdict"], in: app).exists, "No verdict on the last weigh-in")
            snapshot(app, "2-weigh-in-verdict")
            app.swipeDown()
            app.swipeDown()
        }

        for period in ["W", "3M", "Y", "All"] {
            app.buttons[period].tap()
            XCTAssertTrue(app.staticTexts["This period"].waitForExistence(timeout: 10))
            sleep(1)                                     // the new period's reply replaces the last one's
            snapshot(app, "3-weight-\(period)")
        }
        app.buttons["M"].tap()                           // the period is remembered: leave it as it was

        app.swipeUp()
        XCTAssertTrue(app.staticTexts["Weigh-ins"].waitForExistence(timeout: 5))
        snapshot(app, "4-weigh-ins")
    }
}
