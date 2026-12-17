package io.github.atombrake.headwind.core

import android.text.format.DateFormat
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale

/** The server's local start times ("2026-10-20T18:30:00", no zone: the wall-clock time where it happened), read as such. */
object ActivityDates {
    fun parse(s: String): LocalDateTime? = runCatching { LocalDateTime.parse(s.take(19)) }.getOrNull()

    /** Day, short month and two-digit year in the phone's own order ("20 Oct 26", "Oct 20, 26"), as the iPhone's list shows it. */
    fun short(s: String, locale: Locale = Locale.getDefault()): String {
        val d = parse(s) ?: return s.take(10)
        val pattern = runCatching { DateFormat.getBestDateTimePattern(locale, "dMMMyy") }.getOrNull() ?: "d MMM yy"
        return d.format(DateTimeFormatter.ofPattern(pattern, locale))
    }
}
