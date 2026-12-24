import XCTest

/// The notices from a live server: the count on the Today tab, the list, Not now, the news, and the update in Settings. The server needs a goal,
/// two unseen pieces of news with the goal's newest, a sport to check and a newer version kept (UpdateCheck). It puts some away, so it needs its
/// data set up again before another run. HW_NOTICES=old: against a server from before api 16, where nothing about them shows.
@MainActor
final class NoticesUITests: XCTestCase {
    private var env: [String: String] { ProcessInfo.processInfo.environment }

    func testNotices() throws {
        let (server, token) = try liveServer()
        guard env["HW_NOTICES"] == "1" else { throw XCTSkip("Set TEST_RUNNER_HW_NOTICES=1 against a server with notices waiting.") }
        continueAfterFailure = false
        let app = launchPaired(server: server, token: token)
        let card = app.buttons["notices-card"]
        XCTAssertTrue(card.waitForExistence(timeout: 15), "No notices card on Today")
        let tab = app.tabBars.buttons["Today"]
        XCTAssertTrue((tab.value as? String ?? "").contains(where: \.isNumber), "No count on the Today tab: \(tab.value ?? "nil")")
        snapshot(app, "1-today")

        card.tap()
        XCTAssertTrue(app.navigationBars["Notices"].waitForExistence(timeout: 5))
        snapshot(app, "2-notices")
        let away = scrollTo(app.buttons["notice-away-check:sport"], in: app)
        away.tap()
        XCTAssertTrue(away.waitForNonExistence(timeout: 10), "Not now left it waiting")
        XCTAssertTrue(scrollTo(app.staticTexts["Put away"], in: app).exists)
        snapshot(app, "3-put-away")

        // The news: a goal goes back to Today, at its goals
        scrollTo(app.buttons["all-news"], in: app).tap()
        XCTAssertTrue(app.navigationBars["News"].waitForExistence(timeout: 5))
        snapshot(app, "4-news")
        app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH 'news-'")).firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Goals"].waitForExistence(timeout: 10), "A goal's news didn't go to Today")
        XCTAssertTrue(app.navigationBars["News"].waitForNonExistence(timeout: 5))
        sleep(1)
        snapshot(app, "5-goals")
        XCTAssertTrue(app.staticTexts["Goals"].isHittable, "Today isn't at its goals")

        // One left unseen, dismissed
        app.buttons["notices"].tap()
        let dismiss = app.buttons["notice-away-news"]
        for _ in 0..<4 where !dismiss.exists { app.swipeDown() }
        dismiss.tap()
        XCTAssertTrue(dismiss.waitForNonExistence(timeout: 10), "Dismiss left the news waiting")

        // To check opens the web's list
        scrollTo(app.buttons["notice-open-check:climb"], in: app).tap()
        let safari = XCUIApplication(bundleIdentifier: "com.apple.mobilesafari")
        XCTAssertTrue(safari.wait(for: .runningForeground, timeout: 20), "To check didn't open the web page")
        sleep(2)
        snapshot(safari, "6-web")
        app.activate()

        app.tabBars.buttons["Settings"].tap()
        let update = app.buttons.matching(identifier: "settings-update").matching(NSPredicate(format: "label == 'Not now'")).firstMatch
        XCTAssertTrue(update.waitForExistence(timeout: 10), "No newer Headwind in Settings")
        snapshot(app, "7-settings")
        update.tap()
        XCTAssertTrue(update.waitForNonExistence(timeout: 10), "Not now left the update in Settings")
    }

    func testAnOlderServerShowsNothing() throws {
        let (server, token) = try liveServer()
        guard env["HW_NOTICES"] == "old" else { throw XCTSkip("Set TEST_RUNNER_HW_NOTICES=old against a server from before api 16.") }
        let app = launchPaired(server: server, token: token)
        sleep(3)
        XCTAssertFalse(app.buttons["notices"].exists || app.buttons["notices-card"].exists)
        XCTAssertFalse((app.tabBars.buttons["Today"].value as? String ?? "").contains(where: \.isNumber))
        snapshot(app, "old-server")
    }
}
