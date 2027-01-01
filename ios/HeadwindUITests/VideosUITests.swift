import XCTest

/// End-to-end, against a server at api 21 with a real video from a Strava export: the frames on the tiles, one playing, and one captioned, put on the
/// map, moved to the front and deleted. Needs the name of an activity with a track, a photo first and two videos of 10 s or longer after it, with no captions:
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

    /// Scrolls the page by its edge until this is clear of the bars: a swipe from the middle would move the map instead.
    private func bringIntoTheOpen(_ element: XCUIElement, in app: XCUIApplication) {
        let height = app.frame.height
        for _ in 0..<15 {
            let y = element.exists ? element.frame.midY : height
            if y > height * 0.2 && y < height * 0.8 { return }
            let from = app.coordinate(withNormalizedOffset: CGVector(dx: 0.01, dy: 0.5))
            from.press(forDuration: 0.05, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.01, dy: y >= height * 0.8 ? 0.2 : 0.8)))
        }
    }

    /// A video from the photo library goes up and gets its tile. HW_ADD_VIDEO_ACTIVITY names an activity with none, and the library's newest
    /// must be a video: `xcrun simctl addmedia booted ios/HeadwindTests/Fixtures/hevc-4k.mov`. The video is deleted again.
    func testAVideoIsAddedFromTheLibrary() throws {
        let (server, token) = try liveServer()
        guard let activity = ProcessInfo.processInfo.environment["HW_ADD_VIDEO_ACTIVITY"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_ADD_VIDEO_ACTIVITY to the name of an activity to add a video to.")
        }
        let app = launchPaired(server: server, token: token)
        open(activity, in: app)
        let add = app.buttons["Add photos or videos"]
        bringIntoTheOpen(add, in: app)
        add.tap()
        let newest = app.images.matching(NSPredicate(format: "label BEGINSWITH 'Video'")).firstMatch
        XCTAssertTrue(newest.waitForExistence(timeout: 20), "No video in the library")
        snapshot(app, "1-picker")
        newest.tap()
        app.navigationBars.buttons["Add"].firstMatch.tap()

        let tile = app.buttons.matching(identifier: "video-tile").firstMatch
        let going = app.descendants(matching: .any).matching(NSPredicate(format: "label BEGINSWITH 'Video waiting' OR label == 'Video uploading'")).firstMatch
        XCTAssertTrue(going.waitForExistence(timeout: 15) || tile.exists, "No tile while it uploads")
        snapshot(app, "2-uploading")
        XCTAssertTrue(tile.waitForExistence(timeout: 90), "The video didn't reach the server")
        XCTAssertTrue(going.waitForNonExistence(timeout: 5))
        bringIntoTheOpen(tile, in: app)
        sleep(3)
        snapshot(app, "3-uploaded")

        tile.tap()
        XCTAssertTrue(app.navigationBars["Video"].waitForExistence(timeout: 5))
        sleep(2)
        XCTAssertFalse(app.staticTexts["The app could not play this video"].exists)
        snapshot(app, "4-playing")
        app.buttons["Delete"].firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Delete this video?"].waitForExistence(timeout: 5))
        app.buttons.matching(identifier: "Delete").allElementsBoundByIndex.last!.tap()
        XCTAssertTrue(tile.waitForNonExistence(timeout: 10))
    }

    /// The page of the activity called this, from the Activities list.
    private func open(_ activity: String, in app: XCUIApplication) {
        app.tabBars.buttons["Activities"].tap()
        let search = app.searchFields.firstMatch
        if !search.waitForExistence(timeout: 3) { app.swipeDown() }
        search.tap()
        search.typeText(activity)
        let row = app.buttons.containing(NSPredicate(format: "label CONTAINS %@", activity)).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10), "No activity called \(activity)")
        row.tap()
    }

    func testAVideoPlaysAndIsCaptionedPlacedMovedAndDeleted() throws {
        let (server, token) = try liveServer()
        guard let activity = ProcessInfo.processInfo.environment["HW_VIDEO_ACTIVITY"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_VIDEO_ACTIVITY to the name of an activity to try it on.")
        }
        let app = launchPaired(server: server, token: token)
        open(activity, in: app)

        // The tiles, each video with a frame and a ▶
        let videos = app.buttons.matching(identifier: "video-tile"), photo = app.buttons["photo-tile"].firstMatch
        XCTAssertTrue(app.staticTexts["Photos and videos"].waitForExistence(timeout: 15), "No card of photos and videos")
        bringIntoTheOpen(app.buttons["Select"], in: app)                         // the grid makes its tiles as they come into view
        XCTAssertTrue(videos.element(boundBy: 1).waitForExistence(timeout: 10), "Not two videos")
        XCTAssertTrue(photo.exists)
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
        XCTAssertFalse(app.staticTexts["The app could not play this video"].exists)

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
        bringIntoTheOpen(app.buttons["Select"], in: app)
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
        bringIntoTheOpen(app.maps.firstMatch, in: app)
        sleep(2)
        snapshot(app, "7-pin")
        app.buttons.matching(NSPredicate(format: "label == %@ AND identifier != %@", "Video: The drop", "video-tile")).firstMatch.tap()
        XCTAssertTrue(app.navigationBars["Video"].waitForExistence(timeout: 5), "The pin didn't open the video")
        XCTAssertFalse(app.buttons["Delete"].exists)
        sleep(2)
        snapshot(app, "8-from-the-pin")
    }
}
