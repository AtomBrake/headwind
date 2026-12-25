import XCTest

/// End-to-end, against a server at api 25 with an AI provider (a stand-in is enough): the AI coach writes the analysis of an activity and writes it
/// again, and an activity is cropped with its ends dragged on the chart and on the map, then put back with Undo. Needs the name of one of your own
/// activities with a GPS track:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5531 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_CROP_ACTIVITY="Crop test" \
///         xcodebuild test -only-testing:HeadwindUITests/CropAndAnalysisUITests -parallel-testing-enabled NO ...
///
/// Without it the tests are skipped. The crop is undone, so the activity ends as it began. Screenshots are kept in the .xcresult.
@MainActor
final class CropAndAnalysisUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    private func open() throws -> XCUIApplication {
        let (server, token) = try liveServer()
        guard let activity = ProcessInfo.processInfo.environment["HW_CROP_ACTIVITY"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_CROP_ACTIVITY to the name of an activity with a track.")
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
        XCTAssertTrue(app.switches["commute-toggle"].waitForExistence(timeout: 15), "The activity did not load")
        return app
    }

    func testTheCoachWritesTheAnalysisAndWritesItAgain() throws {
        let app = try open()
        let write = app.buttons["ai-write"], text = app.staticTexts["ai-analysis"]
        var before = text.exists ? text.label : ""
        for i in 1...2 {
            tapInTheOpen(write, in: app)
            XCTAssertTrue(app.descendants(matching: .any)["ai-writing"].waitForExistence(timeout: 5), "It does not say that it writes")
            XCTAssertTrue(write.waitForExistence(timeout: 30), "It did not finish")
            XCTAssertTrue(text.exists && text.label != before, "No new text")
            XCTAssertEqual(write.label, "Regenerate")
            before = text.label
            snapshot(app, "analysis-\(i)")
        }
    }

    func testTheEndsAreDraggedThenCroppedThenUndone() throws {
        let app = try open()
        let distance = app.descendants(matching: .any)["stat-Distance"].firstMatch.label
        app.buttons["More"].tap()
        app.buttons["Crop the start or end"].tap()
        let go = app.buttons["crop-go"], start = app.staticTexts["crop-start-at"], end = app.staticTexts["crop-end-at"], keeps = app.staticTexts["crop-keeps"]
        XCTAssertTrue(keeps.waitForExistence(timeout: 15), "The Crop screen did not load")
        XCTAssertFalse(go.isEnabled, "Crop can be tapped with nothing to cut off")
        XCTAssertTrue(keeps.label.hasPrefix("Nothing to cut off yet"))
        snapshot(app, "crop-1-open")

        // The chart: the start to the right, the end to the left
        let chart = { (which: String) in app.descendants(matching: .any)["crop-chart-\(which)"].firstMatch }
        let map = { (which: String) in app.descendants(matching: .any)["crop-map-\(which)"].firstMatch }
        let first = start.label, last = end.label
        drag(chart("start"), by: CGVector(dx: 60, dy: 0))
        XCTAssertNotEqual(start.label, first, "The start did not move on the chart")
        XCTAssertEqual(end.label, last)
        drag(chart("end"), by: CGVector(dx: -60, dy: 0))
        XCTAssertNotEqual(end.label, last, "The end did not move on the chart")
        XCTAssertTrue(keeps.label.contains("the first") && keeps.label.contains("and the last"), keeps.label)
        snapshot(app, "crop-2-chart")

        // The map: to where the start was, so that it certainly moves along the track
        let before = start.label
        for by in [CGVector(dx: 30, dy: 0), CGVector(dx: -60, dy: 0), CGVector(dx: 0, dy: 40), CGVector(dx: 0, dy: -80)] where start.label == before {
            drag(map("start"), by: by)
        }
        XCTAssertNotEqual(start.label, before, "The start did not move on the map")
        snapshot(app, "crop-3-map")

        let nudged = end.label
        tapInTheOpen(app.buttons["crop-end-1"], in: app)
        XCTAssertNotEqual(end.label, nudged, "The button did not move the end")
        snapshot(app, "crop-4-ends")

        go.tap()
        XCTAssertTrue(keeps.waitForNonExistence(timeout: 60), "The Crop screen did not close")
        let undo = app.buttons["change-undo-crop"]
        tapInTheOpen(undo, in: app)                                     // it is there only once the cropped activity has loaded
        snapshot(app, "crop-5-undone")
        XCTAssertTrue(undo.waitForNonExistence(timeout: 30), "The crop cannot be undone")
        let stat = app.descendants(matching: .any)["stat-Distance"].firstMatch
        XCTAssertTrue(stat.waitForExistence(timeout: 10))
        XCTAssertEqual(stat.label, distance, "The full recording is not back")
    }

    private func drag(_ element: XCUIElement, by: CGVector) {
        XCTAssertTrue(element.waitForExistence(timeout: 5), "\(element) is not there")
        let from = element.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5))
        from.press(forDuration: 0.1, thenDragTo: from.withOffset(by), withVelocity: .slow, thenHoldForDuration: 0.1)
    }
}
