package io.github.atombrake.headwind.core

import kotlinx.serialization.KSerializer
import kotlinx.serialization.Serializable
import kotlinx.serialization.descriptors.PrimitiveKind
import kotlinx.serialization.descriptors.PrimitiveSerialDescriptor
import kotlinx.serialization.encoding.Decoder
import kotlinx.serialization.encoding.Encoder
import kotlinx.serialization.json.Json
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.time.Instant
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale
import java.util.UUID
import kotlin.math.asin
import kotlin.math.cos
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt

// A recording and its arithmetic, with no Android in it: ios/Shared/RidePoint, RideTracker, RideJournal, RideSummary and GPXWriter. Times are
// milliseconds since 1970.

/** One GPS fix as it goes into the GPX file. */
@Serializable
data class RidePoint(
    val time: Long, val lat: Double, val lon: Double, val ele: Double? = null,
    /** Metres either way; used to drop poor fixes. */
    val accuracy: Double? = null,
    /** m/s, as the phone gives it; null when it didn't know. */
    val speed: Double? = null,
) {
    /** Great-circle distance in metres (the same formula as the server's services/parser.py _haversine). */
    fun distance(other: RidePoint): Double {
        val p1 = Math.toRadians(lat)
        val p2 = Math.toRadians(other.lat)
        val dp = Math.toRadians(other.lat - lat)
        val dl = Math.toRadians(other.lon - lon)
        val a = sin(dp / 2) * sin(dp / 2) + cos(p1) * cos(p2) * sin(dl / 2) * sin(dl / 2)
        return 2 * 6_371_000.0 * asin(min(1.0, sqrt(a)))
    }
}

/**
 * Collects fixes into the segments of a track, with running totals. The limits are those that the server uses when it reads the GPX
 * (services/parser.py), so the figures on the screen are as near as possible to what Headwind shows afterwards.
 */
class RideTracker() {
    /** One list per stretch between pauses; each becomes a <trkseg>, so paused time isn't drawn as a straight line. */
    private val stretches = mutableListOf(mutableListOf<RidePoint>())
    val segments: List<List<RidePoint>> get() = stretches
    var isPaused = false
        private set
    var distance = 0.0
        private set
    var movingS = 0.0
        private set
    var elevationGain = 0.0
        private set
    var currentSpeed = 0.0
        private set
    private var elevationRef: Double? = null

    val pointCount: Int get() = stretches.sumOf { it.size }
    val lastPoint: RidePoint? get() = stretches.lastOrNull { it.isNotEmpty() }?.last()
    val averageSpeed: Double get() = if (movingS > 0) distance / movingS else 0.0

    /** Made again from a recovered journal. */
    constructor(segments: List<List<RidePoint>>) : this() {
        segments.forEachIndexed { i, segment ->
            if (i > 0) resume()
            segment.forEach(::add)
        }
    }

    fun pause() {
        isPaused = true
        currentSpeed = 0.0
    }

    /** Fixes after this go in a new segment, unless nothing was recorded since the last one began. */
    fun resume() {
        isPaused = false
        if (stretches.last().isNotEmpty()) stretches.add(mutableListOf())
    }

    /** Whether the fix was kept. */
    fun add(point: RidePoint): Boolean {
        if (isPaused) return false
        if (point.accuracy != null && (point.accuracy < 0 || point.accuracy > MAX_ACCURACY)) return false

        // Distance and speed only within a segment: the gap across a pause isn't distance ridden
        val previous = stretches.last().lastOrNull()
        if (previous != null) {
            val dt = (point.time - previous.time) / 1000.0
            if (dt <= 0) return false
            val d = previous.distance(point)
            if (d / dt > MAX_PLAUSIBLE_SPEED) return false
            distance += d
            currentSpeed = point.speed ?: (d / dt)
            if (currentSpeed >= MOVING_SPEED) movingS += min(dt, 30.0)
        } else if (lastPoint?.let { point.time <= it.time } == true) return false

        point.ele?.let { ele ->
            val ref = elevationRef
            when {
                ref == null -> elevationRef = ele
                ele - ref >= CLIMB_HYSTERESIS -> { elevationGain += ele - ref; elevationRef = ele }
                ref - ele >= CLIMB_HYSTERESIS -> elevationRef = ele
            }
        }
        stretches.last().add(point)
        return true
    }

    companion object {
        /** Fixes less accurate than this are dropped (a phone in a pocket under trees can report ±100 m). */
        const val MAX_ACCURACY = 50.0

        /** At or above this speed counts as moving: the limit of the server (services/parser.py MOVING_MPS). */
        const val MOVING_SPEED = 0.3

        /** Faster than this between two fixes is a GPS jump, not riding. */
        const val MAX_PLAUSIBLE_SPEED = 30.0

        /** Climbing counts once the altitude is this far above the last low point, to ignore GPS noise. */
        const val CLIMB_HYSTERESIS = 3.0
    }
}

/** Time spent recording, without the pauses. */
data class ActiveClock(val startedAt: Long? = null, private val before: Long = 0, private val runningSince: Long? = null) {
    val isRunning: Boolean get() = runningSince != null

    fun pause(at: Long): ActiveClock = if (runningSince == null) this else copy(before = before + (at - runningSince), runningSince = null)
    fun resume(at: Long): ActiveClock = if (runningSince != null || startedAt == null) this else copy(runningSince = at)

    /** Seconds. */
    fun elapsed(at: Long): Double = (before + (runningSince?.let { at - it } ?: 0)) / 1000.0

    companion object {
        fun started(at: Long) = ActiveClock(at, 0, at)
    }
}

/** The headline figures of a finished recording, with its sport and bike or kit. A timed session (strength, a treadmill) is only this. */
@Serializable
data class RideSummary(
    val start: Long, val distance: Double, val movingS: Double, val elapsedS: Double, val elevationGain: Double,
    @Serializable(StoredSport::class) val sport: Sport = Sport.Ride,
    /** The bike chosen for a ride; null leaves it to the server's default. */
    val bikeId: Int? = null,
    /** The shoes or other kit chosen for anything but a ride; null leaves it to the server's default. */
    val kitId: Int? = null,
    /** The planned workout that it was recorded as ([PlannedWorkout.id]), sent with the upload. */
    val workoutId: Int? = null,
) {
    /** "Morning Ride", "Evening Run": the names that Headwind gives to imported rides. */
    fun name(zone: ZoneId = ZoneId.systemDefault()): String = when (Instant.ofEpochMilli(start).atZone(zone).hour) {
        in 5..11 -> "Morning"
        in 12..16 -> "Afternoon"
        in 17..20 -> "Evening"
        else -> "Night"
    } + " " + sport.nameWord

    companion object {
        fun of(start: Long, tracker: RideTracker, elapsedS: Double, sport: Sport, bikeId: Int?, kitId: Int?) =
            made(start, tracker.distance, tracker.movingS, elapsedS, tracker.elevationGain, sport, bikeId, kitId)

        /** A timed session: moving for all the time recorded. */
        fun session(start: Long, elapsedS: Double, sport: Sport, bikeId: Int?, kitId: Int?) = made(start, 0.0, elapsedS, elapsedS, 0.0, sport, bikeId, kitId)

        /** A ride has a bike and no kit, all others the opposite. */
        private fun made(start: Long, distance: Double, movingS: Double, elapsedS: Double, gain: Double, sport: Sport, bikeId: Int?, kitId: Int?) =
            RideSummary(start, distance, movingS, elapsedS, gain, sport, bikeId.takeIf { sport.isRide }, kitId.takeIf { !sport.isRide })

        /** The shortest timed session that the server keeps (services/manual_activity). */
        const val MINIMUM_SESSION_S = 60.0
    }
}

/** A sport as the phone keeps it. One that this version doesn't know is a ride. */
object StoredSport : KSerializer<Sport> {
    override val descriptor = PrimitiveSerialDescriptor("Sport", PrimitiveKind.STRING)
    override fun serialize(encoder: Encoder, value: Sport) = encoder.encodeString(value.raw)
    override fun deserialize(decoder: Decoder): Sport = Sport.stored(decoder.decodeString())
}

/** GPX 1.1 in the form that services/parser.py reads: one <trk> with the sport as its type, and a <trkseg> per stretch between pauses. */
object GpxWriter {
    fun gpx(segments: List<List<RidePoint>>, name: String, type: String): ByteArray = buildString {
        append("""<?xml version="1.0" encoding="UTF-8"?>""").append('\n')
        append("""<gpx version="1.1" creator="Headwind Android" xmlns="http://www.topografix.com/GPX/1/1" """)
        append("""xmlns:gpxtpx="http://www.garmin.com/xmlschemas/TrackPointExtension/v2" xmlns:hw="https://github.com/AtomBrake/headwind">""").append('\n')
        segments.firstOrNull { it.isNotEmpty() }?.let { append("  <metadata><time>${time(it.first().time)}</time></metadata>\n") }
        append("  <trk>\n    <name>${escape(name)}</name>\n    <type>${escape(type)}</type>\n")
        segments.filter { it.isNotEmpty() }.forEach { segment ->
            append("    <trkseg>\n")
            segment.forEach { p ->
                append("      <trkpt lat=\"${"%.7f".format(Locale.ROOT, p.lat)}\" lon=\"${"%.7f".format(Locale.ROOT, p.lon)}\">")
                p.ele?.let { append("<ele>${"%.1f".format(Locale.ROOT, it)}</ele>") }
                append("<time>${EXACT.format(Instant.ofEpochMilli(p.time))}</time>")
                if (p.speed != null || p.accuracy != null) {        // as ios/Shared/GPXWriter.swift: services/parser.py reads the speed
                    append("<extensions>")
                    p.speed?.let { append("<gpxtpx:TrackPointExtension><gpxtpx:speed>${"%.2f".format(Locale.ROOT, it)}</gpxtpx:speed></gpxtpx:TrackPointExtension>") }
                    p.accuracy?.let { append("<hw:hacc>${"%.1f".format(Locale.ROOT, it)}</hw:hacc>") }
                    append("</extensions>")
                }
                append("</trkpt>\n")
            }
            append("    </trkseg>\n")
        }
        append("  </trk>\n</gpx>\n")
    }.encodeToByteArray()

    fun gpx(segments: List<List<RidePoint>>, summary: RideSummary): ByteArray = gpx(segments, summary.name(), summary.sport.gpxType)

    private val EXACT = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss.SSS'Z'", Locale.ROOT).withZone(ZoneOffset.UTC)

    private fun time(ms: Long) = DateTimeFormatter.ISO_INSTANT.format(Instant.ofEpochMilli(ms).truncatedTo(ChronoUnit.SECONDS).atOffset(ZoneOffset.UTC))

    private fun escape(s: String) = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\"", "&quot;")
}

/**
 * Adds each kept fix to a file during the recording, so that a crash, an empty battery or a stop by the system doesn't lose it. The next time
 * the app opens, the recorder finds the journal and offers to save it. A timed session has no fixes: it notes its time now and then.
 *
 * One JSON object per line: {"start":…,"sport":"Run","bike":3,"kit":2,"id":"<uuid>","workout":7}, {"p":{point}}, {"seg":true} (after a pause), and
 * {"tick":{"at":…,"active":…}}.
 */
class RideJournal(private val file: File) {
    data class Recovered(
        val start: Long, val sport: Sport, val bikeId: Int?, val kitId: Int?, val segments: List<List<RidePoint>>,
        /** The recording's id, given at Start: the client_id of its upload. */
        val id: UUID?,
        /** How long a timed session had been recorded, in seconds. */
        val activeS: Double? = null,
        val workoutId: Int? = null,
    ) {
        val summary: RideSummary get() {
            if (activeS != null) return RideSummary.session(start, activeS, sport, bikeId, kitId).copy(workoutId = workoutId)
            val tracker = RideTracker(segments)
            return RideSummary.of(start, tracker, ((tracker.lastPoint?.time ?: start) - start) / 1000.0, sport, bikeId, kitId).copy(workoutId = workoutId)
        }
    }

    @Serializable private data class Tick(val at: Long, val active: Double)

    @Serializable
    private data class Event(
        val start: Long? = null, val sport: String? = null, val bike: Int? = null, val kit: Int? = null, val id: String? = null,
        val p: RidePoint? = null, val seg: Boolean? = null, val tick: Tick? = null, val workout: Int? = null,
    )

    val exists: Boolean get() = file.exists()

    fun begin(start: Long, sport: Sport, bikeId: Int?, kitId: Int?, id: UUID?, workoutId: Int? = null) {
        file.delete()
        file.parentFile?.mkdirs()
        write(Event(start = start, sport = sport.raw, bike = bikeId, kit = kitId, id = id?.toString(), workout = workoutId))
    }

    fun append(point: RidePoint) = write(Event(p = point))
    fun newSegment() = write(Event(seg = true))
    fun note(at: Long, activeS: Double) = write(Event(tick = Tick(at, activeS)))
    fun clear() { file.delete() }

    /** null with no journal, or too little in it: the server would refuse a track of one point on each try, and a session under a minute. */
    fun load(): Recovered? {
        val lines = try { file.readLines() } catch (_: IOException) { return null }
        var head = Event()
        val segments = mutableListOf(mutableListOf<RidePoint>())
        var active: Double? = null
        lines.forEach { line ->
            // A crash during a write can leave half a line at the end
            val e = try { json.decodeFromString<Event>(line) } catch (_: IllegalArgumentException) { return@forEach }
            if (e.start != null) head = e
            e.p?.let(segments.last()::add)
            if (e.seg == true && segments.last().isNotEmpty()) segments.add(mutableListOf())
            e.tick?.let { active = it.active }
        }
        segments.removeAll { it.isEmpty() }
        val sport = Sport.stored(head.sport)
        val id = head.id?.let { runCatching { UUID.fromString(it) }.getOrNull() }
        if (!sport.usesGps) {
            val start = head.start ?: return null
            val s = active?.takeIf { it >= RideSummary.MINIMUM_SESSION_S } ?: return null
            return Recovered(start, sport, head.bike, head.kit, emptyList(), id, s, head.workout)
        }
        if (segments.sumOf { it.size } < 2) return null
        return Recovered(head.start ?: segments.first().first().time, sport, head.bike, head.kit, segments, id, workoutId = head.workout)
    }

    private fun write(event: Event) {
        try {
            FileOutputStream(file, true).use { it.write((json.encodeToString(event) + "\n").encodeToByteArray()) }
        } catch (_: IOException) {
            // the recording goes on without: RideRecorder logs a journal that isn't there
        }
    }

    private companion object {
        val json = Json { ignoreUnknownKeys = true; explicitNulls = false; encodeDefaults = false }
    }
}

/**
 * Android gives heights above the ellipsoid, which in Britain are about 50 m more than those above the sea on a map. The GPS chip says the
 * difference in its own sentences (NMEA GGA). One value is used for a whole recording, as a change halfway would look like a climb. Until it
 * is known a fix has no height, and after [PATIENCE_MS] without one the heights stay as they are.
 */
class SeaLevel {
    private var separation: Double? = null
    private var waitingSince: Long? = null

    fun heard(nmea: String) {
        if (separation == null) separation(nmea)?.let { separation = it }
    }

    fun height(ellipsoid: Double, now: Long): Double? {
        separation?.let { return ellipsoid - it }
        val since = waitingSince ?: now.also { waitingSince = it }
        if (now - since < PATIENCE_MS) return null
        separation = 0.0
        return ellipsoid
    }

    companion object {
        const val PATIENCE_MS = 15_000L

        /** "$GPGGA,time,lat,N,lon,W,quality,satellites,hdop,altitude,M,separation,M,…": null for another sentence, or without a fix. */
        fun separation(nmea: String): Double? {
            val f = nmea.trim().split(',')
            if (f.size < 13 || !f[0].endsWith("GGA") || f[6].isEmpty() || f[6] == "0" || f[12].take(1) != "M") return null
            return f[11].toDoubleOrNull()?.takeIf { it in -120.0..120.0 }
        }
    }
}
