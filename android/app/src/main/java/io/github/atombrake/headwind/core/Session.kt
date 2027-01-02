package io.github.atombrake.headwind.core

import android.content.SharedPreferences
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import io.github.atombrake.headwind.core.LogValue.Companion.count
import io.github.atombrake.headwind.core.LogValue.Companion.why
import kotlinx.coroutines.delay
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.serializer
import java.security.SecureRandom
import java.util.Base64

/**
 * App-wide state: which server this phone is paired with, and what that server told us about itself. The Android side of
 * ios/Headwind/Core/Session.swift. Its fields are Compose state, so screens redraw when they change.
 */
class Session(
    private val store: PairingStore,
    private val prefs: SharedPreferences?,
    private val phoneName: String = "Android phone",
    private val askEveryMs: Long = 2000,
    private val clientFor: (Pairing) -> ApiClient = { ApiClient(it) },
) {
    var pairing by mutableStateOf(store.load())
        private set
    var info by mutableStateOf<PingInfo?>(null)
        private set

    /** The new address the user said "Not now" to: it isn't offered again, but another one is. */
    private var declinedMove by mutableStateOf(prefs?.getString(DECLINED_KEY, null))

    /** Set when the server rejects the token, so the pairing screen can say why the user is back there. */
    var wasRevoked by mutableStateOf(false)

    /** A pairing link opened from outside the app (the camera, a message); waits for the user to confirm its server. */
    var pendingLink by mutableStateOf<String?>(null)

    /** While the owner has not allowed this phone yet: the number that Settings → Phones shows too. */
    var pairingNumber by mutableStateOf<String?>(null)
        private set

    /** Counts the pairings that were started or stopped: an earlier one ends. */
    private var attempt = 0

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
        val offered = runCatching { PairLink.offer(link) }.getOrNull()
        if (offered?.token != null && Pairing(offered.server, offered.token) == pairing) return
        pendingLink = link
    }

    /** The server of the last pairing, for a recording that ends after the phone lost it. */
    var lastServer: String? = prefs?.getString(LAST_KEY, null)
        private set

    val units: Units get() = Units(info?.units)

    /** The paired server answered /ping with an `api` older than this app works with. */
    val serverTooOld: Boolean get() = info?.let(::tooOld) ?: false

    /** Whether a switch in the server's Settings → Features is on. Everything is on before the first /ping answers. */
    fun isOn(feature: Feature): Boolean = info?.isOn(feature) ?: true

    /** Checks the link, gets a token for its code, checks the server accepts the token, and only then stores it. */
    suspend fun pair(link: String) = logged { pairWith(allowed(PairLink.offer(link))) }

    /** The user no longer waits for the owner's answer. */
    fun stopPairing() {
        attempt++
        pairingNumber = null
    }

    /**
     * The pairing for a link: for a one-time code, once the owner has allowed this phone in Settings → Phones. The claim is a secret for this one
     * exchange, and goes with each try, so only this phone gets the token, also when a reply was lost (services/pairing.py).
     */
    private suspend fun allowed(offer: PairOffer): Pairing {
        offer.token?.let { return Pairing(offer.server, it) }
        val mine = ++attempt
        val claim = Base64.getUrlEncoder().withoutPadding().encodeToString(ByteArray(32).also(SecureRandom()::nextBytes))
        val body = buildJsonObject { put("code", offer.code); put("claim", claim); put("name", phoneName) }
        val client = clientFor(Pairing(offer.server, ""))
        var failures = 0
        try {
            while (true) {
                try {
                    val reply = client.post<PairReply>("/api/pair", body)
                    if (attempt != mine) throw AppError.pairingStopped
                    failures = 0
                    if (reply.token != null) return PairLink.make(offer.server, reply.token, allowsLocalHttp = true)
                    pairingNumber = reply.number ?: throw AppError.UnexpectedResponse
                } catch (e: AppError) {
                    // No connection for a moment, or the server is busy: the code is still this phone's
                    val again = e.isNetwork || e is AppError.Server && (e.status == 429 || e.status >= 500)
                    if (!again || ++failures > (if (pairingNumber == null) 1 else PATIENCE)) throw e
                }
                delay(askEveryMs)
                if (attempt != mine) throw AppError.pairingStopped
            }
        } finally {
            if (attempt == mine) pairingNumber = null
        }
    }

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

    /**
     * The server's outside address ([PingInfo.serverUrl]) when it isn't the address this phone paired with: it moved, or the phone paired over the
     * home network. null once the user has said no to that address, and for one the app couldn't pair with (not https).
     */
    val movedServer: Pairing? get() {
        val now = pairing ?: return null
        val text = info?.serverUrl?.takeIf { it != declinedMove } ?: return null
        return runCatching { PairLink.make(text, now.token) }.getOrNull()?.takeIf { !it.isSameServer(now.server) }
    }

    fun declineMove() {
        declinedMove = info?.serverUrl ?: return
        prefs?.edit()?.putString(DECLINED_KEY, declinedMove)?.apply()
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

    /**
     * With [server], the request goes only if the phone is still paired with that one: for what was made for one server, such as a recording. The
     * pairing can change while earlier requests are on their way.
     */
    suspend fun <T> call(server: String? = null, request: suspend (ApiClient) -> T): T {
        val p = pairing?.takeIf { server == null || it.isSameServer(server) } ?: throw AppError.NotPaired
        try {
            return request(clientFor(p))
        } catch (e: AppError.Unauthorised) {
            AppLog.sync.error("The server refused this phone's token (HTTP 401)")
            if (pairing == p) {                             // and not paired with another one meanwhile
                unpair()
                wasRevoked = true
            }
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
        pairing?.server?.takeIf { it != lastServer }?.let {
            lastServer = it
            prefs?.edit()?.putString(LAST_KEY, it)?.apply()
        }
        info = ping
        prefs?.edit()?.putString(INFO_KEY, ApiClient.json.encodeToString(ping))?.apply()
    }

    companion object {
        /** Tries with no answer, one after the other, before the app stops asking whether it is allowed. */
        private const val PATIENCE = 30
        private const val LAST_KEY = "last-server"
        private const val INFO_KEY = "ping-info"
        private const val DECLINED_KEY = "declined-move"

        fun tooOld(ping: PingInfo): Boolean = (ping.api ?: 0) < ApiClient.MINIMUM_API
    }
}
