package io.github.atombrake.headwind.core

import android.text.format.DateFormat
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.util.Locale

/** The server's local start times ("2026-10-20T18:30:00", no zone: the wall-clock time where it happened), read as such. */
object ActivityDates {
    fun parse(s: String): LocalDateTime? = runCatching { LocalDateTime.parse(s.take(19)) }.getOrNull()

    /** A calendar day of the server ("2026-10-20", or the day of a time): never moved to a different time zone. */
    fun day(s: String): LocalDate? = runCatching { LocalDate.parse(s.take(10)) }.getOrNull()

    /** Day, short month and two-digit year in the phone's own order ("20 Oct 26", "Oct 20, 26"), as the iPhone's list shows it. */
    fun short(s: String, locale: Locale = Locale.getDefault()): String =
        day(s)?.let { format(it, "dMMMyy", "d MMM yy", locale) } ?: s.take(10)

    /** "Tuesday 20 October 2026 at 18:30", for the top of an activity's page. */
    fun long(s: String?, locale: Locale = Locale.getDefault()): String {
        val d = s?.let(::parse) ?: return ""
        return format(d.toLocalDate(), "EEEEdMMMMyyyy", "EEEE d MMMM yyyy", locale) + " at " + time(d, locale)
    }

    /** A time that the server stamped itself (SQLite datetime('now'): "2026-10-20 08:00:00", UTC), here: "20 Oct 2026 at 09:00". */
    fun synced(s: String?, zone: ZoneId = ZoneId.systemDefault(), locale: Locale = Locale.getDefault()): String {
        val d = s?.let { parse(it.replace(' ', 'T')) }?.atZone(ZoneOffset.UTC)?.withZoneSameInstant(zone)?.toLocalDateTime() ?: return ""
        return format(d.toLocalDate(), "dMMMyyyy", "d MMM yyyy", locale) + " at " + time(d, locale)
    }

    /** "Today", or the day that the server's date is ("Friday 16 October"). */
    fun dayTitle(s: String, today: LocalDate = LocalDate.now(), locale: Locale = Locale.getDefault()): String {
        val d = day(s) ?: return "Today"
        return if (d == today) "Today" else format(d, "EEEEdMMMM", "EEEE d MMMM", locale)
    }

    /** "Mon 3 Nov", with the year if it is not this year. */
    fun weekday(s: String, today: LocalDate = LocalDate.now(), locale: Locale = Locale.getDefault()): String {
        val d = day(s) ?: return s
        return if (d.year == today.year) format(d, "EEEdMMM", "EEE d MMM", locale) else format(d, "EEEdMMMyyyy", "EEE d MMM yyyy", locale)
    }

    /** "October 2026" for "2026-10", a month of the gallery. */
    fun month(key: String, locale: Locale = Locale.getDefault()): String =
        day("$key-01")?.let { format(it, "MMMMyyyy", "MMMM yyyy", locale) } ?: "No date"

    /** "20 Oct 2026". */
    fun medium(d: LocalDate, locale: Locale = Locale.getDefault()): String = format(d, "dMMMyyyy", "d MMM yyyy", locale)

    /** "20 Oct", for the axis of a chart. */
    fun dayMonth(d: LocalDate, locale: Locale = Locale.getDefault()): String = format(d, "dMMM", "d MMM", locale)

    /** The parts of [skeleton] in the phone's own order; [usual] where Android cannot tell (the unit tests). */
    private fun format(d: LocalDate, skeleton: String, usual: String, locale: Locale): String {
        val pattern = runCatching { DateFormat.getBestDateTimePattern(locale, skeleton) }.getOrNull() ?: usual
        return d.format(DateTimeFormatter.ofPattern(pattern, locale))
    }

    private fun time(d: LocalDateTime, locale: Locale): String = d.format(DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT).withLocale(locale))
}
