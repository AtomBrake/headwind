package io.github.atombrake.headwind.core

import io.github.atombrake.headwind.core.TargetCheck.Side
import io.github.atombrake.headwind.core.WorkoutGuide.Reading
import io.github.atombrake.headwind.core.WorkoutRun.Event
import io.github.atombrake.headwind.core.WorkoutRun.Left
import io.github.atombrake.headwind.ui.signed
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.cancel
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.serializer
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.time.LocalDate
import java.util.UUID

/** The cases of TrainingTests of the iPhone, with the same replies of the server. */
class TrainingTest {
    @get:Rule val folder = TemporaryFolder()
    private val scope = CoroutineScope(Dispatchers.Unconfined)

    @After fun stop() = scope.cancel()

    private fun reply(name: String) = requireNotNull(javaClass.classLoader!!.getResourceAsStream("$name.json")).readBytes()
    private fun page(name: String = "training") = ApiClient.reply(reply(name), 200, serializer<TrainingPage>())
    private fun workout(title: String) = page().workouts.first { it.title == title }
    private val intervals get() = workout("Threshold intervals")

    @Test fun theServersPageIsRead() {
        val page = page()
        assertEquals(listOf("This week", "Next week"), page.weeks.map { it.title })
        assertEquals(1, page.suggestions.size)
        assertEquals(listOf("Other training this week: Mountain bike ride, with a load of 110.", null), page.weeks.map { it.other })
        val w = intervals
        assertEquals(10 to 5, w.steps.size to w.outline.size)
        assertEquals(Sport.Ride, w.recordAs)
        assertTrue(w.isOpen && w.copy(status = "partly").isOpen && !w.copy(skipped = true).isOpen)
        assertEquals(190.0 to "W", w.steps[1].target?.let { it.low to it.unit })
        assertNull(w.steps[0].target)
        val done = workout("Easy run")
        assertTrue(done.status == "done" && !done.isOpen && done.steps[0].target?.low == null)
        val goals = requireNotNull(page.plan).goals
        assertEquals(listOf("Autumn 10K · 28 days to go", "Raise the FTP"), goals.map { it.title })
        assertEquals(listOf<Double?>(null, 50.0), goals.map { it.lines[0].pct })
        assertTrue(goals[0].lines[0].label == "Predicted time" && goals[1].lines[0].hint == null)
        val pending = page("training_pending")
        assertTrue(pending.pending && pending.form == null && pending.workouts.size == 4)
        assertNull(page.start)
        assertEquals(listOf("/training/plan", "/training/builder"), pending.start?.actions?.map { it.url })
        assertTrue(page.coming.isNotEmpty() && page.coming.all { it.day == page.today && !it.skipped })
        assertTrue(page.copy(today = "2099-01-01").coming.isEmpty())
        assertEquals(listOf("+3", "0", "-3"), listOf(3.0, 0.0, -3.0).map(::signed))
    }

    @Test fun aNewKindOrStatusOfTheServerKeepsItsText() {
        val w = ApiClient.reply(
            """{"id": 9, "day": "2026-12-23", "sport": "Kayak", "sport_label": "Kayak", "title": "New", "secs": 60, "load": 1, "status": "moved",
                "status_text": "Moved by Sam", "outline": [], "steps": [{"kind": "drill", "label": "Drill", "text": "60 s, 80 strokes", "secs": 60,
                "target": {"metric": "strokes", "text": "80 strokes", "low": 78, "high": 82, "unit": "spm"}}]}""".encodeToByteArray(), 200, serializer<PlannedWorkout>())
        assertEquals("Moved by Sam" to "80 strokes", w.statusText to w.steps[0].target?.text)
        assertNull("the app has no figure for it", Reading(1.0, 0.0, true, 3.0).value("strokes"))
    }

    @Test fun trainingNeedsApi29AndTrainingOn() {
        assertTrue(PingInfo(api = 29).hasTraining)
        assertFalse(PingInfo(api = 28).hasTraining || PingInfo(api = 29, featuresOff = listOf("training")).hasTraining)
    }

    @Test fun aPlannedSportIsTheNearestThatThePhoneRecords() {
        val near = mapOf("Ride" to Sport.Ride, "GravelRide" to Sport.Ride, "Handcycle Ride" to Sport.Ride, "VirtualRide" to Sport.IndoorRide,
            "EMountainBikeRide" to Sport.EBike, "TrailRun" to Sport.Run, "VirtualRun" to Sport.Treadmill, "WeightTraining" to Sport.Strength,
            "Workout" to Sport.Strength, "Yoga" to Sport.Yoga, "Kayak" to null, "Swim" to null, "PoolSwim" to null, "OpenWaterSwim" to null)
        assertEquals(near, near.mapValues { Sport.planned(it.key) })
        assertTrue(Sport.IndoorRide.suits(Sport.Ride) && Sport.Treadmill.suits(Sport.Run))
        assertFalse(Sport.Run.suits(Sport.Ride) || Sport.Yoga.suits(Sport.Strength))
    }

    // The steps through a recording

    @Test fun eachStepEndsAtItsTimeAndTheNextOneStarts() {
        val steps = intervals.steps
        val early = WorkoutRun(intervals).update(599.0, 4000.0)
        assertEquals(null to Left.Time(1.0), early.event to early.run.left)
        val (second, event) = early.run.update(600.4, 4010.0)
        assertEquals(Event.Step(steps[1]), event)
        assertEquals("from the end of the step, thus no time is lost", 1 to 600.0, second.index to second.startedAt)
        val longer = second.extend().update(901.0, 6000.0)
        assertEquals(null to Left.Time(59.0), longer.event to longer.run.left)
        assertEquals("0:59", longer.run.leftText(Units("metric")))
        val (third, skipped) = longer.run.skip()
        assertEquals(Event.Step(steps[2]) to 901.0, skipped to third.startedAt)
        assertEquals("the added minute was for that step only", Left.Time(120.0), third.left)
    }

    @Test fun afterATimeAsleepItIsAtTheCorrectStep() {
        val (run, event) = WorkoutRun(intervals).update(600.0 + 300 + 120 + 10, 0.0)
        assertEquals(Event.Step(intervals.steps[3]), event)
        assertEquals(3 to Left.Time(290.0), run.index to run.left)
        val (done, last) = run.update(9999.0, 0.0)
        assertEquals(Event.Finished, last)
        assertTrue(done.isFinished && done.left == null && done.skip().event == null && done.update(10_000.0, 0.0).event == null)
    }

    @Test fun aStepWithADistanceEndsThereAndRepetitionsEndByHand() {
        val far = WorkoutRun(workout("Kilometre repeats")).update(600.0, 1500.0).run
        assertEquals(Left.Distance(1000.0), far.left)
        assertNull(far.update(850.0, 2499.0).event)
        val (next, event) = far.update(860.0, 2503.0)
        assertEquals(Event.Step(far.workout.steps[2]), event)
        assertEquals(2500.0 to 860.0, next.startedMetres to next.startedAt)
        val legs = WorkoutRun(workout("Legs")).update(5000.0, 0.0)
        assertEquals(null to Left.ByHand, legs.event to legs.run.left)
        assertEquals("only a step with a time gets more of it", legs.run, legs.run.extend())
        assertEquals(Event.Finished, legs.run.skip().event)
    }

    // Strength and calisthenics, set by set (training_exercises.json: the reply of api 37)

    private val push get() = ApiClient.reply(reply("training_exercises"), 200, serializer<PlannedWorkout>())

    @Test fun aSetShowsItsNumberItsUsualTimeAndWhatIsNext() {
        val run = WorkoutRun(push).update(40.0, 0.0).run.update(52.0, 0.0).run
        assertEquals("Press-up" to "Set 1 of 2", run.step?.label to run.step?.round)
        assertEquals("10 repetitions" to 28.0, run.leftText(Units("metric")) to run.usualLeft)
        assertEquals("Rest" to "Plank", run.next?.label to run.afterRest?.label)
        assertEquals("press_up", run.exercise?.id)
        assertEquals(385.0 - 52, run.totalLeft!!, 0.001)
        assertTrue(run.isEstimate)
        assertEquals("it does not end by itself", Left.ByHand to 0.0, run.update(300.0, 0.0).run.let { it.left to it.usualLeft })
        val rest = run.skip().run
        assertEquals("the exercise to come", "plank" to Left.Time(40.0), rest.exercise?.id to rest.left)
        val old = WorkoutRun(workout("Legs"))
        assertTrue("an older server", old.totalLeft == null && old.progress == null && old.usualLeft == null && old.exercise == null)
    }

    @Test fun withTheTimerTheRepetitionsEndByThemselves() {
        val run = WorkoutRun(push, handsFree = true).update(40.0, 0.0).run
        assertEquals(Left.Time(40.0), run.left)
        assertEquals("Rest", run.update(80.0, 0.0).run.step?.label)
        assertEquals(Event.Finished, run.update(386.0, 0.0).event)
        assertEquals(Left.Time(100.0), run.extend().left)
    }

    @Test fun backStartsTheStepAgainAndThenTheOneBeforeIt() {
        val run = WorkoutRun(push).update(40.0, 0.0).run.update(60.0, 0.0).run
        val again = run.back().run
        assertEquals(1 to 60.0, again.index to again.startedAt)
        assertEquals(0 to Left.Time(40.0), again.back().run.let { it.index to it.left })
        var done = run
        while (!done.isFinished) done = done.skip().run
        assertEquals("from the end to the last step", Event.Step(push.steps.last()), done.back().event)
        assertEquals(0, WorkoutRun(push).back().run.index)
    }

    @Test fun theLastThreeSecondsAndTheMiddleOfASideAreTold() {
        val cues = mutableListOf<WorkoutRun.Cue>()
        val guide = WorkoutGuide(MemoryPrefs(), scope, onCue = { cues += it })
        guide.choose(push)
        guide.begin(UUID.randomUUID(), Sport.Strength)
        var run = WorkoutRun(push)
        val told = (1..40).mapNotNull { s -> run.update(s.toDouble(), 0.0).run.let { now -> now.cue(run).also { run = now }?.let { s to it } } }
        assertEquals(listOf(20 to WorkoutRun.Cue.Halfway, 37 to WorkoutRun.Cue.Tick, 38 to WorkoutRun.Cue.Tick, 39 to WorkoutRun.Cue.Tick), told)
        (1..40).forEach { guide.take(Reading(it.toDouble(), 0.0, running = true)) }
        assertEquals("and the change of step has its own sound", 4, cues.size)
    }

    @Test fun theFigureOfAnExerciseMovesFromFrameToFrameAndBack() {
        fun arm(y: Double) = listOf(listOf(120.0, 40.0), listOf(120.0, 80.0, 100.0, y))
        val figure = ExercisePicture(
            240.0, 220.0, 1000.0, listOf(ExercisePicture.Still("place", 4.0, listOf(0.0, 200.0, 240.0, 200.0))),
            listOf(ExercisePicture.Line("body", 30.0), ExercisePicture.Line("body", 8.0)), listOf(arm(100.0), arm(140.0)),
        )
        assertEquals(listOf(100.0, 120.0, 140.0, 120.0, 100.0), (0..4).map { figure.at(it * 500.0).last().points[3] })
        assertEquals("place", figure.at(0.0).first().part)
        assertEquals("the head starts 25 below the top, with 8 to spare", 17.0, figure.top, 0.0)
        assertEquals("a hold has one frame", 100.0, figure.copy(frames = listOf(arm(100.0))).at(700.0).last().points[3], 0.0)
    }

    @Test fun thePicturesOfThePlanAreAskedForOneTimeAndKept() = runBlocking<Unit> {
        MockWebServer().use { server ->
            server.start()
            val file = folder.root.resolve("exercises.json")
            val session = server.paired()
            server.says("{}".encodeToByteArray(), 500)
            server.says("""{"exercises": [{"id": "plank", "picture": {"width": 240, "height": 220, "frame_ms": 900,
                "still": [], "lines": [{"part": "body", "width": 9}], "frames": [[[1, 2, 3, 4]]]}}, {"id": "press_up", "picture": null}]}""".encodeToByteArray())
            val pictures = ExercisePictures(file, session)
            repeat(3) { pictures.load(listOf(push)) }
            assertEquals("again after a failure, and then not", 3, server.requestCount)     // with the ping
            assertEquals("leg_swings,press_up,plank,childs_pose", server.takeRequest().url.queryParameter("ids"))
            assertTrue(pictures["plank"]?.frameMs == 900.0 && pictures["press_up"] == null)
            assertNotNull("without a signal", ExercisePictures(file, session)["plank"])
        }
    }

    @Test fun theTimerForRepetitionsStaysSelected() {
        val prefs = MemoryPrefs()
        WorkoutGuide(prefs, scope).goOnByItself(true)
        val guide = WorkoutGuide(prefs, scope)
        guide.choose(push)
        guide.begin(UUID.randomUUID(), Sport.Strength)
        assertTrue(guide.handsFree && guide.run!!.handsFree)
    }

    // The target

    private val power = PlannedWorkout.Target("power", "190–210 W", 190.0, 210.0, "W")
    private val heart = PlannedWorkout.Target("hr", "150–160 bpm", 150.0, 160.0, "bpm")

    @Test fun aWarningComesAfterTenSecondsOutOfTheRangeAndNotMoreThanTwiceAMinute() {
        val check = TargetCheck()
        assertEquals(listOf(15, 45), (0..70).filter { check.update(150.0, power, it.toDouble()) == Side.Low })
        assertNull(check.update(200.0, power, 71.0))
        assertEquals(Side.Inside, check.side)
        assertEquals("3% of room", Side.Inside to Side.Low, TargetCheck.side(186.0, power) to TargetCheck.side(183.0, power))
        val slow = TargetCheck()
        assertTrue("heart rate is slow", (0..59).all { slow.update(120.0, heart, it.toDouble()) == null })
        assertEquals(Side.Low, slow.update(120.0, heart, 60.0))
        val none = TargetCheck()
        assertTrue(none.update(null, power, 60.0) == null && none.side == null)
    }

    @Test fun theGaugeHasTheTargetInItsMiddleThird() {
        listOf(200.0 to 0.5, 190.0 to 1.0 / 3, 210.0 to 2.0 / 3, 0.0 to 0.0, 900.0 to 1.0).forEach { (value, at) -> assertEquals(at, TargetCheck.position(value, power)!!, 0.001) }
        assertNull(TargetCheck.position(5.0, PlannedWorkout.Target("effort", "effort 7 of 10")))
    }

    // The chosen workout

    @Test fun aRecordingDoesTheChosenWorkoutOfItsSportOneTime() {
        val told = mutableListOf<Event>()
        val awake = mutableListOf<Boolean>()
        val guide = WorkoutGuide(MemoryPrefs(), scope, onEvent = { told += it }, onRunning = { awake += it })
        val id = UUID.randomUUID()
        guide.choose(intervals)
        guide.begin(UUID.randomUUID(), Sport.Run)
        assertNull(guide.run)
        assertEquals(intervals.id, guide.workoutFor(Sport.IndoorRide)?.id)
        guide.begin(id, Sport.IndoorRide)
        guide.take(Reading(10.0, 0.0, running = true))
        guide.take(Reading(10.0, 0.0, running = false))
        guide.take(Reading(11.0, 0.0, running = true))
        assertEquals("the phone can sleep in a pause", listOf(true, false, true), awake)
        guide.take(Reading(601.0, 0.0, running = true))
        assertEquals(1 to 1, told.size to guide.run?.index)
        guide.end(UUID.randomUUID())
        assertNotNull("another recording", guide.run)
        guide.end(id)
        assertTrue(guide.run == null && guide.chosen == null)
        assertEquals(listOf(true, false, true, false), awake)
    }

    @Test fun thePhoneCanSleepAfterTheLastStep() {
        val awake = mutableListOf<Boolean>()
        val guide = WorkoutGuide(MemoryPrefs(), scope, onRunning = { awake += it })
        guide.choose(workout("Legs"))
        guide.begin(UUID.randomUUID(), Sport.Strength)
        guide.skip()
        assertTrue(guide.run!!.isFinished)
        assertEquals(listOf(true, false), awake)
    }

    @Test fun aRunThatIsTooSlowGetsAWarning() {
        val pace = PlannedWorkout.Target("pace", "5:00–5:20 /km", 3.125, 3.333, "m/s")
        val warned = mutableListOf<Side>()
        val guide = WorkoutGuide(MemoryPrefs(), scope, onWarning = { side, _ -> warned += side })
        guide.choose(intervals.copy(sport = "Run", steps = listOf(PlannedWorkout.Step("work", "Work", "5 min", secs = 300.0, target = pace))))
        guide.begin(UUID.randomUUID(), Sport.Run)
        (1..20).forEach { guide.take(Reading(it.toDouble(), it * 2.5, true, speed = 2.5)) }
        assertEquals(listOf(Side.Low) to Side.Low, warned to guide.side)
        guide.take(Reading(21.0, 53.0, true, speed = 3.2))
        assertEquals(Side.Inside, guide.side)
    }

    @Test fun aChoiceStaysAfterARestartButNotUntilTomorrow() {
        val prefs = MemoryPrefs()
        var day = LocalDate.of(2026, 12, 23)
        fun guide() = WorkoutGuide(prefs, scope, today = { day })
        guide().choose(intervals)
        assertEquals(intervals, guide().chosen)
        day = day.plusDays(1)
        assertNull(guide().chosen)
        guide().choose(null)
        day = day.minusDays(1)
        assertNull(guide().chosen)
    }

    @Test fun theWorkoutGoesWithTheUploadAndThroughACrash() {
        val summary = RideSummary(START, 1000.0, 300.0, 300.0, 0.0, Sport.Ride, workoutId = 7)
        val ride = SavedRide(UUID.randomUUID(), summary)
        assertEquals("7", Uploader.fields(ride)["workout_id"])
        assertEquals(7, Uploader.session(ride)["workout_id"]!!.jsonPrimitive.int)
        assertFalse("workout_id" in Uploader.fields(ride.copy(summary = summary.copy(workoutId = null))))
        val journal = RideJournal(folder.root.resolve("journal.jsonl"))
        journal.begin(START, Sport.Yoga, null, null, null, 7)
        journal.note(START + 120_000, 120.0)
        assertEquals(7, journal.load()!!.summary.workoutId)
        journal.begin(START, Sport.Run, null, null, null, 7)
        track(3).forEach(journal::append)
        assertEquals(7, journal.load()!!.summary.workoutId)
    }

    // The page on the phone

    private fun MockWebServer.says(body: ByteArray, code: Int = 200) = enqueue(MockResponse.Builder().code(code).body(body.decodeToString()).build())

    private suspend fun MockWebServer.paired(): Session {
        val session = Session(MemoryPairingStore(Pairing(url("/").toString().trimEnd('/'), "hw_TestOnlyNotARealToken0123456789abcdefghij")), null)
        says("""{"ok": true, "api": 29}""".encodeToByteArray())
        session.refreshInfo()
        takeRequest()
        return session
    }

    @Test fun theLastCopyStaysWithoutAConnectionAndGoesWithItsServer() = runBlocking {
        val file = folder.root.resolve("training.json")
        MockWebServer().use { server ->
            server.start()
            val session = server.paired()
            val store = TrainingStore(file, session)
            server.says(reply("training"))
            store.load()
            assertEquals(page(), store.page)
            server.says("""{"error": "busy"}""".encodeToByteArray(), 500)
            store.load()
            assertTrue(store.error != null && store.page == page())
            val again = TrainingStore(file, session)
            assertEquals("after a restart", page(), again.page)
            assertFalse(again.use(session.pairing!!.server))
            again.moved("https://new.example.com")
            assertFalse(TrainingStore(file, session).use("https://new.example.com"))
            assertTrue(again.use("https://other.example.com") && again.page == null && !file.exists())
        }
    }

    @Test fun aChangeGoesToTheServerAndItsReplyIsThePage() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            val store = TrainingStore(folder.root.resolve("training.json"), server.paired())
            server.says(reply("training"))
            store.skip(intervals, true)
            assertEquals("/api/v1/training/workouts/2/skip", server.takeRequest().url.encodedPath)
            assertEquals(page(), store.page)
            // A suggestion that is no longer there: why, and the page as it is now
            server.says("""{"error": "That suggestion is out of date."}""".encodeToByteArray(), 409)
            server.says(reply("training_pending"))
            store.accept(page().suggestions[0])
            assertEquals("""{"id":2,"action":"move"}""", server.takeRequest().body!!.utf8())
            assertEquals("That suggestion is out of date.", store.problem?.message)
            assertTrue(store.page!!.pending && !store.changing)
        }
    }
}
