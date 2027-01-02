package io.github.atombrake.headwind.core

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.time.Instant
import java.util.UUID

/** The videos that go to activities, as VideoUploadTests of the iPhone app. */
@kotlin.OptIn(kotlinx.coroutines.ExperimentalCoroutinesApi::class)
class VideoUploadsTest {
    @get:Rule val folder = TemporaryFolder()
    private val server = MockWebServer()
    private val home by lazy { server.url("/").toString().trimEnd('/') }
    private val files by lazy { folder.root.resolve("videos") }
    private var time = 1_000_000L
    private var asked = 0

    @Before fun start() { Dispatchers.setMain(UnconfinedTestDispatcher()); server.start() }
    @After fun stop() { server.close(); Dispatchers.resetMain() }

    private fun session(at: String = home) = Session(MemoryPairingStore(Pairing(at, "hw_TestOnlyNotARealToken0123456789abcdefghij")), null)
    private fun uploads(session: Session = session(), prepare: suspend (File, File) -> VideoPlace = { from, to ->
        to.writeText("small " + from.readText())
        VideoPlace(51.5, -0.1, "2026-10-01T08:30:00+01:00")
    }) = VideoUploads(files, session, { time }, { asked++ }, prepare)
    private suspend fun VideoUploads.pick(activity: String = "activities/7") = add(activity) { it.writeText("video") }
    private fun reply(status: Int, body: String) = server.enqueue(MockResponse.Builder().code(status).body(body).build())
    private val added = """{"photos":[{"id":3,"url":"/api/v1/photos/act_1.mp4","video":true,"thumb_url":null}]}"""

    @Test fun aVideoIsMadeSmallerAndGoesUpWithItsPlace() = runTest {
        val uploads = uploads()
        uploads.pick()
        assertEquals(1, asked)
        val id = uploads.of("activities/7").single().id
        reply(201, added)
        uploads.send()
        val sent = server.takeRequest()
        assertEquals("/api/v1/activities/7/photos?videos=1", sent.url.encodedPath + "?" + sent.url.encodedQuery)
        val body = sent.body!!.utf8()
        assertTrue(listOf("small video", "$id", "51.5", "-0.1", "2026-10-01T08:30:00+01:00", "video/mp4", "name=\"taken\"").all { it in body })
        assertEquals("activities/7" to 3, uploads.arrived!!.let { (activity, photos) -> activity to photos.single().id })
        assertTrue(uploads.videos.isEmpty() && !uploads.waits && uploads.progress.isEmpty())
        assertEquals(listOf("index.json"), files.list()!!.toList())
    }

    @Test fun whatThePhotoLibrarySaysOfAVideoWinsOverItsFile() = runTest {
        val uploads = uploads()
        uploads.add("activities/7", VideoPlace(taken = "2026-10-01T07:30:00.123Z")) { it.writeText("video") }
        assertEquals("2026-10-01T07:30:00.123Z", uploads.of("activities/7").single().place.taken)
        reply(503, "busy")
        uploads.send()
        assertEquals(VideoPlace(51.5, -0.1, "2026-10-01T07:30:00.123Z"), uploads.videos.single().place)
        assertEquals(VideoPlace(1.0, 2.0, "t"), VideoPlace(1.0, 2.0, "t").filled(VideoPlace(3.0, 4.0, "u")))
    }

    @Test fun oneWithNoConnectionWaitsAndIsTheSameVideoLater() = runTest {
        val first = uploads()
        first.pick()
        reply(503, "busy")
        first.send()
        assertEquals(WaitingVideo.State.Waiting to "The server replied with an error (HTTP 503).", first.videos.single().let { it.state to it.message })
        val again = uploads { _, _ -> error("it is small already") }          // the app started again
        assertTrue(again.waits)
        reply(201, added)
        again.send()
        fun form() = server.takeRequest().let { r -> r.body!!.utf8().replace(r.headers["Content-Type"]!!.substringAfter("boundary="), "") }
        assertEquals(form(), form())
        assertTrue(again.videos.isEmpty())
    }

    @Test fun oneThatIsRefusedStaysForTheUserAndTheNextOneGoes() = runTest {
        val uploads = uploads()
        uploads.pick()
        uploads.pick()
        reply(422, """{"error":"that file is not an MP4 or MOV video"}""")
        reply(201, added)
        uploads.send()
        val left = uploads.videos.single()
        assertEquals(WaitingVideo.State.Failed to "that file is not an MP4 or MOV video", left.state to left.message)
        assertFalse(uploads.waits)
        uploads.send()
        assertEquals(2, server.requestCount)                                    // not tried again on its own
        uploads.retry(left)
        assertTrue(uploads.waits)
        uploads.remove(uploads.videos.single())
        assertEquals(listOf("index.json"), files.list()!!.toList())
    }

    @Test fun oneThatThePhoneCannotReadSaysSo() = runTest {
        val uploads = uploads { _, _ -> throw VideoPlan.tooLong }
        uploads.pick()
        uploads.send()
        assertEquals(WaitingVideo.State.Failed to "That video is too long. The maximum is 10 minutes.", uploads.videos.single().let { it.state to it.message })
        uploads.retry(uploads.videos.single())
        assertEquals(WaitingVideo.State.Preparing, uploads.videos.single().state)
        assertEquals(0, server.requestCount)
    }

    @Test fun oneForADeletedActivityGoes() = runTest {
        val uploads = uploads()
        uploads.pick()
        reply(404, """{"error":"not found"}""")
        uploads.send()
        assertTrue(uploads.videos.isEmpty())
    }

    @Test fun aVideoGoesOnlyToItsOwnServer() = runTest {
        uploads(session("https://other.example.com")).pick()
        val here = uploads()
        assertFalse(here.waits)
        assertTrue(here.of("activities/7").isEmpty())
        here.send()
        assertEquals(0, server.requestCount)
        here.serverMoved("https://Other.example.com", home)
        assertTrue(here.waits)
        time += 31L * 24 * 3600 * 1000
        assertTrue(uploads().videos.isEmpty())                                  // and not for ever
        assertEquals(listOf("index.json"), files.list()!!.toList())
    }

    @Test fun aNewPairingWhileAVideoIsMadeSmallerKeepsItForItsServer() = runTest {
        val session = session("https://videos.example.com")
        val uploads = uploads(session) { _, to ->
            to.writeText("small")
            reply(200, """{"ok": true, "api": ${ApiClient.MINIMUM_API}}""")
            session.pair(Pairing(home, "hw_TestOnlyNotARealToken0123456789abcdefghij"))
            VideoPlace()
        }
        uploads.pick()
        uploads.send()
        assertEquals(1, server.requestCount)                                    // the ping of the new pairing
        assertEquals("https://videos.example.com" to WaitingVideo.State.Waiting, uploads.videos.single().let { it.server to it.state })
    }

    @Test fun aNewPairingWhileAVideoIsCopiedKeepsItForItsServer() = runTest {
        val session = session("https://videos.example.com")
        val uploads = uploads(session)
        reply(200, """{"ok": true, "api": ${ApiClient.MINIMUM_API}}""")
        uploads.add("activities/7") { file ->
            file.writeText("video")
            runBlocking { session.pair(Pairing(home, "hw_TestOnlyNotARealToken0123456789abcdefghij")) }
        }
        assertEquals("https://videos.example.com", uploads.videos.single().server)
        assertFalse(uploads.waits)
    }

    @Test fun aVideoOfARecordingIsHandedOverAfterItsUpload() = runTest {
        val session = session()
        val uploads = uploads(session)
        val rides = RideStore(folder.root.resolve("recordings"), session, takeVideo = uploads::adopt)
        val ride = rides.add(null, RideSummary.session(Instant.parse("2026-10-01T07:00:00Z").toEpochMilli(), 1200.0, Sport.Strength, null, null), UUID.randomUUID())
        rides.addVideo(ride) { it.writeText("video") }
        rides.addPhoto(byteArrayOf(1), ride)
        val name = rides.find(ride.id)!!.photos.first()
        assertTrue(RideStore.isVideo(name) && uploads.videos.isEmpty())
        reply(201, """{"status":"created","id":"imp_7"}""")
        reply(201, """{"photos":[]}""")
        rides.uploadPending()
        assertTrue(rides.find(ride.id)!!.photos.isEmpty())
        assertEquals(name.removeSuffix(".mp4") to "activities/imp_7", uploads.videos.single().let { "${it.id}" to it.activity })
        reply(201, added)
        uploads.send()
        assertEquals(3, server.requestCount)
        assertTrue(uploads.videos.isEmpty())
    }

    @Test fun whatGoesAsItIsAndWhatIsMadeSmaller() {
        val mb = 1024L * 1024
        assertNull(VideoPlan.of(1080, 1920, 60.0, 80 * mb, plays = true))
        assertEquals(VideoPlan(1080, 8_000_000), VideoPlan.of(1080, 1920, 60.0, 80 * mb, plays = false))            // HEVC
        assertEquals(VideoPlan(1080, 8_000_000), VideoPlan.of(2160, 3840, 30.0, 180 * mb, plays = true))            // 4K
        assertEquals(720, VideoPlan.of(720, 1280, 30.0, 95 * mb, plays = true)!!.shortSide)                         // never larger than it was
        for (seconds in listOf(1.0, 60.0, 119.0, 180.0, 299.0, 450.0, 600.0)) {
            val plan = VideoPlan.of(2160, 3840, seconds, 2000 * mb, plays = false)!!
            assertTrue("$seconds s", (plan.bitrate + 200_000L) * seconds / 8 <= VideoPlan.TARGET_BYTES && plan.bitrate >= 900_000)
        }
        assertEquals(listOf(1080, 720, 480), listOf(100.0, 200.0, 500.0).map { VideoPlan.of(2160, 3840, it, 900 * mb, plays = false)!!.shortSide })
        assertThrows(AppError.Validation::class.java) { VideoPlan.of(1080, 1920, 601.0, 900 * mb, plays = false) }
        assertNull(VideoPlan.of(720, 1280, 900.0, 80 * mb, plays = true))
    }

    @Test fun whereAndWhenAVideoWasTaken() {
        assertEquals(VideoPlace(51.52, -0.1003, "2026-10-01T07:30:00Z"), VideoPlace.of("+51.5200-000.1003/", "20261001T073000.000Z"))
        assertEquals(VideoPlace(-33.9, 18.4, null), VideoPlace.of("-33.9+018.4+012.3/", "19040101T000000.000Z"))
        assertEquals(VideoPlace(), VideoPlace.of(null, "soon"))
        assertEquals(emptyMap<String, String>(), VideoPlace().fields)
        assertEquals(mapOf("taken" to "x"), VideoPlace(taken = "x").fields)
    }
}
