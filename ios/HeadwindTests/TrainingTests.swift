import Foundation
import Testing
@testable import Headwind

/// Planned workouts (Shared/Training.swift): the server's page, the steps through a recording, and the warning about the target.
@MainActor
struct TrainingTests {
    private final class Here {}

    private func page(_ name: String = "training") throws -> TrainingPage {
        let url = try #require(Bundle(for: Here.self).url(forResource: name, withExtension: "json"))
        return try JSONDecoder.headwind.decode(TrainingPage.self, from: Data(contentsOf: url))
    }

    private func intervals() throws -> PlannedWorkout { try #require(page().workouts.first { $0.title == "Threshold intervals" }) }

    @Test func theServersPageIsRead() throws {
        let page = try page()
        #expect(page.weeks.map(\.title) == ["This week", "Next week"] && page.suggestions.count == 1)
        #expect(page.weeks.map(\.other) == ["Other training this week: Mountain bike ride, with a load of 110.", nil])
        let w = try intervals()
        #expect(w.steps.count == 10 && w.outline.count == 5 && w.recordAs == .ride && w.isOpen)
        #expect(w.steps[1].target?.low == 190 && w.steps[1].target?.unit == "W" && w.steps[0].target == nil)
        let done = try #require(page.workouts.first { $0.title == "Easy run" })
        var commute = w
        commute.status = "partly"
        #expect(commute.isOpen)
        #expect(done.status == "done" && !done.isOpen && done.steps[0].target?.low == nil)
        #expect(try JSONDecoder().decode(TrainingPage.self, from: JSONEncoder().encode(page)) == page)      // as the phone and the Watch keep it
        let goals = try #require(page.plan?.goals)
        #expect(goals.map(\.title) == ["Autumn 10K · 28 days to go", "Raise the FTP"] && goals[0].lines[0].label == "Predicted time")
        #expect(goals[0].lines[0].pct == nil && goals[1].lines[0].pct == 50 && goals[1].lines[0].hint == nil)
        let pending = try self.page("training_pending")
        #expect(pending.pending && pending.form == nil && pending.workouts.count == 4)
        #expect(page.start == nil && pending.start?.actions.map(\.url) == ["/training/plan", "/training/builder"])
        var later = page
        #expect(!page.coming.isEmpty && page.coming.allSatisfy { $0.day == page.today && !$0.skipped })
        later.today = "2099-01-01"
        #expect(later.coming.isEmpty)
    }

    @Test func aPlannedSportIsTheNearestThatTheAppsRecord() {
        #expect(Sport(planned: "GravelRide") == .gravelRide && Sport(planned: "Handcycle Ride") == .ride && Sport(planned: "PoolSwim") == .poolSwim)
        #expect(Sport(planned: "VirtualRide") == .indoorRide && Sport(planned: "WeightTraining") == .strength && Sport(planned: "Kayaking") == nil)
        #expect(Sport.ride.suits(.gravelRide) && Sport.run.suits(.trailRun) && Sport.strength.suits(.workout))       // what the iPhone records them as
        #expect(Sport.indoorRide.suits(.ride) && !Sport.run.suits(.ride))
    }

    @Test func eachStepEndsAtItsTimeAndTheNextOneStarts() throws {
        var run = WorkoutRun(workout: try intervals())
        #expect(run.update(elapsed: 599, distance: 4000) == nil && run.left == .time(1))
        #expect(run.update(elapsed: 600.4, distance: 4010) == .step(run.workout.steps[1]))
        #expect(run.index == 1 && run.startedAt == 600)                                 // from the end of the step, thus no time is lost
        run.extend()
        #expect(run.update(elapsed: 901, distance: 6000) == nil && run.left == .time(59))
        #expect(run.skip() == .step(run.workout.steps[2]) && run.startedAt == 901)
        #expect(run.left == .time(120))                                                 // the added minute was for that step only
    }

    @Test func afterATimeAsleepItIsAtTheCorrectStep() throws {
        var run = WorkoutRun(workout: try intervals())
        #expect(run.update(elapsed: 600 + 300 + 120 + 10, distance: 0) == .step(run.workout.steps[3]))
        #expect(run.index == 3 && run.left == .time(290))
        #expect(run.update(elapsed: 9999, distance: 0) == .finished)
        #expect(run.isFinished && run.left == nil && run.skip() == nil && run.update(elapsed: 10_000, distance: 0) == nil)
    }

    @Test func aStepWithADistanceEndsThereAndRepetitionsEndByHand() throws {
        var run = WorkoutRun(workout: try #require(page().workouts.first { $0.title == "Kilometre repeats" }))
        _ = run.update(elapsed: 600, distance: 1500)
        #expect(run.left == .distance(1000))
        #expect(run.update(elapsed: 850, distance: 2499) == nil)
        #expect(run.update(elapsed: 860, distance: 2503) == .step(run.workout.steps[2]))
        #expect(run.startedMetres == 2500 && run.startedAt == 860)
        var legs = WorkoutRun(workout: try #require(page().workouts.first { $0.title == "Legs" }))
        #expect(legs.update(elapsed: 5000, distance: 0) == nil && legs.left == .byHand && legs.upcoming().isEmpty)
        #expect(legs.skip() == .finished)
    }

    @Test func theChangesToComeAreKnownWhileTheyDependOnTimeOnly() throws {
        var run = WorkoutRun(workout: try intervals())
        _ = run.update(elapsed: 100, distance: 0)
        run.extend()
        let next = run.upcoming()
        #expect(next.count == 10 && next[0].after == 560 && next[1].after == 860 && next.last?.event == .finished)
        let byDistance = WorkoutRun(workout: try #require(page().workouts.first { $0.title == "Kilometre repeats" }))
        #expect(byDistance.upcoming().count == 1)                                       // then a distance: no time is known
    }

    // Strength and calisthenics, set by set (training_exercises.json: the reply of api 37)

    private func push() throws -> PlannedWorkout {
        let url = try #require(Bundle(for: Here.self).url(forResource: "training_exercises", withExtension: "json"))
        return try JSONDecoder.headwind.decode(PlannedWorkout.self, from: Data(contentsOf: url))
    }

    @Test func aSetShowsItsNumberItsUsualTimeAndWhatIsNext() throws {
        var run = WorkoutRun(workout: try push())
        _ = run.update(elapsed: 40, distance: 0)
        _ = run.update(elapsed: 52, distance: 0)
        #expect(run.step?.label == "Press-up" && run.step?.round == "Set 1 of 2" && run.leftText(Units(system: "metric")) == "10 repetitions")
        #expect(run.usualLeft == 28 && run.next?.label == "Rest" && run.afterRest?.words == "Plank, 30 s, set 1 of 2" && run.exercise?.id == "press_up")
        #expect(run.totalLeft == 385 - 52 && run.totalLeftText == "about 5:33 left" && run.skipWords == "Done")
        #expect(run.update(elapsed: 300, distance: 0) == nil && run.left == .byHand && run.usualLeft == 0)              // it does not end by itself
        _ = run.skip()
        #expect(run.exercise?.id == "plank" && run.left == .time(40))                                                   // the exercise to come
        let old = WorkoutRun(workout: try #require(page().workouts.first { $0.title == "Legs" }))
        #expect(old.totalLeft == nil && old.progress == nil && old.usualLeft == nil && old.exercise == nil)             // an older server
    }

    @Test func withTheTimerTheRepetitionsEndByThemselves() throws {
        var run = WorkoutRun(workout: try push(), handsFree: true)
        _ = run.update(elapsed: 40, distance: 0)
        #expect(run.left == .time(40) && run.upcoming().count == 9)
        run.extend()
        #expect(run.left == .time(100))
        #expect(run.update(elapsed: 446, distance: 0) == .finished)
    }

    @Test func backStartsTheStepAgainAndThenTheOneBeforeIt() throws {
        var run = WorkoutRun(workout: try push())
        #expect(run.back() != nil && run.index == 0)
        _ = run.update(elapsed: 40, distance: 0)
        _ = run.update(elapsed: 60, distance: 0)
        _ = run.back()
        #expect(run.index == 1 && run.startedAt == 60)
        _ = run.back()
        #expect(run.index == 0 && run.left == .time(40))
        while !run.isFinished { _ = run.skip() }
        #expect(run.back() == run.workout.steps.last.map(WorkoutRun.Event.step))
    }

    @Test func theLastThreeSecondsAndTheMiddleOfASideAreTold() throws {
        var run = WorkoutRun(workout: try push()), told: [Int: WorkoutRun.Cue] = [:]
        for s in 1...40 {
            let before = run
            _ = run.update(elapsed: Double(s), distance: 0)
            told[s] = run.cue(since: before)
        }
        #expect(told == [20: .halfway, 37: .tick, 38: .tick, 39: .tick])            // the change of step has its own sound
    }

    @Test func theTimerForRepetitionsStaysSelected() throws {
        let defaults = try #require(UserDefaults(suiteName: UUID().uuidString))
        WorkoutGuide(defaults: defaults).handsFree = true
        let guide = WorkoutGuide(defaults: defaults), id = UUID()
        guide.choose(try push())
        guide.begin(recording: id, sport: .strength)
        #expect(guide.handsFree && guide.run?.handsFree == true)
        guide.end(recording: id)
    }

    @Test func theFigureOfAnExerciseMovesFromFrameToFrameAndBack() {
        let arm = { (y: Double) in [[120, 40], [120, 80, 100, y]] }
        var figure = ExercisePicture(width: 240, height: 220, frameMs: 1000, still: [.init(part: "place", width: 4, points: [0, 200, 240, 200])],
                                     lines: [.init(part: "body", width: 30), .init(part: "body", width: 8)], frames: [arm(100), arm(140)])
        #expect((0...4).map { figure.at(ms: Double($0) * 500).last?.points[3] } == [100, 120, 140, 120, 100])
        #expect(figure.at(ms: 0).first?.part == "place")
        #expect(figure.top == 17)                                                 // the head starts 25 below the top, with 8 to spare
        figure.frames = [arm(100)]
        #expect(figure.at(ms: 700).last?.points[3] == 100)                          // a hold has one frame
    }

    private let power = PlannedWorkout.Target(metric: "power", text: "190–210 W", low: 190, high: 210, unit: "W")
    private let heart = PlannedWorkout.Target(metric: "hr", text: "150–160 bpm", low: 150, high: 160, unit: "bpm")

    @Test func aWarningComesAfterTenSecondsOutOfTheRangeAndNotMoreThanTwiceAMinute() {
        var check = TargetCheck()
        var warned: [Int] = []
        for s in 0...70 where check.update(value: 150, target: power, into: Double(s)) == .low { warned.append(s) }
        #expect(warned == [15, 45])
        #expect(check.update(value: 200, target: power, into: 71) == nil && check.side == .inside)
        #expect(TargetCheck.side(of: 186, in: power) == .inside && TargetCheck.side(of: 183, in: power) == .low)        // 3% of room
        var slow = TargetCheck()
        #expect(!(0..<60).contains { slow.update(value: 120, target: heart, into: Double($0)) != nil })                 // heart rate is slow
        #expect(slow.update(value: 120, target: heart, into: 60) == .low)
        var none = TargetCheck()
        #expect(none.update(value: nil, target: power, into: 60) == nil && none.side == nil)
    }

    @Test func theGaugeHasTheTargetInItsMiddleThird() throws {
        let at = { (v: Double) in TargetCheck.position(of: v, in: self.power) ?? -1 }
        #expect(abs(at(200) - 0.5) < 0.001 && abs(at(190) - 1.0 / 3) < 0.001 && abs(at(210) - 2.0 / 3) < 0.001 && at(0) == 0 && at(900) == 1)
        #expect(TargetCheck.position(of: 5, in: .init(metric: "effort", text: "effort 7 of 10")) == nil)
    }

    private func guide() throws -> WorkoutGuide { WorkoutGuide(defaults: try #require(UserDefaults(suiteName: UUID().uuidString))) }

    @Test func aRecordingDoesTheChosenWorkoutOfItsSportOneTime() throws {
        let guide = try guide(), w = try intervals(), id = UUID()
        var told: [WorkoutRun.Event] = [], plans: [Bool] = []
        guide.onEvent = { told.append($0) }
        guide.onPlan = { plans.append($0 != nil) }
        guide.choose(w)
        guide.begin(recording: UUID(), sport: .run)
        #expect(guide.run == nil && guide.workout(for: .indoorRide)?.id == w.id)
        guide.begin(recording: id, sport: .indoorRide)
        guide.take(.init(elapsed: 10, distance: 0, running: true))
        guide.take(.init(elapsed: 10, distance: 0, running: false))                     // paused: no notifications while it is
        guide.take(.init(elapsed: 11, distance: 0, running: true))
        #expect(plans == [true, false, true])
        guide.take(.init(elapsed: 601, distance: 0, running: true))
        #expect(told.count == 1 && guide.run?.index == 1)
        guide.end(recording: id)
        #expect(guide.run == nil && guide.chosen == nil && plans.last == false)
    }

    @Test func aWorkoutChosenYesterdayIsNotForToday() throws {
        let guide = try guide()
        guide.choose(try intervals(), at: Date(timeIntervalSinceNow: -26 * 3600))
        #expect(guide.chosen == nil)
    }

    @Test func theWorkoutGoesWithTheUploadAndThroughACrash() throws {
        var summary = RideSummary(start: .now, distance: 1000, movingTime: 300, elapsedTime: 300, elevationGain: 0, sport: .ride)
        summary.workoutId = 7
        #expect(Uploader.destination(summary: summary, id: UUID(), name: "Ride").fields["workout_id"] == "7")
        #expect(Uploader.sessionBody(summary: summary, id: UUID(), name: "Ride").workout_id == 7)
        #expect(RideSummary(dictionary: summary.dictionary)?.workoutId == 7)                                             // from the Watch
        #expect(try JSONDecoder().decode(RideSummary.self, from: JSONEncoder().encode(summary)).workoutId == 7)
        let journal = RideJournal(url: FileManager.default.temporaryDirectory.appending(path: UUID().uuidString))
        journal.begin(start: .now, sport: .yoga, workoutId: 7)
        journal.note(.init(at: .now, active: 120))
        #expect(journal.load().map { RideJournal.summary(of: $0).workoutId } == 7)
        journal.clear()
    }

    @Test func theWatchGetsTheOpenWorkoutsOfTodayAndTomorrow() throws {
        let day = try Date("2026-12-22T12:00:00Z", strategy: .iso8601)
        let data = try #require(WatchBridge.workoutsData(page().workouts, at: day))
        #expect(try JSONDecoder().decode([PlannedWorkout].self, from: data).map(\.title) == ["Threshold intervals"])     // the run is done
        #expect(TrainingDay.name("2026-12-29").contains("29"))
    }
}
