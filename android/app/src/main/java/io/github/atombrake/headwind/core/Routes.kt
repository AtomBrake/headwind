package io.github.atombrake.headwind.core

import android.content.SharedPreferences
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.builtins.MapSerializer
import kotlinx.serialization.builtins.serializer
import kotlinx.serialization.json.Json
import java.io.File
import java.io.IOException
import java.util.UUID

/** The athlete's routes that suit the sport, newest first (api 7). */
suspend fun ApiClient.routes(sport: Sport): List<RouteSummary> = get<RouteList>("routes", mapOf("sport" to sport.raw)).routes

/** One route to follow, with the athlete's pace for the sport. */
suspend fun ApiClient.route(id: Int, sport: Sport): FollowRoute =
    get<FollowRoute>("routes/$id", mapOf("sport" to sport.raw)).copy(fetchedAt = System.currentTimeMillis()).also { if (!it.isUsable) throw AppError.UnexpectedResponse }

/**
 * The routes that this phone keeps, so that one can be followed without a signal (ios/Shared/Routes.swift): the one chosen for the next
 * recording or followed now, each route that was opened, and the last list for each sport.
 */
class RouteStore(private val folder: File, private val prefs: SharedPreferences?) {
    /** The last list for each sport, shown while a new one loads and when there is no signal. */
    var lists by mutableStateOf(read("lists.json")?.let { decode(LISTS, it) }.orEmpty())
        private set
    var chosen by mutableStateOf(prefs?.getInt(CHOSEN, 0)?.takeIf { it > 0 }?.let(::stored))
        private set

    /** Alerts off the route, and how far off counts. */
    var alerts by mutableStateOf(prefs?.getInt(ALERTS, 1) != 0)
        private set
    var offMetres by mutableStateOf(prefs?.getInt(OFF, 0)?.takeIf { it > 0 } ?: OffRouteAlarm.STANDARD.toInt())
        private set
    var turnAlerts by mutableStateOf(prefs?.getInt(TURNS, 1) != 0)
        private set

    fun switchAlerts(on: Boolean) { alerts = on; put(ALERTS, if (on) 1 else 0) }
    fun switchTurnAlerts(on: Boolean) { turnAlerts = on; put(TURNS, if (on) 1 else 0) }
    fun alertAt(metres: Int) { offMetres = metres; put(OFF, metres) }

    /** Follow this one next, or none. */
    fun choose(route: FollowRoute?) {
        route?.let(::keep)
        chosen = route
        put(CHOSEN, route?.id ?: 0)
    }

    fun stored(id: Int): FollowRoute? = read(name(id))?.let { decode(FollowRoute.serializer(), it) }

    fun remember(list: List<RouteSummary>, sport: Sport) {
        lists = lists + (sport.raw to list)
        write("lists.json", json.encodeToString(LISTS, lists))
    }

    /** The routes are of the server that the phone is paired with. Unpaired they stay: it possibly pairs with the same one again. */
    fun use(server: String?) {
        if (server == null) return
        if (prefs?.getString(SERVER, null)?.let { it != server } == true) forget()
        moved(server)
    }

    /** The same server, at another address. */
    fun moved(server: String) { prefs?.edit()?.putString(SERVER, server)?.apply() }

    /** The routes of one server mean nothing on another one. */
    fun forget() {
        choose(null)
        folder.deleteRecursively()
        lists = emptyMap()
    }

    private fun keep(route: FollowRoute) {
        write(name(route.id), json.encodeToString(FollowRoute.serializer(), route))
        folder.listFiles { f -> f.name.startsWith("route-") && f.name != name(route.id) }.orEmpty().sortedByDescending { it.lastModified() }.drop(KEEP - 1).forEach { it.delete() }
    }

    private fun name(id: Int) = "route-$id.json"
    private fun put(key: String, value: Int) { prefs?.edit()?.putInt(key, value)?.apply() }
    private fun read(name: String): String? = try { File(folder, name).readText() } catch (_: IOException) { null }
    private fun <T> decode(how: kotlinx.serialization.KSerializer<T>, text: String): T? = try { json.decodeFromString(how, text) } catch (_: IllegalArgumentException) { null }

    /** Without it the route is only not there after a restart. */
    private fun write(name: String, text: String) {
        try { folder.mkdirs(); File(folder, name).writeText(text) } catch (_: IOException) { }
    }

    private companion object {
        const val SERVER = "route-server"
        const val CHOSEN = "route-chosen"
        const val ALERTS = "route-alerts"
        const val OFF = "route-off-metres"
        const val TURNS = "route-turn-alerts"
        const val KEEP = 30
        val LISTS = MapSerializer(String.serializer(), ListSerializer(RouteSummary.serializer()))
        val json = Json { ignoreUnknownKeys = true }
    }
}

/** Follows the chosen route during a recording: the place on it, the finish time, and the alerts. [RideRecorder] gives it each fix. */
class RouteGuide(
    private val store: RouteStore,
    /** With the alerts on: for the vibration or the notification. */
    private val onAlarm: (OffRouteAlarm.Event, FollowRoute, offBy: Double?) -> Unit = { _, _, _ -> },
    private val onTurn: (TurnAlarm.Event) -> Unit = {},
) {
    /** What the Record screen shows. */
    data class Progress(
        val route: FollowRoute, val done: Double? = null, val left: Double? = null, /** Metres to the nearest of the route. */ val offBy: Double? = null,
        val isOff: Boolean = false, val finishAt: Long? = null, val nextTurn: RouteTurn? = null,
    ) {
        /** Before the route is joined: how far away it is. */
        val toJoin: Double? get() = offBy.takeIf { done == null }
        val toTurn: Double? get() = if (nextTurn != null && done != null) nextTurn.at - done else null
    }

    /** null when the recording follows none. */
    var progress by mutableStateOf<Progress?>(null)
        private set
    private var follower: RouteFollower? = null
    private var recording: UUID? = null
    private var moving = MovingSoFar()
    private var alarm = OffRouteAlarm()
    private var turnAlarm = TurnAlarm()

    /** The last fix on the route, and the speed along it, for the time to the next turn. */
    private var last: Pair<Double, Long>? = null
    private var speed = 0.0

    val route: FollowRoute? get() = progress?.route

    /** A recording started: it follows the chosen route, if it has GPS. */
    fun begin(id: UUID, sport: Sport) {
        recording = id
        moving = MovingSoFar()
        alarm = OffRouteAlarm(store.offMetres.toDouble())
        turnAlarm = TurnAlarm()
        last = null
        speed = 0.0
        follower = store.chosen?.takeIf { sport.usesGps }?.let(::RouteFollower)
        progress = follower?.let { Progress(it.route) }
    }

    fun fix(point: RidePoint) {
        val f = follower ?: return
        val matched = f.update(point.lat, point.lon)
        moving.add(point.lat, point.lon, point.time)
        val event = alarm.update(f.offBy, f.done != null, point.time)
        val isOff = when (event) { OffRouteAlarm.Event.Off -> true; OffRouteAlarm.Event.Back -> false; null -> progress?.isOff == true }
        val done = f.done
        progress = Progress(f.route, done, f.left, f.offBy, isOff, f.secondsLeft(moving.moving)?.let { point.time + (it * 1000).toLong() },
            if (isOff || done == null) null else TurnAlarm.next(f.route.turns.orEmpty(), done))
        if (event != null && store.alerts) onAlarm(event, f.route, f.offBy)
        if (matched && !isOff && done != null) turn(done, point.time, f.route)
    }

    private fun turn(done: Double, at: Long, route: FollowRoute) {
        last?.let { (before, then) ->
            val s = (at - then) / 1000.0
            // Half the new speed and half the old, because one fix can jump. After a gap of a minute (a pause) it starts again.
            if (s > 60) speed = 0.0 else if (s > 0) speed = (speed + maxOf(0.0, done - before) / s) / 2
        }
        last = done to at
        val event = turnAlarm.update(route.turns.orEmpty(), done, speed) ?: return
        if (store.turnAlerts) onTurn(event)
    }

    /** The route isn't chosen for the next recording, which would start off it. A timed session leaves the choice as it is. */
    fun end(id: UUID?) {
        if (recording == null || recording != id) return
        val followed = follower != null
        recording = null
        follower = null
        progress = null
        if (followed) store.choose(null)
    }
}
