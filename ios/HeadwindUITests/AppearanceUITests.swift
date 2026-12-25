import XCTest

/// End-to-end: Settings → Appearance changes the app, and stays after a restart. It takes a screenshot of each tab in light and dark mode. Needs a
/// server, as PairAndBrowseUITests does.
@MainActor
final class AppearanceUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testLightAndDark() throws {
        let (server, token) = try liveServer()
        let app = launchPaired(server: server, token: token)
        for style in ["Light", "Dark"] {
            choose(style, in: app)
            XCTAssertEqual(isLight(app), style == "Light", "The app did not change to \(style)")
            snapshot(app, "\(style)-settings")
            for tab in ["Today", "Record", "Activities", "Overview"] {
                if tab == "Overview" { openOverview(app) } else { app.tabBars.buttons[tab].tap() }
                sleep(2)
                snapshot(app, "\(style)-\(tab)")
                if tab == "Today" || tab == "Overview" {
                    app.swipeUp()
                    snapshot(app, "\(style)-\(tab)-2")
                }
            }
        }
        app.terminate()
        app.launch()
        XCTAssertTrue(app.tabBars.buttons["Settings"].waitForExistence(timeout: 10))
        app.tabBars.buttons["Settings"].tap()
        XCTAssertFalse(isLight(app), "Dark did not stay after a restart")
        choose("Auto", in: app)
    }

    private func choose(_ style: String, in app: XCUIApplication) {
        app.tabBars.buttons["Settings"].tap()
        let picker = scrollTo(app.segmentedControls["settings-appearance"], in: app)
        XCTAssertTrue(picker.exists, "No Appearance in Settings")
        picker.buttons[style].tap()
        sleep(1)
    }

    /// Whether the edge of the screen, where there is only background, is light.
    private func isLight(_ app: XCUIApplication) -> Bool {
        let image = app.screenshot().image.cgImage!
        var pixel = [UInt8](repeating: 0, count: 4)
        let context = CGContext(data: &pixel, width: 1, height: 1, bitsPerComponent: 8, bytesPerRow: 4, space: CGColorSpaceCreateDeviceRGB(),
                                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        context.draw(image, in: CGRect(x: -4, y: -image.height / 2, width: image.width, height: image.height))
        return pixel[0] > 128
    }
}
