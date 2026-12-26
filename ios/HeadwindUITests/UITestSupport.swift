import XCTest

@MainActor
extension XCTestCase {
    /// Server and token for a live Headwind, passed from the shell as TEST_RUNNER_HW_SERVER / TEST_RUNNER_HW_TOKEN
    /// (xcodebuild strips the prefix). Skips the test when they're not set.
    func liveServer() throws -> (server: String, token: String) {
        let env = ProcessInfo.processInfo.environment
        guard let server = env["HW_SERVER"], let token = env["HW_TOKEN"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_SERVER and TEST_RUNNER_HW_TOKEN to run against a server.")
        }
        return (server, token)
    }

    /// Launches the app and pairs it through the manual form, unpairing first if a previous run left it paired.
    func launchPaired(server: String, token: String, onPairingScreen: (XCUIApplication) -> Void = { _ in }) -> XCUIApplication {
        let app = XCUIApplication()
        app.launch()

        if app.tabBars.buttons["Settings"].waitForExistence(timeout: 3) {
            app.tabBars.buttons["Settings"].tap()
            scrollTo(app.buttons["Unpair this phone"], in: app).tap()
            app.buttons["Unpair"].firstMatch.tap()
        }

        XCTAssertTrue(app.staticTexts["Pair with your Headwind"].waitForExistence(timeout: 5))
        onPairingScreen(app)

        app.buttons["Enter details manually"].tap()
        let serverField = app.textFields["https://bike.example.com"]
        serverField.tap()
        serverField.typeText(server)
        let tokenField = app.textFields["Token (hw_…) or pairing link"]
        tokenField.tap()
        tokenField.typeText(token)
        app.buttons["Pair"].tap()

        // Calories with Nutrition on; with it off (FeaturesOffUITests) the Today screen has no food on it
        XCTAssertTrue(app.staticTexts["Calories"].waitForExistence(timeout: 10) || app.staticTexts["Steps"].exists,
                      "Today didn't load after pairing")
        return app
    }

    /// The Overview: its own tab, or the switch at the top of the Training tab on a server with Training.
    func openOverview(_ app: XCUIApplication) {
        if app.tabBars.buttons["Training"].exists {
            app.tabBars.buttons["Training"].tap()
            let overview = app.segmentedControls["training-switch"].buttons["Overview"]
            XCTAssertTrue(overview.waitForExistence(timeout: 5), "The Training tab has no switch to the Overview")
            overview.tap()
        } else {
            app.tabBars.buttons["Overview"].tap()
        }
    }

    /// Swipes up until the element exists: a List only makes the rows on screen, so one further down isn't there to find.
    @discardableResult
    func scrollTo(_ element: XCUIElement, in app: XCUIApplication, swipes: Int = 6) -> XCUIElement {
        for _ in 0..<swipes where !element.waitForExistence(timeout: 1) { app.swipeUp() }
        return element
    }

    /// Scroll until the element is clear of the bars, for a picture of it: one that exists can still be far below the screen.
    /// `lowest`: how far down it may stay, as a part of the height. What is last on a page can't go to the middle; the tab bar starts at 0.9.
    func bringIntoView(_ element: XCUIElement, in app: XCUIApplication, swipes: Int = 25, lowest: CGFloat = 0.6) {
        let height = app.frame.height
        for _ in 0..<swipes {
            let y = element.exists ? element.frame.midY : height
            if y > height * 0.15 && y < height * lowest { return }
            let from = app.coordinate(withNormalizedOffset: CGVector(dx: 0.03, dy: 0.5))
            from.press(forDuration: 0.05, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.03, dy: y >= height * lowest ? 0.1 : 0.8)))
        }
        XCTFail("\(element) did not come into view")
    }

    /// Tap something on a scrolling screen once it's clear of the bars: a tap on what has only just come into view lands on the tab bar over it.
    func tapInTheOpen(_ element: XCUIElement, in app: XCUIApplication, swipes: Int = 12) {
        let height = app.frame.height
        for _ in 0..<swipes {
            let y = element.exists ? element.frame.midY : height
            if y > height * 0.15 && y < height * 0.8 { break }
            let from = app.coordinate(withNormalizedOffset: CGVector(dx: 0.03, dy: 0.5))
            from.press(forDuration: 0.05, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.03, dy: y >= height * 0.8 ? 0.2 : 0.8)))
        }
        element.tap()
    }

    func snapshot(_ app: XCUIApplication, _ name: String) {
        let attachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}
