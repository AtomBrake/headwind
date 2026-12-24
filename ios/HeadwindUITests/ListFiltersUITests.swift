import XCTest

/// End-to-end: the Activities list's Gear and Done with menus, together with the sport filter, and a friend's list, which has Done with but no
/// Gear. Needs a running server with a bike that has rides, a friend with activities done together with yours, and a device token:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5281 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_FILTER_BIKE="Test Levo" \
///         TEST_RUNNER_HW_WITH_FRIEND="Sam" xcodebuild test -only-testing:HeadwindUITests/ListFiltersUITests ...
///
/// Without them the test is skipped. Screenshots are kept in the .xcresult.
@MainActor
final class ListFiltersUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testGearAndDoneWithFilterTheList() throws {
        let (server, token) = try liveServer()
        let env = ProcessInfo.processInfo.environment
        guard let bike = env["HW_FILTER_BIKE"], let friend = env["HW_WITH_FRIEND"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_FILTER_BIKE and TEST_RUNNER_HW_WITH_FRIEND: a bike with rides, and a friend some were done with.")
        }
        let app = launchPaired(server: server, token: token)
        app.tabBars.buttons["Activities"].tap()
        XCTAssertTrue(app.navigationBars.buttons["Gear"].waitForExistence(timeout: 10), "No Gear menu")
        XCTAssertTrue(app.navigationBars.buttons["Done with"].exists, "No Done with menu")
        snapshot(app, "1-toolbar")

        pick("Done with", friend, in: app)
        let without = app.staticTexts.matching(NSPredicate(format: "label CONTAINS ' · ' AND NOT (label CONTAINS 'with ')"))
        XCTAssertTrue(waitUntil { without.count == 0 && app.staticTexts.matching(NSPredicate(format: "label CONTAINS 'with '")).count > 0 },
                      "Activities done alone are still listed")
        snapshot(app, "2-with-\(friend)")

        app.navigationBars.buttons["Gear"].tap()
        XCTAssertTrue(app.buttons[bike].waitForExistence(timeout: 5), "\(bike) isn't in the Gear menu")
        snapshot(app, "3-gear-menu")
        app.buttons[bike].tap()
        XCTAssertTrue(waitUntil { !app.buttons[bike].exists })
        snapshot(app, "4-with-and-gear")

        // The sport filter on top: nothing on a bike is a swim, and the menus stay to undo it
        pick("Sport", "Swims", in: app)
        XCTAssertTrue(app.staticTexts["Nothing found"].waitForExistence(timeout: 10), "Swims on a bike?")
        XCTAssertTrue(app.staticTexts["Nothing found"].isHittable, "Nothing found is out of sight (below the to-check row?)")
        snapshot(app, "4b-nothing-found")
        XCTAssertTrue(app.navigationBars.buttons["Gear"].exists && app.navigationBars.buttons["Done with"].exists, "The menus went with the list")
        pick("Sport", "Every sport", in: app)
        XCTAssertTrue(waitUntil { !app.staticTexts["Nothing found"].exists })

        // A friend's list: no Gear, and you among those it was done with
        pick("Whose", friend, in: app)
        XCTAssertTrue(waitUntil { !app.navigationBars.buttons["Gear"].exists }, "Gear is offered on a friend's list")
        XCTAssertTrue(app.navigationBars.buttons["Done with"].exists, "No Done with on a friend's list")
        app.navigationBars.buttons["Done with"].tap()
        XCTAssertTrue(app.buttons["No one"].waitForExistence(timeout: 5))
        snapshot(app, "5-friends-done-with")
        app.buttons["No one"].tap()
        pick("Whose", "Me", in: app)
        XCTAssertTrue(app.navigationBars.buttons["Gear"].waitForExistence(timeout: 10), "Gear didn't come back with your own list")
        snapshot(app, "6-mine-again")
    }

    /// Opens a toolbar menu and picks the entry whose label starts with name.
    private func pick(_ menu: String, _ name: String, in app: XCUIApplication) {
        app.navigationBars.buttons[menu].tap()
        let entry = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", name)).firstMatch
        XCTAssertTrue(entry.waitForExistence(timeout: 5), "\(name) isn't in the \(menu) menu")
        entry.tap()
    }

    private func waitUntil(timeout: TimeInterval = 10, _ condition: () -> Bool) -> Bool {
        let end = Date().addingTimeInterval(timeout)
        while Date() < end {
            if condition() { return true }
            RunLoop.current.run(until: Date().addingTimeInterval(0.25))
        }
        return condition()
    }
}
