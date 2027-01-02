package io.github.atombrake.headwind.core

import android.content.SharedPreferences
import kotlinx.coroutines.test.runTest
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.lang.reflect.Proxy

class SessionTest {
    private val server = MockWebServer()
    private val token = "hw_TestOnlyNotARealToken0123456789abcdefghij"
    private lateinit var candidate: Pairing

    @Before fun start() {
        server.start()
        candidate = Pairing(server.url("/").toString().trimEnd('/'), token)
    }

    @After fun stop() = server.close()

    private fun reply(status: Int, body: String) = server.enqueue(MockResponse.Builder().code(status).body(body).build())

    @Test fun pairsOnlyOnceTheServerAcceptsTheToken() = runTest {
        val store = MemoryPairingStore()
        val session = Session(store, null)
        reply(200, """{"ok": true, "api": 5, "rider": "Tom", "units": "imperial"}""")
        session.pair(candidate)
        assertEquals(candidate, store.load())
        assertEquals("Tom", session.info?.rider)
        val request = server.takeRequest()
        assertEquals("/api/v1/ping", request.url.encodedPath)
        assertEquals("Bearer $token", request.headers["Authorization"])
    }

    @Test fun refusesAServerTooOld() = runTest {
        val store = MemoryPairingStore()
        val session = Session(store, null)
        reply(200, """{"ok": true, "api": 2}""")
        val e = runCatching { session.pair(candidate) }.exceptionOrNull()
        assertEquals(AppError.serverTooOld.message, e?.message)
        assertNull(store.load())
    }

    @Test fun aRevokedTokenUnpairs() = runTest {
        val store = MemoryPairingStore(candidate)
        val session = Session(store, null)
        reply(401, """{"error": "unauthorised"}""")
        val e = runCatching { session.load<ActivityPage>(ActivityPath.LIST) }.exceptionOrNull()
        assertEquals(AppError.Unauthorised, e)
        assertNull(session.pairing)
        assertNull(store.load())
        assertTrue(session.wasRevoked)
    }

    @Test fun whatIsForOneServerGoesToNoOther() = runTest {
        val session = Session(MemoryPairingStore(candidate), null)
        assertEquals(AppError.NotPaired, runCatching { session.call("https://other.example.com") { it.get<PingInfo>("ping") } }.exceptionOrNull())
        assertEquals(0, server.requestCount)
        reply(200, """{"ok": true}""")
        assertEquals(true, session.call(candidate.server) { it.get<PingInfo>("ping") }.ok)
    }

    @Test fun aLateRefusalFromTheServerBeforeKeepsTheNewPairing() = runTest {
        val session = Session(MemoryPairingStore(candidate), null)
        val next = Pairing(candidate.server, token.replace("TestOnly", "TestNext"))
        reply(200, """{"ok": true, "api": ${ApiClient.MINIMUM_API}}""")
        val e = runCatching { session.call<Unit> { session.pair(next); throw AppError.Unauthorised } }.exceptionOrNull()
        assertEquals(AppError.Unauthorised, e)
        assertEquals(next, session.pairing)
        assertFalse(session.wasRevoked)
    }

    @Test fun sendsTheListsQuery() = runTest {
        val session = Session(MemoryPairingStore(candidate), null)
        reply(200, """{"total": 0, "offset": 30, "items": []}""")
        session.load<ActivityPage>(ActivityPath.LIST, mapOf("offset" to "30", "q" to "café ride"))
        val url = server.takeRequest().url
        assertEquals("30", url.queryParameter("offset"))
        assertEquals("café ride", url.queryParameter("q"))
    }

    @Test fun aLinkToTheSamePairingAsksNothing() {
        val paired = Pairing("https://bike.example.com", token)
        val session = Session(MemoryPairingStore(paired), null)
        session.offer("headwind://pair?u=https%3A%2F%2Fbike.example.com&t=$token")
        assertNull(session.pendingLink)
        val other = "headwind://pair?u=https%3A%2F%2Fother.example.com&t=$token"
        session.offer(other)
        assertEquals(other, session.pendingLink)
    }

    @Test fun notPairedSaysSo() = runTest {
        val session = Session(MemoryPairingStore(), null)
        val e = runCatching { session.load<PingInfo>("ping") }.exceptionOrNull()
        assertEquals(AppError.NotPaired, e)
    }

    // The server's outside address from /ping, when it isn't the one this phone paired with

    private val kept = mutableMapOf<String, String?>()

    /** Only what the Session uses of it. */
    private val prefs = object : SharedPreferences by unused() {
        override fun getString(key: String, other: String?) = kept[key] ?: other
        override fun edit(): SharedPreferences.Editor = object : SharedPreferences.Editor by unused() {
            override fun putString(key: String, value: String?) = apply { kept[key] = value }
            override fun remove(key: String) = apply { kept -= key }
            override fun apply() = Unit
        }
    }

    private inline fun <reified T> unused(): T =
        Proxy.newProxyInstance(T::class.java.classLoader, arrayOf(T::class.java)) { _, method, _ -> error("${method.name} isn't in this test") } as T

    private fun session(pairedWith: String, pingSays: String?): Session {
        kept["ping-info"] = ApiClient.json.encodeToString(PingInfo(serverUrl = pingSays))
        return Session(MemoryPairingStore(Pairing(pairedWith, token)), prefs)
    }

    @Test fun offersTheServersNewAddressWithTheSameToken() =
        assertEquals(Pairing("https://headwind.example.com", token), session("https://192.168.1.5", "https://headwind.example.com").movedServer)

    @Test fun offersNoMoveToTheSameAddressToNoneOrToOneWithoutHttps() {
        assertNull(session("https://Headwind.example.com", "https://headwind.example.com/").movedServer)
        assertNull(session("https://headwind.example.com", null).movedServer)
        assertNull(session("https://headwind.example.com", "http://192.168.1.5").movedServer)
    }

    @Test fun notNowIsRememberedForThatAddressOnly() {
        val s = session("https://192.168.1.5", "https://headwind.example.com")
        s.declineMove()
        assertNull(s.movedServer)
        assertNull(session("https://192.168.1.5", "https://headwind.example.com").movedServer)
        assertEquals("other.example.com", session("https://192.168.1.5", "https://other.example.com").movedServer?.host)
    }
}
