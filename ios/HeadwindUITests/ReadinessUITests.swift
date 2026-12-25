import XCTest

/// End-to-end: the Recovery card of the Overview has Headwind's readiness and the vitals of the night. Needs a server with 14 days or more of
/// resting heart rate or HRV before the last one, and no Body Battery on it (TEST_RUNNER_HW_READINESS=1). With TEST_RUNNER_HW_READINESS=vitals,
/// the last day also has vitals. Screenshots are kept in the .xcresult.
@MainActor
final class ReadinessUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testTheOverviewHasReadiness() throws {
        let (server, token) = try liveServer()
        guard let want = ProcessInfo.processInfo.environment["HW_READINESS"] else {
            throw XCTSkip("Set TEST_RUNNER_HW_READINESS for a server that has readiness.")
        }
        let app = launchPaired(server: server, token: token)
        app.tabBars.buttons["Overview"].tap()
        let readiness = scrollTo(app.descendants(matching: .any)["readiness"].firstMatch, in: app)
        XCTAssertTrue(readiness.exists, "No readiness on the Recovery card")
        XCTAssertTrue(readiness.label.contains("of 100") && readiness.label.contains("From Headwind"), readiness.label)
        bringIntoView(readiness, in: app)
        snapshot(app, "readiness")
        if want == "vitals" {
            let vitals = app.staticTexts["Vitals in the night"]
            XCTAssertTrue(scrollTo(vitals, in: app).exists, "No vitals on the Recovery card")
            bringIntoView(vitals, in: app)
            snapshot(app, "vitals")
        }
    }
}
