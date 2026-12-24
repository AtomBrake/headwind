import XCTest

/// End-to-end, against a server at api 23: a friend's photos on their activity, to look at only; "Not available now" on a friend's whose Headwind
/// is off; and a friend code that runs out and is replaced. Needs an activity of a friend's with two photos, the first captioned "The view", their
/// Headwind running; one of another friend's with a photo, theirs stopped; and codes that last under a minute (services/friend_codes.TTL):
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5501 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_PHOTO_ACTIVITY="Planks, Masts" \
///         TEST_RUNNER_HW_OFFLINE_ACTIVITY="..." TEST_RUNNER_HW_CODE_SECONDS=25 \
///         xcodebuild test -only-testing:HeadwindUITests/FriendPhotosUITests -parallel-testing-enabled NO ...
///
/// Each part is skipped without its own variable. Screenshots are kept in the .xcresult.
@MainActor
final class FriendPhotosUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    private func setting(_ name: String) throws -> String {
        guard let value = ProcessInfo.processInfo.environment[name] else { throw XCTSkip("Set TEST_RUNNER_\(name).") }
        return value
    }

    /// Opens a friend's activity from Activities, with Whose on Everyone.
    private func open(_ activity: String) throws -> XCUIApplication {
        let (server, token) = try liveServer()
        let app = launchPaired(server: server, token: token)
        app.tabBars.buttons["Activities"].tap()
        let whose = app.navigationBars.buttons["Whose"]
        XCTAssertTrue(whose.waitForExistence(timeout: 10))
        whose.tap()
        app.buttons["Everyone"].firstMatch.tap()
        let search = app.searchFields.firstMatch
        if !search.waitForExistence(timeout: 3) { app.swipeDown() }
        search.tap()
        search.typeText(activity)
        let row = app.buttons.containing(NSPredicate(format: "label CONTAINS %@", activity)).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10), "No activity called \(activity)")
        row.tap()
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label CONTAINS 'synced from their instance'")).firstMatch.waitForExistence(timeout: 15),
                      "\(activity) isn't a friend's")
        return app
    }

    /// The first photo tile, once it's in view: the grid makes its tiles as they come into view.
    private func firstTile(in app: XCUIApplication) -> XCUIElement {
        let tile = app.buttons["photo-tile"].firstMatch
        for _ in 0..<15 where !(tile.exists && tile.frame.midY < app.frame.height * 0.75) {
            let from = app.coordinate(withNormalizedOffset: CGVector(dx: 0.01, dy: 0.7))
            from.press(forDuration: 0.05, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.01, dy: 0.3)))
        }
        return tile
    }

    func testAFriendsPhotosAreOnlyLookedAt() throws {
        let app = try open(setting("HW_PHOTO_ACTIVITY"))
        sleep(3)
        snapshot(app, "1-map")
        let tile = firstTile(in: app)
        XCTAssertTrue(tile.waitForExistence(timeout: 10), "No photos")
        sleep(3)
        snapshot(app, "2-tiles")
        XCTAssertEqual(app.buttons.matching(identifier: "photo-tile").count, 2)
        XCTAssertEqual(tile.label, "The view")
        XCTAssertFalse(app.staticTexts["Not available now"].exists)
        XCTAssertFalse(app.buttons["Add photos"].exists || app.buttons["Select"].exists || app.buttons["Camera"].exists)
        tile.tap()
        XCTAssertTrue(app.navigationBars["Photo"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["The view"].waitForExistence(timeout: 5))
        sleep(2)
        snapshot(app, "3-viewer")
        XCTAssertFalse(app.staticTexts["Not available now"].exists)
        XCTAssertFalse(app.buttons["Edit caption"].exists || app.buttons["Delete"].exists || app.buttons["Move on the map"].exists)
        app.buttons["Done"].firstMatch.tap()
    }

    func testAFriendsPhotoWithTheirHeadwindOff() throws {
        let app = try open(setting("HW_OFFLINE_ACTIVITY"))
        let tile = firstTile(in: app)
        XCTAssertTrue(tile.waitForExistence(timeout: 10), "No photos")
        let said = NSPredicate(format: "label ENDSWITH 'not available now' AND isEnabled == false")
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: said, object: tile)], timeout: 20), .completed, "\(tile.label) isn't said to be missing")
        snapshot(app, "4-not-available")
    }

    func testACodeRunsOutAndIsReplaced() throws {
        let seconds = try XCTUnwrap(Double(setting("HW_CODE_SECONDS")))
        let (server, token) = try liveServer()
        let app = launchPaired(server: server, token: token)
        app.tabBars.buttons["Settings"].tap()
        scrollTo(app.buttons["Share with a friend"], in: app)
        tapInTheOpen(app.buttons["Share with a friend"], in: app)
        let photos = app.switches["share-photos"]
        XCTAssertTrue(photos.waitForExistence(timeout: 5), "No Photos switch")
        XCTAssertEqual(photos.value as? String, "0", "Photos is on by default")
        photos.switches.firstMatch.tap()
        XCTAssertEqual(photos.value as? String, "1")
        let name = app.textFields.firstMatch
        name.tap()
        name.typeText("Code test\n")
        snapshot(app, "5-form")
        scrollTo(app.buttons["Create QR code"], in: app)
        tapInTheOpen(app.buttons["Create QR code"], in: app)

        let expires = app.staticTexts["code-expires"], over = app.descendants(matching: .any)["code-ran-out"].firstMatch
        XCTAssertTrue(expires.waitForExistence(timeout: 10), "It doesn't say when the code runs out")
        XCTAssertTrue(expires.label.hasPrefix("Works one time, until ") && expires.label.contains(" left"), expires.label)
        snapshot(app, "6-code")
        XCTAssertTrue(over.waitForExistence(timeout: seconds + 10), "It doesn't say the code ran out")
        XCTAssertFalse(expires.exists || app.buttons["Copy code"].exists, "A code that has run out is still shown")
        snapshot(app, "7-ran-out")
        app.buttons["New code"].firstMatch.tap()
        XCTAssertTrue(expires.waitForExistence(timeout: 10), "No new code")
        XCTAssertFalse(over.exists)
        snapshot(app, "8-new-code")
        XCTAssertTrue(over.waitForExistence(timeout: seconds + 10), "The new code doesn't run out")
    }
}
