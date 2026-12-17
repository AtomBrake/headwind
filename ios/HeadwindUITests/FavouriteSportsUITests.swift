import XCTest

/// End-to-end: the favourite sports picked on the web (Settings → Display) are one-tap filters on the Activities tab. Needs a running server
/// whose favourites include Rides and Run (one family, one sport) and that has runs and rides, and a device token:
///
///     TEST_RUNNER_HW_SERVER=http://localhost:5097 TEST_RUNNER_HW_TOKEN=hw_... TEST_RUNNER_HW_FAVOURITES=1 \
///         xcodebuild test -only-testing:HeadwindUITests/FavouriteSportsUITests ...
///
/// Without them the test is skipped. Screenshots are kept in the .xcresult.
@MainActor
final class FavouriteSportsUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testAFavouriteFiltersTheActivitiesInOneTap() throws {
        let (server, token) = try liveServer()
        guard ProcessInfo.processInfo.environment["HW_FAVOURITES"] != nil else {
            throw XCTSkip("Set TEST_RUNNER_HW_FAVOURITES=1 with a server whose favourite sports include Rides and Run.")
        }
        let app = launchPaired(server: server, token: token)
        app.tabBars.buttons["Activities"].tap()

        let rides = app.buttons["favourite-group:ride"], runs = app.buttons["favourite-sport:Run"]
        // A row's icon is labelled with its sport: "Ride", "Indoor ride", "E-bike ride", ...
        let rideIcon = app.images.matching(NSPredicate(format: "label CONTAINS[c] 'ride'")).firstMatch
        XCTAssertTrue(runs.waitForExistence(timeout: 10), "No favourites row")
        XCTAssertTrue(rides.exists)
        XCTAssertFalse(runs.isSelected)
        snapshot(app, "1-favourites")

        runs.tap()
        XCTAssertTrue(runs.isSelected, "Run isn't chosen after a tap")
        XCTAssertTrue(app.images["Run"].firstMatch.waitForExistence(timeout: 10), "No runs listed")
        XCTAssertTrue(waitUntil { !rideIcon.exists }, "Rides still listed with only runs chosen")
        snapshot(app, "2-runs-only")

        // The Sport menu has the favourites it lacks (Run), once each, and none it already has (Rides is its own "Rides")
        app.buttons["Sport"].tap()
        let menu = { (name: String) in    // the menu's entries, not the chips behind it
            app.buttons.matching(NSPredicate(format: "label ENDSWITH %@ AND NOT (identifier BEGINSWITH 'favourite-')", name))
        }
        XCTAssertTrue(menu("Run").firstMatch.waitForExistence(timeout: 5),
                      "Run isn't in the Sport menu")
        XCTAssertEqual(menu("Rides").count, 1, "Rides is in the Sport menu twice")
        XCTAssertLessThanOrEqual(menu("Yoga").count, 1, "Yoga is in the Sport menu twice")
        snapshot(app, "3-sport-menu")
        menu("Run").firstMatch.tap()                                    // choosing it again closes the menu and keeps it chosen
        XCTAssertTrue(waitUntil { runs.isSelected })
        XCTAssertTrue(runs.waitForExistence(timeout: 5))

        rides.tap()                                                     // another favourite takes its place
        XCTAssertTrue(waitUntil { rides.isSelected && !runs.isSelected })
        XCTAssertTrue(waitUntil { rideIcon.exists && !app.images["Run"].exists }, "Runs still listed with only rides chosen")

        rides.tap()                                                     // a second tap: every sport again
        XCTAssertTrue(waitUntil { !rides.isSelected && !runs.isSelected })
        snapshot(app, "4-every-sport")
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
