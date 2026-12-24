import XCTest

/// End-to-end: the rest of the food diary on the Today tab: other days, Copy yd, Save as meal, Drink, a food's own figures and photo, and making
/// and deleting My Foods, Go-Tos and saved meals. Needs a running server with Nutrition on, food logged yesterday (beans on toast for lunch),
/// nothing yet today, a Go-To called Latte and a device token, and a connection for the photo search:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5491 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_DIARY=1 \
///         xcodebuild test -only-testing:HeadwindUITests/FoodDiaryUITests ...
///
/// It writes to the diary, so without HW_DIARY it's skipped. The offline half is as FoodLoggingUITests': testYesterdayOffline with the server
/// stopped and HW_DIARY=down, after a run with it up, then testYesterdayIsSent with it back and HW_DIARY=up.
@MainActor
final class FoodDiaryUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    private func paired() throws -> XCUIApplication {
        let (server, token) = try liveServer()
        try need("1")
        return launchPaired(server: server, token: token)
    }

    private func need(_ stage: String) throws {
        guard ProcessInfo.processInfo.environment["HW_DIARY"] == stage else {
            throw XCTSkip("Set TEST_RUNNER_HW_DIARY=\(stage) with a test server whose food diary this may write to.")
        }
    }

    private func entry(_ name: String, in app: XCUIApplication) -> XCUIElement {
        app.buttons.matching(identifier: "diary-entry").containing(NSPredicate(format: "label CONTAINS %@", name)).firstMatch
    }

    private func type(_ text: String, into id: String, in app: XCUIApplication) {
        let field = app.textFields[id]
        XCTAssertTrue(field.waitForExistence(timeout: 5), "no \(id)")
        field.tap()
        field.typeText(text)
        XCTAssertEqual(field.value as? String, text)
    }

    private func addByHand(_ name: String, kcal: String, in app: XCUIApplication) {
        app.buttons["add-food"].tap()
        XCTAssertTrue(app.buttons["add-food-manual"].waitForExistence(timeout: 5))
        app.buttons["add-food-manual"].tap()
        type(name, into: "manual-name", in: app)
        type(kcal, into: "manual-kcal", in: app)
        app.buttons["save-food"].tap()
        XCTAssertTrue(app.buttons["diary-day"].waitForExistence(timeout: 5))
    }

    private func toTheTop(_ app: XCUIApplication) {
        for _ in 0..<8 where !app.buttons["previous-day"].isHittable { app.swipeDown(velocity: .fast) }
    }

    /// The add screen's list, from the toolbar's +.
    private func open(_ tab: String, in app: XCUIApplication) {
        app.buttons["add-food"].tap()
        XCTAssertTrue(app.buttons[tab].waitForExistence(timeout: 5))
        app.buttons[tab].tap()
    }

    private func confirmDelete(_ name: String, in app: XCUIApplication) {
        XCTAssertTrue(app.staticTexts["Delete “\(name)”?"].waitForExistence(timeout: 5))
        snapshot(app, "delete-\(name)")
        app.buttons.matching(NSPredicate(format: "label == 'Delete'")).allElementsBoundByIndex.last?.tap()
    }

    func testAnotherDayCopyYdAndSaveAsMeal() throws {
        let app = try paired()
        let day = app.buttons["diary-day"]
        XCTAssertTrue(day.waitForExistence(timeout: 10))
        XCTAssertEqual(day.label, "Today")
        snapshot(app, "1-today")

        app.buttons["previous-day"].tap()
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "identifier == 'diary-day' AND label == 'Yesterday'")).firstMatch.waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["Steps"].exists, "Another day's screen is only the food diary")
        addByHand("Yesterday's pie", kcal: "321", in: app)
        XCTAssertTrue(scrollTo(entry("Yesterday's pie", in: app), in: app).exists)
        snapshot(app, "2-yesterday")
        toTheTop(app)
        day.tap()                                                      // back to today, where it isn't
        XCTAssertTrue(app.staticTexts["Steps"].waitForExistence(timeout: 5))

        // Lunch from yesterday
        app.buttons["copy-yd"].tap()
        app.buttons["Copy Lunch"].tap()
        XCTAssertTrue(app.alerts["Copy Lunch from Yesterday?"].waitForExistence(timeout: 5))
        snapshot(app, "3-copy")
        app.alerts.buttons["Copy"].tap()
        let save = scrollTo(app.buttons["save-as-meal-lunch"], in: app)
        XCTAssertTrue(save.waitForExistence(timeout: 10))
        XCTAssertFalse(entry("Yesterday's pie", in: app).exists)

        // Kept as a meal, then deleted from Recipes
        tapInTheOpen(save, in: app)
        let name = app.alerts["Save as meal"].textFields.firstMatch
        XCTAssertTrue(name.waitForExistence(timeout: 5))
        name.typeText("Diary test lunch")
        app.alerts.buttons["Save"].tap()
        XCTAssertTrue(app.staticTexts["meal-saved"].waitForExistence(timeout: 10))
        snapshot(app, "4-saved-as-meal")
        open("Recipes", in: app)
        let delete = app.buttons["Delete Diary test lunch"]
        XCTAssertTrue(scrollTo(delete, in: app).waitForExistence(timeout: 10))
        snapshot(app, "5-recipes")
        tapInTheOpen(delete, in: app)
        confirmDelete("Diary test lunch", in: app)
        XCTAssertTrue(delete.waitForNonExistence(timeout: 10))
    }

    func testADrink() throws {
        let app = try paired()
        app.buttons["add-food"].tap()
        XCTAssertTrue(app.buttons["add-food-drink"].waitForExistence(timeout: 5))
        app.buttons["add-food-drink"].tap()
        let pint = app.buttons.matching(NSPredicate(format: "identifier == 'drink-preset' AND label CONTAINS 'Pint of lager'")).firstMatch
        XCTAssertTrue(pint.waitForExistence(timeout: 5))
        pint.tap()
        let summary = scrollTo(app.staticTexts["drink-summary"], in: app)
        XCTAssertEqual(summary.label, "2.6 units")
        XCTAssertEqual(app.textFields["drink-kcal"].value as? String, "141")
        type("2", into: "drink-count", in: app)
        XCTAssertEqual(summary.label, "5.1 units (2.6 each)")
        snapshot(app, "1-drink")
        app.buttons["save-food"].tap()
        XCTAssertTrue(scrollTo(entry("Pint of lager x2", in: app), in: app).waitForExistence(timeout: 5))
        XCTAssertTrue(entry("5.1 units", in: app).exists)
        sleep(3)
    }

    func testMyFoodsGoTosAndBuildingAMeal() throws {
        let app = try paired()
        open("My Foods", in: app)
        app.buttons["create-food"].tap()
        type("Diary test granola", into: "my-food-name", in: app)
        type("450", into: "my-food-kcal", in: app)
        type("10", into: "my-food-protein", in: app)
        type("50", into: "my-food-serving", in: app)
        snapshot(app, "1-create-food")
        app.buttons["save-my-food"].tap()
        let granola = app.cells.containing(.staticText, identifier: "Diary test granola").firstMatch
        XCTAssertTrue(granola.waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts["50g · 225 kcal"].exists)

        granola.swipeLeft()
        snapshot(app, "2-my-foods")
        app.buttons["Edit"].firstMatch.tap()
        type("400", into: "my-food-kcal", in: app)
        app.buttons["save-my-food"].tap()
        XCTAssertTrue(app.staticTexts["50g · 200 kcal"].waitForExistence(timeout: 10))

        // A meal built from it, 2 × 50 g
        app.buttons["Recipes"].tap()
        app.buttons["create-meal"].tap()
        type("Diary test breakfast", into: "build-name", in: app)
        app.buttons["add-ingredient"].tap()
        let finding = app.navigationBars["Add Ingredient"]
        XCTAssertTrue(finding.waitForExistence(timeout: 5))
        finding.buttons["Cancel"].tap()                                // nothing chosen: back with nothing added
        XCTAssertTrue(app.staticTexts["No ingredients yet"].waitForExistence(timeout: 5))
        app.buttons["add-ingredient"].tap()
        XCTAssertTrue(finding.waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["add-food-drink"].isHittable)
        app.buttons.matching(NSPredicate(format: "label == 'My Foods'")).allElementsBoundByIndex.last?.tap()
        let row = app.staticTexts.matching(NSPredicate(format: "label == 'Diary test granola'")).allElementsBoundByIndex.last
        XCTAssertTrue(row?.waitForExistence(timeout: 10) == true)
        row?.tap()
        type("2", into: "serving-quantity", in: app)
        snapshot(app, "3-ingredient")
        app.buttons["save-food"].tap()
        XCTAssertTrue(app.staticTexts["50g × 2"].waitForExistence(timeout: 5))
        XCTAssertEqual(app.staticTexts["build-total"].label, "400 kcal")
        snapshot(app, "4-build-a-meal")
        app.buttons["save-meal"].tap()
        let delete = app.buttons["Delete Diary test breakfast"]
        XCTAssertTrue(scrollTo(delete, in: app).waitForExistence(timeout: 10))
        tapInTheOpen(delete, in: app)
        confirmDelete("Diary test breakfast", in: app)
        XCTAssertTrue(delete.waitForNonExistence(timeout: 10))

        // Both lists' own Delete
        for _ in 0..<4 where !app.buttons["My Foods"].isHittable { app.swipeDown() }
        app.buttons["My Foods"].tap()
        XCTAssertTrue(granola.waitForExistence(timeout: 10))
        granola.swipeLeft()
        app.buttons["Delete"].firstMatch.tap()
        confirmDelete("Diary test granola", in: app)
        XCTAssertTrue(granola.waitForNonExistence(timeout: 10))
        app.buttons["Go-Tos"].tap()
        let latte = app.cells.containing(.staticText, identifier: "Latte").firstMatch
        XCTAssertTrue(latte.waitForExistence(timeout: 10))
        latte.swipeLeft()
        app.buttons["Delete"].firstMatch.tap()
        confirmDelete("Latte", in: app)
        XCTAssertTrue(latte.waitForNonExistence(timeout: 10))
    }

    func testAFoodsFiguresAndPhoto() throws {
        let app = try paired()
        app.buttons["previous-day"].tap()
        let toast = entry("Beans on toast", in: app)
        XCTAssertTrue(scrollTo(toast, in: app).waitForExistence(timeout: 10))
        tapInTheOpen(toast, in: app)
        let edit = app.buttons["edit-nutrition"]
        XCTAssertTrue(scrollTo(edit, in: app).waitForExistence(timeout: 5))
        tapInTheOpen(edit, in: app)
        type("333", into: "nutrition-calories", in: app)
        snapshot(app, "1-edit-nutrition")
        app.buttons["save-food"].tap()                                 // saves the figures, and leaves the card open
        XCTAssertTrue(app.buttons["✓ Saved to your database"].waitForExistence(timeout: 10))

        tapInTheOpen(scrollTo(app.buttons["update-photo"], in: app), in: app)
        let photo = app.buttons["photo-choice"].firstMatch
        XCTAssertTrue(photo.waitForExistence(timeout: 50), "The photo search found nothing: is there a connection?")
        sleep(4)
        snapshot(app, "2-photos")
        photo.tap()
        XCTAssertTrue(app.navigationBars["Choose a photo"].waitForNonExistence(timeout: 30))
        sleep(2)
        snapshot(app, "3-card")
        app.navigationBars.buttons["Cancel"].firstMatch.tap()
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "identifier == 'diary-entry' AND label CONTAINS 'Beans on toast' AND label CONTAINS '333'"))
            .firstMatch.waitForExistence(timeout: 10))
    }

    func testYesterdayOffline() throws {
        try need("down")
        let app = XCUIApplication()
        app.launch()
        XCTAssertTrue(app.buttons["previous-day"].waitForExistence(timeout: 30))
        app.buttons["previous-day"].tap()
        XCTAssertTrue(app.descendants(matching: .any)["diary-notice"].waitForExistence(timeout: 30))
        addByHand("Offline yesterday", kcal: "111", in: app)
        XCTAssertTrue(scrollTo(entry("Offline yesterday", in: app), in: app).waitForExistence(timeout: 5))
        snapshot(app, "1-waiting-yesterday")
        app.terminate()
        app.launch()
        XCTAssertTrue(app.buttons["diary-day"].waitForExistence(timeout: 30))
        XCTAssertEqual(app.buttons["diary-day"].label, "Today")
        app.buttons["previous-day"].tap()
        XCTAssertTrue(scrollTo(entry("Offline yesterday", in: app), in: app).waitForExistence(timeout: 5))
        toTheTop(app)
        for _ in 0..<20 { app.buttons["previous-day"].tap() }           // a day the phone has never seen
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label CONTAINS \"this day is not on the phone\"")).firstMatch.waitForExistence(timeout: 30))
        snapshot(app, "2-a-day-not-on-the-phone")
    }

    func testYesterdayIsSent() throws {
        try need("up")
        let app = XCUIApplication()
        app.launch()
        XCTAssertTrue(app.buttons["previous-day"].waitForExistence(timeout: 30))
        sleep(5)
        XCTAssertFalse(app.descendants(matching: .any)["diary-notice"].exists)
        app.buttons["previous-day"].tap()
        XCTAssertTrue(scrollTo(entry("Offline yesterday", in: app), in: app).waitForExistence(timeout: 10))
        snapshot(app, "1-sent")
    }
}
