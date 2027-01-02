package io.github.atombrake.headwind.core

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonPrimitive
import mockwebserver3.Dispatcher
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import mockwebserver3.RecordedRequest
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/** The recordings on the phone and their upload: UploadRoutingTests, RideServerTests and the photo cases of the iPhone. */
class RideStoreTest {
    @get:Rule val folder = TemporaryFolder()
    private val server = MockWebServer()
    private val token = "hw_TestOnlyNotARealToken0123456789abcdefghij"
    private val home by lazy { server.url("/").toString().trimEnd('/') }
    private val other = "https://other.example.com"

    @Before fun start() = server.start()
    @After fun stop() = server.close()

    private fun session(at: String? = home) = Session(MemoryPairingStore(at?.let { Pairing(it, token) }), null)
    private fun store(session: Session = session(), madeUnder: String? = home) = RideStore(folder.root.resolve("my recordings"), session, { madeUnder })
    private fun reply(status: Int, body: String) = server.enqueue(MockResponse.Builder().code(status).body(body).build())
    private fun summary(sport: Sport, bike: Int? = null, kit: Int? = null) = RideSummary(START, 1000.0, 200.0, 210.0, 5.0, sport, bike, kit)
    private fun RideStore.ride(sport: Sport = Sport.Ride) = add("<gpx/>".encodeToByteArray(), summary(sport), UUID.randomUUID())
    private fun RideStore.session(sport: Sport = Sport.Strength) = add(null, RideSummary.session(START, 1200.0, sport, null, null), UUID.randomUUID())
    private val SavedRide.Status.isUp get() = this == SavedRide.Status.Uploaded

    @Test fun whatGoesWithATrack() {
        val ride = SavedRide(UUID.randomUUID(), summary(Sport.EBike, bike = 2))
        val f = Uploader.fields(ride)
        assertEquals(listOf("EBikeRide", "2", ride.id.toString(), "android"), listOf("sport", "bike_id", "client_id", "source").map(f::get))
        assertNull(Uploader.fields(SavedRide(UUID.randomUUID(), summary(Sport.Ride)))["bike_id"])       // the server gives it the default
        assertEquals("3", Uploader.fields(SavedRide(UUID.randomUUID(), summary(Sport.Run, kit = 3)))["kit_id"])
        assertTrue(f["name"]!!.endsWith("E-bike Ride"))
    }

    @Test fun whatGoesForATimedSession() {
        val ride = SavedRide(UUID.randomUUID(), RideSummary.session(START, 3600.4, Sport.Yoga, null, 5))
        val body = Uploader.session(ride, ZoneId.of("Europe/London"))
        fun value(key: String) = (body[key] as JsonPrimitive).content
        assertEquals("2025-10-09T09:53:20+01:00", value("start"))        // the server keeps the local time
        assertEquals(Instant.ofEpochMilli(START), OffsetDateTime.parse(value("start")).toInstant())
        assertEquals(listOf("Yoga", "3600", "5", "android", "${ride.id}"), listOf("sport", "duration_s", "kit_id", "source", "client_id").map(::value))
        assertFalse("distance_m" in body)
    }

    @Test fun aRideGoesUpOneTime() = runTest {
        val store = store()
        val ride = store.ride()
        assertEquals(1, store.pendingCount)
        reply(201, """{"status":"created","created":true,"id":"imp_7","duplicate":null}""")
        store.uploadPending()
        val sent = server.takeRequest()
        assertEquals("/api/v1/activities", sent.url.encodedPath)
        val body = sent.body!!.utf8()
        assertTrue("name=\"client_id\"" in body && "${ride.id}" in body && "<gpx/>" in body && "Ride.gpx\"" in body)
        assertEquals(SavedRide.Status.Uploaded to "imp_7", store.find(ride.id)!!.let { it.status to it.serverId })
        store.uploadPending()
        assertEquals(1, server.requestCount)
        assertEquals(0, store.pendingCount)
        assertTrue(RideStore(folder.root.resolve("my recordings"), session()).rides.single().status.isUp)         // and after a restart
    }

    @Test fun aSecondTryAfterALostReplyIsTheSameRide() = runTest {
        val store = store()
        store.session()
        reply(503, "busy")
        store.uploadPending()
        assertEquals(SavedRide.Status.Failed, store.rides.single().status)
        reply(200, """{"status":"exists","created":false,"id":7,"duplicate":null}""")
        store.uploadPending()
        val (first, second) = server.takeRequest() to server.takeRequest()
        assertEquals(first.body!!.utf8(), second.body!!.utf8())
        assertEquals("Already on the server" to "7", store.rides.single().let { it.message to it.serverId })
    }

    @Test fun oneThatTheServerRefusesIsNotTriedAgainOnItsOwn() = runTest {
        val store = store()
        val ride = store.ride()
        reply(422, """{"error":"The GPX has no track"}""")
        store.uploadPending()
        store.uploadPending()
        assertEquals(1, server.requestCount)
        assertEquals(SavedRide.Status.Rejected to "The GPX has no track", store.find(ride.id)!!.let { it.status to it.message })
        reply(201, """{"status":"created","id":"1"}""")
        store.retry(store.find(ride.id)!!)
        assertTrue(store.find(ride.id)!!.status.isUp)
        assertTrue(AppError.Server(413, null).isRejection && !AppError.Server(500, null).isRejection && !AppError.Server(409, "no rider").isRejection)
    }

    @Test fun aRideWaitsForTheServerItWasMadeUnder() = runTest {
        val store = store(session(home), madeUnder = other)
        val ride = store.ride()
        assertEquals(other, ride.server)
        assertTrue(ride.belongsTo("https://Other.example.com") && !ride.belongsTo(home) && !ride.belongsTo(null))
        assertEquals(1 to 0, store.waitingCount(other) to store.waitingCount(home))
        store.uploadPending()
        assertEquals(0, server.requestCount)
        assertEquals("other.example.com", ride.host)
        reply(201, """{"status":"created","id":"1"}""")
        store.sendToPaired(ride)                                     // the user says that it can go here
        assertEquals(home to true, store.find(ride.id)!!.let { it.server to it.status.isUp })
    }

    @Test fun unpairedItWaits() = runTest {
        val store = store(session(null), madeUnder = null)
        val ride = store.ride()
        store.uploadPending()
        assertEquals(SavedRide.Status.Pending, store.find(ride.id)!!.status)
        assertTrue(ride.belongsTo(other) && !ride.belongsTo(null))      // it goes to the next one
    }

    @Test fun theServerMovesAndItsRidesFollow() {
        val store = store(madeUnder = other)
        store.ride()
        store.serverMoved(other, "https://new.example.com")
        assertEquals("https://new.example.com", RideStore(folder.root.resolve("my recordings"), session()).rides.single().server)
    }

    @Test fun theLastServerOutlivesAnUnpair() = runTest {
        val prefs = MemoryPrefs()
        val session = Session(MemoryPairingStore(), prefs)
        reply(200, """{"ok": true, "api": 24}""")
        session.pair(Pairing(home, token))
        session.unpair()
        assertEquals(home, session.lastServer)
        assertEquals(home, Session(MemoryPairingStore(), prefs).lastServer)
    }

    @Test fun waitingPhotosKeepTheirSequence() = runTest {
        val store = store()
        val ride = store.session()
        for (byte in 1..3) store.addPhoto(byteArrayOf(byte.toByte()), ride)
        val names = store.rides.single().photos
        assertEquals(3, names.size)
        store.movePhoto(ride, 2, 0)
        store.removePhoto(ride, names[0])
        assertEquals(listOf(names[2], names[1]), store.rides.single().photos)
        assertFalse(store.photoFile(ride, names[0]).exists())
        assertArrayEquals(byteArrayOf(3), store.photoFile(ride, names[2]).readBytes())
        assertEquals(listOf(names[2], names[1]), RideStore(folder.root.resolve("my recordings"), session()).rides.single().photos)
    }

    @Test fun photosGoAfterTheirRide() = runTest {
        val store = store()
        val ride = store.ride()
        store.addPhoto(byteArrayOf(1), ride)
        store.addPhoto(byteArrayOf(2), ride)
        val names = store.rides.single().photos
        reply(201, """{"status":"created","id":"imp_7"}""")
        reply(422, """{"error":"Not a photo"}""")                     // dropped: the next goes on
        reply(201, """{"ok":true}""")
        store.uploadPending()
        server.takeRequest()
        val photo = server.takeRequest()
        assertEquals("/api/v1/activities/imp_7/photos", photo.url.encodedPath)
        assertTrue(names[0].removeSuffix(".jpg") in photo.body!!.utf8())
        assertEquals(3, server.requestCount)
        assertTrue(store.rides.single().photos.isEmpty() && !store.photoFile(ride, names[1]).exists())
    }

    /** The user pairs the phone with a different server while the first photo goes up: an activity with the same id there is another one. */
    @Test fun afterANewPairingTheOtherPhotosAndTheVideoWait() = runTest {
        val session = session()
        var handedOver = 0
        val store = RideStore(folder.root.resolve("my recordings"), session, { home }, takeVideo = { _, _, _ -> handedOver++; true })
        val ride = store.ride()
        store.addPhoto(byteArrayOf(1), ride)
        store.addPhoto(byteArrayOf(2), ride)
        store.addVideo(ride) { it.writeText("video") }
        val names = store.rides.single().photos
        val paired = CountDownLatch(1)
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val photo = request.url.encodedPath.endsWith("/photos")
                if (photo) paired.await(10, TimeUnit.SECONDS)
                return MockResponse.Builder().code(201).body(if (photo) """{"ok":true}""" else """{"status":"created","id":"7"}""").build()
            }
        }
        val next = MockWebServer()
        next.start()
        try {
            val upload = launch { store.uploadPending() }
            withContext(Dispatchers.IO) { repeat(2) { server.takeRequest() } }            // the recording, and the first photo
            next.enqueue(MockResponse.Builder().code(200).body("""{"ok":true,"api":${ApiClient.MINIMUM_API}}""").build())
            session.pair(Pairing(next.url("/").toString().trimEnd('/'), token))
            paired.countDown()
            upload.join()
            assertEquals(1, next.requestCount)                       // its ping
            assertEquals(2, server.requestCount)
            assertEquals(names.drop(1), store.rides.single().photos)
            assertTrue(names.drop(1).all { store.photoFile(ride, it).exists() } && handedOver == 0)
            store.uploadPending()
            assertEquals(1, next.requestCount)
            server.dispatcher = object : Dispatcher() {
                override fun dispatch(request: RecordedRequest) = MockResponse.Builder().code(200).body("""{"ok":true,"api":${ApiClient.MINIMUM_API}}""").build()
            }
            session.pair(Pairing(home, token))                       // and back again
            store.uploadPending()
            assertTrue(store.rides.single().photos.isEmpty() && handedOver == 1)
        } finally {
            next.close()
        }
    }

    @Test fun aBikeAfterTheUploadGoesToTheServerFirst() = runTest {
        val store = store()
        val ride = store.ride()
        store.setBike(4, ride)
        assertEquals(4 to 0, store.rides.single().summary.bikeId to server.requestCount)
        reply(201, """{"status":"created","id":"imp_7"}""")
        store.uploadPending()
        server.takeRequest()
        reply(500, "")
        assertTrue(runCatching { store.setBike(5, ride) }.isFailure)
        assertEquals(4, store.rides.single().summary.bikeId)
        reply(200, """{"ok":true}""")
        store.setBike(5, ride)
        server.takeRequest()
        val sent = server.takeRequest()
        assertEquals("/api/v1/activities/imp_7/bike" to """{"bike_id":5}""", sent.url.encodedPath to sent.body!!.utf8())
        assertEquals(5, store.rides.single().summary.bikeId)
        store.setKit(1, ride)                                         // a ride has none
        assertNull(store.rides.single().summary.kitId)
    }

    @Test fun deletingTakesItsFilesToo() = runTest {
        val store = store()
        val ride = store.ride()
        store.addPhoto(byteArrayOf(1), ride)
        store.delete(ride)
        assertTrue(store.rides.isEmpty())
        assertFalse(store.gpxFile(ride).exists() || folder.root.resolve("my recordings/Photos/${ride.id}").exists())
    }

    @Test fun aListThatCannotBeReadIsKeptAside() {
        val dir = folder.root.resolve("my recordings").apply { mkdirs() }
        dir.resolve("index.json").writeText("{ not a list")
        assertTrue(store().rides.isEmpty())
        assertEquals("{ not a list", dir.resolve("index.unreadable.json").readText())
    }
}
