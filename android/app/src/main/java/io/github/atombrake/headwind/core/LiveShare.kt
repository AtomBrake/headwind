package io.github.atombrake.headwind.core

import android.content.SharedPreferences
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import io.github.atombrake.headwind.core.LogValue.Companion.count
import io.github.atombrake.headwind.core.LogValue.Companion.id
import io.github.atombrake.headwind.core.LogValue.Companion.line
import io.github.atombrake.headwind.core.LogValue.Companion.why
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.add
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.serializer
import java.util.UUID
import kotlin.math.roundToInt

// The live tracking link (services/live_share.py): a page that anyone with it opens in a browser, to see where you are, the track so far and
// the figures. ios/Shared/LiveShare.swift and ios/Headwind/Record/LiveShareController.swift, without the parts for the Watch.

/** One of the athlete's contacts that the server emails a new link to (services/contacts.py), and how it went. */
@Serializable
data class LiveRecipient(val name: String, /** "sending", "sent" or "failed". */ val state: String, val error: String? = null) {
    val isSending: Boolean get() = state == "sending"
    val isSent: Boolean get() = state == "sent"
    val isFailed: Boolean get() = !isSending && !isSent
}

object LiveRecipients {
    /** "Sam", "Sam and Alex", "Sam, Alex and Jo". */
    fun names(names: List<String>): String = if (names.size < 2) names.firstOrNull().orEmpty() else names.dropLast(1).joinToString(", ") + " and " + names.last()

    fun settled(all: List<LiveRecipient>): Boolean = all.none { it.isSending }

    /** Someone gets the link or has it: the share sheet needn't open at Start. */
    fun anyReached(all: List<LiveRecipient>?): Boolean = all.orEmpty().any { !it.isFailed }

    /** "Sent to Sam and Alex.", "Emailing Sam…", "Could not send to Jo: <why>.", together as they apply. */
    fun summary(all: List<LiveRecipient>): String? {
        fun who(which: (LiveRecipient) -> Boolean) = all.filter(which).takeIf { it.isNotEmpty() }?.let { r -> names(r.map { it.name }) }
        return listOfNotNull(
            who { it.isSent }?.let { "Sent to $it." },
            who { it.isSending }?.let { "Emailing $it…" },
            who { it.isFailed }?.let { "Could not send to $it" + (all.firstNotNullOfOrNull { r -> r.error.takeIf { r.isFailed } }?.let { why -> ": ${why.trimEnd('.')}." } ?: ".") },
        ).joinToString(" ").ifEmpty { null }
    }
}

/** POST and GET /api/v1/live/share. */
@Serializable
data class LiveShareReply(
    val url: String, val recording: String,
    /** Seconds since 1970. */
    val expiresAt: Double,
    val ended: Boolean = false,
    /** How often to send the position while the link runs. */
    val sendEveryS: Double? = null,
    val contacts: List<LiveRecipient>? = null,
    /** null when none was asked for, or the server doesn't have it any more. */
    val route: Route? = null,
) {
    @Serializable data class Route(val id: Int, val shown: Boolean = false)
}

/** 409: the server has no https address that others can open. */
@Serializable
private data class LiveShareRefusal(val error: String, val settingsUrl: String? = null)

/** How often the phone sends its position. */
object LiveCadence {
    /** For Home Assistant each 15 s, and with a link as the server asks: 5 s, never less than 1 and never more than 15. */
    fun everyMs(sharing: Boolean, sendEveryS: Double? = null): Long = when {
        !sharing -> RideRecorder.LIVE_MS
        sendEveryS == null || !sendEveryS.isFinite() || sendEveryS <= 0 -> 5000
        else -> (sendEveryS * 1000).toLong().coerceIn(1000, RideRecorder.LIVE_MS)
    }
}

/** What was recorded before sharing began, thinned as the server thins what it keeps (live_share._add_point). */
object LiveTrack {
    const val LIMIT = 5000

    /** At most [limit], spread over the track, with its last one kept. */
    fun thinned(points: List<RidePoint>, limit: Int = LIMIT): List<RidePoint> {
        val kept = mutableListOf<RidePoint>()
        points.forEach { p ->
            val last = kept.lastOrNull()
            if (last != null) {
                if (p.time <= last.time) return@forEach
                val moved = last.distance(p)
                if (moved < 5 || (moved < 25 && p.time - last.time < 10_000)) return@forEach
            }
            kept += p
        }
        if (kept.size <= limit) return kept
        val step = (kept.size - 1).toDouble() / (limit - 1)
        return List(limit) { kept[(it * step).roundToInt()] }
    }
}

object LiveShareBody {
    /** The start of a link: with the track so far, and the route that the recording follows. */
    fun start(recording: UUID, sport: Sport, points: List<RidePoint> = emptyList(), route: Int? = null, showRoute: Boolean = false): JsonObject = buildJsonObject {
        put("recording", "$recording")
        put("sport", sport.raw)
        LiveTrack.thinned(points).takeIf { it.isNotEmpty() }?.let { track ->
            putJsonArray("track") { track.forEach { p -> add(buildJsonArray { add(p.lat); add(p.lon); add(p.time / 1000.0) }) } }
        }
        if (route != null) {
            put("route", route)
            put("show_route", showRoute)
        }
    }

    fun stop(recording: String): JsonObject = buildJsonObject { put("recording", recording) }
}

/** The link of the recording, from its start until one hour after the end (or Stop sharing). It never holds the recording up. */
class LiveShareController(
    private val prefs: SharedPreferences?,
    private val scope: CoroutineScope,
    private val pairing: () -> Pairing?,
    /** The route that the recording follows, or will. */
    private val followedRoute: () -> Int? = { null },
    private val now: () -> Long = System::currentTimeMillis,
    private val clientFor: (Pairing) -> ApiClient = { ApiClient(it) },
) {
    @Serializable
    data class Link(
        val recording: String, val url: String, /** Milliseconds since 1970. */ val expiresAt: Long, val sport: String,
        val ended: Boolean = false, val recipients: List<LiveRecipient>? = null,
        /** Started with a route that the server didn't take: the page has no distance to go. */
        val routeMissing: Boolean = false,
    )

    /** Why there is no link, and the page of the server where that can be put right. */
    data class Problem(val message: String, val settings: String? = null)

    /** Settings: a link with each recording. */
    var byDefault by mutableStateOf(prefs?.getInt(DEFAULT, 0) == 1)
        private set

    /** The switch on the Record screen before Start. After each recording it goes back to [byDefault]. */
    var wanted by mutableStateOf(byDefault)

    /** Whether the page draws the route. Off at the start: a link then shows where you are, and not where you go. */
    var showRoute by mutableStateOf(false)
        private set
    var busy by mutableStateOf(false)
        private set
    var problem by mutableStateOf<Problem?>(null)

    /** A link for the share sheet now. */
    var outgoing by mutableStateOf<Link?>(null)
    private var link by mutableStateOf(prefs?.getString(LINK, null)?.let { runCatching { ApiClient.json.decodeFromString<Link>(it) }.getOrNull() })
    private var following: Job? = null

    fun setDefault(on: Boolean) {
        byDefault = on
        wanted = on
        prefs?.edit()?.putInt(DEFAULT, if (on) 1 else 0)?.apply()
    }

    /** The one that still works, possibly of a recording that ended. */
    val current: Link? get() = link?.takeIf { it.expiresAt > now() }

    fun isSharing(recording: UUID?): Boolean = recording != null && current?.let { it.recording == "$recording" && !it.ended } == true

    /** For the recording that runs, with its track so far. */
    suspend fun start(recorder: RideRecorder) {
        val id = recorder.recordingId ?: return
        if (!recorder.sport.usesGps || busy) return
        val server = pairing() ?: run { problem = Problem(AppError.NotPaired.message); return }
        busy = true
        try {
            val route = followedRoute()
            val client = clientFor(server)
            val (status, bytes) = client.perform(client.json("POST", "live/share", LiveShareBody.start(id, recorder.sport, recorder.tracker.segments.flatten(), route, showRoute)))
            if (status == 409) runCatching { ApiClient.reply(bytes, 200, serializer<LiveShareRefusal>()) }.getOrNull()?.let { refusal ->
                AppLog.live.error("The server won't make a link for {} (HTTP 409)", id(id))
                wanted = false
                problem = Problem(refusal.error, refusal.settingsUrl)
                return
            }
            val reply = ApiClient.reply(bytes, status, serializer<LiveShareReply>())
            if (recorder.recordingId != id) {
                // It ended while the server answered, and its last reading was possibly there first: the link ends too
                AppLog.live.info("The link for {} came after the recording ended: ending it", id(id))
                client.sendJson<JsonElement>("DELETE", "live/share", LiveShareBody.stop("$id"))
                return
            }
            val missing = route != null && reply.route == null
            val new = Link("$id", reply.url, (reply.expiresAt * 1000).toLong(), recorder.sport.raw, reply.ended, reply.contacts, missing)
            keep(new)
            recorder.liveEveryMs = LiveCadence.everyMs(sharing = true, reply.sendEveryS)
            AppLog.live.info("Link running for {}{}", id(id), if (missing) line(", without its route") else line(""))
            log(reply.contacts, id)
            if (!LiveRecipients.anyReached(reply.contacts)) outgoing = new       // no person gets it: the share sheet, to send it
            follow("$id", client, reply.contacts.orEmpty())
        } catch (e: AppError) {
            AppLog.live.error("Starting a link for {}: {}", id(id), why(e))
            wanted = false
            problem = Problem("Headwind could not start the live link: ${e.message} The recording continues.")
        } finally {
            busy = false
        }
    }

    /** The server emails the contacts after its reply: asks each 3 s how it went, for one minute at most. */
    private fun follow(recording: String, client: ApiClient, first: List<LiveRecipient>) {
        following?.cancel()
        if (LiveRecipients.settled(first)) return
        following = scope.launch {
            repeat(20) {
                delay(3000)
                val reply = try {
                    client.get<LiveShareReply>("live/share", mapOf("recording" to recording))
                } catch (e: AppError) {
                    if (e.isNotFound) return@launch else return@repeat          // the link is gone; or no signal: again
                }
                val all = reply.contacts.orEmpty()
                val l = link?.takeIf { it.recording == recording } ?: return@launch
                if (l.recipients != all) {
                    keep(l.copy(recipients = all))
                    log(all, UUID.fromString(recording))
                }
                if (LiveRecipients.settled(all)) return@launch
            }
        }
    }

    /** Before Start it's kept for the link to come. With the link running, the server is told. */
    suspend fun setShowRoute(on: Boolean, recorder: RideRecorder) {
        val was = showRoute
        showRoute = on
        val id = recorder.recordingId
        val server = pairing()
        if (id == null || server == null || !isSharing(id) || busy) return
        busy = true
        try {
            val route = followedRoute()
            val reply = clientFor(server).sendJson<LiveShareReply>("POST", "live/share", LiveShareBody.start(id, recorder.sport, route = route, showRoute = on))
            showRoute = reply.route?.shown == true
            link?.takeIf { it.recording == "$id" }?.let { keep(it.copy(routeMissing = route != null && reply.route == null)) }
        } catch (e: AppError) {
            AppLog.live.error("Changing the link for {}: {}", id(id), why(e))
            showRoute = was
            problem = Problem("Headwind could not change the live link: ${e.message}")
        } finally {
            busy = false
        }
    }

    /** It ends at once for each person who has it. */
    suspend fun stop(recorder: RideRecorder) {
        if (busy) return
        val l = current ?: run { keep(null); return }
        val server = pairing() ?: run { problem = Problem(AppError.NotPaired.message); return }
        busy = true
        val id = runCatching { UUID.fromString(l.recording) }.getOrNull()
        try {
            clientFor(server).sendJson<JsonElement>("DELETE", "live/share", LiveShareBody.stop(l.recording))
            AppLog.live.info("Stopped the link for {}", id(id))
            following?.cancel()
            keep(null)
            if ("${recorder.recordingId}" == l.recording) recorder.liveEveryMs = RideRecorder.LIVE_MS
            wanted = false
        } catch (e: AppError) {
            AppLog.live.error("Stopping the link for {}: {}", id(id), why(e))
            problem = Problem("Headwind could not stop the live link: ${e.message} Try again, or stop it on the server.")
        } finally {
            busy = false
        }
    }

    /** Saved or discarded, and its idle reading is on the way: the link works for one hour more. */
    fun recordingEnded(recording: UUID) {
        link?.takeIf { it.recording == "$recording" && !it.ended }?.let { keep(it.copy(ended = true, expiresAt = minOf(it.expiresAt, now() + AFTER_END_MS))) }
        wanted = byDefault
        showRoute = false
    }

    private fun keep(new: Link?) {
        link = new
        prefs?.edit()?.apply { if (new == null) remove(LINK) else putString(LINK, ApiClient.json.encodeToString(new)) }?.apply()
    }

    /** In numbers, never who. */
    private fun log(all: List<LiveRecipient>?, id: UUID) {
        if (!all.isNullOrEmpty()) AppLog.live.info("Emailing the link for {}: {} sent, {} going, {} failed", id(id), count(all.count { it.isSent }), count(all.count { it.isSending }), count(all.count { it.isFailed }))
    }

    companion object {
        private const val DEFAULT = "live-share-default"
        private const val LINK = "live-share-link"

        /** services/live_share.AFTER_END_S. */
        const val AFTER_END_MS = 3_600_000L
    }
}

/** GET /api/v1/contacts: the people that the server emails a link to when it starts, and a safety alert if you stop for a long time. */
@Serializable
data class ContactList(val contacts: List<Contact> = emptyList(), val email: Email = Email(), /** null from an older server. */ val safety: Safety? = null) {
    @Serializable data class Contact(val id: Int, val name: String, val email: String, val liveLinks: Boolean = false, /** null from an older server. */ val safetyAlerts: Boolean? = null)

    /** Whether the server can send email, and if not why. */
    @Serializable data class Email(val ready: Boolean = true, val error: String? = null, val settingsUrl: String? = null)

    /** How long stopped, away from home with a link running, before an alert. */
    @Serializable data class Safety(val afterMin: Int, val choices: List<Int> = emptyList())
}
