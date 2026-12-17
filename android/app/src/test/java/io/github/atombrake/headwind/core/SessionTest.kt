package io.github.atombrake.headwind.core

import kotlinx.coroutines.test.runTest
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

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
}
