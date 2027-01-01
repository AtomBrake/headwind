import XCTest

/// Records a short ride and a short run on the Watch simulator, checking the map page each has after its figures, and a strength
/// session, which has no map page. Run with a simulated route on the Watch, e.g.
///     xcrun simctl location <watch> start --speed=8 51.4545,-2.5879 51.4645,-2.5879
/// (a longer one for the whole suite, in ios/README.md: the map tests fail once it has ended) and a paired iPhone simulator with the Headwind app paired to a server to see the ride arrive and upload.
///
/// On a simulator that has never granted Headwind Health access, the first test pages through Apple's permission sheet
/// itself: its buttons are list cells that load only once scrolled into view, and its last page wants a "how far back"
/// choice before Done works.
@MainActor
final class WatchRecordRideUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    func testRecordARideOnTheWatch() throws {
        let app = launch()
        try startRecording(app, sport: "Ride")
        snapshot(app, "w2-riding")

        try checkMapPage(app, name: "ride")
        checkCrownAndBackground(app, name: "ride")
        app.swipeRight()   // back to the figures
        endRecording(app)
    }

    /// A run has the map page too, with its pace over the map.
    func testMapPageOnARun() throws {
        let app = launch()
        try startRecording(app, sport: "Run")
        try checkMapPage(app, name: "run")
        let pace = app.staticTexts.matching(NSPredicate(format: "label ENDSWITH %@ OR label ENDSWITH %@", "/km", "/mi")).firstMatch
        XCTAssertTrue(pace.exists, "No pace over the run's map")
        app.swipeRight()
        endRecording(app)
    }

    /// A timed-only session keeps two pages: controls and figures, no map.
    func testNoMapPageForStrength() throws {
        let app = launch()
        try startRecording(app, sport: "Strength")
        snapshot(app, "strength-figures")
        app.swipeLeft()
        Thread.sleep(forTimeInterval: 1)
        XCTAssertFalse(app.descendants(matching: .any)["watch-map-page"].exists, "A timed-only session has no map page")
        XCTAssertTrue(clock(app).exists, "Swiping left from the figures should stay on them")
        endRecording(app)
    }

    /// The server's list of sports, as the phone sends it: a family that the Watch's own short list doesn't have, and a sport of it recorded. The
    /// list comes from the launch arguments, where UserDefaults also looks for what the phone sent (PhoneLink).
    func testASportFromTheServersList() throws {
        let json = #"[{"key":"ride","label":"Rides","icon":"🚴","sports":[{"sport":"Ride","label":"Road ride"},{"sport":"GravelRide","label":"Gravel ride"}]},"#
            + #"{"key":"water","label":"Water sports","icon":"🏄","sports":[{"sport":"Surf","label":"Surf"},{"sport":"Kayak","label":"Kayak"},"#
            + #"{"sport":"NotKnownYet","label":"Not known yet"}]}]"#
        let app = launch(arguments: ["-sport-families", "<" + Data(json.utf8).map { String(format: "%02x", $0) }.joined() + ">"])
        try startRecording(app, sport: "Kayak")
        XCTAssertFalse(app.buttons["watch-sport-NotKnownYet"].exists)
        endRecording(app)
    }

    /// Locked with Lock on the controls page: the figures show, no swipe leaves them, and holding the lock unlocks. The one page has no use for the crown.
    func testLockTheScreen() throws {
        let app = launch()
        try startRecording(app, sport: "Strength")
        lock(app)
        snapshot(app, "locked")
        XCTAssertTrue(onScreen(clock(app), app), "The figures don't show after Lock")
        app.swipeRight()
        Thread.sleep(forTimeInterval: 1)
        XCTAssertFalse(onScreen(app.buttons["watch-end-ride"], app), "A swipe went to the controls while locked")
        unlock(app)
        endRecording(app)
    }

    /// Locked, the crown goes from the figures to the map and back, and stops there. Unlocked, a swipe works again.
    func testTheCrownChangesThePageWhileLocked() throws {
        let app = launch()
        try startRecording(app, sport: "Ride")
        lock(app)
        let map = app.staticTexts["watch-map-distance"]
        XCTAssertFalse(onScreen(map, app), "The figures don't show after Lock")
        XCUIDevice.shared.rotateDigitalCrown(delta: 1)
        Thread.sleep(forTimeInterval: 2)
        snapshot(app, "locked-map")
        XCTAssertTrue(onScreen(map, app), "The crown didn't go to the map")
        app.swipeRight()
        Thread.sleep(forTimeInterval: 1)
        XCTAssertTrue(onScreen(map, app), "A swipe changed the page while locked")
        app.tap()                                       // shows the lock, and the crown still works after a touch
        Thread.sleep(forTimeInterval: 6)
        XCTAssertFalse(app.descendants(matching: .any)["watch-unlock"].exists, "The lock stayed on the screen")
        XCUIDevice.shared.rotateDigitalCrown(delta: -3)
        Thread.sleep(forTimeInterval: 2)
        snapshot(app, "locked-figures")
        XCTAssertFalse(onScreen(map, app), "The crown didn't go back to the figures")
        XCTAssertFalse(onScreen(app.buttons["watch-end-ride"], app), "The crown went to the controls")
        unlock(app)
        endRecording(app)
    }

    private func lock(_ app: XCUIApplication) {
        app.swipeRight()   // controls page
        let lock = app.buttons["watch-lock"]
        XCTAssertTrue(lock.waitForExistence(timeout: 5), "No Lock on the controls page")
        for _ in 0..<4 where !lock.isHittable { app.swipeUp() }
        snapshot(app, "lock-controls")
        lock.tap()
        XCTAssertTrue(app.descendants(matching: .any)["watch-locked"].waitForExistence(timeout: 5), "Lock didn't lock")
        Thread.sleep(forTimeInterval: 1)
    }

    private func unlock(_ app: XCUIApplication) {
        app.tap()
        let hold = app.descendants(matching: .any)["watch-unlock"]
        XCTAssertTrue(hold.waitForExistence(timeout: 3), "A tap didn't show the lock")
        snapshot(app, "locked-tapped")
        hold.press(forDuration: 1.5)
        XCTAssertTrue(app.descendants(matching: .any)["watch-locked"].waitForNonExistence(timeout: 3), "Holding the lock didn't unlock")
    }

    /// The lock lies over the pages, so isHittable is false for all of them.
    private func onScreen(_ element: XCUIElement, _ app: XCUIApplication) -> Bool {
        element.exists && app.frame.contains(CGPoint(x: element.frame.midX, y: element.frame.midY))
    }

    /// A strength workout, set by set: repetitions wait for Done, a rest counts down, and Back goes to the set again.
    func testAStrengthWorkoutSetBySet() throws {
        let day = Date.now.formatted(.iso8601.year().month().day().dateSeparator(.dash))
        let set = { (n: Int) in #"{"kind":"work","label":"Press-up","text":"10 repetitions","amount":"10 repetitions","round":"Set \#(n) of 2","reps":10,"aboutSecs":40,"exercise":"press_up"}"# }
        let rest = #"{"kind":"recovery","label":"Rest","text":"40 s","amount":"40 s","secs":40,"aboutSecs":40}"#
        let json = #"[{"id":9002,"day":"\#(day)","sport":"Strength","sportLabel":"Strength","title":"Push","important":false,"hard":false,"#
            + #""secs":120,"load":3,"status":"today","statusText":"Today","skipped":false,"canUndo":false,"outline":[],"steps":[\#(set(1)),\#(rest),\#(set(2))],"#
            + #""exercises":[{"id":"press_up","name":"Press-up","muscles":"Chest, triceps, core","how":"Lower your chest to the floor, then push up."}]}]"#
        let app = XCUIApplication()
        app.launchArguments += ["-planned-workouts", "<" + Data(json.utf8).map { String(format: "%02x", $0) }.joined() + ">"]
        app.launch()
        let picker = app.buttons["watch-workout-picker"]
        for _ in 0..<6 where !(picker.exists && picker.isHittable) { app.swipeUp() }
        picker.tap()
        XCTAssertTrue(app.switches["watch-hands-free"].waitForExistence(timeout: 5), "No timer for repetitions")
        app.buttons["watch-workout-9002"].tap()
        let start = app.buttons["watch-start-ride"]
        for _ in 0..<6 where !(start.exists && start.isHittable) { app.swipeDown() }
        start.tap()
        let step = app.staticTexts["watch-step"]
        waitUntilItRuns(app, sport: "Strength", showing: step)
        XCTAssertEqual(app.staticTexts["watch-step-left"].label, "10 repetitions")
        XCTAssertTrue(app.staticTexts["watch-workout-total-left"].exists, "No time for all the workout")
        checkFirstScreen(app)
        snapshot(app, "strength-set")
        press("watch-step-skip", in: app)
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "identifier == 'watch-step' AND label == 'Rest'")).firstMatch.waitForExistence(timeout: 5))
        app.swipeDown()
        checkFirstScreen(app)
        snapshot(app, "strength-rest")
        press("watch-step-back", in: app)               // more than 3 seconds in the rest starts it again, and the second press goes back
        press("watch-step-back", in: app)
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "identifier == 'watch-step' AND label == 'Press-up'")).firstMatch.waitForExistence(timeout: 5))
        app.terminate()
        _ = launch()                                    // discards it
    }

    /// A planned workout: chosen on the start screen, its steps change at their time, by hand and with a minute added. The workout comes from
    /// the launch arguments, where UserDefaults also looks for what the phone sent (WatchWorkouts).
    func testAPlannedWorkoutOnTheWatch() throws {
        let day = Date.now.formatted(.iso8601.year().month().day().dateSeparator(.dash))
        func step(_ kind: String, _ label: String, _ secs: Int, target: String = "") -> String {
            #"{"kind":"\#(kind)","label":"\#(label)","text":"\#(secs) s","secs":\#(secs)\#(target)}"#
        }
        let hold = #","target":{"metric":"hr","text":"140–150 bpm","low":140,"high":150,"unit":"bpm"}"#
        let steps = [step("warmup", "Warm-up", 45), step("work", "Work", 60, target: hold), step("cooldown", "Cool-down", 60)].joined(separator: ",")
        let json = #"[{"id":9001,"day":"\#(day)","sport":"VirtualRide","sportLabel":"Indoor ride","title":"Short test","important":false,"hard":false,"#
            + #""secs":165,"load":3,"status":"today","statusText":"Today","skipped":false,"canUndo":false,"outline":[],"steps":[\#(steps)]}]"#
        let app = XCUIApplication()
        app.launchArguments += ["-planned-workouts", "<" + Data(json.utf8).map { String(format: "%02x", $0) }.joined() + ">"]
        app.launch()

        let picker = app.buttons["watch-workout-picker"]
        for _ in 0..<6 where !(picker.exists && picker.isHittable) { app.swipeUp() }
        XCTAssertTrue(picker.exists, "No planned workout on the start screen")
        picker.tap()
        let row = app.buttons["watch-workout-9001"]
        XCTAssertTrue(row.waitForExistence(timeout: 5), "The workout is not in the list")
        snapshot(app, "workout-list")
        row.tap()
        let start = app.buttons["watch-start-ride"]
        for _ in 0..<6 where !(start.exists && start.isHittable) { app.swipeDown() }
        start.tap()
        let step = app.staticTexts["watch-step"]
        waitUntilItRuns(app, sport: "Indoor ride", showing: step)
        XCTAssertEqual(step.label, "Warm-up")
        snapshot(app, "workout-first-step")
        let second = app.staticTexts.matching(NSPredicate(format: "identifier == 'watch-step' AND label == 'Work'")).firstMatch
        XCTAssertTrue(second.waitForExistence(timeout: 70), "The second step did not start by itself")
        checkFirstScreen(app)
        snapshot(app, "workout-second-step")
        press("watch-step-extend", in: app)
        app.swipeDown()
        let left = app.staticTexts["watch-step-left"]
        XCTAssertTrue(left.label.hasPrefix("1:"), "One minute was not added: \(left.label)")
        press("watch-step-skip", in: app)
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "identifier == 'watch-step' AND label == 'Cool-down'")).firstMatch.waitForExistence(timeout: 5))
        press("watch-step-skip", in: app)
        XCTAssertTrue(app.descendants(matching: .any)["watch-workout-done"].firstMatch.waitForExistence(timeout: 5), "The workout did not end")
        snapshot(app, "workout-done")
        app.swipeRight()
        endRecording(app)
    }

    /// Without a scroll: what is left, the button for the next step, and the next step.
    private func checkFirstScreen(_ app: XCUIApplication) {
        let left = app.staticTexts["watch-step-left"].frame, skip = app.buttons["watch-step-skip"].frame, next = app.staticTexts["watch-step-next"].frame
        let screen = app.frame
        XCTAssertTrue(screen.contains(left) && screen.contains(skip) && screen.contains(next), "Not all on the first screen: \(left), \(skip), \(next) in \(screen)")
        XCTAssertFalse(left.intersects(skip) || next.intersects(skip), "The button covers a text: \(left), \(skip), \(next)")
    }

    private func press(_ id: String, in app: XCUIApplication) {
        let button = app.buttons[id]
        for _ in 0..<4 where !(button.exists && button.isHittable) { app.swipeUp() }
        button.tap()
    }

    /// The start screen's Send log to iPhone hands the log to the system's queue, and says so.
    func testSendTheLogToTheIPhone() throws {
        let app = launch()
        let send = app.buttons["watch-send-log"]
        for _ in 0..<8 where !(send.exists && send.isHittable) { app.swipeUp() }
        XCTAssertTrue(send.exists, "No Send log to iPhone on the start screen")
        send.tap()
        let state = app.staticTexts["watch-log-state"]
        for _ in 0..<3 where !state.waitForExistence(timeout: 3) { app.swipeUp() }
        XCTAssertTrue(state.exists, "It doesn't say what became of the log")
        snapshot(app, "log-sent")
    }

    /// The app stops mid-ride: the next launch offers what was recorded, and nothing once that has been saved.
    func testARideCutOffIsOfferedAgain() throws {
        let app = launch()
        try startRecording(app, sport: "Ride")
        Thread.sleep(forTimeInterval: 15)
        app.terminate()

        app.launch()
        let save = app.buttons["Save"]
        XCTAssertTrue(save.waitForExistence(timeout: 10), "The unfinished ride isn't offered")
        snapshot(app, "recovered")
        save.tap()
        XCTAssertTrue(save.waitForNonExistence(timeout: 5), "Save didn't take it")
        app.terminate()
        app.launch()
        XCTAssertTrue(app.buttons["watch-start-ride"].waitForExistence(timeout: 10))
        XCTAssertFalse(save.exists, "A saved ride is offered again")
    }

    /// With no phone in reach, the Watch uploads a ride itself after the time it gives the phone: 5 s here, not its usual 45. Needs a server and a token
    /// (TEST_RUNNER_HW_SERVER, TEST_RUNNER_HW_TOKEN); the app leaves its link to the phone off (PhoneLink.init).
    func testTheWatchUploadsARideItself() throws {
        let env = ProcessInfo.processInfo.environment
        guard let server = env["HW_SERVER"], let token = env["HW_TOKEN"] else { throw XCTSkip("Set TEST_RUNNER_HW_SERVER and TEST_RUNNER_HW_TOKEN.") }
        let app = launch(["HW_WATCH_SERVER": server, "HW_WATCH_TOKEN": token, "HW_WATCH_GRACE": "5"])
        try startRecording(app, sport: "Ride")
        Thread.sleep(forTimeInterval: 15)
        app.swipeRight()
        app.buttons["watch-end-ride"].tap()
        XCTAssertTrue(app.buttons["Done"].waitForExistence(timeout: 30), "No summary after ending")
        let uploaded = app.staticTexts["Uploaded to Headwind"]
        for _ in 0..<24 where !uploaded.waitForExistence(timeout: 5) { app.activate() }      // the screen would sleep, and the app with it
        snapshot(app, "uploaded-itself")
        XCTAssertTrue(uploaded.exists, "The Watch didn't upload the ride")
        app.buttons["Done"].tap()
        app.terminate()
        app.launch()                                        // finished normally: nothing left to offer
        XCTAssertTrue(app.buttons["watch-start-ride"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["Save"].exists, "A finished ride is offered again")
    }

    // MARK: - Steps

    private func launch(_ environment: [String: String] = [:], arguments: [String] = []) -> XCUIApplication {
        let app = XCUIApplication()
        // The Watch keeps a chosen workout for the day. An argument hides the one that another test chose: it would add a page to this recording.
        app.launchArguments += ["-workout-chosen", "none"] + arguments
        app.launchEnvironment = environment
        app.launch()
        // A ride left over from an earlier run would show its recovery prompt first.
        if app.buttons["Discard"].waitForExistence(timeout: 2) { app.buttons["Discard"].tap() }
        return app
    }

    private func clock(_ app: XCUIApplication) -> XCUIElement {
        app.staticTexts.matching(NSPredicate(format: "label MATCHES %@", "^[0-9]+:[0-9]{2}$")).firstMatch
    }

    /// Picks the sport (remembered between launches, so always picked) and starts it, accepting any permission sheets on the way.
    private func startRecording(_ app: XCUIApplication, sport: String) throws {
        let start = app.buttons["watch-start-ride"]
        XCTAssertTrue(start.waitForExistence(timeout: 10))
        let picker = app.buttons["watch-sport-picker"]
        XCTAssertTrue(picker.waitForExistence(timeout: 5))
        picker.tap()
        // The families, with the sports of one under it: open the sport's family unless it is open, then tap the sport.
        let (family, name) = Self.rows[sport] ?? ("", "")
        let choice = app.buttons["watch-sport-\(name)"], heading = app.buttons["watch-family-\(family)"]
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH 'watch-family-'")).firstMatch.waitForExistence(timeout: 5))
        Thread.sleep(forTimeInterval: 1)
        if !choice.exists {
            scroll(app, to: heading)
            if (heading.value as? String) != "Open" { heading.tap() }
            _ = choice.waitForExistence(timeout: 3)
        }
        scroll(app, to: choice)
        snapshot(app, "sports-\(family)")
        choice.tap()
        XCTAssertTrue(start.waitForExistence(timeout: 5))
        XCTAssertTrue(picker.label.hasSuffix(sport), "Picked \(picker.label), not \(sport)")
        snapshot(app, "w1-start-\(sport.lowercased())")
        start.tap()
        waitUntilItRuns(app, sport: sport, showing: clock(app))
    }

    /// Each sport these tests record: its family, and its name on the server.
    private static let rows = ["Ride": ("ride", "Ride"), "Run": ("run", "Run"), "Strength": ("gym", "Strength"), "Kayak": ("water", "Kayak")]

    /// The list loads its rows as they scroll into view, so one further down isn't there until scrolled to. Down first, then back up.
    private func scroll(_ app: XCUIApplication, to row: XCUIElement) {
        for i in 0..<24 where !(row.exists && row.isHittable) { i < 10 ? app.swipeUp() : app.swipeDown() }
        XCTAssertTrue(row.exists && row.isHittable, "No \(row.identifier) in the sport list")
    }

    /// Accept any permission sheets until the recording shows `metrics`.
    private func waitUntilItRuns(_ app: XCUIApplication, sport: String, showing metrics: XCUIElement) {
        // First run: Health and location permission sheets. Accept whatever appears until the ride is running.
        let deadline = Date().addingTimeInterval(180)   // the Health sheet has several pages
        let carousel = XCUIApplication(bundleIdentifier: "com.apple.Carousel")
        // Start is disabled while a ride is starting, then goes. One query for both: reading isEnabled fails the test if it goes in between.
        let ready = app.buttons.matching(NSPredicate(format: "identifier == 'watch-start-ride' AND enabled == true")).firstMatch
        var round = 0
        var pickedHistory = false
        while !metrics.exists && Date() < deadline {
            round += 1
            if round % 5 == 1 { snapshot(app, "w1-waiting-\(round)") }
            let alert = carousel.alerts.firstMatch
            if alert.exists {
                // The Health sheet is a list that loads its rows as they scroll into view, its buttons (cells, not buttons) at the
                // bottom: switch on what's showing, scroll to the end, then press whatever moves it on.
                for toggle in carousel.switches.allElementsBoundByIndex where toggle.isHittable && (toggle.value as? String) == "0" {
                    toggle.tap()
                }
                for _ in 0..<3 { alert.swipeUp() }
                // Read access ends by asking how far back: Done stays greyed until one is picked. ("Full History" before watchOS 27.2.)
                let history = carousel.descendants(matching: .any)
                    .matching(NSPredicate(format: "label == 'Full History' OR label CONTAINS[c] 'and future data'")).firstMatch
                if !pickedHistory, history.exists, history.isHittable {
                    history.tap()
                    pickedHistory = true
                    continue
                }
                let labels = ["Allow While Using App", "Review", "Turn On All", "Allow All", "Next", "Continue", "Allow", "Done"]
                let controls = labels.map { carousel.descendants(matching: .any).matching(NSPredicate(format: "label == %@", $0)).firstMatch }
                    + [carousel.descendants(matching: .any)["UIA.Health.WatchAuthSheet.ConfigureCell.Button"]]   // the sheet's own, whatever it says
                if let control = controls.first(where: { $0.exists && $0.isHittable }) { control.tap() }
            } else if round > 3 && ready.exists && ready.isHittable {      // the tap was lost
                ready.tap()
            }
            Thread.sleep(forTimeInterval: 1)
        }
        XCTAssertTrue(metrics.exists, "The \(sport.lowercased()) never started")
    }

    /// From the figures, the third page: the map with its figures, once the simulated route has moved the distance on from nought.
    private func checkMapPage(_ app: XCUIApplication, name: String) throws {
        app.swipeLeft()
        let map = app.descendants(matching: .any)["watch-map-page"]
        XCTAssertTrue(map.waitForExistence(timeout: 5), "No map page after the figures")
        XCTAssertTrue(app.staticTexts["watch-map-distance"].exists, "No distance over the map")
        let moved = app.staticTexts.matching(NSPredicate(format: "identifier == 'watch-map-distance' AND label MATCHES '.*[1-9].*'")).firstMatch
        XCTAssertTrue(moved.waitForExistence(timeout: 60), "The distance stayed at nought: is the Watch being given a moving location?")
        Thread.sleep(forTimeInterval: 2)   // tiles, for the picture
        snapshot(app, "map-\(name)")
    }

    /// On the map page: the crown zooms it, and it survives the app going to the background. Slow, so one sport does it for all.
    private func checkCrownAndBackground(_ app: XCUIApplication, name: String) {
        let map = app.descendants(matching: .any)["watch-map-page"]
        XCUIDevice.shared.rotateDigitalCrown(delta: 3)
        Thread.sleep(forTimeInterval: 1)
        snapshot(app, "map-\(name)-crown-in")
        XCUIDevice.shared.rotateDigitalCrown(delta: -6)
        Thread.sleep(forTimeInterval: 1)
        snapshot(app, "map-\(name)-crown-out")
        // Away and back: the page rests, then follows again.
        XCUIDevice.shared.press(.home)
        Thread.sleep(forTimeInterval: 2)
        app.activate()
        XCTAssertTrue(map.waitForExistence(timeout: 10), "The map page went away after the app was in the background")
        Thread.sleep(forTimeInterval: 2)
        snapshot(app, "map-\(name)-back")
        app.swipeLeft()   // the last page: stays on the map
        XCTAssertTrue(map.exists)
    }

    private func endRecording(_ app: XCUIApplication) {
        app.swipeRight()   // controls page
        let end = app.buttons["watch-end-ride"]
        XCTAssertTrue(end.waitForExistence(timeout: 5))
        snapshot(app, "w3-controls")
        end.tap()
        XCTAssertTrue(app.buttons["Done"].waitForExistence(timeout: 30), "No summary after ending")
        Thread.sleep(forTimeInterval: 3)
        snapshot(app, "w4-summary")
        app.buttons["Done"].tap()
    }

    private func snapshot(_ app: XCUIApplication, _ name: String) {
        let attachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}
