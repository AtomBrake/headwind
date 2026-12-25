package io.github.atombrake.headwind.core

import kotlinx.serialization.Serializable
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.roundToLong

/**
 * GET /api/v1/activities/<id>/crop (api 25, services/crop.page): an activity's recording, thinned, to choose where to cut it. Each list has one
 * value for each second in [t]. As CropPage in the iPhone app (ios/Headwind/Activities/CropView.swift).
 */
@Serializable
data class CropPage(
    /** Seconds into the recording. */
    val t: List<Double>,
    /** [lat, lng], null where there was no fix; null altogether with no track, or in a Zwift world. */
    val ll: List<List<Double>?>? = null,
    /** Metres along. */
    val d: List<Double?>? = null,
    /** Metres per second. */
    val v: List<Double?>? = null,
    val hr: List<Double?>? = null,
    val first: Double,
    val last: Double,
    val start: Double,
    val end: Double,
    /** The least that a crop must keep, in seconds. */
    val minS: Double,
    /** The time of day at second 0, in seconds. */
    val clockS: Double,
)

enum class CropEnd(val key: String) { Start("start"), End("end") }

/** Where an activity is cut: its two ends, in seconds into the recording, and what they keep. As CropEnds in the iPhone app. */
data class CropEnds(val page: CropPage, val start: Double = page.start, val end: Double = page.end) {
    operator fun get(which: CropEnd): Double = if (which == CropEnd.Start) start else end

    /** One end moved, to a whole second. The other stays, with the least that can be kept between them. */
    fun moved(which: CropEnd, to: Double): CropEnds {
        val s = to.roundToLong().toDouble()
        return if (which == CropEnd.Start) copy(start = maxOf(page.first, minOf(s, end - page.minS)))
        else copy(end = minOf(page.last, maxOf(s, start + page.minS)))
    }

    val cutsSomething: Boolean get() = start > page.first || end < page.last

    /** The time of day at a second of the recording: "09:01:00". */
    fun clock(s: Double): String {
        val c = Math.floorMod(page.clockS.toLong() + s.roundToLong(), 86400L)
        return "%02d:%02d:%02d".format(c / 3600, c % 3600 / 60, c % 60)
    }

    /** The first point at or after a second. */
    private fun indexFrom(s: Double): Int = page.t.binarySearch { it.compareTo(s) }.let { if (it >= 0) it else -it - 1 }

    /** Metres along at a second, between the points on each side of it. */
    fun along(s: Double): Double? {
        val d = page.d?.takeIf { it.isNotEmpty() } ?: return null
        val i = minOf(indexFrom(s), d.lastIndex)
        val a = d.getOrNull(i - 1)
        val b = d[i]
        if (a == null || b == null || page.t[i] <= page.t[i - 1]) return b ?: 0.0
        return a + (b - a) * ((s - page.t[i - 1]) / (page.t[i] - page.t[i - 1])).coerceIn(0.0, 1.0)
    }

    /** "Cuts off the first 1:00 and the last 0:25. Keeps 2.2 km in 23:59." */
    fun summary(distance: (Double) -> String): String {
        val cut = listOfNotNull(
            if (start > page.first) "the first " + Units.clock(start - page.first) else null,
            if (end < page.last) "the last " + Units.clock(page.last - end) else null,
        )
        val a = along(start)
        val b = along(end)
        val kept = (if (a != null && b != null) distance(maxOf(0.0, b - a)) + " in " else "") + Units.clock(end - start)
        return if (cut.isEmpty()) "Nothing to cut off yet: $kept." else "Cuts off ${cut.joinToString(" and ")}. Keeps $kept."
    }

    private fun point(i: Int): List<Double>? = page.ll?.getOrNull(i)?.takeIf { it.size >= 2 }

    /** Where the athlete was at a second: on the line between the fixes on each side of it. */
    fun place(s: Double): List<Double>? {
        val i = indexFrom(s)
        val b = (i..page.t.lastIndex).firstOrNull { point(it) != null }
        val a = (minOf(i, page.t.size) - 1 downTo 0).firstOrNull { point(it) != null }
        val to = b?.let(::point) ?: return a?.let(::point)
        val from = a?.let(::point) ?: return to
        if (page.t[b] <= page.t[a]) return to
        val share = ((s - page.t[a]) / (page.t[b] - page.t[a])).coerceIn(0.0, 1.0)
        return listOf(from[0] + (to[0] - from[0]) * share, from[1] + (to[1] - from[1]) * share)
    }

    /** The track from one second to another, its ends included. */
    fun line(from: Double, to: Double): List<List<Double>> {
        if (to <= from) return emptyList()
        val inside = page.t.indices.filter { page.t[it] > from && page.t[it] < to }.mapNotNull(::point)
        return listOfNotNull(place(from)) + inside + listOfNotNull(place(to))
    }

    /**
     * The second to move an end to when it is dragged to a place on the map: the nearest point of the track. Where the track passes there more
     * than once (out and back on one road, laps), the pass nearest in time to where the end is now, so that the end does not jump to another.
     * [reach]: how many metres farther than the nearest a pass can be and still count.
     */
    fun secondNear(which: CropEnd, lat: Double, lng: Double, reach: Double): Double? {
        val perLng = cos(Math.toRadians(lat))
        val away = page.t.indices.map { i -> point(i)?.let { hypot(it[0] - lat, (it[1] - lng) * perLng) * 111_195 } ?: Double.POSITIVE_INFINITY }
        val nearest = away.minOrNull()?.takeIf { it.isFinite() } ?: return null
        val now = this[which]
        var bestGap = Double.POSITIVE_INFINITY
        var best: Double? = null
        var i = 0
        while (i < away.size) {
            if (away[i] > nearest + reach) { i++; continue }
            var j = i
            var closest = i
            while (j < away.size && away[j] <= nearest + reach) {
                if (away[j] < away[closest]) closest = j
                j++
            }
            val gap = if (now < page.t[i]) page.t[i] - now else maxOf(0.0, now - page.t[j - 1])
            if (best == null || gap < bestGap) { bestGap = gap; best = page.t[closest] }
            i = j
        }
        return best
    }
}
