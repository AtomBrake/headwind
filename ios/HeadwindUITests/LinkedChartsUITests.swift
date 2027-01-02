import XCTest

/// End-to-end: a finger on a chart of an activity shows that point on all its charts and on the map, and the page still scrolls. The same on the
/// comparison with a friend. Needs a running server with api 42, a device token, and the names of an activity with a track and a minimum of two
/// charts, and of one done with a friend:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5161 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_SEGMENT_ACTIVITY="Morning ride" \
///         TEST_RUNNER_HW_WITH_ACTIVITY="Saved by Sam" xcodebuild test -only-testing:HeadwindUITests/LinkedChartsUITests ...
///
/// Without them the tests are skipped. Screenshots are kept in the .xcresult.
@MainActor
final class LinkedChartsUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testAPointShowsOnAllChartsAndOnTheMap() throws {
        let app = try openActivity("HW_SEGMENT_ACTIVITY")
        let readings = app.descendants(matching: .any).matching(identifier: "chart-reading")
        bringIntoView(readings.element(boundBy: 0), in: app)
        XCTAssertGreaterThan(readings.count, 1, "The activity needs a minimum of two charts")
        drag(try chart(below: readings.element(boundBy: 0), in: app), to: 0.6)
        let shown = (0..<readings.count).map { readings.element(boundBy: $0).label }
        XCTAssertTrue(shown.allSatisfy { $0.contains("at ") || $0 == "–" }, "A chart does not show the point: \(shown)")        // –: no reading there
        XCTAssertGreaterThan(shown.filter { $0.contains("at ") }.count, 1, "The point is not on two charts: \(shown)")
        snapshot(app, "1-charts")
        drag(try chart(below: readings.element(boundBy: 0), in: app), to: 0.6, slowly: true)
        XCTAssertEqual(readings.element(boundBy: 0).label, shown[0], "A quick drag left the point behind the finger")
        let before = readings.element(boundBy: 0).label
        bringIntoView(readings.element(boundBy: 1), in: app)
        drag(try chart(below: readings.element(boundBy: 1), in: app), to: 0.25)
        XCTAssertNotEqual(readings.element(boundBy: 0).label, before, "The first chart did not follow the second")
        snapshot(app, "2-from-the-second-chart")

        let y = readings.element(boundBy: 0).frame.midY
        app.swipeUp()                                           // starts on a chart or near one
        XCTAssertNotEqual(readings.element(boundBy: 0).frame.midY, y, "The page did not scroll")
        backToTheMap(in: app)
        snapshot(app, "3-map")
    }

    func testTheComparisonShowsTheSameMoment() throws {
        let app = try openActivity("HW_WITH_ACTIVITY")
        let compare = app.buttons.containing(NSPredicate(format: "label BEGINSWITH 'Compare'")).firstMatch
        XCTAssertTrue(compare.waitForExistence(timeout: 10), "No Compare under who it was done with")
        tapInTheOpen(compare, in: app)
        let chart = app.descendants(matching: .any)["together-chart"].firstMatch
        XCTAssertTrue(chart.waitForExistence(timeout: 15), "The comparison did not open")
        bringIntoView(chart, in: app)
        drag(chart, to: 0.5)
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH 'at '")).firstMatch.exists, "The charts do not show the moment")
        snapshot(app, "4-comparison-charts")
        backToTheMap(in: app)
        snapshot(app, "5-comparison-map")
    }

    /// Scroll up to the point on the map. At the edge of the screen, because a swipe on the map moves the map.
    private func backToTheMap(in app: XCUIApplication) {
        let point = app.descendants(matching: .any)["chart-point"].firstMatch
        for _ in 0..<12 where !(point.exists && point.frame.minY > app.frame.height * 0.12) {
            app.coordinate(withNormalizedOffset: CGVector(dx: 0.03, dy: 0.3))
                .press(forDuration: 0.05, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.03, dy: 0.8)))
        }
        XCTAssertTrue(point.exists && app.frame.contains(point.frame), "No point on the map")
    }

    /// The chart of a reading. Swift Charts gives two elements with the identifier for each chart, so a chart has no fixed index.
    private func chart(below reading: XCUIElement, in app: XCUIApplication) throws -> XCUIElement {
        let y = reading.frame.minY
        let charts = app.descendants(matching: .any).matching(identifier: "activity-chart").allElementsBoundByIndex
        return try XCTUnwrap(charts.first { $0.frame.minY > y }, "No chart below the reading")
    }

    private func drag(_ chart: XCUIElement, to x: CGFloat, slowly: Bool = false) {
        chart.coordinate(withNormalizedOffset: CGVector(dx: 0.4, dy: 0.5))
            .press(forDuration: 0.3, thenDragTo: chart.coordinate(withNormalizedOffset: CGVector(dx: x, dy: 0.5)), withVelocity: slowly ? 60 : .default,
                   thenHoldForDuration: slowly ? 0.5 : 0)
    }

    private func openActivity(_ variable: String) throws -> XCUIApplication {
        let (server, token) = try liveServer()
        guard let activity = ProcessInfo.processInfo.environment[variable] else { throw XCTSkip("Set TEST_RUNNER_\(variable) to the name of an activity.") }
        let app = launchPaired(server: server, token: token)
        app.tabBars.buttons["Activities"].tap()
        let search = app.searchFields.firstMatch
        if !search.waitForExistence(timeout: 3) { app.swipeDown() }
        search.tap()
        search.typeText(activity)
        let row = app.buttons.containing(NSPredicate(format: "label CONTAINS %@", activity)).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10), "No activity called \(activity)")
        row.tap()
        XCTAssertTrue(app.buttons["More"].waitForExistence(timeout: 10), "The activity did not open")
        return app
    }
}
