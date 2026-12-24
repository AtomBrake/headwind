import XCTest

/// End-to-end: logging food from the Today tab. Needs a running server with Nutrition on, recent foods and a saved meal, a device token, and a
/// connection to Open Food Facts for the search and the barcode:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5411 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_FOOD=1 \
///         xcodebuild test -only-testing:HeadwindUITests/FoodLoggingUITests ...
///
/// It writes to the diary, so without HW_FOOD it's skipped. The barcode is typed: a simulator has no camera to scan with.
///
/// The offline half needs the server stopped halfway: testOfflineEntriesWait with it down (after a run with it up, which leaves the phone
/// paired), then testWaitingEntriesGo with it up again.
@MainActor
final class FoodLoggingUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    private func foodServer() throws -> (server: String, token: String) {
        let live = try liveServer()
        guard ProcessInfo.processInfo.environment["HW_FOOD"] != nil else {
            throw XCTSkip("Set TEST_RUNNER_HW_FOOD=1 with a test server whose food diary this may write to.")
        }
        return live
    }

    private func entry(_ name: String, in app: XCUIApplication) -> XCUIElement {
        app.buttons.matching(identifier: "diary-entry").containing(NSPredicate(format: "label CONTAINS %@", name)).firstMatch
    }

    /// Types over what's in a number box as a person would, with a tap and no deleting.
    private func typeOver(_ field: XCUIElement, with text: String) {
        field.tap()
        field.typeText(text)
        XCTAssertEqual(field.value as? String, text)
    }

    func testLoggingAFoodEachWay() throws {
        let (server, token) = try foodServer()
        let app = launchPaired(server: server, token: token)

        // Water: a tap, and Undo
        let water = scrollTo(app.buttons["water-250"], in: app)
        XCTAssertTrue(water.exists)
        water.tap()
        XCTAssertTrue(app.buttons["water-undo"].waitForExistence(timeout: 5) && app.buttons["water-undo"].isEnabled)
        snapshot(app, "1-water")
        app.buttons["water-undo"].tap()

        // Recent, with +
        scrollTo(app.buttons["add-to-breakfast"], in: app).tap()
        XCTAssertTrue(app.staticTexts["Recent Breakfast"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.buttons["quick-add"].firstMatch.waitForExistence(timeout: 10))
        snapshot(app, "2-recent")
        app.buttons["quick-add"].firstMatch.tap()

        // A search, its card, and a different weight
        XCTAssertTrue(app.buttons["add-to-lunch"].waitForExistence(timeout: 5))
        scrollTo(app.buttons["add-to-lunch"], in: app).tap()
        let search = app.searchFields.firstMatch
        XCTAssertTrue(search.waitForExistence(timeout: 5))
        search.tap()
        search.typeText("weetabix\n")
        XCTAssertTrue(app.buttons["quick-add"].firstMatch.waitForExistence(timeout: 25))
        XCTAssertTrue(app.staticTexts["Results for “weetabix”"].exists)
        snapshot(app, "3-search")
        app.cells.containing(.button, identifier: "quick-add").firstMatch.staticTexts.firstMatch.tap()
        let grams = app.textFields["serving-grams"]
        XCTAssertTrue(grams.waitForExistence(timeout: 5))
        typeOver(grams, with: "50")
        snapshot(app, "4-card")
        app.buttons["save-food"].tap()

        let weetabix = app.buttons.matching(NSPredicate(format: "identifier == 'diary-entry' AND label CONTAINS[c] 'weetabix' AND label CONTAINS '50g'"))
        XCTAssertTrue(scrollTo(weetabix.firstMatch, in: app).waitForExistence(timeout: 10))

        // A barcode, typed
        XCTAssertTrue(app.buttons["add-food"].waitForExistence(timeout: 5))
        app.buttons["add-food"].tap()
        app.buttons["add-food-scan"].tap()
        let number = app.textFields["barcode-number"]
        XCTAssertTrue(number.waitForExistence(timeout: 5))
        number.tap()
        number.typeText("5010029000023")
        snapshot(app, "5-barcode")
        app.buttons["Look up"].tap()
        XCTAssertTrue(app.buttons["save-food"].waitForExistence(timeout: 20))
        snapshot(app, "6-barcode-found")
        app.buttons["save-food"].tap()

        // A saved meal, at half
        scrollTo(app.buttons["add-to-dinner"], in: app).tap()
        XCTAssertTrue(app.buttons["Recipes"].waitForExistence(timeout: 5))
        app.buttons["Recipes"].tap()
        XCTAssertTrue(app.buttons["log-saved-meal"].firstMatch.waitForExistence(timeout: 10))
        app.buttons["0.5×"].firstMatch.tap()
        snapshot(app, "7-saved-meals")
        app.buttons["log-saved-meal"].firstMatch.tap()

        // Typed in, then changed, deleted and put back
        scrollTo(app.buttons["add-to-snacks"], in: app).tap()
        app.buttons["add-food-manual"].tap()
        let name = app.textFields["manual-name"]
        XCTAssertTrue(name.waitForExistence(timeout: 5))
        name.tap()
        name.typeText("Test flapjack")
        app.textFields["manual-kcal"].tap()
        app.textFields["manual-kcal"].typeText("300")
        snapshot(app, "8-manual")
        app.buttons["save-food"].tap()

        let flapjack = scrollTo(entry("Test flapjack", in: app), in: app)
        XCTAssertTrue(flapjack.waitForExistence(timeout: 5))
        snapshot(app, "9-diary")
        flapjack.tap()
        let quantity = app.textFields["serving-quantity"]
        XCTAssertTrue(quantity.waitForExistence(timeout: 5))
        typeOver(quantity, with: "2")
        app.buttons["save-food"].tap()
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label CONTAINS 'Test flapjack' AND label CONTAINS '600'")).firstMatch
            .waitForExistence(timeout: 10))

        entry("Test flapjack", in: app).press(forDuration: 1.2)
        app.buttons["Delete"].tap()
        XCTAssertTrue(app.buttons["undo-delete"].waitForExistence(timeout: 5))
        XCTAssertFalse(entry("Test flapjack", in: app).exists)
        snapshot(app, "10-undo")
        app.buttons["undo-delete"].tap()
        XCTAssertTrue(entry("Test flapjack", in: app).waitForExistence(timeout: 10))
        sleep(3)                                                      // the last of it goes before the app is closed
    }

    func testAnUnknownBarcodeIsTypedIn() throws {
        let (server, token) = try foodServer()
        let app = launchPaired(server: server, token: token)
        app.buttons["add-food"].tap()
        app.buttons["add-food-scan"].tap()
        let number = app.textFields["barcode-number"]
        XCTAssertTrue(number.waitForExistence(timeout: 5))
        number.tap()
        number.typeText("0000000000017")
        app.buttons["Look up"].tap()
        let name = app.textFields["manual-name"]
        XCTAssertTrue(name.waitForExistence(timeout: 20))
        XCTAssertEqual(name.value as? String, "Barcode 0000000000017 (not found)")
        XCTAssertFalse(app.buttons["save-food"].isEnabled, "Calories are required")
        snapshot(app, "1-unknown-barcode")
    }

    func testOfflineEntriesWait() throws {
        guard ProcessInfo.processInfo.environment["HW_FOOD_OFFLINE"] == "down" else { throw XCTSkip("Set TEST_RUNNER_HW_FOOD_OFFLINE=down with the server stopped.") }
        let app = XCUIApplication()
        app.launch()
        XCTAssertTrue(app.staticTexts["Calories"].waitForExistence(timeout: 30), "The last Today isn't kept on the phone")
        scrollTo(app.buttons["water-500"], in: app).tap()
        scrollTo(app.buttons["add-to-snacks"], in: app).tap()
        app.buttons["add-food-manual"].tap()
        let name = app.textFields["manual-name"]
        XCTAssertTrue(name.waitForExistence(timeout: 5))
        name.tap()
        name.typeText("Offline apple")
        app.textFields["manual-kcal"].tap()
        app.textFields["manual-kcal"].typeText("52")
        app.buttons["save-food"].tap()
        XCTAssertTrue(scrollTo(entry("Offline apple", in: app), in: app).waitForExistence(timeout: 5))
        snapshot(app, "1-waiting")

        app.terminate()
        app.launch()
        XCTAssertTrue(app.descendants(matching: .any)["diary-notice"].waitForExistence(timeout: 30))
        snapshot(app, "2-after-a-restart")
        XCTAssertTrue(scrollTo(entry("Offline apple", in: app), in: app).exists, "The queue didn't survive the app closing")
    }

    func testWaitingEntriesGo() throws {
        guard ProcessInfo.processInfo.environment["HW_FOOD_OFFLINE"] == "up" else { throw XCTSkip("Set TEST_RUNNER_HW_FOOD_OFFLINE=up with the server back.") }
        let app = XCUIApplication()
        app.launch()
        XCTAssertTrue(app.staticTexts["Calories"].waitForExistence(timeout: 30))
        sleep(5)
        XCTAssertFalse(app.descendants(matching: .any)["diary-notice"].exists)
        XCTAssertTrue(scrollTo(entry("Offline apple", in: app), in: app).exists)
        snapshot(app, "1-sent")
    }
}
