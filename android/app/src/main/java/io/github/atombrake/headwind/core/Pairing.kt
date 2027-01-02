package io.github.atombrake.headwind.core

import io.github.atombrake.headwind.BuildConfig
import kotlinx.serialization.Serializable
import java.net.URI

/** One paired server: its base address (no trailing slash) and the per-device token made under Settings → Phones on the server (services/device_auth.py). */
@Serializable
data class Pairing(val server: String, val token: String) {
    /** The host alone, for "Pair with bike.example.com?". */
    val host: String get() = runCatching { URI(server).host }.getOrNull() ?: server

    fun isSameServer(other: String): Boolean = isSameServer(server, other)
}

/**
 * Whether two addresses are the same server. The case of the scheme and host makes no difference; the case of a path does, because a proxy can have
 * two servers there (java.net.URI compares them in this way). A server reached by two addresses counts as two. Two nulls are no server.
 */
fun isSameServer(one: String?, other: String?): Boolean {
    if (one == null || other == null) return false
    return one == other || runCatching { URI(one) == URI(other) }.getOrDefault(false)
}

/** Parses and checks `headwind://pair?u=<server>&t=<token>`, the link routes/phones.py puts in the QR code (as ios/Shared/Pairing.swift). */
object PairLink {
    const val TOKEN_PREFIX = "hw_"

    /** Plain http only for a server on this device, in debug builds: with `adb reverse tcp:5551 tcp:5551` that's a dev server on the Mac. */
    private val allowsLocalHttpByDefault = BuildConfig.DEBUG

    fun parse(text: String, allowsLocalHttp: Boolean = allowsLocalHttpByDefault): Pairing {
        val uri = runCatching { URI(text.trim()) }.getOrNull() ?: throw AppError.notAPairingLink
        if (!uri.scheme.equals("headwind", ignoreCase = true) || !uri.host.equals("pair", ignoreCase = true)) {
            throw AppError.notAPairingLink
        }
        val query = queryItems(uri.rawQuery)
        return make(query["u"].orEmpty(), query["t"].orEmpty(), allowsLocalHttp)
    }

    fun make(server: String, token: String, allowsLocalHttp: Boolean = allowsLocalHttpByDefault): Pairing {
        val address = server.trim().trimEnd('/')
        val uri = runCatching { URI(address) }.getOrNull()
        val scheme = uri?.scheme?.lowercase()
        val host = uri?.host?.lowercase()
        if (scheme == null || host.isNullOrEmpty()) throw AppError.missingServer
        val isLocal = host in setOf("localhost", "127.0.0.1", "::1", "[::1]")
        if (!(scheme == "https" || (scheme == "http" && isLocal && allowsLocalHttp))) throw AppError.insecureServer
        val t = token.trim()
        if (!t.startsWith(TOKEN_PREFIX) || t.length <= TOKEN_PREFIX.length + 16) throw AppError.badToken
        return Pairing(address, t)
    }

    private fun queryItems(raw: String?): Map<String, String> =
        raw.orEmpty().split('&').filter { it.isNotEmpty() }.associate { part ->
            val key = part.substringBefore('=')
            val value = part.substringAfter('=', "")
            decode(key) to decode(value)
        }

    // URLDecoder is for forms and reads "+" as a space; in a link, as iOS's URLComponents reads it, "+" is itself.
    private fun decode(s: String): String = java.net.URLDecoder.decode(s.replace("+", "%2B"), Charsets.UTF_8)
}
