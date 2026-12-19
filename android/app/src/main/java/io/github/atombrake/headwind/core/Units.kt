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

    companion object {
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

        /** A number with grouping and a fixed count of decimals, in the phone's own way of writing numbers. */
        fun number(value: Double, decimals: Int): String =
            NumberFormat.getNumberInstance(Locale.getDefault()).apply {
                minimumFractionDigits = decimals
                maximumFractionDigits = decimals
            }.format(if (abs(value) < 0.5 * Math.pow(10.0, -decimals.toDouble())) 0.0 else value)
    }
}
