import XCTest

/// Photos and videos in the library from the time of an activity are offered on its page. Needs a test server at api 34, and the name of an activity
/// from 2026-10-01, 07:00 to 08:00 UTC, with no photos or videos. Before the run, put the generated video (taken at 07:30 UTC) and a JPEG
/// with a DateTimeOriginal in that hour in the library, and take the access of the app away:
///
///     xcrun simctl addmedia booted ios/HeadwindTests/Fixtures/hevc-4k.mov photo.jpg
///     xcrun simctl privacy booted reset photos io.github.atombrake.headwind
///     TEST_RUNNER_HW_SERVER=http://localhost:5551 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_SUGGEST_ACTIVITY="Photo ride" \
///         xcodebuild test -only-testing:HeadwindUITests/PhotoSuggestionsUITests -parallel-testing-enabled NO ...
///
/// It deletes what it added. Screenshots are kept in the .xcresult.
@MainActor
final class PhotoSuggestionsUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testPhotosFromTheActivityAreOfferedAddedAndDismissed() throws {
        let (server, token) = try liveServer()
        guard let activity = ProcessInfo.processInfo.environment["HW_SUGGEST_ACTIVITY"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_SUGGEST_ACTIVITY to the name of the activity.")
        }
        let app = launchPaired(server: server, token: token)

        app.tabBars.buttons["Settings"].tap()
        let toggle = app.switches["settings-suggest-photos"].firstMatch
        scrollTo(toggle, in: app)
        bringIntoView(toggle, in: app)
        XCTAssertEqual(toggle.value as? String, "0", "It is off until the athlete turns it on")
        snapshot(app, "1-settings")
        toggle.switches.firstMatch.tap()
        let allow = XCUIApplication(bundleIdentifier: "com.apple.springboard").buttons.matching(NSPredicate(format: "label BEGINSWITH 'Allow Full' OR label BEGINSWITH 'Allow Access to All'")).firstMatch
        XCTAssertTrue(allow.waitForExistence(timeout: 10), "iOS didn't ask for the access")
        sleep(1)                                                                 // the sheet comes up
        snapshot(app, "2-access")
        allow.tap()
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: NSPredicate(format: "value == '1'"), object: toggle)], timeout: 10), .completed)

        app.tabBars.buttons["Activities"].tap()
        let search = app.searchFields.firstMatch
        if !search.waitForExistence(timeout: 3) { app.swipeDown() }
        search.tap()
        search.typeText(activity)
        let row = app.buttons.containing(NSPredicate(format: "label CONTAINS %@", activity)).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10), "No activity called \(activity)")
        row.tap()

        let add = app.buttons["suggested-add"], tiles = app.buttons.matching(identifier: "suggested-tile")
        bringIntoView(add, in: app, lowest: 0.88)                                // the card can be the last on the page
        XCTAssertEqual(tiles.count, 2)
        XCTAssertFalse(add.isEnabled)
        sleep(2)                                                                 // the pictures
        snapshot(app, "3-offered")
        app.buttons["Select all"].tap()
        XCTAssertEqual(add.label, "Add (2)")
        snapshot(app, "4-selected")
        add.tap()

        let photo = app.buttons["photo-tile"].firstMatch, video = app.buttons["video-tile"].firstMatch
        XCTAssertTrue(photo.waitForExistence(timeout: 30), "The photo didn't reach the server")
        XCTAssertTrue(video.waitForExistence(timeout: 90), "The video didn't reach the server")
        XCTAssertFalse(add.exists, "What the activity has is still offered")
        sleep(2)
        snapshot(app, "5-added")

        // Deleted, they are offered again, until the athlete dismisses them
        for tile in [photo, video] {
            tapInTheOpen(tile, in: app)
            app.buttons["Delete"].firstMatch.tap()
            XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH 'Delete this'")).firstMatch.waitForExistence(timeout: 5))
            app.buttons.matching(identifier: "Delete").allElementsBoundByIndex.last!.tap()
            XCTAssertTrue(tile.waitForNonExistence(timeout: 10))
        }
        let dismiss = app.buttons["suggested-dismiss"]
        XCTAssertTrue(dismiss.waitForExistence(timeout: 5))
        tapInTheOpen(dismiss, in: app)
        XCTAssertTrue(dismiss.waitForNonExistence(timeout: 5))
    }
}
