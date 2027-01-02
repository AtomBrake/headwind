package io.github.atombrake.headwind.core

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.net.URI
import java.net.URLDecoder
import java.time.LocalDate
import kotlin.math.ceil

/** A friend's share code: `hwfc_…`, or `headwind://friend?c=hwfc_…` as the QR code of an older Headwind holds it (services/feed_tokens.py). The app only
 * recognises it; the server reads what's in it. As ios/Headwind/Friends/FriendLink.swift. */
object FriendLink {
    const val CODE_PREFIX = "hwfc_"
    val notACode = AppError.Validation("That is not a friend code from Headwind. A friend code starts with hwfc_.")

    /** The code as typed, pasted or scanned, if it looks like one. */
    fun code(text: String): String? {
        val t = text.trim()
        if (isCode(t)) return t
        val uri = runCatching { URI(t) }.getOrNull() ?: return null
        if (!uri.scheme.equals("headwind", ignoreCase = true) || !uri.host.equals("friend", ignoreCase = true)) return null
        val c = uri.rawQuery.orEmpty().split('&').firstOrNull { it.startsWith("c=") }?.removePrefix("c=") ?: return null
        return runCatching { URLDecoder.decode(c, "UTF-8") }.getOrNull()?.takeIf(::isCode)
    }

    private fun isCode(s: String) = s.startsWith(CODE_PREFIX) && s.length > CODE_PREFIX.length + 16
}

/** What one friend may see, as the form has it. Out now and Photos are off until they're turned on, for each friend. */
@Serializable
data class FriendShares(
    val activities: Boolean = true,
    val segments: Boolean = true,
    val foods: Boolean = true,
    val outNow: Boolean = false,
    val photos: Boolean = false,
) {
    val any: Boolean get() = activities || segments || foods

    /** Body of POST /api/v1/friends/tokens. An open end of the dates is left out. */
    fun request(name: String, since: LocalDate?, until: LocalDate?, server: String): JsonObject = buildJsonObject {
        put("name", name.trim())
        put("rides", activities)
        put("segments", segments)
        put("foods", foods)
        put("out_now", outNow)
        put("photos", photos && activities)
        if (since != null) put("since", since.toString())
        if (until != null) put("until", until.toString())
        put("server_url", server)
    }
}

/** The quick ranges on the web's form, plus dates of your own. */
enum class ShareRange(val title: String) {
    All("All"), SixMonths("Past 6 months"), Month("Past month"), Today("From today"), Custom("Between dates");

    /** The first and last day shared; a null end is open. */
    fun window(since: LocalDate, until: LocalDate?, today: LocalDate = LocalDate.now()): Pair<LocalDate?, LocalDate?> = when (this) {
        All -> null to null
        SixMonths -> today.minusMonths(6) to null
        Month -> today.minusMonths(1) to null
        Today -> today to null
        Custom -> since to until
    }
}

/** A new code for a friend, shown once: only its hash stays on the server. It works once, for [expiresIn] seconds (services/friend_codes.py). */
@Serializable
data class FriendShare(
    val id: Int,
    val url: String,
    val code: String,
    val link: String,
    /** null from a server from before one-time codes, whose codes work until they're revoked. */
    val expiresIn: Double? = null,
)

/** A code on the screen, and when it runs out by this phone's clock (epoch milliseconds). */
@Serializable
data class MadeCode(val name: String, val share: FriendShare, val ends: Long?) {
    fun hasRunOut(now: Long = System.currentTimeMillis()): Boolean = ends != null && now >= ends

    /** "15 min left", then "40 s left" in the last minute, as the web says it; null for a code that doesn't run out. */
    fun left(now: Long = System.currentTimeMillis()): String? {
        if (ends == null) return null
        val secs = ceil((ends - now).coerceAtLeast(0) / 1000.0).toLong()
        return if (secs >= 60) "${(secs + 59) / 60} min left" else "$secs s left"
    }

    companion object {
        /** [asked]: when the request went, so the code is never shown for longer than it works. */
        fun of(name: String, share: FriendShare, asked: Long) = MadeCode(name, share, share.expiresIn?.let { asked + (it * 1000).toLong() })
    }
}

/** Who a friend's code connects to (POST /api/v1/friends/probe). Looking doesn't use the code up. */
@Serializable
data class FriendProbe(val url: String, val riders: List<Rider> = emptyList()) {
    @Serializable
    data class Rider(val name: String, val isDefault: Boolean = false) {
        /** What to call them here to begin with: nothing when their Headwind didn't give a name. */
        val shownAs: String get() = if (name == "Default rider") "" else name
    }

    val first: Rider? get() = riders.firstOrNull { it.isDefault } ?: riders.firstOrNull()
}

/** POST /api/v1/friends' reply. */
@Serializable
data class FriendAdded(val id: Int? = null, val name: String? = null)
