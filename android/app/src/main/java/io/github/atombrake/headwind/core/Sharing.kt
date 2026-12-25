package io.github.atombrake.headwind.core

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle

/** GET /api/v1/shares/<kind>/<id> (api 20): links anyone can open to the way an activity went (or a saved route), and what to say before
 * making one. As ios/Headwind/Sharing/ShareLinks.swift. */
@Serializable
data class ShareInfo(
    /** The working ones, newest first. */
    val links: List<SharedLink> = emptyList(),
    /** What a new link is called to begin with: empty for an activity, whose own name often says when and with whom. */
    val name: String? = null,
    /** How long a link can be made to work for, besides until it's switched off. */
    val days: List<Int> = emptyList(),
    /** Your privacy zones leave part of it out, */
    val cut: Boolean = false,
    /** or all of it, so there's nothing to share. */
    val hidden: Boolean = false,
    /** Why no link can be made (no outside address anyone could open), and the web page to put that right on. */
    val why: String? = null,
    val settingsUrl: String? = null,
    /** The web page with the privacy zones. */
    val zonesUrl: String? = null,
)

/** A link anyone can open until it's switched off, or its time is up. The times are the server's UTC ("2026-12-20 08:00:00"). */
@Serializable
data class SharedLink(
    val id: Int,
    val name: String,
    /** null when the server can't show it again: it can still be switched off. */
    val url: String? = null,
    val created: String? = null,
    /** null: until it's switched off. */
    val expires: String? = null,
) {
    fun terms(zone: ZoneId = ZoneId.systemDefault()): String =
        "Made ${ShareWords.time(created, zone)}, works until ${expires?.let { ShareWords.time(it, zone) } ?: "you switch it off"}"
}

/** POST's reply. */
@Serializable
data class SharedLinkMade(val link: SharedLink, val links: List<SharedLink> = emptyList())

object ShareWords {
    /** Where the links of an activity or a route are in the phone API; its GPX file is under it. */
    fun path(kind: String, id: String) = "shares/$kind/$id"

    /** POST's body. No days: the link works until it's switched off. */
    fun request(name: String, days: Int?): JsonObject = buildJsonObject {
        put("name", name)
        if (days != null) put("days", days)
    }

    fun lasts(days: Int?): String = when (days) {
        null -> "Until you switch it off"
        1 -> "For a day"
        7 -> "For a week"
        else -> "For $days days"
    }

    fun time(utc: String?, zone: ZoneId = ZoneId.systemDefault()): String {
        val at = runCatching { LocalDateTime.parse(utc.orEmpty().replace(' ', 'T').take(19)) }.getOrNull() ?: return utc.orEmpty()
        return at.atOffset(ZoneOffset.UTC).atZoneSameInstant(zone).format(DateTimeFormatter.ofLocalizedDateTime(FormatStyle.MEDIUM, FormatStyle.SHORT))
    }

    /** The GPX file's name, from what the link would be called: no character a file system or another app would trip on. */
    fun filename(name: String): String {
        val words = name.replace(Regex("[/\\\\:*?\"<>|\\p{Cntrl}]"), " ").split(' ').filter { it.isNotEmpty() }.joinToString(" ")
        return words.take(60).trim('.', ' ').ifEmpty { "Shared route" } + ".gpx"
    }
}
