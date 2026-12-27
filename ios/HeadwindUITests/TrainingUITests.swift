import XCTest

/// End-to-end: the Training tab, a planned workout skipped and put back, then done with an indoor ride: its steps, + 1 min, Next step and the end.
/// Needs a server with Training on and two workouts for today that TEST_RUNNER_HW_TRAINING names by id: "<ride id>,<other id>". The ride is a
/// VirtualRide with three steps: 20 s, then 60 s with a target, then 60 s. The recording is discarded, thus the server keeps its plan.
@MainActor
final class TrainingUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testAWorkoutFromThePlanToTheRecording() throws {
        let (server, token) = try liveServer()
        guard let ids = ProcessInfo.processInfo.environment["HW_TRAINING"]?.split(separator: ","), ids.count == 2 else {
            throw XCTSkip("Set TEST_RUNNER_HW_TRAINING for a server with two workouts today.")
        }
        let app = launchPaired(server: server, token: token)
        XCTAssertTrue(app.tabBars.buttons["Training"].waitForExistence(timeout: 10), "No Training tab")
        app.tabBars.buttons["Training"].tap()
        let ride = app.buttons["workout-\(ids[0])"], other = app.buttons["workout-\(ids[1])"]
        XCTAssertTrue(scrollTo(ride, in: app).exists, "The ride is not in the week")
        snapshot(app, "t1-training")

        tapInTheOpen(other, in: app)
        let skip = scrollTo(app.buttons["workout-skip"], in: app)
        tapInTheOpen(skip, in: app)
        XCTAssertTrue(app.buttons["Do not skip"].waitForExistence(timeout: 10), "It was not skipped")
        snapshot(app, "t2-skipped")
        tapInTheOpen(app.buttons["Do not skip"], in: app)
        XCTAssertTrue(app.buttons["Skip this workout"].waitForExistence(timeout: 10), "It did not come back")
        app.navigationBars.buttons.element(boundBy: 0).tap()

        tapInTheOpen(ride, in: app)
        XCTAssertTrue(app.staticTexts["Steps"].waitForExistence(timeout: 5))
        snapshot(app, "t3-workout")
        tapInTheOpen(scrollTo(app.buttons["workout-start"], in: app), in: app)
        let allow = XCUIApplication(bundleIdentifier: "com.apple.springboard").buttons["Allow"]
        if allow.waitForExistence(timeout: 3) { allow.tap() }
        XCTAssertTrue(app.buttons["workout-clear"].waitForExistence(timeout: 5), "The workout is not on the Record screen")
        snapshot(app, "t4-record")
        app.buttons["start-ride"].tap()

        let step = app.staticTexts["workout-step"]
        XCTAssertTrue(step.waitForExistence(timeout: 5), "No step during the recording")
        XCTAssertEqual(step.label, "Warm-up")
        snapshot(app, "t5-first-step")
        XCTAssertTrue(app.staticTexts["workout-target"].waitForExistence(timeout: 30), "The second step did not start by itself")
        XCTAssertEqual(step.label, "Work")
        app.buttons["workout-extend"].tap()
        let left = app.staticTexts["workout-left"]
        XCTAssertTrue(left.label.hasPrefix("1:") || left.label == "2:00", "One minute was not added: \(left.label)")
        snapshot(app, "t6-second-step")
        app.buttons["workout-skip-step"].tap()
        XCTAssertTrue(app.buttons["End the workout"].waitForExistence(timeout: 5))
        XCTAssertEqual(step.label, "Cool-down")
        app.buttons["workout-skip-step"].tap()
        XCTAssertTrue(app.descendants(matching: .any)["workout-done"].firstMatch.waitForExistence(timeout: 5), "The workout did not end")
        snapshot(app, "t7-done")

        app.buttons["finish-ride"].tap()
        app.buttons["Discard indoor ride"].tap()
        XCTAssertTrue(app.buttons["start-ride"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["workout-clear"].exists, "The workout is still chosen after the recording")

        app.tabBars.buttons["Training"].tap()                 // the workout's page is still open there
        app.navigationBars.buttons["BackButton"].tap()
        openOverview(app)
        XCTAssertTrue(app.staticTexts["Distance"].firstMatch.waitForExistence(timeout: 10), "The switch does not show the Overview")
        snapshot(app, "t8-overview")
    }

    /// TEST_RUNNER_HW_FOLLOW: the id of a Strength workout of today, with a timed step, a set of repetitions and a rest first. Discarded too.
    func testAStrengthWorkoutIsFollowedOnALargeScreen() throws {
        let (server, token) = try liveServer()
        guard let id = ProcessInfo.processInfo.environment["HW_FOLLOW"], !id.isEmpty else {
            throw XCTSkip("Set TEST_RUNNER_HW_FOLLOW for a server with a strength workout today.")
        }
        let app = launchPaired(server: server, token: token)
        XCTAssertTrue(app.tabBars.buttons["Training"].waitForExistence(timeout: 10), "No Training tab")
        app.tabBars.buttons["Training"].tap()
        tapInTheOpen(scrollTo(app.buttons["workout-\(id)"], in: app), in: app)
        tapInTheOpen(scrollTo(app.buttons["workout-start"], in: app), in: app)
        let allow = XCUIApplication(bundleIdentifier: "com.apple.springboard").buttons["Allow"]
        if allow.waitForExistence(timeout: 3) { allow.tap() }
        XCTAssertTrue(app.switches["workout-hands-free"].waitForExistence(timeout: 5), "No timer for repetitions")
        snapshot(app, "f1-before")
        app.buttons["start-ride"].tap()
        XCTAssertTrue(app.staticTexts["workout-total-left"].waitForExistence(timeout: 5), "No time for all the workout")
        snapshot(app, "f2-timed-step")
        app.buttons["workout-skip-step"].tap()
        XCTAssertTrue(app.staticTexts["workout-usual"].waitForExistence(timeout: 5), "The repetitions do not wait")
        XCTAssertTrue(app.staticTexts["workout-round"].exists && app.buttons["Done"].exists)
        snapshot(app, "f3-repetitions")
        app.buttons["workout-skip-step"].tap()
        XCTAssertTrue(app.staticTexts["workout-step"].waitForExistence(timeout: 5))
        XCTAssertEqual(app.staticTexts["workout-step"].label, "Rest")
        snapshot(app, "f4-rest")
        app.buttons["workout-back-step"].tap()
        // After 3 seconds in the rest, Back starts the rest again, and the second one goes to the set.
        if !app.staticTexts["workout-usual"].waitForExistence(timeout: 2) { app.buttons["workout-back-step"].tap() }
        XCTAssertTrue(app.staticTexts["workout-usual"].waitForExistence(timeout: 5), "It did not go back")
        app.buttons["finish-ride"].tap()
        app.buttons["Discard strength"].firstMatch.tap()
        XCTAssertTrue(app.buttons["start-ride"].waitForExistence(timeout: 5))
    }
}
