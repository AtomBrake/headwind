import XCTest

/// The gallery, against a server at api 30 with photos and at least one video. It changes nothing there:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5311 TEST_RUNNER_HW_TOKEN=hw_... \
///         xcodebuild test -only-testing:HeadwindUITests/GalleryUITests -parallel-testing-enabled NO ...
///
/// Screenshots are kept in the .xcresult.
@MainActor
final class GalleryUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    private func openGallery() throws -> XCUIApplication {
        let (server, token) = try liveServer()
        let app = launchPaired(server: server, token: token)
        app.tabBars.buttons["Activities"].tap()
        let row = app.buttons["gallery-row"]
        XCTAssertTrue(row.waitForExistence(timeout: 15), "No Gallery in the list")
        snapshot(app, "1-row")
        row.tap()
        XCTAssertTrue(app.navigationBars["Gallery"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts["gallery-count"].waitForExistence(timeout: 15), "No photos")
        return app
    }

    func testAPhotoOpensLargeAndThenItsActivity() throws {
        let app = try openGallery()
        let photo = app.buttons["gallery-photo"].firstMatch
        XCTAssertTrue(photo.waitForExistence(timeout: 10))
        sleep(3)                                                                 // the pictures
        snapshot(app, "2-gallery")
        photo.tap()
        XCTAssertTrue(app.navigationBars["Photo"].waitForExistence(timeout: 5))
        sleep(2)
        snapshot(app, "3-photo")
        app.buttons["open-activity"].tap()
        XCTAssertTrue(app.navigationBars["Photo"].waitForNonExistence(timeout: 5))
        XCTAssertTrue(app.navigationBars.buttons["Gallery"].waitForExistence(timeout: 10), "The activity didn't open over the gallery")
        sleep(2)
        snapshot(app, "4-activity")
        app.navigationBars.buttons["Gallery"].tap()
        XCTAssertTrue(app.staticTexts["gallery-count"].waitForExistence(timeout: 10))
    }

    func testVideosOnlyAndOnePlays() throws {
        let app = try openGallery()
        app.navigationBars["Gallery"].buttons["Show"].tap()
        app.buttons["Videos only"].tap()
        XCTAssertTrue(app.buttons["gallery-photo"].firstMatch.waitForNonExistence(timeout: 10), "A photo is still there")
        let video = app.buttons["gallery-video"].firstMatch
        XCTAssertTrue(video.waitForExistence(timeout: 10), "The server needs a video")
        sleep(3)                                                                 // the frames
        snapshot(app, "5-videos")
        video.tap()
        XCTAssertTrue(app.navigationBars["Video"].waitForExistence(timeout: 5))
        sleep(2)
        snapshot(app, "6-playing")
        XCTAssertFalse(app.staticTexts["The app could not play this video"].exists)
    }
}
