import XCTest

/// End-to-end: Headwind's widgets on the Home Screen, added from the widget gallery. Needs a running server and a token (UITestSupport), and
/// TEST_RUNNER_HW_WIDGETS set to the stage: `add` (pairs, and puts both widgets on the Home Screen), then `offline` with the server stopped, then
/// `unpaired`. Each leaves a screenshot in the .xcresult.
@MainActor
final class WidgetsUITests: XCTestCase {
    private let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")

    override func setUp() {
        continueAfterFailure = false
    }

    private func stage(_ name: String) throws {
        guard ProcessInfo.processInfo.environment["HW_WIDGETS"] == name else { throw XCTSkip("Set TEST_RUNNER_HW_WIDGETS=\(name).") }
    }

    /// How many texts on the Home Screen's two pages contain this. iOS puts each widget where it likes, and only the page showing has its
    /// widgets' texts; it's left showing the last page with one. Asks again for a while, as the widgets take a moment to draw.
    private func count(_ text: String, wanted: Int, picture: String? = nil) -> Int {
        let texts = springboard.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", text)), width = springboard.frame.width
        var found = 0
        for _ in 0..<8 {
            found = 0
            XCUIDevice.shared.press(.home)
            sleep(1)
            XCUIDevice.shared.press(.home)          // back to the first page
            sleep(2)
            for page in 1...2 {
                if page == 2 {
                    springboard.swipeLeft()
                    sleep(2)
                }
                found += texts.allElementsBoundByIndex.filter { (0..<width).contains($0.frame.midX) }.count
                if let picture { snapshot(springboard, "\(picture)-page-\(page)") }
                if found >= wanted { return found }
            }
        }
        tree(text)
        return found
    }

    private func tree(_ why: String) { print("SPRINGBOARD TREE (\(why))\n\(springboard.debugDescription)") }

    func testAddBothWidgets() throws {
        try stage("add")
        let (server, token) = try liveServer()
        _ = launchPaired(server: server, token: token)
        for name in ["Calories and water", "Week's totals"] { try add(name) }
        XCTAssertEqual(count("kcal left", wanted: 1, picture: "w1-food"), 1)
        XCTAssertEqual(count("Past 7 days", wanted: 1, picture: "w1-week"), 1)
        springboard.staticTexts["Past 7 days"].tap()
        let app = XCUIApplication()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10))
        XCTAssertTrue(app.navigationBars["Overview"].waitForExistence(timeout: 10), "The week's widget should open Overview")
    }

    func testOfflineTheyKeepTheLastFiguresWithTheirTime() throws {
        try stage("offline")
        XCUIApplication().launch()          // opening the app has them look again
        sleep(3)
        XCTAssertEqual(count("as of", wanted: 2, picture: "w2-offline"), 2)
    }

    func testUnpairedTheySaySo() throws {
        try stage("unpaired")
        let app = XCUIApplication()
        app.launch()
        app.tabBars.buttons["Settings"].tap()
        scrollTo(app.buttons["Unpair this phone"], in: app).tap()
        app.buttons["Unpair"].firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Pair with your Headwind"].waitForExistence(timeout: 5))
        XCTAssertEqual(count("Not paired", wanted: 2, picture: "w3-unpaired"), 2)
    }

    private func add(_ name: String) throws {
        XCUIDevice.shared.press(.home)
        sleep(1)
        springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.72)).press(forDuration: 2.5)
        let edit = springboard.buttons["Edit"]
        if !edit.waitForExistence(timeout: 5) { tree("no Edit") }
        edit.tap()
        let addWidget = springboard.buttons["Add Widget"]
        if !addWidget.waitForExistence(timeout: 5) { tree("no Add Widget") }
        addWidget.tap()
        let search = springboard.searchFields.firstMatch
        if !search.waitForExistence(timeout: 10) { tree("no search") }
        search.tap()
        search.typeText("Headwind")
        let result = springboard.cells.matching(NSPredicate(format: "label CONTAINS 'Headwind'")).firstMatch
        if !result.waitForExistence(timeout: 10) { tree("no result") }
        result.tap()
        let title = springboard.staticTexts[name]
        for _ in 0..<10 where !(title.waitForExistence(timeout: 2) && title.isHittable) { springboard.swipeLeft() }
        snapshot(springboard, "g-\(name)")
        let confirm = springboard.buttons.matching(NSPredicate(format: "label CONTAINS 'Add Widget'")).firstMatch
        if !confirm.waitForExistence(timeout: 5) { tree("no confirm") }
        confirm.tap()
        sleep(1)
        let done = springboard.buttons["Done"]
        if done.waitForExistence(timeout: 5) { done.tap() }
    }
}
