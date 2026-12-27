package io.github.atombrake.headwind.core

import android.content.SharedPreferences
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.io.File
import java.io.IOException
import java.time.LocalDate
import java.util.UUID
import kotlin.math.ceil
import kotlin.math.max

// The planned workouts of the server's Training page (GET /api/v1/training, api 29), and doing one during a recording (ios/Shared/Training.swift
// and ios/Headwind/Training/TrainingStore.swift). The server works out the targets for the day and writes the repeats out, thus a recording only
// goes from one step to the next. The text for a kind, a status or a metric is that of the server, thus a new one needs no new app.

/** One planned workout (services/phone_training.workout). */
@Serializable
data class PlannedWorkout(
    val id: Int,
    /** yyyy-MM-dd. */
    val day: String,
    val sport: String, val sportLabel: String, val title: String, val why: String? = null,
    val important: Boolean = false, val hard: Boolean = false,
    val secs: Double, val metres: Double? = null, val load: Double,
    /** done, partly, missed, skipped, today or planned. */
    val status: String, val statusText: String,
    val skipped: Boolean = false, val changed: String? = null, val canUndo: Boolean = false, val activity: Done? = null,
    val outline: List<Line> = emptyList(), val steps: List<Step> = emptyList(),
    /** How to do each exercise in it. From api 37. */
    val exercises: List<Exercise> = emptyList(),
) {
    @Serializable data class Exercise(val id: String, val name: String, val muscles: String, val how: String)

    /** What to hold during a step. [low] and [high] are in [unit] (W, bpm or m/s); null for an effort, and for a threshold the server does not know. */
    @Serializable data class Target(val metric: String, val text: String, val low: Double? = null, val high: Double? = null, val unit: String? = null)

    /** One step in the sequence to do them. It has one of [secs], [metres] and [reps]. */
    @Serializable data class Step(
        val kind: String, val label: String, val text: String, val secs: Double? = null, val metres: Double? = null, val reps: Int? = null,
        val target: Target? = null,
        /** From api 37: [text] without the target, "Set 2 of 3", and how long the step takes, an estimate if it has no [secs]. */
        val amount: String? = null, val round: String? = null, val aboutSecs: Double? = null,
        /** Change sides in the middle of its time. */
        val halfway: Boolean = false,
        /** An id in the exercises of the workout. */
        val exercise: String? = null,
    ) {
        val isRest: Boolean get() = kind == "recovery"
        val usualSecs: Double? get() = secs ?: aboutSecs
    }

    /** A line of the workout to read: a repeat is one line, and its steps are inside it. */
    @Serializable data class Line(val kind: String, val label: String, val text: String, val inside: Boolean = false)

    @Serializable data class Done(val id: String, val name: String? = null, val secs: Double)

    /** What to record it as; null for a sport that the phone does not record. */
    val recordAs: Sport? get() = Sport.planned(sport)

    /** Still to do: it can be started. A partly done one also, because a short commute of that day can look like it. */
    val isOpen: Boolean get() = status != "done" && !skipped && steps.isNotEmpty()
}

/** GET /api/v1/training (services/phone_training.page), as each change to it also replies. */
@Serializable
data class TrainingPage(
    val pending: Boolean = false, val today: String, val form: Form? = null, val plan: Plan? = null,
    /** Null with a plan. From api 38. */
    val start: Start? = null,
    val suggestions: List<Suggestion> = emptyList(), val weeks: List<Week> = emptyList(),
) {
    /** The way to a plan when there is none (plan_progress.start), with state new, writing, draft or failed. */
    @Serializable data class Start(val state: String, val title: String, val text: String, val actions: List<Action> = emptyList()) {
        /** [url] is a path of the web. */
        @Serializable data class Action(val label: String, val url: String)
    }

    @Serializable data class Form(val fitness: Double, val fatigue: Double, val form: Double, val words: String)
    @Serializable data class Plan(
        val id: Int, val name: String, val daysLeft: Int, val due: Int, val done: Int,
        /** From api 36. */
        val goals: List<Goal> = emptyList(),
    )

    /** A goal of the plan, with what the server says about it: the predicted time of an event, or a threshold against its target. */
    @Serializable data class Goal(val text: String, /** Until its date; null without one. */ val days: Int? = null, val lines: List<Line> = emptyList()) {
        /** pct: how much of the way from the start of the plan to the target is done, if it is known. */
        @Serializable data class Line(val label: String, val text: String, val hint: String? = null, val pct: Double? = null)

        /** "Autumn 10K · 28 days to go". */
        val title: String get() = when {
            days == null || days < 0 -> text
            days == 0 -> "$text · today"
            else -> "$text · $days day${if (days == 1) "" else "s"} to go"
        }
    }

    @Serializable data class Suggestion(
        val id: Int, val title: String, val reason: String, val text: String,
        /** move or ease. */
        val action: String,
        val to: String? = null,
    )
    @Serializable data class Week(
        val start: String, val end: String, val title: String, val plannedLoad: Double, val doneLoad: Double? = null,
        val workouts: List<PlannedWorkout> = emptyList(),
        /** A sentence about the training that was not planned, in this week only. From api 36. */
        val other: String? = null,
    )

    val workouts: List<PlannedWorkout> get() = weeks.flatMap { it.workouts }

    /** The workouts of today, else of the first day after it that has one, without the skipped ones. */
    val coming: List<PlannedWorkout> get() {
        val next = workouts.filter { it.day >= today && !it.skipped }
        val first = next.minOfOrNull { it.day }
        return next.filter { it.day == first }
    }

    fun workout(id: Int): PlannedWorkout? = workouts.firstOrNull { it.id == id }
}

/** The server's Training page on the phone. It keeps the last copy, thus a workout can start without a signal. */
class TrainingStore(
    private val file: File, private val session: Session,
    /** A new copy came from the server. */
    private val onPage: (TrainingPage) -> Unit = {},
) {
    @Serializable private data class Kept(val server: String?, val page: TrainingPage)

    private var kept = read()
    var page by mutableStateOf(kept?.page)
        private set
    var error by mutableStateOf<AppError?>(null)
        private set

    /** Why the last skip, suggestion or undo did not work. */
    var problem by mutableStateOf<AppError?>(null)

    /** A change is on its way to the server. */
    var changing by mutableStateOf(false)
        private set

    suspend fun load() {
        val info = session.info ?: return
        if (!info.hasTraining) return forget()                  // set to off on the server
        val server = session.pairing
        try {
            val got = session.load<TrainingPage>("training")
            if (session.pairing == server) take(got)
        } catch (e: AppError) {
            if (session.pairing == server) error = e
        }
    }

    suspend fun skip(workout: PlannedWorkout, skip: Boolean) = change("training/workouts/${workout.id}/${if (skip) "skip" else "unskip"}")
    suspend fun undo(workout: PlannedWorkout) = change("training/workouts/${workout.id}/undo")
    suspend fun accept(s: TrainingPage.Suggestion) = change("training/suggestion", buildJsonObject { put("id", s.id); put("action", s.action) })

    private suspend fun change(path: String, body: JsonObject = JsonObject(emptyMap())) {
        if (changing) return
        changing = true
        val server = session.pairing
        try {
            val got = session.call { it.post<TrainingPage>(path, body) }
            if (session.pairing == server) take(got)
        } catch (e: AppError) {
            problem = e
            load()                                              // a suggestion that is no longer there goes
        } finally {
            changing = false
        }
    }

    private fun take(new: TrainingPage) {
        error = null
        page = new
        keep(Kept(session.pairing?.server, new))
        onPage(new)
    }

    /** The copy is of one server. True if it went, because the phone is not paired with that server now. */
    fun use(server: String?): Boolean {
        if (kept == null || kept?.server == server) return false
        forget()
        return true
    }

    /** The same server, at another address. */
    fun moved(server: String) { kept?.let { keep(it.copy(server = server)) } }

    private fun forget() {
        kept = null
        page = null
        error = null
        file.delete()
    }

    /** Without the file it is only not there after a restart. */
    private fun keep(new: Kept) {
        kept = new
        try { file.parentFile?.mkdirs(); file.writeText(json.encodeToString(new)) } catch (_: IOException) { }
    }

    private fun read(): Kept? =
        try { json.decodeFromString<Kept>(file.readText()) } catch (_: IOException) { null } catch (_: IllegalArgumentException) { null }

    private companion object { val json = Json { ignoreUnknownKeys = true; explicitNulls = false } }
}

/** A workout during a recording: which step it is, and what is left of it. It counts the active time of the recording, thus a pause stops it. */
data class WorkoutRun(
    val workout: PlannedWorkout, val index: Int = 0, val elapsed: Double = 0.0, val distance: Double = 0.0,
    /** Where the step started, and the time added to it. */
    val startedAt: Double = 0.0, val startedMetres: Double = 0.0, val extra: Double = 0.0,
    /** Repetitions end by themselves after their usual time. Else the athlete says when they are done. */
    val handsFree: Boolean = false,
) {
    /** What to tell in the middle of a step: its last three seconds, and the time to change sides. */
    enum class Cue { Tick, Halfway }

    sealed interface Event {
        data class Step(val step: PlannedWorkout.Step) : Event
        data object Finished : Event
    }

    sealed interface Left {
        data class Time(val secs: Double) : Left
        data class Distance(val metres: Double) : Left
        /** Repetitions: the athlete says when the step is done. */
        data object ByHand : Left
    }

    /** The workout after a change of time or place, and the change of step, if there was one. */
    data class Moved(val run: WorkoutRun, val event: Event?)

    val step: PlannedWorkout.Step? get() = workout.steps.getOrNull(index)
    val next: PlannedWorkout.Step? get() = workout.steps.getOrNull(index + 1)
    val isFinished: Boolean get() = step == null
    /** Seconds into the step. */
    val into: Double get() = max(0.0, elapsed - startedAt)

    val left: Left? get() {
        val step = step ?: return null
        ends(step)?.let { return Left.Time(max(0.0, it - elapsed)) }
        step.metres?.let { return Left.Distance(max(0.0, startedMetres + it - distance)) }
        return Left.ByHand
    }

    /** When a step that starts now ends by itself, if its time says so. */
    private fun ends(step: PlannedWorkout.Step): Double? =
        (step.secs ?: step.aboutSecs.takeIf { handsFree && step.reps != null })?.let { startedAt + it + extra }

    /** The usual time that is left for repetitions that end by hand; 0 when it is over. */
    val usualLeft: Double? get() = step?.takeIf { left == Left.ByHand }?.aboutSecs?.let { max(0.0, it - into) }

    /** What is left of all the workout; null if the server did not say how long each step takes (before api 37). */
    val totalLeft: Double? get() {
        val step = step ?: return 0.0
        val now = when (val left = left) {
            is Left.Time -> left.secs
            is Left.Distance -> step.aboutSecs?.let { it * left.metres / max(step.metres ?: 1.0, 1.0) }
            else -> usualLeft
        } ?: return null
        return workout.steps.drop(index + 1).fold(now) { sum, s -> sum + (s.usualSecs ?: return null) }
    }

    /** [totalLeft] is an estimate: a step to come has no time of its own. */
    val isEstimate: Boolean get() = workout.steps.drop(index).any { it.secs == null }

    /** How much of the workout is done, from 0 to 1. */
    val progress: Double? get() = totalLeft?.let { if (elapsed + it > 0) elapsed / (elapsed + it) else 0.0 }

    /** What comes after a rest that is next: "Next: Rest, 40 s", then this. */
    val afterRest: PlannedWorkout.Step? get() = if (next?.isRest == true) workout.steps.getOrNull(index + 2) else null

    /** The exercise of the step. In a rest it is the one to come, thus the athlete can prepare. */
    val exercise: PlannedWorkout.Exercise? get() {
        val id = (if (step?.isRest == true) next else step)?.exercise ?: return null
        return workout.exercises.firstOrNull { it.id == id }
    }

    /** What to tell between [before] and now. A change of step has its own alert. */
    fun cue(before: WorkoutRun): Cue? {
        val step = step ?: return null
        val end = ends(step) ?: return null
        if (before.index != index || before.startedAt != startedAt || before.extra != extra) return null
        fun passed(at: Double) = before.elapsed < at && elapsed >= at
        if (step.halfway && passed((startedAt + end) / 2)) return Cue.Halfway
        return if (end - startedAt >= TICKS_FROM_S && (1..3).any { passed(end - it) }) Cue.Tick else null
    }

    /** What is left of the step: "4:32", "350 m" or "8 repetitions". */
    fun leftText(units: Units): String = when (val left = left) {
        is Left.Time -> Units.clock(ceil(left.secs))
        is Left.Distance -> units.nearby(left.metres)
        Left.ByHand -> step?.let { it.amount ?: it.text }.orEmpty()
        null -> ""
    }

    /**
     * The recording is at [elapsed] active seconds and [distance] metres. After a time asleep it goes past each step that ended in it, from the
     * moment that step ended, and gives only the last change.
     */
    fun update(elapsed: Double, distance: Double): Moved {
        var run = copy(elapsed = elapsed, distance = distance)
        var event: Event? = null
        while (true) {
            val step = run.step ?: break
            val end = run.ends(step)
            val next = if (end != null) {
                if (elapsed < end) break
                run.advance(end, distance)
            } else if (step.metres != null) {
                val there = run.startedMetres + step.metres
                if (distance < there) break
                run.advance(elapsed, there)
            } else break
            run = next.run
            event = next.event
        }
        return Moved(run, event)
    }

    /** Go to the next step now. */
    fun skip(): Moved = if (isFinished) Moved(this, null) else advance(elapsed, distance)

    /** Start this step again, or go to the one before it if this one started just now or the workout is done. */
    fun back(): Moved {
        val to = if (index > 0 && (isFinished || into < AGAIN_S)) index - 1 else index
        return go(to, elapsed, distance)
    }

    /** More time in this step; only for a step that ends by its time. */
    fun extend(): WorkoutRun = if (left is Left.Time) copy(extra = extra + EXTRA_S) else this

    private fun advance(at: Double, metres: Double): Moved = go(index + 1, at, metres)

    private fun go(to: Int, at: Double, metres: Double): Moved {
        val run = copy(index = to, startedAt = at, startedMetres = metres, extra = 0.0)
        return Moved(run, run.step?.let(Event::Step) ?: Event.Finished)
    }

    companion object {
        /** What "+1 min" adds. */
        const val EXTRA_S = 60.0
        /** Back in the first seconds of a step goes to the one before it. */
        const val AGAIN_S = 3.0
        /** A shorter step has no countdown. */
        const val TICKS_FROM_S = 10.0
    }
}

/** Whether the athlete holds the target of a step, and the warning when they do not. */
class TargetCheck {
    enum class Side { Low, Inside, High }

    var side: Side? = null
        private set
    private var outSince: Double? = null
    private var told: Double? = null

    /** [into] seconds in a step with this value. Gives the side to warn about, if a warning is due. */
    fun update(value: Double?, target: PlannedWorkout.Target?, into: Double): Side? {
        val now = side(value, target)
        side = now
        if (now == null || now == Side.Inside) {
            outSince = null
            return null
        }
        val since = outSince ?: into.also { outSince = it }
        val settle = if (target?.metric == "hr") SETTLE_HEART_S else SETTLE_S
        if (into < settle || into - since < PATIENCE_S || told?.let { into - it < AGAIN_S } == true) return null
        told = into
        return now
    }

    companion object {
        /** Out of the range for this long before a warning, and no second warning before [AGAIN_S]. */
        const val PATIENCE_S = 10.0
        const val AGAIN_S = 30.0
        /** No warning so soon in a step. Heart rate follows the effort slowly. */
        const val SETTLE_S = 15.0
        const val SETTLE_HEART_S = 60.0

        /** Where a value is, with the room that the server's page also gives (training_plan._in_range). */
        fun side(value: Double?, target: PlannedWorkout.Target?): Side? {
            val low = target?.low ?: return null
            val high = target.high ?: return null
            if (value == null) return null
            val room = if (target.metric == "hr") 0.02 else 0.03
            return if (value < low * (1 - room)) Side.Low else if (value > high * (1 + room)) Side.High else Side.Inside
        }

        /** Where a value is on a gauge from 0 to 1, with the target from a third to two thirds of it. */
        fun position(value: Double, target: PlannedWorkout.Target): Double? {
            val low = target.low ?: return null
            val high = target.high?.takeIf { it > 0 } ?: return null
            val width = max(high - low, high * 0.06)
            return (0.5 + (value - (low + high) / 2) / (3 * width)).coerceIn(0.0, 1.0)
        }
    }
}

/**
 * The chosen workout, and doing it through a recording. The figures of the recorder come in each second ([read]). It belongs to the app and not to
 * a screen, as the recorder does.
 */
class WorkoutGuide(
    private val prefs: SharedPreferences?,
    private val scope: CoroutineScope,
    private val read: () -> Reading? = { null },
    /** The step changed, or the workout is done: for the sound or the notification. */
    private val onEvent: (WorkoutRun.Event) -> Unit = {},
    private val onWarning: (TargetCheck.Side, PlannedWorkout.Target) -> Unit = { _, _ -> },
    /** Steps run now, or stop with a pause and at the end: the phone must stay awake for them. */
    private val onRunning: (Boolean) -> Unit = {},
    private val today: () -> LocalDate = LocalDate::now,
    /** The last seconds of a step, or the time to change sides. */
    private val onCue: (WorkoutRun.Cue) -> Unit = {},
) {
    data class Reading(val elapsed: Double, val distance: Double, val running: Boolean, /** m/s; null in a timed session. */ val speed: Double? = null) {
        /** The figure that a target is about. The app has no heart rate and no power, because it does not read Bluetooth sensors yet. */
        fun value(metric: String): Double? = if (metric == "pace") speed else null
    }

    @Serializable private data class Kept(val workout: PlannedWorkout, /** yyyy-MM-dd. */ val chosenOn: String)

    private var kept by mutableStateOf(prefs?.getString(KEY, null)?.let { try { json.decodeFromString<Kept>(it) } catch (_: IllegalArgumentException) { null } })
    var run by mutableStateOf<WorkoutRun?>(null)
        private set
    var reading by mutableStateOf<Reading?>(null)
        private set
    /** Where the athlete is against the target of the step; null without a figure for it. */
    var side by mutableStateOf<TargetCheck.Side?>(null)
        private set
    /** Repetitions end by themselves after their usual time. The phone keeps this selection. */
    var handsFree by mutableStateOf(prefs?.getBoolean(HANDS_FREE, false) == true)
        private set
    private var recording: UUID? = null
    private var check = TargetCheck()
    private var ticking: Job? = null
    private var running = false

    /** The workout for the next recording. It is for the day that it was chosen only: next week's ride is not last week's workout. */
    val chosen: PlannedWorkout? get() = kept?.takeIf { it.chosenOn == "${today()}" }?.workout

    fun choose(workout: PlannedWorkout?) {
        kept = workout?.let { Kept(it, "${today()}") }
        prefs?.edit()?.apply { kept?.let { putString(KEY, json.encodeToString(it)) } ?: remove(KEY) }?.apply()
    }

    fun goOnByItself(on: Boolean) {
        handsFree = on
        prefs?.edit()?.putBoolean(HANDS_FREE, on)?.apply()
    }

    /** The workout that a recording of this sport does. */
    fun workoutFor(sport: Sport): PlannedWorkout? = chosen?.takeIf { w -> w.recordAs?.let(sport::suits) == true }

    /** A recording started. */
    fun begin(id: UUID, sport: Sport) {
        recording = id
        reading = null
        fresh()
        run = workoutFor(sport)?.let { WorkoutRun(it, handsFree = handsFree) }
        tellRunning()
        ticking?.cancel()
        ticking = if (run == null) null else scope.launch {
            while (true) {
                read()?.let(::take)
                delay(untilTheNextSecond())
            }
        }
    }

    /** The seconds of the step, and not of the clock: the countdown and its sounds then change together. */
    private fun untilTheNextSecond(): Long {
        val run = run?.takeIf { reading?.running == true } ?: return 1000
        return (1000 * (1 - run.into % 1)).toLong() + 10
    }

    fun take(now: Reading) {
        val before = run ?: return
        reading = now
        val (after, event) = before.update(now.elapsed, now.distance)
        run = after
        event?.let(::changed)
        if (event == null) after.cue(before)?.let(onCue)
        tellRunning()
        val target = after.step?.target ?: return
        if (!now.running) return
        val warn = check.update(now.value(target.metric), target, after.into)
        side = check.side
        warn?.let { onWarning(it, target) }
    }

    /** Go to the next step, or end the workout. */
    fun skip() = move { it.skip() }

    /** Start the step again, or go to the one before it. */
    fun back() = move { it.back() }

    private fun move(how: (WorkoutRun) -> WorkoutRun.Moved) {
        val (after, event) = run?.let(how) ?: return
        run = after
        event?.let(::changed)
        tellRunning()
    }

    fun extend() { run = run?.extend() }

    private fun changed(event: WorkoutRun.Event) {
        fresh()
        onEvent(event)
    }

    private fun fresh() {
        check = TargetCheck()
        side = null
    }

    private fun tellRunning() {
        val now = run?.isFinished == false && reading?.running != false
        if (now == running) return
        running = now
        onRunning(now)
    }

    /** The recording ended, saved or not: the workout is not chosen for the next one. */
    fun end(id: UUID?) {
        if (recording == null || recording != id) return
        ticking?.cancel()
        ticking = null
        val did = run != null
        recording = null
        run = null
        reading = null
        fresh()
        tellRunning()
        if (did) choose(null)
    }

    private companion object {
        const val KEY = "workout-chosen"
        const val HANDS_FREE = "workout-hands-free"
        val json = Json { ignoreUnknownKeys = true; explicitNulls = false }
    }
}
