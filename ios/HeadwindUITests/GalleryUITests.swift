import XCTest

/// The gallery, against a server at api 31 with photos and at least one video. It changes nothing there:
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

    /// A tap near the edge of a tile opens that tile's photo, also next to a wide photo, whose cut-off sides reach over it. Needs
    /// TEST_RUNNER_HW_GALLERY_CAPTIONS=1, and a server whose first six photos each have a caption of their own, some of them very wide.
    func testATapAtTheEdgeOfATileOpensItsOwnPhoto() throws {
        guard ProcessInfo.processInfo.environment["HW_GALLERY_CAPTIONS"] != nil else { throw XCTSkip("Set TEST_RUNNER_HW_GALLERY_CAPTIONS=1.") }
        let app = try openGallery()
        let photos = app.buttons.matching(identifier: "gallery-photo")
        XCTAssertTrue(photos.element(boundBy: 5).waitForExistence(timeout: 10))
        sleep(3)                                                                 // a picture takes taps only once it's there
        for n in 0..<6 {
            for edge in [0.05, 0.95] {
                let tile = photos.element(boundBy: n), caption = tile.label
                tile.coordinate(withNormalizedOffset: CGVector(dx: edge, dy: 0.4)).tap()
                XCTAssertTrue(app.navigationBars["Photo"].waitForExistence(timeout: 5))
                XCTAssertTrue(app.staticTexts[caption].waitForExistence(timeout: 2), "Tile \(n) opened another photo")
                app.navigationBars["Photo"].buttons["Done"].tap()
                XCTAssertTrue(app.navigationBars["Photo"].waitForNonExistence(timeout: 5))
            }
        }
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
