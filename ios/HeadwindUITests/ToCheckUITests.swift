import XCTest

/// End-to-end, against a server at api 17 with real activities to check: the To check list and its kinds, a spike picked out on the map and the
/// charts, an uplift day counted with a lift unticked and undone from Changes, and the date set on an activity whose clock was wrong. Each
/// test takes the name of an activity, and is skipped without it:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5311 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_SPIKE_ACTIVITY="Did someone say hills?" \
///         TEST_RUNNER_HW_UPLIFT_ACTIVITY=BPW TEST_RUNNER_HW_DATE_ACTIVITY="..." \
///         xcodebuild test -only-testing:HeadwindUITests/ToCheckUITests -parallel-testing-enabled NO ...
///
/// The date one changes the activity's start for good. Screenshots are kept in the .xcresult.
@MainActor
final class ToCheckUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    private func open(_ variable: String) throws -> XCUIApplication {
        let (server, token) = try liveServer()
        guard let activity = ProcessInfo.processInfo.environment[variable] else {
            throw XCTSkip("Set TEST_RUNNER_\(variable) to the name of an activity to try it on.")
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
        return app
    }

    func testTheListByKindAndAnActivityFromIt() throws {
        let (server, token) = try liveServer()
        let app = launchPaired(server: server, token: token)
        app.tabBars.buttons["Activities"].tap()
        let row = app.buttons["to-check"]
        XCTAssertTrue(row.waitForExistence(timeout: 15), "Nothing to check in the list")
        snapshot(app, "list-1-row")
        row.tap()
        XCTAssertTrue(app.buttons["to-check-row"].firstMatch.waitForExistence(timeout: 15), "No activities in To check")
        snapshot(app, "list-2-to-check")
        app.buttons["to-check-kind-looks_wrong"].tap()
        let one = app.buttons["to-check-row"].firstMatch
        XCTAssertTrue(one.waitForExistence(timeout: 15))
        XCTAssertFalse(app.buttons["to-check-kind-climb"].exists, "The kinds are offered again inside one")
        snapshot(app, "list-3-one-kind")
        one.tap()
        XCTAssertTrue(app.descendants(matching: .any)["finding-looks_wrong"].waitForExistence(timeout: 15), "The activity doesn't ask")
        snapshot(app, "list-4-activity")
    }

    func testTheNoticeOpensItsKind() throws {
        let (server, token) = try liveServer()
        let app = launchPaired(server: server, token: token)
        let card = app.buttons["notices-card"]
        XCTAssertTrue(card.waitForExistence(timeout: 15), "No notices card on Today")
        card.tap()
        tapInTheOpen(app.buttons["notice-open-check:uplift"], in: app)
        XCTAssertTrue(app.navigationBars["To check"].waitForExistence(timeout: 15), "The notice didn't open To check")
        XCTAssertTrue(app.buttons["to-check-row"].firstMatch.waitForExistence(timeout: 15))
        XCTAssertFalse(app.buttons["to-check-kind-climb"].exists, "It opened every kind")
        snapshot(app, "notice-to-check")
        app.navigationBars.buttons.firstMatch.tap()
        XCTAssertTrue(app.navigationBars["Notices"].waitForExistence(timeout: 5))
    }

    func testASpikeOnTheMapAndTheCharts() throws {
        let app = try open("HW_SPIKE_ACTIVITY")
        let show = app.buttons["finding-show-0"]
        XCTAssertTrue(show.waitForExistence(timeout: 15), "Nothing to show on the map")
        snapshot(app, "spike-1-card")
        show.tap()
        let clear = app.buttons["picked-clear"]
        XCTAssertTrue(clear.waitForExistence(timeout: 5), "Nothing picked out")
        sleep(3)                                                                 // the map's tiles
        snapshot(app, "spike-2-map")
        app.swipeUp()
        snapshot(app, "spike-3-charts")
        app.swipeDown()
        clear.tap()
        XCTAssertFalse(clear.waitForExistence(timeout: 2))
    }

    func testAnUpliftDayWithALiftUntickedThenUndone() throws {
        let app = try open("HW_UPLIFT_ACTIVITY")
        let pick = app.buttons["Select the lifts yourself"]
        XCTAssertTrue(pick.waitForExistence(timeout: 15), "No lifts to pick")
        pick.tap()
        let first = app.switches["finding-lift-0"]
        XCTAssertTrue(first.waitForExistence(timeout: 5))
        XCTAssertEqual(first.value as? String, "1", "The lifts found aren't ticked")
        snapshot(app, "uplift-1-lifts")
        first.switches.firstMatch.exists ? first.switches.firstMatch.tap() : first.tap()
        XCTAssertEqual(first.value as? String, "0")
        app.buttons["finding-lift-map-1"].tap()
        XCTAssertTrue(app.buttons["picked-clear"].waitForExistence(timeout: 5))
        sleep(3)
        snapshot(app, "uplift-2-map")
        tapInTheOpen(app.buttons["finding-answer-uplift"], in: app)
        XCTAssertTrue(app.buttons["finding-answer-uplift"].waitForNonExistence(timeout: 15), "The answer wasn't taken")
        let undo = scrollTo(app.buttons["change-undo-uplift"], in: app, swipes: 12)
        XCTAssertTrue(undo.waitForExistence(timeout: 10), "The uplift day isn't in Changes")
        snapshot(app, "uplift-3-changes")
        tapInTheOpen(undo, in: app)
        for _ in 0..<10 where !app.staticTexts["This looks like an uplift day"].exists { app.swipeDown() }
        XCTAssertTrue(app.staticTexts["This looks like an uplift day"].waitForExistence(timeout: 10), "It isn't asked again")
    }

    func testSetTheDate() throws {
        let app = try open("HW_DATE_ACTIVITY")
        let set = app.buttons["finding-answer-set_start"]
        XCTAssertTrue(set.waitForExistence(timeout: 15), "No Set the date")
        snapshot(app, "date-1-card")
        set.tap()
        let save = app.buttons["Save"]
        XCTAssertTrue(save.waitForExistence(timeout: 5))
        XCTAssertFalse(save.isEnabled, "Save before a date is chosen")
        app.datePickers.buttons["Previous Month"].firstMatch.tap()
        let day = app.datePickers.buttons.containing(NSPredicate(format: "label CONTAINS '15'")).firstMatch
        XCTAssertTrue(day.waitForExistence(timeout: 5))
        day.tap()
        snapshot(app, "date-2-sheet")
        XCTAssertTrue(save.isEnabled)
        save.tap()
        let changed = scrollTo(app.buttons["change-undo-looks_wrong"], in: app, swipes: 12)
        XCTAssertTrue(changed.waitForExistence(timeout: 10), "The date isn't in Changes")
        XCTAssertFalse(app.buttons["finding-answer-set_start"].exists, "Still asked")
        snapshot(app, "date-3-changes")
    }
}
