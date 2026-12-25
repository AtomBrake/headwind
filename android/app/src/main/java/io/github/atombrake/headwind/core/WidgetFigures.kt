package io.github.atombrake.headwind.core

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.serialization.KSerializer
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.serializer
import java.io.File
import java.time.Instant
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.time.temporal.ChronoUnit
import java.util.Locale
import kotlin.math.abs

// What the Home Screen widgets show (ui/FiguresWidgets.kt). The Android side of ios/Shared/WidgetFigures.swift. The last figures stay on the phone,
// to show with their time when the server can't be reached.

/** Today's calories and water, from GET /api/v1/today. */
@Serializable
data class FoodFigures(val eaten: Double, val goal: Double? = null, val left: Double? = null, val waterMl: Double = 0.0, val waterGoalMl: Double? = null) {
    /** How far round the calories ring goes; full with no goal once something is eaten, as on the Today screen. */
    val caloriesShare: Double get() = (eaten / maxOf(goal ?: eaten, 1.0)).coerceIn(0.0, 1.0)
    val waterShare: Double get() = (waterMl / maxOf(waterGoalMl ?: waterMl, 1.0)).coerceIn(0.0, 1.0)
    val isOver: Boolean get() = (left ?: 0.0) < 0

    /** "820 kcal left" or "120 kcal over"; with no goal, what's been eaten. */
    val caloriesLine: String get() = if (left == null) "${Units.whole(eaten)} kcal" else "${Units.whole(abs(left))} kcal ${if (isOver) "over" else "left"}"

    /** "1,250 / 2,000 ml", in millilitres whatever the units, as in the app. */
    val waterLine: String get() = Units.whole(waterMl) + (waterGoalMl?.let { " / ${Units.whole(it)}" } ?: "") + " ml"
}

/** The week's totals for each sport group that has any, from GET /api/v1/overview: the past 7 days or the calendar week, as the server counts it. */
@Serializable
data class WeekFigures(val title: String, val groups: List<Group>) {
    @Serializable
    data class Group(val key: String, val label: String, val hasDistance: Boolean, val count: Int, val distanceM: Double, val movingS: Double) {
        /** The distance, or the time for a sport without one. A swim's in metres or yards, as in the app. */
        fun amount(units: Units): String = when {
            !hasDistance -> Units.duration(movingS)
            key == "swim" -> units.distance(distanceM, Sport.PoolSwim)
            else -> units.distance(distanceM)
        }
    }

    /** Time and activities add up across sports; a swim's metres and a ride's miles don't. */
    val movingS: Double get() = groups.sumOf { it.movingS }
    val count: Int get() = groups.sumOf { it.count }
    val countLine: String get() = if (count == 1) "1 activity" else "$count activities"
}

/** The same sums as the calories and water cards. */
val Today.figures: FoodFigures get() {
    val eaten = eaten?.calories ?: 0.0
    return FoodFigures(eaten, goals?.cal, remaining?.calories ?: goals?.cal?.let { it - eaten }, waterMl ?: 0.0, waterGoalMl ?: goals?.water)
}

val Overview.figures: WeekFigures get() = WeekFigures(periods?.get("week")?.label ?: "This week", groups.mapNotNull { g ->
    g.totals["week"]?.takeIf { it.count > 0 }?.let { WeekFigures.Group(g.key, g.label, g.hasDistance ?: true, it.count, it.distanceM, it.movingS) }
})

/** Why a widget has no figures to show. */
enum class WidgetMessage(val title: String, val detail: String) {
    NotPaired("Not paired", "Open Headwind to pair this phone with your server."),
    Revoked("Not paired", "Your server does not accept this phone now. Open Headwind to pair it again."),
    NutritionOff("Nutrition is off", "It is off in the Settings of your server, in Features."),
    ServerTooOld("Server too old", "Update Headwind on your server."),
    Unreachable("No connection", "Your figures show here when Headwind replies."),
}

sealed interface WidgetContent<out F> {
    /** [old]: the server couldn't be reached the last time, or it's another day, so they show the time they're from. */
    data class Figures<F>(val figures: F, val at: Instant, val old: Boolean) : WidgetContent<F>
    data class Message(val message: WidgetMessage) : WidgetContent<Nothing>
}

/** The widgets' figures: a small file for each kind, with the server it came from. The app and the widgets' own work both write them, whole. */
class WidgetFigures(private val folder: File, private val session: Session, private val now: () -> Instant = Instant::now, private val zone: () -> ZoneId = ZoneId::systemDefault) {
    @Serializable class Kept<F>(val server: String, val at: Long, val value: F, val missed: Boolean = false)

    class Kind<F>(val name: String, val path: String, internal val type: KSerializer<F>)

    /** Goes up when a figure changes, for a widget on the screen to read them again. */
    val changes = MutableStateFlow(0)

    private fun file(kind: Kind<*>) = File(folder, "${kind.name}.json")

    private fun <F> kept(kind: Kind<F>): Kept<F>? =
        runCatching { Json.decodeFromString(Kept.serializer(kind.type), file(kind).readText()) }.getOrNull()?.takeIf { it.server == session.pairing?.server }

    private fun <F> keep(kind: Kind<F>, kept: Kept<F>) {
        runCatching {
            folder.mkdirs()
            FoodDiary.write(file(kind), Json.encodeToString(Kept.serializer(kind.type), kept))
        }
        changes.update { it + 1 }
    }

    /** What the widget shows now. It asks nobody. */
    fun <F> content(kind: Kind<F>): WidgetContent<F> {
        val message = when {
            session.pairing == null -> if (session.wasRevoked) WidgetMessage.Revoked else WidgetMessage.NotPaired
            session.serverTooOld -> WidgetMessage.ServerTooOld
            kind == food && !session.isOn(Feature.Nutrition) -> WidgetMessage.NutritionOff
            else -> null
        }
        if (message != null) return WidgetContent.Message(message)
        val kept = kept(kind) ?: return WidgetContent.Message(WidgetMessage.Unreachable)
        val at = Instant.ofEpochMilli(kept.at)
        return WidgetContent.Figures(kept.value, at, kept.missed || at.atZone(zone()).toLocalDate() != now().atZone(zone()).toLocalDate())
    }

    /** Asks the server for the figures, with what it says of itself first. False when it couldn't be reached. Figures the app has only just loaded
     * are used as they are. */
    suspend fun refresh(kinds: List<Kind<*>>): Boolean {
        val stale = kinds.filter { kind -> kept(kind).let { it == null || it.missed || abs(now().toEpochMilli() - it.at) >= FRESH_MS } }
        if (session.pairing == null || stale.isEmpty()) return true
        session.refreshInfo()
        return stale.map { ask(it) }.all { it }
    }

    private suspend fun <F> ask(kind: Kind<F>): Boolean {
        if (content(kind).let { it is WidgetContent.Message && it.message != WidgetMessage.Unreachable }) return true
        val server = session.pairing?.server ?: return true
        try {
            @Suppress("UNCHECKED_CAST")
            val figures = (if (kind == food) session.load<Today>(kind.path).figures else session.load<Overview>(kind.path).figures) as F
            keep(kind, Kept(server, now().toEpochMilli(), figures))
            return true
        } catch (e: AppError) {
            if (e == AppError.Unauthorised) changes.update { it + 1 }
            else kept(kind)?.let { keep(kind, Kept(it.server, it.at, it.value, missed = true)) }
            return false
        }
    }

    /** The Today screen's figures, from the server at [at]. Those a widget has fetched since stay, unless the phone has changes of its own ([waiting]).
     * True when they're new to the widget. */
    fun fromDiary(today: Today?, at: Instant?, waiting: Boolean): Boolean {
        val server = session.pairing?.server ?: return false
        if (today == null || at == null) return false
        val figures = today.figures
        val kept = kept(food)
        if (kept != null && !waiting && (kept.at > at.toEpochMilli() || (kept.at == at.toEpochMilli() && kept.value == figures))) return false
        if (kept != null && waiting && kept.at == at.toEpochMilli() && kept.value == figures) return false
        keep(food, Kept(server, at.toEpochMilli(), figures))
        return true
    }

    /** The Overview screen has just loaded it. */
    fun fromOverview(overview: Overview) = session.pairing?.let { keep(week, Kept(it.server, now().toEpochMilli(), overview.figures)) }

    /** Unpaired: nothing of the old server stays on the Home Screen. */
    fun clear() {
        folder.deleteRecursively()
        changes.update { it + 1 }
    }

    companion object {
        val food = Kind("food", "today", serializer<FoodFigures>())
        val week = Kind("week", "overview", serializer<WeekFigures>())

        /** Figures this new (the app has just been open) are shown without asking the server again. */
        private const val FRESH_MS = 60_000L

        /** A minute after midnight, when the day's figures start again. */
        fun untilTomorrow(now: ZonedDateTime): Long = ChronoUnit.SECONDS.between(now, now.toLocalDate().plusDays(1).atStartOfDay(now.zone)) + 60

        /** The time old figures are from: "21:40", with the day once it isn't today ("Wed 21:40"), or the date after a week. */
        fun time(at: ZonedDateTime, now: ZonedDateTime, locale: Locale = Locale.getDefault()): String {
            val time = at.format(DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT).withLocale(locale))
            return when (ChronoUnit.DAYS.between(at.toLocalDate(), now.toLocalDate())) {
                0L -> time
                in 1L..6L -> at.format(DateTimeFormatter.ofPattern("EEE", locale)) + " " + time
                else -> ActivityDates.dayMonth(at.toLocalDate(), locale)
            }
        }
    }
}
