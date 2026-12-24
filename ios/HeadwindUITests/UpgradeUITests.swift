import XCTest

/// A phone paired by an older build stays paired once this one is installed over it (KeychainPairingStore.load moves the pairing to the App
/// Group). First run the older build's PairAndBrowseUITests on the same simulator, then this with TEST_RUNNER_HW_UPGRADE=1. It types no token.
@MainActor
final class UpgradeUITests: XCTestCase {
    func testStillPairedAfterUpdating() throws {
        continueAfterFailure = false
        guard ProcessInfo.processInfo.environment["HW_UPGRADE"] != nil else { throw XCTSkip("Set TEST_RUNNER_HW_UPGRADE=1 after pairing an older build.") }
        let app = XCUIApplication()
        for time in ["first", "second"] {           // the first launch moves the pairing, the second reads it from where it was moved
            app.launch()
            XCTAssertTrue(app.tabBars.buttons["Settings"].waitForExistence(timeout: 10), "The \(time) launch asks to pair again")
            XCTAssertFalse(app.staticTexts["Pair with your Headwind"].exists)
            app.tabBars.buttons["Overview"].tap()
            XCTAssertTrue(app.staticTexts["Distance"].firstMatch.waitForExistence(timeout: 15), "The server didn't take the token on the \(time) launch")
            snapshot(app, "u-\(time)-launch")
            app.terminate()
        }
    }
}
