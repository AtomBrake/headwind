package io.github.atombrake.headwind.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import org.xml.sax.InputSource
import java.time.ZoneOffset
import java.util.UUID
import javax.xml.parsers.DocumentBuilderFactory

internal const val START = 1_760_000_000_000L

/** Straight north at a steady speed: one fix each second, 5 m apart. */
internal fun track(seconds: Int, from: Long = START, speed: Double = 5.0, lat: Double = 51.5, ele: ((Int) -> Double)? = null): List<RidePoint> =
    (0 until seconds).map { RidePoint(from + it * 1000L, lat + it * speed / 111_195.0, -0.1, ele?.invoke(it), 5.0, speed) }

/** The same cases as ios/HeadwindTests/RecordingTests.swift and the journal and sport cases of SportTests.swift. */
class RecordingTest {
    @get:Rule val folder = TemporaryFolder()
    private fun journal() = RideJournal(folder.root.resolve("journal ${UUID.randomUUID()}.jsonl"))

    @Test fun addsUpDistanceAndMovingTime() {
        val t = RideTracker()
        track(61).forEach(t::add)
        assertEquals(300.0, t.distance, 1.0)
        assertEquals(60.0, t.movingS, 0.0)
        assertEquals(5.0, t.averageSpeed, 0.05)
        assertEquals(61, t.pointCount)
    }

    @Test fun standingStillIsNotMoving() {
        val t = RideTracker()
        repeat(30) { t.add(RidePoint(START + it * 1000L, 51.5, -0.1, accuracy = 5.0, speed = 0.0)) }
        assertEquals(0.0, t.movingS, 0.0)
        assertTrue(t.distance < 1)
    }

    /** The limit of the server is 0.3 m/s (tests/test_track_totals.py): a bike pushed up a hill moves, GPS drift at a stop does not. */
    @Test fun slowIsMovingAndDriftIsNot() {
        val slow = RideTracker()
        val drift = RideTracker()
        track(61, speed = 0.5).forEach(slow::add)
        track(61, speed = 0.1).forEach(drift::add)
        assertEquals(60.0, slow.movingS, 0.0)
        assertEquals(0.0, drift.movingS, 0.0)
    }

    @Test fun dropsVagueFixesAndJumps() {
        val t = RideTracker()
        val p = track(3)
        assertTrue(t.add(p[0]))
        assertFalse(t.add(p[1].copy(accuracy = 120.0)))
        assertFalse(t.add(p[1].copy(lat = p[1].lat + 0.01)))        // 1.1 km in one second
        assertTrue(t.add(p[2]))
        assertFalse(t.add(p[2]))                                     // the same time again
        assertEquals(2, t.pointCount)
    }

    @Test fun climbingIgnoresNoise() {
        val t = RideTracker()
        track(40, ele = { if (it < 20) 100.0 + it % 2 else 80.0 + it }).forEach(t::add)
        assertTrue("${t.elevationGain}", t.elevationGain in 15.0..20.0)
    }

    @Test fun aPauseStartsANewSegmentAndItsGapDoesNotCount() {
        val t = RideTracker()
        val first = track(11)
        first.forEach(t::add)
        t.pause()
        assertFalse(t.add(track(1, first.last().time + 1000)[0]))
        t.resume()
        track(11, first.last().time + 600_000, lat = 51.52).forEach(t::add)     // 10 minutes and 2 km further on
        assertEquals(2, t.segments.size)
        assertEquals(100.0, t.distance, 1.0)
        assertEquals(20.0, t.movingS, 0.0)
    }

    @Test fun theClockLeavesOutPauses() {
        val c = ActiveClock.started(0).pause(60_000).resume(300_000)
        assertEquals(90.0, c.elapsed(330_000), 0.0)
        assertEquals(60.0, ActiveClock.started(0).pause(60_000).elapsed(999_000), 0.0)
    }

    @Test fun writesWhatTheServerReads() {
        val p = track(3, ele = { 42.0 })
        val gpx = GpxWriter.gpx(listOf(p.take(2), emptyList(), p.drop(2)), "Evening <Ride> & co", "cycling").decodeToString()
        assertTrue("<type>cycling</type>" in gpx)
        assertTrue("<name>Evening &lt;Ride&gt; &amp; co</name>" in gpx)
        assertEquals(2, gpx.split("<trkseg>").size - 1)
        assertTrue("<ele>42.0</ele>" in gpx)
        assertTrue("<metadata><time>2025-10-09T08:53:20Z</time>" in gpx && "<time>2025-10-09T08:53:20.000Z</time>" in gpx)
        assertTrue("<gpxtpx:speed>5.00</gpxtpx:speed>" in gpx && "<hw:hacc>5.0</hw:hacc>" in gpx)
        val part = GpxWriter.gpx(listOf(listOf(p[0].copy(time = START + 250, speed = null, accuracy = null))), "x", "cycling").decodeToString()
        assertTrue("<time>2025-10-09T08:53:20.250Z</time></trkpt>" in part)
        assertTrue("lat=\"51.5000000\" lon=\"-0.1000000\"" in gpx)
        val read = DocumentBuilderFactory.newInstance().newDocumentBuilder().parse(InputSource(gpx.reader()))
        assertEquals(3, read.getElementsByTagName("trkpt").length)
    }

    @Test fun theGpxHasTheTypeOfTheSport() {
        // services/parser.py _SPORT_MAP
        val gps = Sport.entries.filter { it.usesGps }
        assertEquals(listOf("cycling", "ebike", "running", "walking", "hiking", "swimming"), gps.map { it.gpxType })
        assertEquals(listOf("Ride", "EBikeRide", "Run", "Walk", "Hike", "Swim"), gps.map { it.serverSport })
        // services/manual_activity.SPORTS
        assertEquals(listOf("VirtualRide", "VirtualRun", "Swim", "Strength", "HIIT", "Yoga"), Sport.entries.filter { !it.usesGps }.map { it.serverSport })
        assertTrue(Sport.onPhone.none { it.isSwim } && Sport.onPhone.size == 10)
        val summary = RideSummary(START, 5.0, 1.0, 1.0, 0.0, Sport.EBike)
        assertTrue("<type>ebike</type>" in GpxWriter.gpx(listOf(track(2)), summary).decodeToString())
    }

    @Test fun namesByTheTimeOfDayAndTheSport() {
        val day = START - START % 86_400_000
        fun name(hour: Int, sport: Sport = Sport.Ride) = RideSummary(day + hour * 3_600_000L, 0.0, 0.0, 0.0, 0.0, sport).name(ZoneOffset.UTC)
        assertEquals(listOf("Morning Ride", "Afternoon Ride", "Evening Ride", "Night Ride"), listOf(7, 13, 18, 23).map { name(it) })
        assertEquals("Morning Run", name(7, Sport.Run))
        assertEquals("Morning E-bike Ride", name(7, Sport.EBike))
        assertEquals("Morning Strength Session", name(7, Sport.Strength))
    }

    @Test fun aSportThatItDoesNotKnowIsARide() {
        assertEquals(listOf(Sport.Ride, Sport.Ride, Sport.Hike), listOf(null, "Kitesurf", "Hike").map(Sport::stored))
    }

    @Test fun aRideHasABikeAndTheOthersKit() {
        val t = RideTracker()
        assertEquals(2 to null, RideSummary.of(START, t, 1.0, Sport.Ride, 2, 3).let { it.bikeId to it.kitId })
        assertEquals(null to 3, RideSummary.of(START, t, 1.0, Sport.Walk, 2, 3).let { it.bikeId to it.kitId })
    }

    // The journal

    @Test fun theJournalIsThereUntilItIsCleared() {
        val j = journal()
        assertFalse(j.exists)
        j.begin(START, Sport.Ride, null, null, null)
        assertTrue(j.exists)
        assertNull(j.load())                                         // nothing to recover yet
        j.clear()
        assertFalse(j.exists)
        assertNull(j.load())
    }

    @Test fun aRecordingComesBackAfterACrash() {
        val file = folder.root.resolve("crash.jsonl")
        val j = RideJournal(file)
        val p = track(4, ele = { 12.5 })
        val id = UUID.randomUUID()
        j.begin(START, Sport.Run, null, 3, id)
        p.take(2).forEach(j::append)
        j.newSegment()
        p.drop(2).forEach(j::append)
        file.appendText("{\"p\":{\"lat\":51.")                      // the app stopped in the middle of a line
        val r = j.load()!!
        assertEquals(listOf(p.take(2), p.drop(2)), r.segments)
        assertEquals(listOf(START, Sport.Run, 3, null, id), listOf(r.start, r.sport, r.kitId, r.bikeId, r.id))
        assertEquals(3, r.summary.kitId)
        assertEquals(3.0, r.summary.elapsedS, 0.0)
    }

    @Test fun onePointIsNothingToRecover() {
        val j = journal()
        j.begin(START, Sport.Walk, null, null, null)
        j.append(track(1)[0])
        assertNull(j.load())
    }

    @Test fun aTimedSessionKeepsItsTime() {
        val j = journal()
        j.begin(START, Sport.Yoga, null, null, null)
        j.note(START + 30_000, 30.0)
        assertNull(j.load())                                         // under a minute: the server refuses it
        j.note(START + 1_800_000, 1750.0)
        val r = j.load()!!
        assertEquals(1750.0, r.activeS!!, 0.0)
        assertEquals(1750.0 to 1750.0, r.summary.let { it.movingS to it.elapsedS })
    }

    // Heights

    @Test fun theChipSaysHowFarTheSeaIsBelow() {
        val gga = "\$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47"
        assertEquals(46.9, SeaLevel.separation(gga)!!, 0.0)
        assertEquals(46.9, SeaLevel.separation(gga.replace("GPGGA", "GNGGA") + "\r\n")!!, 0.0)
        assertNull(SeaLevel.separation("\$GPGGA,123519,,,,,0,00,,,M,,M,,*47"))
        assertNull(SeaLevel.separation("\$GPRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W*6A"))
        val heights = SeaLevel()
        assertNull(heights.height(592.3, 0))
        heights.heard(gga)
        assertEquals(545.4, heights.height(592.3, 1000)!!, 1e-9)
        heights.heard(gga.replace("46.9", "20.0"))                    // a second value would look like a climb
        assertEquals(545.4, heights.height(592.3, 2000)!!, 1e-9)
    }

    @Test fun withNoWordFromTheChipTheHeightsStayAsTheyAre() {
        val heights = SeaLevel()
        assertNull(heights.height(100.0, 5_000))
        assertNull(heights.height(100.0, 19_999))
        assertEquals(100.0, heights.height(100.0, 20_000)!!, 0.0)
        heights.heard("\$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47")
        assertEquals(100.0, heights.height(100.0, 21_000)!!, 0.0)
    }

    // Bikes and kit

    @Test fun aSportStartsOnItsOwnBike() {
        val bikes = listOf(Bike(1, "Roadie", isDefault = true), Bike(2, "Zappy", defaultFor = listOf("Commute", "EBikeRide")), Bike(3, "Turbo", defaultFor = listOf("VirtualRide")))
        fun pick(chosen: Int?, sport: Sport) = Bike.pick(chosen, bikes, sport)
        assertEquals(listOf<Int?>(2, 3, 1), listOf(Sport.EBike, Sport.IndoorRide, Sport.Ride).map { pick(null, it) })
        assertEquals(1, pick(1, Sport.EBike))                        // what was chosen comes first
        assertEquals(1, pick(9, Sport.Ride))                         // the server doesn't have it any more
        assertNull(Bike.pick(null, listOf(Bike(3, "Spare")), Sport.Ride))
    }

    @Test fun aSportStartsWithItsOwnKit() {
        val kit = listOf(Kit(1, "Road shoes", defaultFor = listOf("Run", "VirtualRun", "Walk")), Kit(2, "Boots", defaultFor = listOf("Commute", "Hike")), Kit(3, "Wetsuit"))
        assertEquals(listOf<Int?>(1, 1, 2, null), listOf(Sport.Run, Sport.Treadmill, Sport.Hike, Sport.OpenWaterSwim).map { Kit.pick(null, kit, it) })
        assertEquals(3, Kit.pick(3, kit, Sport.OpenWaterSwim))
        assertEquals(1, Kit.pick(9, kit, Sport.Run))
        assertTrue(Kit.hasPicker(Sport.Run, kit) && !Kit.hasPicker(Sport.Ride, kit) && !Kit.hasPicker(Sport.IndoorRide, kit) && !Kit.hasPicker(Sport.Yoga, kit))
        assertTrue(Kit.hasPicker(Sport.Yoga, listOf(Kit(4, "Mat", defaultFor = listOf("Yoga")))) && !Kit.hasPicker(Sport.Run, emptyList()))
        assertEquals("Swim" to "VirtualRun", Sport.OpenWaterSwim.gearKey to Sport.Treadmill.gearKey)
    }

    @Test fun pingHasTheBikesAndTheKit() {
        fun read(text: String) = ApiClient.reply(text.encodeToByteArray(), 200, PingInfo.serializer())
        val ping = read("""{"ok":true,"bikes":[{"id":2,"name":"Zappy","is_default":false,"default_for":["EBikeRide"]}],"kit":[{"id":1,"name":"Road shoes","kind":"shoes","default_for":["Run"]}]}""")
        assertEquals(listOf("EBikeRide"), ping.bikes!![0].defaultFor)
        assertEquals(Kit(1, "Road shoes", "shoes", listOf("Run")), ping.kit!![0])
        assertNull(read("""{"ok":true}""").kit)
    }

    @Test fun ratesBySport() {
        assertEquals("5:32 /km", Units("metric").rate(1000.0 / 332, Sport.Run))
        assertEquals("18.0 km/h", Units("metric").rate(5.0, Sport.Ride))
        assertEquals("Avg pace" to "Speed", Units.rateCaption(Sport.Walk, average = true) to Units.rateCaption(Sport.EBike))
    }
}
