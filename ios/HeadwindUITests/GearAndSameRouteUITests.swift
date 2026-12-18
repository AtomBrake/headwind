import XCTest

/// End-to-end: the kit picker on the Record screen starts on the server's default for the sport, and an activity's screen has the Commute
/// switch and the Same route card (api 8). Needs a running server with kit (a default for runs) and an activity on a route done before, and a
/// device token:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5099 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_RUN_KIT="Mizuno Inspire" \
///         TEST_RUNNER_HW_SAME_ROUTE_ACTIVITY="Morning commute" xcodebuild test -only-testing:HeadwindUITests/GearAndSameRouteUITests ...
///
/// Without them the test is skipped. Screenshots are kept in the .xcresult.
@MainActor
final class GearAndSameRouteUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testTheKitPickerStartsOnTheSportsDefault() throws {
        let (server, token) = try liveServer()
        guard let kit = ProcessInfo.processInfo.environment["HW_RUN_KIT"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_RUN_KIT to the name of the server's default kit for runs.")
        }
        addUIInterruptionMonitor(withDescription: "Location") { alert in
            let allow = alert.buttons["Allow While Using App"]
            guard allow.exists else { return false }
            allow.tap()
            return true
        }
        let app = launchPaired(server: server, token: token)
        app.tabBars.buttons["Record"].tap()
        app.tap()                                                        // lets the interruption monitor answer a location prompt

        choose(app, "sport-picker", "Run")
        let picker = app.buttons["kit-picker"]
        XCTAssertTrue(picker.waitForExistence(timeout: 5), "No kit picker for a run")
        XCTAssertTrue(picker.label.contains(kit), "The kit picker says \(picker.label), not \(kit)")
        XCTAssertFalse(app.buttons["bike-picker"].exists, "A bike on foot")
        snapshot(app, "1-run-kit")

        choose(app, "sport-picker", "Ride")
        XCTAssertTrue(waitUntil { !app.buttons["kit-picker"].exists }, "Kit on a ride")
        snapshot(app, "2-ride")
        choose(app, "sport-picker", "Run")                               // as it was, for the next run
    }

    func testAnActivityHasCommuteAndSameRoute() throws {
        let (server, token) = try liveServer()
        guard let activity = ProcessInfo.processInfo.environment["HW_SAME_ROUTE_ACTIVITY"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_SAME_ROUTE_ACTIVITY to the name of a commute on a route done before.")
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

        let commute = app.switches["commute-toggle"]
        XCTAssertTrue(commute.waitForExistence(timeout: 10), "No Commute switch")
        XCTAssertEqual(commute.value as? String, "1", "It isn't ticked as a commute")
        snapshot(app, "3-commute")
        commute.switches.firstMatch.tap()
        XCTAssertTrue(waitUntil { commute.value as? String == "0" }, "Commute didn't untick")
        commute.switches.firstMatch.tap()                                // back as it was
        XCTAssertTrue(waitUntil { commute.value as? String == "1" }, "Commute didn't tick again")

        let card = scrollTo(app.staticTexts["Same route"], in: app, swipes: 8)
        XCTAssertTrue(card.exists, "No Same route card")
        for _ in 0..<8 where !card.isHittable { app.swipeUp() }        // on screen, not only made: the card stands under its own heading
        app.swipeUp()
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label CONTAINS 'quickest of'")).firstMatch.exists)
        snapshot(app, "4-same-route")
    }

    private func choose(_ app: XCUIApplication, _ picker: String, _ option: String) {
        app.buttons[picker].tap()
        let item = app.buttons[option]
        XCTAssertTrue(item.waitForExistence(timeout: 5), "No \(option) in \(picker)")
        item.tap()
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
