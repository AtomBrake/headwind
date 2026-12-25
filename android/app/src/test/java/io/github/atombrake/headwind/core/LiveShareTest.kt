package io.github.atombrake.headwind.core

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonPrimitive
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.util.UUID

/** The cases of ios/HeadwindTests/LiveShareTests.swift that are about the phone, and the controller against a server. */
class LiveShareTest {
    @get:Rule val folder = TemporaryFolder()
    private val server = MockWebServer()
    private val token = "hw_TestOnlyNotARealToken0123456789abcdefghij"
    private val scope = CoroutineScope(Dispatchers.Unconfined)
    private var now = START
    private var route: Int? = null

    @Before fun start() = server.start()
    @After fun stop() = server.close()

    private fun reply(status: Int, body: String) = server.enqueue(MockResponse.Builder().code(status).body(body).build())
    private fun link(id: Any?, more: String = "") = """{"id": 7, "url": "https://example.com/live/hwl_abc", "recording": "$id", "expires_at": ${START / 1000 + 21_600}.5, "ended": false, "send_every_s": 5, "created": true$more}"""
    private fun live(prefs: MemoryPrefs = MemoryPrefs(), paired: Boolean = true) =
        LiveShareController(prefs, scope, { if (paired) Pairing(server.url("/").toString().trimEnd('/'), token) else null }, { route }, { now })
    private fun recorder() = RideRecorder(RideJournal(folder.root.resolve("j")), RecordChoices(MemoryPrefs()), scope, now = { now })
    private fun fast(seconds: Int, speed: Double = 6.0) = track(seconds, speed = speed)

    @Test fun theTrackHasAPointEachTenSecondsOr25Metres() {
        val t = LiveTrack.thinned(fast(61))
        assertEquals(13, t.size)
        assertEquals(5000L, t[1].time - t[0].time)
        assertEquals(7, LiveTrack.thinned(fast(61, 1.5)).size)
        assertEquals(1, LiveTrack.thinned(List(120) { RidePoint(START + it * 1000L, 51.5, -0.1) }).size)
        val long = fast(2000, 30.0)
        val capped = LiveTrack.thinned(long, 100)
        assertEquals(listOf(100, long.first(), long.last()), listOf(capped.size, capped.first(), capped.last()))
    }

    @Test fun howOftenThePositionGoes() {
        assertEquals(listOf<Long>(15_000, 5000, 8000, 1000, 15_000, 5000),
            listOf(LiveCadence.everyMs(false, 5.0), LiveCadence.everyMs(true), LiveCadence.everyMs(true, 8.0), LiveCadence.everyMs(true, 0.1), LiveCadence.everyMs(true, 600.0), LiveCadence.everyMs(true, -1.0)))
    }

    @Test fun whatTheServerGets() {
        val id = UUID.randomUUID()
        val bare = LiveShareBody.start(id, Sport.Run)
        assertEquals(setOf("recording", "sport"), bare.keys)
        val body = LiveShareBody.start(id, Sport.Ride, fast(61), 7, true)
        assertEquals("[51.5,-0.1,1.76E9]", (body["track"] as JsonArray)[0].toString())
        assertEquals("7" to "true", (body["route"] as JsonPrimitive).content to (body["show_route"] as JsonPrimitive).content)
    }

    @Test fun whoItWentTo() {
        val (sam, alex) = LiveRecipient("Sam", "sent") to LiveRecipient("Alex", "sent")
        val jo = LiveRecipient("Jo", "failed", "The mail server did not accept this address.")
        assertNull(LiveRecipients.summary(emptyList()))
        assertEquals("Sent to Sam and Alex.", LiveRecipients.summary(listOf(sam, alex)))
        assertEquals("Emailing Pat…", LiveRecipients.summary(listOf(LiveRecipient("Pat", "sending"))))
        assertEquals("Sent to Sam. Could not send to Jo: The mail server did not accept this address.", LiveRecipients.summary(listOf(sam, jo)))
        assertEquals("Could not send to Jo.", LiveRecipients.summary(listOf(jo.copy(error = null))))
        assertEquals("Sam, Alex and Jo", LiveRecipients.names(listOf("Sam", "Alex", "Jo")))
        assertTrue(LiveRecipients.settled(listOf(sam, jo)) && !LiveRecipients.anyReached(listOf(jo)) && !LiveRecipients.anyReached(null))
    }

    @Test fun aLinkFromStartToOneHourAfterTheEnd() = runTest {
        val prefs = MemoryPrefs()
        val live = live(prefs)
        val r = recorder()
        r.start()
        val id = r.recordingId!!
        reply(201, link(id))
        live.start(r)
        assertTrue(live.isSharing(id) && !live.busy)
        assertEquals(5000, r.liveEveryMs)
        assertEquals("no contact gets it: the share sheet", "https://example.com/live/hwl_abc", live.outgoing?.url)
        val sent = server.takeRequest()
        assertEquals("POST" to "/api/v1/live/share", sent.method to sent.url.encodedPath)
        r.discard()
        live.recordingEnded(id)
        assertFalse(live.isSharing(id))
        assertEquals(now + 3_600_000, live(prefs).current?.expiresAt)              // and after a restart
        now += 3_600_001
        assertNull(live.current)
    }

    @Test fun theSwitchGoesBackToTheSettingAfterARecording() {
        val prefs = MemoryPrefs()
        val live = live(prefs)
        assertFalse(live.wanted)
        live.setDefault(true)
        live.wanted = false                                            // off for one recording
        live.recordingEnded(UUID.randomUUID())
        assertTrue(live.wanted && live(prefs).wanted)
    }

    @Test fun aServerWithoutAnOutsideAddressSaysSo() = runTest {
        val live = live()
        val r = recorder()
        r.start()
        live.wanted = true
        reply(409, """{"error": "Headwind has no outside address.", "settings_url": "/settings#address"}""")
        live.start(r)
        assertEquals(LiveShareController.Problem("Headwind has no outside address.", "/settings#address"), live.problem)
        assertTrue(r.isRecording && !live.wanted && live.current == null)
        reply(500, "")
        live.start(r)
        assertTrue(live.problem!!.message.endsWith("The recording continues."))
    }

    @Test fun aLinkThatComesTooLateIsEnded() = runTest {
        val live = live()
        val r = recorder()
        r.start()
        val id = r.recordingId
        server.enqueue(MockResponse.Builder().code(201).body(link(id)).headersDelay(300, java.util.concurrent.TimeUnit.MILLISECONDS).build())
        reply(200, """{"stopped": 1}""")
        val starting = scope.launch { live.start(r) }                  // it runs until the server has to answer
        r.discard()
        starting.join()
        server.takeRequest()
        val stop = server.takeRequest()
        assertEquals("DELETE" to """{"recording":"$id"}""", stop.method to stop.body!!.utf8())
        assertNull(live.current)
    }

    @Test fun stoppingEndsItForEachPerson() = runTest {
        val live = live()
        val r = recorder()
        r.start()
        reply(201, link(r.recordingId))
        live.start(r)
        reply(500, "")
        live.stop(r)
        assertTrue("it still runs", live.isSharing(r.recordingId) && live.problem != null)
        reply(200, """{"stopped": 1}""")
        live.stop(r)
        assertNull(live.current)
        assertEquals(RideRecorder.LIVE_MS, r.liveEveryMs)
    }

    @Test fun theRouteGoesWithItAndShowsOnlyWhenAsked() = runTest {
        route = 7
        val live = live()
        val r = recorder()
        r.start()
        reply(201, link(r.recordingId, ""","contacts": [{"name": "Sam", "state": "sent"}], "route": {"id": 7, "shown": false}"""))
        live.start(r)
        assertNull("Sam has it", live.outgoing)
        assertFalse(live.showRoute || live.current!!.routeMissing)
        reply(200, link(r.recordingId, ""","route": {"id": 7, "shown": true}"""))
        live.setShowRoute(true, r)
        assertTrue(live.showRoute)
        reply(200, link(r.recordingId))
        live.setShowRoute(false, r)
        assertTrue(live.current!!.routeMissing)
        server.takeRequest()
        assertTrue("\"show_route\":true" in server.takeRequest().body!!.utf8())
    }

    @Test fun itReadsTheContacts() {
        val list = ApiClient.reply("""{"contacts":[{"id":1,"name":"Sam","email":"sam@example.com","live_links":true,"safety_alerts":false}],"email":{"ready":false,"error":"No mail server","settings_url":"/settings#email"},"safety":{"after_min":10,"choices":[5,10,20]}}"""
            .encodeToByteArray(), 200, ContactList.serializer())
        assertEquals(ContactList.Contact(1, "Sam", "sam@example.com", true, false), list.contacts.single())
        assertEquals(10 to "/settings#email", list.safety?.afterMin to list.email.settingsUrl)
    }
}
