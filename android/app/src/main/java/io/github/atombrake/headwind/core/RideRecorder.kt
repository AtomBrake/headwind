package io.github.atombrake.headwind.core

import android.content.SharedPreferences
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import io.github.atombrake.headwind.core.LogValue.Companion.count
import io.github.atombrake.headwind.core.LogValue.Companion.id
import io.github.atombrake.headwind.core.LogValue.Companion.line
import io.github.atombrake.headwind.core.LogValue.Companion.seconds
import io.github.atombrake.headwind.core.LogValue.Companion.why
import io.github.atombrake.headwind.core.LogValue.Companion.word
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.util.UUID

/** The last sport, and the bike or kit last chosen for each sport, on this phone. */
class RecordChoices(private val prefs: SharedPreferences?) {
    var sport: Sport
        get() = Sport.stored(prefs?.getString("record-sport", null)).takeIf { it in Sport.onPhone } ?: Sport.Ride
        set(value) { prefs?.edit()?.putString("record-sport", value.raw)?.apply() }

    fun bike(sport: Sport): Int? = get("record-bike-${sport.raw}")
    fun setBike(id: Int, sport: Sport) = set("record-bike-${sport.raw}", id)
    fun kit(sport: Sport): Int? = get("record-kit-${sport.raw}")
    fun setKit(id: Int, sport: Sport) = set("record-kit-${sport.raw}", id)

    private fun get(key: String) = prefs?.takeIf { it.contains(key) }?.getInt(key, 0)
    private fun set(key: String, id: Int) { prefs?.edit()?.putInt(key, id)?.apply() }
}

/** The phone's GPS. [RideRecorder] asks for it on the Record screen, and during a recording with [background]. */
interface LocationFeed {
    fun start(background: Boolean)
    fun stop()
}

/** Body of POST /api/v1/live (services/live.py), for Home Assistant. The idle one at the end carries the id of its recording too. */
data class LiveUpdate(
    val riding: Boolean, val recording: UUID?, val sport: Sport, val distance: Double, val elapsedS: Double, val speed: Double = 0.0,
    val at: RidePoint? = null, val battery: Int? = null,
) {
    val json: JsonObject get() = buildJsonObject {
        put("state", if (riding) "riding" else "idle")
        recording?.let { put("recording", "$it") }
        at?.let { p ->
            put("lat", p.lat)
            put("lng", p.lon)
            p.ele?.let { put("alt_m", it) }
            p.accuracy?.let { put("accuracy_m", it) }
        }
        put("speed_mps", speed)
        put("distance_m", distance)
        put("elapsed_s", elapsedS.toInt())
        put("sport", sport.raw)
        battery?.let { put("battery_pct", it) }
    }
}

/**
 * Records a ride, walk, run or hike with the phone's GPS, or a timed session without it (ios/Headwind/Record/PhoneRideRecorder.swift). Each kept
 * fix goes to the journal, and each [LIVE_MS] the position goes to the server for Home Assistant. It belongs to the app and not to a screen, so
 * turning the phone or opening another tab changes nothing; ui/RecordService.kt keeps the app running with the screen off. All of it is on
 * the main thread.
 */
class RideRecorder(
    private val journal: RideJournal,
    private val choices: RecordChoices,
    private val scope: CoroutineScope,
    private val feed: LocationFeed? = null,
    private val now: () -> Long = System::currentTimeMillis,
    private val battery: () -> Int? = { null },
    private val postLive: (suspend (LiveUpdate) -> Unit)? = null,
    /** Start, pause, resume and end, for the notification and its service. */
    private val onChange: (RideRecorder) -> Unit = {},
    /** Each point that the recording kept, for the route that it follows. */
    private val onFix: (RidePoint) -> Unit = {},
    private val onStarted: (UUID, Sport) -> Unit = { _, _ -> },
    /** After the last reading is on its way. */
    private val onEnded: (UUID) -> Unit = {},
) {
    enum class State { Idle, Recording, Paused }

    var state by mutableStateOf(State.Idle)
        private set
    var clock by mutableStateOf(ActiveClock())
        private set
    var tracker = RideTracker()
        private set

    /** Goes up with each kept fix. [tracker] is not Compose state itself, thus a screen reads this with it. */
    var fixes by mutableStateOf(0)
        private set

    /** The last fix, also before Start: for the map and "GPS ready". */
    var lastFix by mutableStateOf<RidePoint?>(null)
        private set
    private var lastFixAt = 0L

    /** One that was cut off, until the user saves or discards it. */
    var recovered by mutableStateOf(journal.load())
        private set

    /** The sport of the next recording, or of the one that runs. */
    var sport by mutableStateOf(choices.sport)
        private set
    var chosenBike by mutableStateOf(choices.bike(sport))
        private set
    var chosenKit by mutableStateOf(choices.kit(sport))
        private set
    var recordingId: UUID? = null
        private set
    private var bikeId: Int? = null
    private var kitId: Int? = null
    /** The planned workout that the recording is. */
    private var workoutId: Int? = null
    private var onScreen = false
    private var lastLive = 0L
    private var ticking: Job? = null

    /** How often the position goes to the server: more often with a live link, whose page then has one at once. */
    var liveEveryMs = LIVE_MS
        set(value) {
            val sooner = value < field
            field = value
            if (sooner && isRecording) sendLive(force = true)
        }

    // For the log
    private var leftOut = 0
    private var lastHeard: Long? = null

    init {
        recovered?.let { AppLog.recording.info("{} {} wasn't finished: offered to save", word(it.sport), id(it.id)) }
    }

    val isRecording: Boolean get() = state != State.Idle
    val elapsedS: Double get() = clock.elapsed(now())

    /** A recent fix that the tracker would keep. */
    val gpsReady: Boolean get() = (lastFix?.accuracy ?: return false) <= RideTracker.MAX_ACCURACY && now() - lastFixAt < 10_000

    /** The Record screen is open: the map wants the position, before Start too. During a recording the feed runs already. */
    fun warmUp() {
        onScreen = true
        if (state == State.Idle && sport.usesGps) feed?.start(background = false)
    }

    fun coolDown() {
        onScreen = false
        if (state == State.Idle) feed?.stop()
    }

    /** Not during a recording: a ride can't become a run halfway. */
    fun choose(sport: Sport) {
        if (state != State.Idle || sport !in Sport.onPhone) return
        this.sport = sport
        choices.sport = sport
        chosenBike = choices.bike(sport)
        chosenKit = choices.kit(sport)
        if (onScreen) if (sport.usesGps) feed?.start(background = false) else feed?.stop()
    }

    fun chooseBike(id: Int) {
        if (state != State.Idle) return
        chosenBike = id
        choices.setBike(id, sport)
    }

    fun chooseKit(id: Int) {
        if (state != State.Idle) return
        chosenKit = id
        choices.setKit(id, sport)
    }

    /** Nothing happens while a recovered recording waits, because the new journal would replace it ([startAfterSaving] saves it first). */
    fun start(bike: Int? = null, kit: Int? = null, workout: Int? = null) {
        if (state != State.Idle || recovered != null) return
        val at = now()
        val id = UUID.randomUUID()
        tracker = RideTracker()
        fixes = 0
        bikeId = bike.takeIf { sport.isRide }
        kitId = kit.takeIf { !sport.isRide }
        workoutId = workout
        recordingId = id
        clock = ActiveClock.started(at)
        journal.begin(at, sport, bikeId, kitId, id, workoutId)
        leftOut = 0
        lastHeard = null
        state = State.Recording
        AppLog.recording.info("{} {} started{}", word(sport), id(id), if (sport.usesGps) line(", with GPS") else line(", timed"))
        if (!journal.exists) AppLog.recording.error("{} has no journal: a crash would lose it", id(id))
        if (sport.usesGps) feed?.start(background = true)
        else {
            feed?.stop()
            ticking = scope.launch {
                while (true) {
                    delay(NOTE_MS)
                    note()
                }
            }
        }
        onStarted(id, sport)
        onChange(this)
        sendLive(force = true)
    }

    /** Start as the button does it: one that was cut off is saved first. If that fails, this throws and nothing starts. */
    fun startAfterSaving(bikes: List<Bike>, kit: List<Kit>, workout: Int? = null, keep: (ByteArray?, RideSummary, UUID) -> SavedRide) {
        if (isRecording) return
        if (recovered != null) saveRecovered(keep)
        start(Bike.pick(chosenBike, bikes, sport), Kit.pick(chosenKit, kit, sport), workout)
    }

    /** A timed session has no fixes in the journal, only how far it is. */
    private fun note() {
        if (isRecording && !sport.usesGps) journal.note(now(), elapsedS)
    }

    fun pause() {
        if (state != State.Recording) return
        state = State.Paused
        tracker.pause()
        clock = clock.pause(now())
        note()
        AppLog.recording.info("{} paused", id(recordingId))
        onChange(this)
    }

    fun resume() {
        if (state != State.Paused) return
        state = State.Recording
        tracker.resume()
        clock = clock.resume(now())
        lastHeard = null
        if (sport.usesGps) journal.newSegment()
        AppLog.recording.info("{} resumed", id(recordingId))
        onChange(this)
    }

    /**
     * Gives the recording to [keep], and stops only when that worked. With too little to save, or if [keep] fails, this throws and the recording
     * continues, so that the user can try again or discard it.
     */
    fun <T> finish(keep: (ByteArray?, RideSummary, UUID) -> T): T {
        val id = recordingId
        val active = elapsedS
        try {
            val kept = save(active, keep)
            AppLog.recording.info("{} finished after {}: {} points kept, {} left out", id(id), seconds(active), count(tracker.pointCount), count(leftOut))
            end()
            return kept
        } catch (e: AppError) {
            AppLog.recording.error("Finishing {}, {} points, still recording: {}", id(id), count(tracker.pointCount), why(e))
            throw e
        }
    }

    private fun <T> save(active: Double, keep: (ByteArray?, RideSummary, UUID) -> T): T {
        val start = clock.startedAt?.takeIf { isRecording } ?: throw AppError.rideTooShort
        val id = recordingId ?: UUID.randomUUID()
        if (!sport.usesGps) {
            if (active < RideSummary.MINIMUM_SESSION_S) throw AppError.sessionTooShort
            return keep(null, RideSummary.session(start, active, sport, bikeId, kitId).copy(workoutId = workoutId), id)
        }
        if (tracker.pointCount < 2) throw AppError.rideTooShort
        val summary = RideSummary.of(start, tracker, active, sport, bikeId, kitId).copy(workoutId = workoutId)
        return keep(GpxWriter.gpx(tracker.segments, summary), summary, id)
    }

    fun discard() {
        if (!isRecording) return
        AppLog.recording.info("{} discarded", id(recordingId))
        end()
    }

    private fun end() {
        state = State.Idle
        ticking?.cancel()
        ticking = null
        journal.clear()
        if (onScreen && sport.usesGps) feed?.start(background = false) else feed?.stop()
        onChange(this)
        sendLive(force = true)                              // idle, with the id of the recording
        val ended = recordingId
        recordingId = null
        liveEveryMs = LIVE_MS
        ended?.let(onEnded)
    }

    /** It stays offered, with its journal, unless [keep] works. */
    fun <T> saveRecovered(keep: (ByteArray?, RideSummary, UUID) -> T): T {
        val r = recovered ?: throw AppError.rideTooShort
        val summary = r.summary
        if (r.activeS == null && RideTracker(r.segments).pointCount < 2) {
            discardRecovered()
            throw AppError.rideTooShort
        }
        val kept = keep(if (r.activeS == null) GpxWriter.gpx(r.segments, summary) else null, summary, r.id ?: UUID.randomUUID())
        AppLog.recording.info("Unfinished {} saved", id(r.id))
        settled(r)
        return kept
    }

    fun discardRecovered() {
        val r = recovered ?: return
        AppLog.recording.info("Unfinished {} discarded", id(r.id))
        settled(r)
    }

    /** The app stopped before it could tell the server that this one ended. */
    private fun settled(r: RideJournal.Recovered) {
        recovered = null
        journal.clear()
        if (r.id != null) post(LiveUpdate(false, r.id, r.sport, r.summary.distance, r.summary.elapsedS, battery = battery()))
    }

    /** From the GPS. */
    fun received(point: RidePoint) {
        lastFix = point
        lastFixAt = now()
        if (state != State.Recording || !sport.usesGps) return
        lastHeard?.let { if (lastFixAt - it > QUIET_MS) AppLog.recording.info("GPS came back after {}", seconds((lastFixAt - it) / 1000.0)) }
        lastHeard = lastFixAt
        if (tracker.add(point)) {
            journal.append(point)
            fixes++
            onFix(point)
        } else leftOut++
        sendLive()
    }

    private fun sendLive(force: Boolean = false) {
        if (!force && now() - lastLive < liveEveryMs) return
        lastLive = now()
        post(LiveUpdate(
            isRecording, recordingId, sport, tracker.distance, elapsedS, if (state == State.Recording) tracker.currentSpeed else 0.0,
            lastFix.takeIf { isRecording && sport.usesGps }, battery(),
        ))
    }

    /** One that is lost doesn't matter: the recording itself is in the journal. */
    private fun post(update: LiveUpdate) {
        postLive?.let { scope.launch { it(update) } }
    }

    companion object {
        const val LIVE_MS = 15_000L
        const val NOTE_MS = 30_000L
        private const val QUIET_MS = 20_000L
    }
}

/** Of the readings, only the first that gets through, the first that fails, when they get through again, and the last go to the log. */
class LivePostLog {
    private var recording: UUID? = null
    private var through = false
    private var failed = 0

    fun note(update: LiveUpdate, error: AppError?) {
        if (recording != update.recording) {
            recording = update.recording
            through = false
            failed = 0
        }
        if (error != null) {
            failed++
            if (!update.riding) AppLog.live.error("The last reading of {}: {}", id(update.recording), why(error))
            else if (failed == 1) AppLog.live.error("Reading of {} not taken: {}", id(update.recording), why(error))
            return
        }
        if (failed > 0) AppLog.live.info("Readings of {} get through again after {} failed", id(update.recording), count(failed))
        else if (!through) AppLog.live.info("The server takes the readings of {}", id(update.recording))
        if (!update.riding) AppLog.live.info("Last reading of {} sent", id(update.recording))
        through = true
        failed = 0
    }
}
