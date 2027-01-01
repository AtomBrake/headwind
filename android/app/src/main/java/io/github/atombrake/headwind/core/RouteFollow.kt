package io.github.atombrake.headwind.core

import kotlinx.serialization.Serializable
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sqrt

// Following a saved route during a recording (ios/Shared/RouteFollow.swift): where along it the athlete is, how far is done and to go, when they
// finish, and if they left it. The server's live link does the same with the same line (services/live_share.py _follow, _finish_s), so the
// recording screen and the page of the live link agree. Times are milliseconds since 1970.

/** One of the athlete's saved routes in a list (GET /api/v1/routes). */
@Serializable
data class RouteSummary(
    val id: Int, val name: String,
    /** The server's name of the sport, null for a route with none. */
    val sport: String? = null,
    val distanceM: Double, val climbM: Double? = null,
    /** [[lat, lng], …], a few dozen points. */
    val outline: List<List<Double>> = emptyList(),
) {
    val start: Pair<Double, Double>? get() = outline.firstOrNull()?.takeIf { it.size >= 2 }?.let { it[0] to it[1] }

    /** "42.1 km · 610 m up · about 2h 05m". */
    fun figures(units: Units, predictedS: Double? = null): String = listOfNotNull(
        units.distance(distanceM), climbM?.takeIf { it >= 1 }?.let { "${units.elevation(it)} up" }, predictedS?.let { "about ${Units.duration(it)}" },
    ).joinToString(" · ")
}

@Serializable
data class RouteList(val routes: List<RouteSummary> = emptyList())

/** The athlete's usual pace for the sport: seconds for a metre on the flat, and for each metre climbed (services/route_time.rates). */
@Serializable
data class RoutePace(val flatSPerM: Double, val climbSPerM: Double) {
    /** How many metres on the flat take as long as a metre climbed (live_share._climb_cost). */
    val climbCost: Double get() = if (flatSPerM > 0) climbSPerM / flatSPerM else 0.0
}

/** A turn of the route (services/route_turns.py): the metres along the line, which way, and the server's words for it. */
@Serializable
data class RouteTurn(val at: Double, val way: String, val text: String)

/** A route to follow (GET /api/v1/routes/<id>). */
@Serializable
data class FollowRoute(
    val id: Int, val name: String, val sport: String? = null, val distanceM: Double, val climbM: Double? = null,
    /** [[lat, lng, metres along, metres climbed until there], …], without the climb when the route has no heights. */
    val line: List<List<Double>>,
    val pace: RoutePace? = null,
    val predictedS: Double? = null,
    /** In sequence (api 28); null from an older server. */
    val turns: List<RouteTurn>? = null,
    /** When the app got this copy. */
    val fetchedAt: Long? = null,
) {
    val isUsable: Boolean get() = line.size >= 2 && line.all { it.size >= 3 }

    val summary: RouteSummary get() {
        val step = max(1, line.size / 60)
        val outline = line.filterIndexed { i, _ -> i % step == 0 || i == line.lastIndex }.map { it.take(2) }
        return RouteSummary(id, name, sport, distanceM, climbM, outline)
    }
}

/**
 * The alert before a turn: one time for each, [NOTICE_S] before it at the speed so far. Turns near each other are one alert, because a second
 * would come too late.
 */
class TurnAlarm {
    data class Event(val turn: RouteTurn, /** The turn immediately after it, if it is near. */ val then: RouteTurn?, val metres: Double) {
        /** "Turn left, then turn right". */
        val words: String get() = then?.let { "${turn.text}, then ${it.text.replaceFirstChar(Char::lowercase)}" } ?: turn.text
    }

    /** The metres along the line up to which the turns had their alert. */
    private var told = -1.0

    /** The athlete is [done] metres along, at [speed] m/s. */
    fun update(turns: List<RouteTurn>, done: Double, speed: Double): Event? {
        val ahead = (speed * NOTICE_S).coerceIn(NEAREST, FARTHEST)
        if (told > done + BACK) told = done
        val i = turns.indexOfFirst { it.at > max(done, told) }
        if (i < 0 || turns[i].at - done > ahead) return null
        val turn = turns[i]
        val then = turns.getOrNull(i + 1)?.takeIf { it.at - turn.at <= TOGETHER }
        told = then?.at ?: turn.at
        return Event(turn, then, turn.at - done)
    }

    companion object {
        const val NOTICE_S = 10.0
        const val NEAREST = 30.0
        const val FARTHEST = 150.0
        /** A turn this near after another is in the same alert. */
        const val TOGETHER = 40.0
        /** Farther back than this from the last alert, the athlete is on an earlier part of the route, and its turns get their alerts. */
        const val BACK = 400.0

        fun next(turns: List<RouteTurn>, done: Double): RouteTurn? = turns.firstOrNull { it.at > done }
    }
}

/**
 * Where along the route the athlete is, matched forward from the last match as the live page does (live_share._follow): a loop, or a way out and
 * back on one road, doesn't jump ahead or back.
 */
class RouteFollower(val route: FollowRoute) {
    /** Metres along the line of the last fix on it, and the part it was on; null until the athlete first gets to the line. */
    var done: Double? = null
        private set
    private var seg = 0

    /** Metres from the last fix to the nearest of the line that was looked at. Near the start, with only the end of the loop in reach: to the start. */
    var offBy: Double? = null
        private set

    /** Metres that the line climbs over what was matched so far (live_share's routeUp). */
    var climbedSoFar = 0.0
        private set

    val total: Double get() = route.line.lastOrNull()?.get(2) ?: 0.0
    val left: Double? get() = done?.let { max(0.0, total - it) }
    private val hasClimb = (route.line.firstOrNull()?.size ?: 0) > 3

    /** Metres climbed from the start to [along] (live_share._climbed_at). */
    fun climbed(along: Double): Double {
        val line = route.line
        if (!hasClimb || along <= 0) return 0.0
        var lo = 0
        var hi = line.size                                       // the first point further along
        while (lo < hi) {
            val mid = (lo + hi) / 2
            if (line[mid][2] <= along) lo = mid + 1 else hi = mid
        }
        if (lo >= line.size) return line.last()[3]
        if (lo == 0) return line[0][3]
        val (a, b) = line[lo - 1] to line[lo]
        return if (b[2] > a[2]) a[3] + (b[3] - a[3]) * (along - a[2]) / (b[2] - a[2]) else a[3]
    }

    /** Whether the fix was matched to the line, within [ON_ROUTE] of it. */
    fun update(lat: Double, lon: Double): Boolean {
        val line = route.line
        val parts = line.size - 1
        if (parts < 1) return false
        val near = Nearest()
        val was = done
        val toStart = metres(line[0][0], line[0][1], lat, lon)
        val atStart = toStart <= NEAR_START
        var got: Pair<Int, Double>?
        if (was != null) {
            val s = min(seg, parts - 1)
            val (pLat, pLon) = point(line, s, was)
            val expect = was + metres(pLat, pLon, lat, lon)
            var first = s
            while (first > 0 && line[first][2] > was - BEHIND) first--
            var last = s
            while (last < parts - 1 && line[last + 1][2] < was + AHEAD) last++
            got = match(line, lat, lon, first, last, expect, near)
                // Near the start, the end of the loop isn't a short cut.
                ?: match(line, lat, lon, last + 1, parts - 1, expect, near)?.takeUnless { atStart && was < total / 2 && it.second > total / 2 }
            // Neither near nor ahead: the match was wrong, so look at the part behind. Not from the end of the route, because the way home
            // often crosses it.
            if (got == null && total - was > ON_ROUTE) got = match(line, lat, lon, 0, first - 1, expect, near)
        } else {
            got = match(line, lat, lon, 0, parts - 1, null, near)
            if (got != null && atStart && got.second > total / 2) {     // the end of the loop: the route isn't joined yet
                got = null
                near.metres = toStart
            }
        }
        offBy = near.metres
        if (got == null) return false
        seg = got.first
        val now = (got.second * 10).roundToInt() / 10.0
        done = now
        if (hasClimb && was != null) {
            if (now > was) climbedSoFar += max(0.0, climbed(now) - climbed(was))
            // Back to an earlier part: that climbing wasn't done.
            else if (now < was - 2 * BEHIND) climbedSoFar = max(0.0, climbedSoFar - max(0.0, climbed(was) - climbed(now)))
        }
        return true
    }

    /**
     * Seconds still to go (live_share._finish_s): the distance left and its climbing, at the pace of the moving so far ([moving], metres and
     * seconds), or before there is a minute of it at the athlete's usual pace. null before the line is reached, or with neither.
     */
    fun secondsLeft(moving: Pair<Double, Double>?): Double? {
        val done = done ?: return null
        val left = left ?: return null
        val k = route.pace?.climbCost ?: 0.0
        val upLeft = max(0.0, climbed(total) - climbed(done))
        if (moving != null && moving.first > 0 && moving.second > 0) return moving.second * (left + k * upLeft) / (moving.first + k * climbedSoFar)
        val pace = route.pace ?: return null
        return left * pace.flatSPerM + upLeft * pace.climbSPerM
    }

    private class Nearest(var metres: Double = Double.POSITIVE_INFINITY)

    companion object {
        /** A fix this near is on the line (live_share.ON_ROUTE_M). */
        const val ON_ROUTE = 50.0
        /** A fix is matched first within this far ahead of the last match, and this far behind it (live_share.AHEAD_M, BEHIND_M). */
        const val AHEAD = 2000.0
        const val BEHIND = 100.0
        /**
         * This close to the start of a route, a place in its second half isn't where the athlete is: a loop ends near its start
         * (live_share.NEAR_START_M).
         */
        const val NEAR_START = 200.0

        /** The place on parts [first]..[last] within [ON_ROUTE] that is nearest [expect] metres along, or without it the first along. */
        private fun match(line: List<List<Double>>, lat: Double, lon: Double, first: Int, last: Int, expect: Double?, nearest: Nearest): Pair<Int, Double>? {
            var best: Pair<Int, Double>? = null
            var bestKey = 0.0
            var bestD = 0.0
            for (i in first..last) {
                val (d, along) = near(line, i, lat, lon)
                nearest.metres = min(nearest.metres, d)
                if (d > ON_ROUTE) continue
                val key = if (expect == null) along else abs(along - expect)
                if (best == null || key < bestKey || (key == bestKey && d < bestD)) { best = i to along; bestKey = key; bestD = d }
            }
            return best
        }

        /** Metres from the position to part [i] of the line, and metres along the line of its nearest point. */
        private fun near(line: List<List<Double>>, i: Int, lat: Double, lon: Double): Pair<Double, Double> {
            val a = line[i]
            val b = line[i + 1]
            val kx = 111_320.0 * cos(lat * PI / 180)
            val ax = (a[1] - lon) * kx
            val ay = (a[0] - lat) * 111_320.0
            val dx = (b[1] - lon) * kx - ax
            val dy = (b[0] - lat) * 111_320.0 - ay
            val ll = dx * dx + dy * dy
            val t = if (ll == 0.0) 0.0 else (-(ax * dx + ay * dy) / ll).coerceIn(0.0, 1.0)
            val x = ax + t * dx
            val y = ay + t * dy
            return sqrt(x * x + y * y) to a[2] + t * (b[2] - a[2])
        }

        private fun point(line: List<List<Double>>, seg: Int, at: Double): Pair<Double, Double> {
            val a = line[seg]
            val b = line[seg + 1]
            val t = if (b[2] == a[2]) 0.0 else ((at - a[2]) / (b[2] - a[2])).coerceIn(0.0, 1.0)
            return a[0] + t * (b[0] - a[0]) to a[1] + t * (b[1] - a[1])
        }

        fun metres(aLat: Double, aLon: Double, bLat: Double, bLon: Double): Double = RidePoint(0, aLat, aLon).distance(RidePoint(0, bLat, bLon))
    }
}

/**
 * The moving so far, for the finish time (live_share._moving): only the steps at 0.5 m/s or more, so that a stop at a café doesn't slow it.
 * Thinned as the live page's track is, so that GPS that wanders while standing still doesn't count.
 */
class MovingSoFar {
    private var last: Triple<Long, Double, Double>? = null
    private var metres = 0.0
    private var seconds = 0.0

    fun add(lat: Double, lon: Double, time: Long) {
        val from = last ?: run { last = Triple(time, lat, lon); return }
        val dt = (time - from.first) / 1000.0
        if (dt <= 0) return
        val d = RouteFollower.metres(from.second, from.third, lat, lon)
        if (d < 5 || (d < 25 && dt < 10)) return                  // live_share MIN_MOVE_M, THIN_M, THIN_S
        last = Triple(time, lat, lon)
        if (d / dt >= 0.5) { metres += d; seconds += dt }
    }

    /** Metres and seconds, or null with less than a minute of it: too little to go on. */
    val moving: Pair<Double, Double>? get() = (metres to seconds).takeIf { seconds >= 60 && metres > 0 }
}

/** Off the route by more than [metres] for some seconds: an alert, and another once back on it. Only after the route was joined. */
class OffRouteAlarm(private val metres: Double = STANDARD) {
    enum class Event { Off, Back }

    private var isOff = false
    private var offSince: Long? = null

    fun update(offBy: Double?, joined: Boolean, at: Long): Event? {
        if (!joined || offBy == null) return null
        if (offBy <= metres) {
            offSince = null
            if (!isOff) return null
            isOff = false
            return Event.Back
        }
        val since = offSince ?: at.also { offSince = it }
        if (isOff || at - since < AFTER_MS) return null
        isOff = true
        return Event.Off
    }

    companion object {
        /** The choices in Settings for how far off counts. */
        val CHOICES = listOf(20, 30, 50, 100)
        const val STANDARD = 30.0
        /** GPS wanders for a fix or two. */
        const val AFTER_MS = 5000L
    }
}
