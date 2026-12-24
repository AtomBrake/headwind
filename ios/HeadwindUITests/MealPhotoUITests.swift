import XCTest

/// End-to-end: a meal from photos or a description, from the Today tab. Needs a test server (it writes to the diary) with Nutrition on, a device
/// token, and a fake AI behind it that answers with fish and chips, a beer, water and a juice for a photo, and squash for a description:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5481 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_MEAL=ai \
///         xcodebuild test -only-testing:HeadwindUITests/MealPhotoUITests ...
///
/// HW_MEAL picks the tests by the server's state: "ai", then "down" (stopped; the phone is still paired), "up" (back, with the AI), "noai" (no
/// provider set up). The photos come from the simulator's library: it has no camera, and no dictation.
@MainActor
final class MealPhotoUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    private func need(_ state: String) throws {
        guard ProcessInfo.processInfo.environment["HW_MEAL"] == state else { throw XCTSkip("Set TEST_RUNNER_HW_MEAL=\(state) with a server in that state.") }
    }

    private func open(_ app: XCUIApplication, meal: String) {
        scrollTo(app.buttons["add-to-\(meal)"], in: app).tap()
        let way = app.buttons["add-food-photo"]
        XCTAssertTrue(way.waitForExistence(timeout: 10))
        way.tap()
        XCTAssertTrue(app.navigationBars["What did you have?"].waitForExistence(timeout: 10))
    }

    private func pick(_ count: Int, in app: XCUIApplication) {
        app.buttons["meal-library"].tap()
        let photos = app.images.matching(identifier: "PXGGridLayout-Info")
        XCTAssertTrue(photos.firstMatch.waitForExistence(timeout: 30), "The photo picker didn't open")
        for n in 0..<count { photos.element(boundBy: n).tap() }
        app.buttons["Add"].firstMatch.tap()
        let last = app.descendants(matching: .any).matching(identifier: "meal-photo").element(boundBy: count - 1)
        XCTAssertTrue(last.waitForExistence(timeout: 30), "\(count) photos weren't added")
    }

    private func write(_ text: String, in app: XCUIApplication) {
        let note = app.descendants(matching: .any)["meal-note"].firstMatch
        note.tap()
        note.typeText(text)
        app.buttons["Done"].firstMatch.tap()
    }

    private func entry(_ text: String, in app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", text)).firstMatch
    }

    private func typeOver(_ field: XCUIElement, with text: String, in app: XCUIApplication) {
        field.tap()
        field.typeText(text)
        XCTAssertEqual(field.value as? String, text)
        app.buttons["Done"].firstMatch.tap()
    }

    func testAMealFromPhotosItemByItem() throws {
        try need("ai")
        let (server, token) = try liveServer()
        let app = launchPaired(server: server, token: token)
        open(app, meal: "dinner")
        XCTAssertFalse(app.buttons["estimate-meal"].isEnabled)
        snapshot(app, "1-pick")
        pick(2, in: app)
        write("half the chips left", in: app)
        snapshot(app, "2-photos")
        app.buttons["estimate-meal"].tap()
        XCTAssertTrue(app.staticTexts["Looking at your meal…"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.navigationBars["Check the estimate"].waitForExistence(timeout: 30))
        snapshot(app, "3-review")
        XCTAssertEqual(app.buttons["log-meal"].label, "Log · 700 kcal + 480 ml water")

        // Re-weigh one, rename one, remove one
        typeOver(app.textFields.matching(identifier: "item-kcal").element(boundBy: 0), with: "500", in: app)
        XCTAssertEqual(app.buttons["log-meal"].label, "Log · 745 kcal + 480 ml water")
        let name = app.textFields.matching(identifier: "item-name").element(boundBy: 0)
        name.tap()
        name.typeText(" cake")
        app.buttons["Done"].firstMatch.tap()
        app.buttons["Remove Bitter"].tap()
        tapInTheOpen(app.buttons["Each item separately (3)"], in: app)
        XCTAssertEqual(app.buttons["log-meal"].label, "Log 2 items · 563 kcal + 480 ml water")
        snapshot(app, "4-each")

        // Kept as a saved meal
        let save = scrollTo(app.buttons["save-for-next-time"], in: app)
        tapInTheOpen(save, in: app)
        app.buttons["As a saved meal (these items)"].tap()
        snapshot(app, "5-save")
        app.buttons["log-meal"].tap()

        XCTAssertTrue(scrollTo(entry("Orange juice", in: app), in: app).waitForExistence(timeout: 10))
        XCTAssertTrue(app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS 'cake'")).firstMatch.exists)
        snapshot(app, "6-diary")
        scrollTo(app.buttons["add-to-snacks"], in: app).tap()
        app.buttons["Recipes"].tap()
        XCTAssertTrue(app.buttons["log-saved-meal"].firstMatch.waitForExistence(timeout: 10))
        XCTAssertTrue(scrollTo(app.staticTexts["Pub dinner"].firstMatch, in: app).exists, "It wasn't saved for next time")
        for _ in 0..<4 where !app.buttons["add-food-photo"].isHittable { app.swipeDown() }
        app.buttons["add-food-photo"].tap()                                                      // logged, so nothing is left of it here
        XCTAssertTrue(app.navigationBars["What did you have?"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.descendants(matching: .any)["meal-photo"].exists)
        XCTAssertFalse(app.buttons["clear-draft"].exists)
    }

    func testADescriptionAsOneEntry() throws {
        try need("ai")
        let (server, token) = try liveServer()
        let app = launchPaired(server: server, token: token)
        open(app, meal: "lunch")
        write("a pint of squash and a flapjack", in: app)
        app.buttons["estimate-meal"].tap()
        XCTAssertTrue(app.navigationBars["Check the estimate"].waitForExistence(timeout: 30))
        app.buttons["Back"].firstMatch.tap()                                                      // what was typed is still there
        XCTAssertEqual(app.descendants(matching: .any)["meal-note"].firstMatch.value as? String, "a pint of squash and a flapjack")
        app.buttons["estimate-meal"].tap()
        XCTAssertTrue(app.buttons["log-meal"].waitForExistence(timeout: 30))
        app.buttons["1.5×"].tap()
        XCTAssertEqual(app.buttons["log-meal"].label, "Log · 420 kcal + 852 ml water")
        let water = app.switches["count-water"]
        tapInTheOpen(scrollTo(water, in: app).switches.firstMatch, in: app)
        XCTAssertEqual(app.buttons["log-meal"].label, "Log · 420 kcal")
        snapshot(app, "1-water-off")
        tapInTheOpen(water.switches.firstMatch, in: app)
        let protein = app.textFields["total-protein"]
        for _ in 0..<4 where !protein.isHittable { app.swipeDown() }
        typeOver(protein, with: "12", in: app)
        app.buttons["log-meal"].tap()
        let row = app.buttons.matching(NSPredicate(format: "identifier == 'diary-entry' AND label CONTAINS 'Squash and flapjack' AND label CONTAINS 'P12g'"))
        XCTAssertTrue(scrollTo(row.firstMatch, in: app).waitForExistence(timeout: 15))
        XCTAssertTrue(row.firstMatch.label.contains("AI estimate"))
        snapshot(app, "2-diary")
    }

    func testWithNoConnectionItsKept() throws {
        try need("down")
        let app = XCUIApplication()
        app.launch()
        XCTAssertTrue(app.staticTexts["Calories"].waitForExistence(timeout: 30))
        open(app, meal: "snacks")
        pick(1, in: app)
        write("in a cafe", in: app)
        app.buttons["estimate-meal"].tap()
        let error = app.staticTexts["meal-error"]
        XCTAssertTrue(error.waitForExistence(timeout: 30))
        XCTAssertTrue(error.label.hasPrefix("An estimate needs a connection to your Headwind"))
        snapshot(app, "1-no-connection")
        app.terminate()
        app.launch()
        open(app, meal: "snacks")
        XCTAssertTrue(app.buttons["clear-draft"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.descendants(matching: .any)["meal-photo"].exists)
        snapshot(app, "2-kept")
    }

    func testBackOnlineTheKeptOneIsEstimated() throws {
        try need("up")
        let app = XCUIApplication()
        app.launch()
        XCTAssertTrue(app.staticTexts["Calories"].waitForExistence(timeout: 30))
        open(app, meal: "snacks")
        XCTAssertEqual(app.descendants(matching: .any)["meal-note"].firstMatch.value as? String, "in a cafe")
        app.buttons["estimate-meal"].tap()
        XCTAssertTrue(app.buttons["log-meal"].waitForExistence(timeout: 30))
        app.buttons["log-meal"].tap()
        XCTAssertTrue(scrollTo(entry("Pub dinner", in: app), in: app).waitForExistence(timeout: 15))
    }

    func testWithNoAIItSaysSo() throws {
        try need("noai")
        let (server, token) = try liveServer()
        let app = launchPaired(server: server, token: token)
        open(app, meal: "lunch")
        XCTAssertTrue(app.descendants(matching: .any)["no-ai"].waitForExistence(timeout: 10))
        write("a banana", in: app)
        app.buttons["estimate-meal"].tap()
        XCTAssertTrue(app.buttons["estimate-meal"].waitForExistence(timeout: 20))
        XCTAssertTrue(app.descendants(matching: .any)["no-ai"].exists)
        XCTAssertEqual(app.descendants(matching: .any)["meal-note"].firstMatch.value as? String, "a banana")
        snapshot(app, "1-no-ai")
        app.navigationBars.buttons.firstMatch.tap()
    }
}
