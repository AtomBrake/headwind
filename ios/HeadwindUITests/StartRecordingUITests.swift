import AppIntentsTesting
import XCTest

/// End-to-end: StartRecordingIntent run by the system, as the Action button, Siri and Shortcuts run it, with the app in the background. Needs a
/// running server and a token (UITestSupport), and iOS 27 for AppIntentsTesting.
@MainActor
final class StartRecordingUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    @available(iOS 27.0, *)
    private func start(_ sport: String) async throws {
        let headwind = IntentDefinitions(bundleIdentifier: "io.github.atombrake.headwind")
        let choice = headwind.enums["RecordingSport"].makeCase(sport)
        try await headwind.intents["StartRecordingIntent"].makeIntent(sport: choice).run()
    }

    func testItOpensTheAppAndNeverReplacesARecording() async throws {
        guard #available(iOS 27.0, *) else { throw XCTSkip("AppIntentsTesting needs iOS 27.") }
        let (server, token) = try liveServer()
        let app = launchPaired(server: server, token: token)
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(app.wait(for: .runningBackground, timeout: 10) || app.state == .runningBackgroundSuspended)

        try await start("yoga")
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10), "The app didn't come to the front")
        XCTAssertTrue(app.buttons["finish-ride"].waitForExistence(timeout: 10), "No recording on the Record tab")
        XCTAssertTrue(app.staticTexts["Yoga"].exists)
        snapshot(app, "a1-started-from-the-background")

        // Again for another sport: the first goes on
        try await Task.sleep(for: .seconds(5))
        XCUIDevice.shared.press(.home)
        try await start("strength")
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10))
        XCTAssertTrue(app.staticTexts["Yoga"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["Strength"].exists)
        XCTAssertNotEqual(app.staticTexts["ride-elapsed"].label, "0:00")
        snapshot(app, "a2-still-the-first")
        app.buttons["finish-ride"].tap()
        app.buttons["Discard yoga"].tap()

        // With the app not running at all
        app.terminate()
        try await start("walk")
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 15))
        XCTAssertTrue(app.buttons["finish-ride"].waitForExistence(timeout: 10), "Nothing started from a cold launch")
        XCTAssertTrue(app.staticTexts["Pace"].exists)
        snapshot(app, "a3-a-walk-from-a-cold-start")
        app.buttons["finish-ride"].tap()
        app.buttons["Discard walk"].tap()
        XCTAssertTrue(app.buttons["start-ride"].waitForExistence(timeout: 5))
    }

    /// The App Shortcut is there in the Shortcuts app with nothing set up.
    func testItIsInShortcuts() throws {
        XCUIApplication().launch()          // iOS reads an app's shortcuts once it has been opened
        let shortcuts = XCUIApplication(bundleIdentifier: "com.apple.shortcuts")
        shortcuts.launch()
        for button in ["Continue", "Not Now"] where shortcuts.buttons[button].waitForExistence(timeout: 3) { shortcuts.buttons[button].tap() }
        let library = shortcuts.navigationBars.buttons["Library"]           // it opens on All Shortcuts, which has only your own
        if library.waitForExistence(timeout: 5) { library.tap() }
        snapshot(shortcuts, "b1-shortcuts")
        let tile = shortcuts.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS 'Headwind'")).firstMatch
        for _ in 0..<6 where !tile.waitForExistence(timeout: 2) { shortcuts.swipeUp() }
        if !tile.exists { print("SHORTCUTS TREE\n\(shortcuts.debugDescription)") }
        XCTAssertTrue(tile.exists, "Headwind isn't in Shortcuts")
        tile.tap()
        sleep(2)
        snapshot(shortcuts, "b2-headwinds-shortcuts")
        let start = shortcuts.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS 'Start Recording'")).firstMatch
        if !start.exists { print("SHORTCUTS TREE\n\(shortcuts.debugDescription)") }
        XCTAssertTrue(start.exists)
    }
}
