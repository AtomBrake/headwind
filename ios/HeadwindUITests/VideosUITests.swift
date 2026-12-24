import XCTest

/// End-to-end, against a server at api 21 with a real video from a Strava export: the frames on the tiles, one playing, and one captioned, put on the
/// map, moved to the front and deleted. Needs the name of an activity with a track, a photo first and two videos after it, with no captions:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5431 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_VIDEO_ACTIVITY="Bike park afternoon" \
///         xcodebuild test -only-testing:HeadwindUITests/VideosUITests -parallel-testing-enabled NO ...
///
/// It deletes one of the videos for good. Screenshots are kept in the .xcresult.
@MainActor
final class VideosUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testAVideoPlaysAndIsCaptionedPlacedMovedAndDeleted() throws {
        let (server, token) = try liveServer()
        guard let activity = ProcessInfo.processInfo.environment["HW_VIDEO_ACTIVITY"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_VIDEO_ACTIVITY to the name of an activity to try it on.")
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

        // The tiles, each video with a frame and a ▶
        let videos = app.buttons.matching(identifier: "video-tile"), photo = app.buttons["photo-tile"].firstMatch
        scrollTo(app.staticTexts["Photos and videos"], in: app, swipes: 12)
        XCTAssertTrue(videos.element(boundBy: 1).waitForExistence(timeout: 10), "Not two videos")
        XCTAssertTrue(photo.exists)
        for _ in 0..<6 where !app.buttons["Select"].isHittable { app.swipeUp() }
        sleep(3)                                                                 // the frames
        snapshot(app, "1-tiles")

        // One playing: the picture moves
        tapInTheOpen(videos.element(boundBy: 0), in: app)
        XCTAssertTrue(app.navigationBars["Video"].waitForExistence(timeout: 5))
        sleep(2)
        let early = app.screenshot().pngRepresentation
        snapshot(app, "2-playing")
        sleep(2)
        snapshot(app, "3-playing-later")
        XCTAssertNotEqual(early, app.screenshot().pngRepresentation, "The video isn't moving")
        XCTAssertFalse(app.staticTexts["This video couldn't be played"].exists)

        // A caption, then its place, both from the viewer
        app.buttons["Add caption"].tap()
        let field = app.alerts["Caption"].textFields.firstMatch
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.typeText("The drop")
        app.alerts["Caption"].buttons["Save"].tap()
        XCTAssertTrue(app.staticTexts["The drop"].waitForExistence(timeout: 10), "The caption isn't under the video")
        app.buttons["Place on the map"].firstMatch.tap()
        XCTAssertTrue(app.navigationBars["Place on the map"].waitForExistence(timeout: 10))
        sleep(2)
        app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
        snapshot(app, "4-place")
        app.navigationBars["Place on the map"].buttons["Save"].tap()
        XCTAssertTrue(app.buttons["Video: The drop"].firstMatch.waitForExistence(timeout: 10))

        // To the front of the photos, by dragging in Select
        for _ in 0..<6 where !app.buttons["Select"].isHittable { app.swipeUp() }
        app.buttons["Select"].tap()
        let dropped = app.buttons.matching(identifier: "video-tile").element(boundBy: 0)
        XCTAssertGreaterThan(dropped.frame.minX, photo.frame.minX)
        dropped.press(forDuration: 1, thenDragTo: photo, withVelocity: .slow, thenHoldForDuration: 1)
        sleep(2)
        snapshot(app, "5-moved")
        XCTAssertLessThan(dropped.frame.minX, photo.frame.minX, "The video didn't move to the front")
        app.buttons["Done"].firstMatch.tap()

        // The other one deleted, from its viewer
        app.buttons.matching(identifier: "video-tile").element(boundBy: 1).tap()
        XCTAssertTrue(app.navigationBars["Video"].waitForExistence(timeout: 5))
        app.buttons["Delete"].firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Delete this video?"].waitForExistence(timeout: 5))
        snapshot(app, "6-delete")
        app.buttons.matching(identifier: "Delete").allElementsBoundByIndex.last!.tap()
        XCTAssertTrue(app.navigationBars["Video"].waitForNonExistence(timeout: 10))
        let one = NSPredicate(format: "count == 1")
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: one, object: videos)], timeout: 10), .completed)

        // The pin on the activity's map opens it, to look at only
        for _ in 0..<12 where !app.maps.firstMatch.isHittable { app.swipeDown() }
        sleep(2)
        snapshot(app, "7-pin")
        app.buttons["Video: The drop"].firstMatch.tap()
        XCTAssertTrue(app.navigationBars["Video"].waitForExistence(timeout: 5), "The pin didn't open the video")
        XCTAssertFalse(app.buttons["Delete"].exists)
        sleep(2)
        snapshot(app, "8-from-the-pin")
    }
}
