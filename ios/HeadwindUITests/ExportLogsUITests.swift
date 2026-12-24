import XCTest

/// Settings → Export logs opens the share sheet with the log as a text file. Needs a running server and a device token, as PairAndBrowseUITests
/// does; without them it's skipped.
@MainActor
final class ExportLogsUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testExportLogs() throws {
        let (server, token) = try liveServer()
        let app = launchPaired(server: server, token: token)
        app.tabBars.buttons["Settings"].tap()
        let export = scrollTo(app.buttons["settings-export-logs"], in: app, swipes: 12)
        tapInTheOpen(export, in: app)
        let name = app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS 'Headwind log'")).firstMatch
        XCTAssertTrue(name.waitForExistence(timeout: 15), "No share sheet with the log")
        snapshot(app, "logs-share-sheet")
    }
}
