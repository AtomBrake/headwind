package io.github.atombrake.headwind.core

import android.content.SharedPreferences
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import io.github.atombrake.headwind.core.LogValue.Companion.count
import io.github.atombrake.headwind.core.LogValue.Companion.why
import kotlinx.serialization.serializer

/**
 * App-wide state: which server this phone is paired with, and what that server told us about itself. The Android side of
 * ios/Headwind/Core/Session.swift. Its fields are Compose state, so screens redraw when they change.
 */
class Session(
    private val store: PairingStore,
    private val prefs: SharedPreferences?,
    private val clientFor: (Pairing) -> ApiClient = { ApiClient(it) },
) {
    var pairing by mutableStateOf(store.load())
        private set
    var info by mutableStateOf<PingInfo?>(null)
        private set

    /** Set when the server rejects the token, so the pairing screen can say why the user is back there. */
    var wasRevoked by mutableStateOf(false)

    /** A pairing link opened from outside the app (the camera, a message); waits for the user to confirm its server. */
    var pendingLink by mutableStateOf<String?>(null)

    /** A friend's code opened from outside the app; waits for a paired phone, and for the user to add them (MainTabs). */
    var pendingFriendCode by mutableStateOf<String?>(null)

    init {
        if (pairing != null) {
            info = prefs?.getString(INFO_KEY, null)?.let { runCatching { ApiClient.json.decodeFromString<PingInfo>(it) }.getOrNull() }
        }
    }

    /** A link opened from outside the app. The pairing this phone already has is dropped: there's nothing to ask. */
    fun offer(link: String) {
        FriendLink.code(link)?.let {
            pendingFriendCode = it
            return
        }
        val offered = runCatching { PairLink.parse(link) }.getOrNull()
        if (offered != null && offered == pairing) return
        pendingLink = link
    }

    val units: Units get() = Units(info?.units)

    /** The paired server answered /ping with an `api` older than this app works with. */
    val serverTooOld: Boolean get() = info?.let(::tooOld) ?: false

    /** Whether a switch in the server's Settings → Features is on. Everything is on before the first /ping answers. */
    fun isOn(feature: Feature): Boolean = info?.isOn(feature) ?: true

    /** Checks the link, checks the server accepts the token, and only then stores it. */
    suspend fun pair(link: String) = logged { pairWith(PairLink.parse(link)) }

    suspend fun pair(candidate: Pairing) = logged { pairWith(candidate) }

    private suspend fun logged(pair: suspend () -> Unit) {
        try {
            pair()
        } catch (e: AppError) {
            AppLog.sync.error("Pairing: {}", why(e))
            throw e
        }
        AppLog.sync.info("Paired, server API {}", count(info?.api ?: 0))
    }

    private suspend fun pairWith(candidate: Pairing) {
        val ping = clientFor(candidate).get<PingInfo>("ping")
        if (tooOld(ping)) throw AppError.serverTooOld
        store.save(candidate)
        pairing = candidate
        remember(ping)
        wasRevoked = false
        pendingLink = null
    }

    fun unpair() {
        store.clear()
        prefs?.edit()?.remove(INFO_KEY)?.apply()
        pairing = null
        info = null
        AppLog.sync.info("Unpaired")
    }

    /** Every screen loads through here, so a revoked token sends the user back to pairing wherever it's noticed. */
    suspend inline fun <reified T> load(path: String, query: Map<String, String> = emptyMap()): T =
        call { it.get(path, query, serializer<T>()) }

    suspend fun <T> call(request: suspend (ApiClient) -> T): T {
        val p = pairing ?: throw AppError.NotPaired
        try {
            return request(clientFor(p))
        } catch (e: AppError.Unauthorised) {
            AppLog.sync.error("The server refused this phone's token (HTTP 401)")
            unpair()
            wasRevoked = true
            throw e
        }
    }

    suspend fun refreshInfo() {
        try {
            remember(load<PingInfo>("ping"))
        } catch (e: AppError) {
            if (pairing != null) AppLog.sync.error("Asking the server for its settings: {}", why(e))
        }
    }

    private fun remember(ping: PingInfo) {
        info = ping
        prefs?.edit()?.putString(INFO_KEY, ApiClient.json.encodeToString(ping))?.apply()
    }

    companion object {
        private const val INFO_KEY = "ping-info"

        fun tooOld(ping: PingInfo): Boolean = (ping.api ?: 0) < ApiClient.MINIMUM_API
    }
}
