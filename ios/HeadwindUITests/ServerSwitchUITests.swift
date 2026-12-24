import XCTest

/// End-to-end: a pairing link to another server, opened while paired, and Activities and Overview then showing that server's figures and not
/// the one before's. Needs two running servers with different activities, the first with a friend, and a device token for each:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5261 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_SERVER2=http://localhost:5262 \
///         TEST_RUNNER_HW_TOKEN2=hw_... xcodebuild test -only-testing:HeadwindUITests/ServerSwitchUITests ...
///
/// Without them the test is skipped. Screenshots are kept in the .xcresult.
@MainActor
final class ServerSwitchUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = true                         // each screen is a check of its own
    }

    func testAnotherServersFiguresReplaceTheOldOnes() throws {
        let (server, token) = try liveServer()
        let env = ProcessInfo.processInfo.environment
        guard let server2 = env["HW_SERVER2"], let token2 = env["HW_TOKEN2"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_SERVER2 and TEST_RUNNER_HW_TOKEN2: the server to switch to.")
        }
        let app = launchPaired(server: server, token: token)
        app.tabBars.buttons["Overview"].tap()
        XCTAssertTrue(app.navigationBars["Overview"].waitForExistence(timeout: 5))
        sleep(2)
        let overview = texts(app)
        snapshot(app, "1-overview-first")

        app.tabBars.buttons["Activities"].tap()
        app.navigationBars.buttons["Whose"].tap()
        XCTAssertTrue(app.buttons["Everyone"].waitForExistence(timeout: 5))
        app.buttons["Everyone"].tap()
        sleep(2)
        let activities = texts(app)
        snapshot(app, "2-activities-first")

        switchTo(server2, token2, in: app)
        sleep(3)
        XCTAssertNotEqual(texts(app), activities, "Activities still shows the first server's")
        snapshot(app, "3-activities-second")
        if app.navigationBars.buttons["Whose"].exists {
            app.navigationBars.buttons["Whose"].tap()
            XCTAssertTrue(app.buttons["Me"].waitForExistence(timeout: 5))
            XCTAssertTrue(app.buttons["Me"].isSelected, "The first server's Whose choice is still on")
            snapshot(app, "4-whose-second")
            app.buttons["Me"].tap()
        }
        // And with Overview open: a tab opened after the switch loads again anyway
        app.tabBars.buttons["Overview"].tap()
        sleep(2)
        let second = texts(app)
        XCTAssertNotEqual(second, overview, "Overview still shows the first server's")
        snapshot(app, "5-overview-second")
        switchTo(server, token, in: app)
        sleep(3)
        XCTAssertNotEqual(texts(app), second, "Overview, open during the switch, still shows the server before's")
        snapshot(app, "6-overview-first-again")
    }

    private func texts(_ app: XCUIApplication) -> [String] { app.staticTexts.allElementsBoundByIndex.map(\.label) }

    private func switchTo(_ server: String, _ token: String, in app: XCUIApplication) {
        var link = URLComponents(string: "headwind://pair")!
        link.queryItems = [URLQueryItem(name: "u", value: server), URLQueryItem(name: "t", value: token)]
        XCUIDevice.shared.system.open(link.url!)            // app.open could start the app again, which reloads everything
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        if springboard.buttons["Open"].waitForExistence(timeout: 3) { springboard.buttons["Open"].tap() }
        let alert = app.alerts["Pair with a different server?"]
        XCTAssertTrue(alert.waitForExistence(timeout: 5), "The link didn't ask to switch")
        alert.buttons["Pair"].tap()
    }
}
