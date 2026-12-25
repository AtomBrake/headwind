package io.github.atombrake.headwind.core

import java.text.NumberFormat
import java.util.Locale
import kotlin.math.abs
import kotlin.math.roundToInt

/**
 * Display formatting that follows the server's Settings: `units` from /ping for distance and climbing. The same output as
 * ios/Shared/Units.swift, so the two apps read alike.
 */
class Units(system: String?) {
    val metric: Boolean = (system ?: "metric") == "metric"

    fun distance(metres: Double): String {
        val value = if (metric) metres / 1000 else metres / 1609.344
        return number(value, if (value >= 100) 0 else 1) + if (metric) " km" else " mi"
    }

    /** The distance to a thing near you, as a turn: "80 m" or "90 yd" to the nearest ten, then km or miles. */
    fun nearby(metres: Double): String {
        val value = if (metric) metres else metres / 0.9144
        if (value >= if (metric) 1000 else 440) return distance(metres)
        return number((value / 10).roundToInt() * 10.0, 0) + if (metric) " m" else " yd"
    }

    /** A swim's distance reads in metres or yards ("1,500 m"), everything else in km or miles. */
    fun distance(metres: Double, sport: Sport): String {
        if (!sport.isSwim) return distance(metres)
        val value = if (metric) metres else metres / 0.9144
        return number(value, 0) + if (metric) " m" else " yd"
    }

    fun elevation(metres: Double): String = number(if (metric) metres else metres * 3.28084, 0) + if (metric) " m" else " ft"

    fun speed(metresPerSecond: Double): String =
        number(if (metric) metresPerSecond * 3.6 else metresPerSecond * 2.236936, 1) + if (metric) " km/h" else " mph"

    /** Minutes per kilometre or mile on foot: "5:32 /km". A dash when standing still. */
    fun pace(metresPerSecond: Double): String {
        val unit = if (metric) " /km" else " /mi"
        if (metresPerSecond < 0.3) return "–$unit"
        val total = ((if (metric) 1000.0 else 1609.344) / metresPerSecond).roundToInt()
        return "%d:%02d".format(total / 60, total % 60) + unit
    }

    /** Minutes per 100 m (or 100 yd) in the water: "1:52 /100m". */
    fun swimPace(metresPerSecond: Double): String {
        val unit = if (metric) " /100m" else " /100yd"
        if (metresPerSecond < 0.05) return "–$unit"
        val total = ((if (metric) 100.0 else 91.44) / metresPerSecond).roundToInt()
        return "%d:%02d".format(total / 60, total % 60) + unit
    }

    /** The rate of a stat group that the server sends ("speed", "pace", "swim"); "time" has none. */
    fun rate(metresPerSecond: Double, style: String?): String? = when (style) {
        "pace" -> pace(metresPerSecond)
        "swim" -> swimPace(metresPerSecond)
        "time" -> null
        else -> speed(metresPerSecond)
    }

    /** For a recording: pace on foot and in the water, speed for the others. */
    fun rate(metresPerSecond: Double, sport: Sport): String =
        if (sport.isSwim) swimPace(metresPerSecond) else if (sport.isOnFoot) pace(metresPerSecond) else speed(metresPerSecond)

    /** The length of a segment, with two decimals as on the web: a segment is often less than a mile. */
    fun segmentDistance(metres: Double): String {
        val value = if (metric) metres / 1000 else metres / 1609.344
        return number(value, if (value >= 10) 1 else 2) + if (metric) " km" else " mi"
    }

    companion object {
        fun rateCaption(sport: Sport, average: Boolean = false): String {
            val pace = sport.isSwim || sport.isOnFoot
            return if (average) (if (pace) "Avg pace" else "Avg speed") else if (pace) "Pace" else "Speed"
        }

        /** Stopwatch style for a session in progress: 0:42, 12:05, 1:03:27. */
        fun clock(seconds: Double): String {
            val total = maxOf(0, seconds.toInt())
            val h = total / 3600
            val m = (total % 3600) / 60
            val s = total % 60
            return if (h > 0) "%d:%02d:%02d".format(h, m, s) else "%d:%02d".format(m, s)
        }

        fun duration(seconds: Double): String {
            val total = seconds.roundToInt()
            val h = total / 3600
            val m = (total % 3600) / 60
            if (h > 0) return "${h}h ${"%02d".format(m)}m"
            return if (m > 0) "${m}m" else "${total}s"
        }

        fun whole(value: Double?): String = value?.let { number(it, 0) } ?: "–"

        fun weight(kg: Double, unit: String?): String = when (unit) {
            "kg" -> "${number(kg, 1)} kg"
            "lb" -> "${number(kg * 2.20462, 1)} lb"
            else -> {
                val pounds = kg * 2.20462
                var stone = (pounds / 14).toInt()
                var rest = ((pounds - stone * 14) * 10).roundToInt() / 10.0
                if (rest >= 14) { stone++; rest -= 14 }
                "$stone st ${number(rest, 1)} lb"
            }
        }

        /** A weight in the unit of its chart: kilograms for kg, pounds for lb and for stone. */
        fun weightValue(kg: Double, unit: String?): Double = if (unit == "kg") kg else kg * 2.20462

        /** The label on a chart's axis for the number of [weightValue]: "84 kg", "185 lb", or "13st 3" for stone. */
        fun weightAxis(value: Double, unit: String?): String = when (unit) {
            "kg" -> "${upTo(value, 1)} kg"
            "lb" -> "${upTo(value, 1)} lb"
            else -> {
                val tenths = (value * 10).roundToInt()          // rounded first, so that 14 lb never shows
                "${tenths / 140}st ${upTo((tenths % 140) / 10.0, 1)}"
            }
        }

        /** A change in weight with its sign, in kilograms for kg and pounds for the others: "−1.4 lb", "+0.3 kg". */
        fun weightChange(kg: Double, unit: String?): String {
            val value = weightValue(kg, unit)
            val tenths = (abs(value) * 10).roundToInt()             // rounded first, so that "−0.0" never shows
            val sign = if (tenths == 0) "" else if (value < 0) "−" else "+"
            return sign + number(tenths / 10.0, 1) + if (unit == "kg") " kg" else " lb"
        }

        /** 1st, 2nd, 3rd, 4th ... 11th, 12th, 13th, 21st. */
        fun ordinal(n: Int): String = "$n" + when {
            n % 100 in 11..13 -> "th"
            n % 10 == 1 -> "st"
            n % 10 == 2 -> "nd"
            n % 10 == 3 -> "rd"
            else -> "th"
        }

        /** "−1:10" quicker, "+0:45" slower, "±0:00" the same. */
        fun gap(seconds: Double): String = (if (seconds > 0) "+" else if (seconds < 0) "−" else "±") + clock(abs(seconds))

        /** At most [decimals] decimals: "84", "84.5". */
        fun upTo(value: Double, decimals: Int): String =
            NumberFormat.getNumberInstance(Locale.getDefault()).apply { minimumFractionDigits = 0; maximumFractionDigits = decimals }.format(value)

        /** A number with grouping and a fixed count of decimals, in the phone's own way of writing numbers. */
        fun number(value: Double, decimals: Int): String =
            NumberFormat.getNumberInstance(Locale.getDefault()).apply {
                minimumFractionDigits = decimals
                maximumFractionDigits = decimals
            }.format(if (abs(value) < 0.5 * Math.pow(10.0, -decimals.toDouble())) 0.0 else value)
    }
}
