import XCTest

/// The list of segments (GET /api/v1/segments, api 43), from the Activities list, and the screen of a segment that has no efforts. It changes
/// nothing on the server. The server needs segments of rides and of activities on foot, and one on foot with no efforts that activities go along
/// from the finish to the start, with the segment that the web makes in the other direction, which has efforts (TEST_RUNNER_HW_EMPTY_SEGMENT: its name):
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5001 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_EMPTY_SEGMENT="Mill Lane up" \
///         xcodebuild test -only-testing:HeadwindUITests/SegmentListUITests ...
///
/// Screenshots are kept in the .xcresult.
@MainActor
final class SegmentListUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testAnEmptySegmentInTheListSaysWhy() throws {
        let (server, token) = try liveServer()
        guard let name = ProcessInfo.processInfo.environment["HW_EMPTY_SEGMENT"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_EMPTY_SEGMENT to the name of a segment with no efforts.")
        }
        let app = launchPaired(server: server, token: token)
        app.tabBars.buttons["Activities"].tap()
        let way = app.buttons["segments-row"]
        XCTAssertTrue(way.waitForExistence(timeout: 15), "No Segments in the list, or the server is older than api 43")
        snapshot(app, "1-row")
        way.tap()
        let bar = app.navigationBars["Segments"]                     // the bar of Activities, behind it, has a Sport button too
        XCTAssertTrue(bar.waitForExistence(timeout: 10))
        let rows = app.buttons.matching(identifier: "segment-list-row")
        XCTAssertTrue(rows.firstMatch.waitForExistence(timeout: 15), "No segments")
        snapshot(app, "2-rides")

        bar.buttons["Sport"].tap()
        app.buttons.matching(NSPredicate(format: "label CONTAINS 'On foot'")).firstMatch.tap()
        let empty = rows.containing(NSPredicate(format: "label CONTAINS %@", name)).firstMatch
        XCTAssertTrue(empty.waitForExistence(timeout: 10), "No segment called \(name)")
        bar.buttons["Sort by"].tap()
        app.buttons["Fewest efforts"].tap()
        XCTAssertTrue(rows.firstMatch.waitForExistence(timeout: 5))
        XCTAssertTrue(rows.firstMatch.label.contains("0 efforts"), "The first one has efforts: \(rows.firstMatch.label)")
        snapshot(app, "3-on-foot-fewest-efforts")

        tapInTheOpen(empty, in: app)
        let other = app.buttons["segment-reverse"]
        XCTAssertTrue(scrollTo(other, in: app, swipes: 5).exists, "No link to the segment in the other direction")
        XCTAssertTrue(app.staticTexts["No efforts yet."].exists)
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label CONTAINS 'from the finish to the start'")).firstMatch.exists, "No reason")
        app.swipeUp()
        snapshot(app, "4-why")
        tapInTheOpen(other, in: app)
        XCTAssertTrue(scrollTo(app.buttons["effort-row"].firstMatch, in: app, swipes: 5).exists, "The segment in the other direction didn't open")
        snapshot(app, "5-other-direction")
        app.navigationBars[name + " (other direction)"].buttons.firstMatch.tap()
        XCTAssertTrue(other.waitForExistence(timeout: 5), "Back didn't return to the empty segment")
        app.navigationBars[name].buttons.firstMatch.tap()
        XCTAssertTrue(rows.firstMatch.waitForExistence(timeout: 5), "Back didn't return to the list")

        let search = app.searchFields["Part of a name"]
        if !search.waitForExistence(timeout: 3) { app.swipeDown() }
        search.tap()
        search.typeText("no such segment")
        XCTAssertTrue(app.staticTexts["Nothing found"].waitForExistence(timeout: 5))
    }
}
