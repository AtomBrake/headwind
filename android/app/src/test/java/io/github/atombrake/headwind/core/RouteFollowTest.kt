package io.github.atombrake.headwind.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.util.UUID
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max

/** The same cases as ios/HeadwindTests/RouteFollowTests.swift. */
class RouteFollowTest {
    @get:Rule val folder = TemporaryFolder()

    private fun at(north: Double, east: Double) = 51.5 + north / 111_320.0 to -0.1 + east / (111_320.0 * cos(51.5 * PI / 180))
    private fun RouteFollower.go(north: Double, east: Double) = at(north, east).let { (lat, lon) -> update(lat, lon) }

    /** A point each 100 m through these places (metres north and east), with [climb] metres climbed until there. */
    private fun line(vararg corners: Pair<Int, Int>, climb: ((Double) -> Double)? = null): List<List<Double>> {
        fun point(n: Double, e: Double, along: Double) = at(n, e).toList() + along + listOfNotNull(climb?.invoke(along))
        var along = 0.0
        return buildList {
            corners.toList().zipWithNext { a, b ->
                val d = hypot((b.first - a.first).toDouble(), (b.second - a.second).toDouble())
                val n = max(1, (d / 100).toInt())
                repeat(n) { k ->
                    val t = k.toDouble() / n
                    add(point(a.first + (b.first - a.first) * t, a.second + (b.second - a.second) * t, along + d * t))
                }
                along += d
            }
            add(point(corners.last().first.toDouble(), corners.last().second.toDouble(), along))
        }
    }

    private fun route(line: List<List<Double>>, pace: RoutePace? = null, turns: List<RouteTurn>? = null) = FollowRoute(1, "Test", "Ride", line.last()[2], line = line, pace = pace, turns = turns)

    private fun read(text: String) = ApiClient.reply(text.encodeToByteArray(), 200, FollowRoute.serializer())

    @Test fun anOutAndBackDoesNotJump() {
        val f = RouteFollower(route(line(0 to 0, 3000 to 0, 0 to 0)))
        for (north in 0..3000 step 100) {
            assertTrue(f.go(north.toDouble(), 5.0))
            assertEquals(north.toDouble(), f.done!!, 15.0)
        }
        for (north in 2900 downTo 1000 step 100) {
            f.go(north.toDouble(), -5.0)
            assertEquals(6000.0 - north, f.done!!, 15.0)
        }
        assertEquals(1000.0, f.left!!, 15.0)
    }

    @Test fun offTheLineTheProgressStays() {
        val f = RouteFollower(route(line(0 to 0, 3000 to 0)))
        f.go(1000.0, 0.0)
        assertFalse(f.go(1100.0, 200.0))
        assertEquals(1000.0, f.done!!, 1.0)
        assertEquals(200.0, f.offBy!!, 5.0)
    }

    /** A loop that ends 60 m east of its start. */
    private val loop get() = line(0 to 0, 2000 to 0, 2000 to 2000, 0 to 2000, 0 to 60)

    @Test fun aLoopReachedNearItsEndFirstIsFollowedFromItsStart() {
        val f = RouteFollower(route(loop))
        assertFalse(f.go(-20.0, 130.0))                                 // near the end of the loop only
        assertNull(f.done)
        assertEquals(131.5, f.offBy!!, 2.0)                             // metres to the start
        var before = 0.0
        for (p in loop) {
            assertTrue(f.update(p[0], p[1]))
            assertTrue(f.done!! >= before - 60)
            before = f.done!!
        }
        assertEquals(0.0, f.left!!, 1.0)
        for (east in listOf(60.0, 20.0, 0.0)) f.go(200.0, east)         // the way home, over the start
        assertEquals(0.0, f.left!!, 1.0)
    }

    @Test fun nearTheStartOfALoopAStrayFixDoesNotJumpToItsEnd() {
        val f = RouteFollower(route(loop))
        f.go(0.0, 0.0)
        f.go(40.0, 0.0)
        f.go(20.0, 90.0)                                                // on the end of the loop only
        assertEquals(40.0, f.done!!, 2.0)
        assertTrue(f.go(200.0, 0.0))
        assertEquals(200.0, f.done!!, 2.0)
    }

    @Test fun aWrongJumpAheadIsPutRight() {
        // North 3 km, 200 m east, back south 2 km, and away; 10 m up each km
        val f = RouteFollower(route(line(0 to 0, 3000 to 0, 3000 to 200, 1000 to 200, 1000 to 3000) { it / 100 }))
        for (north in 0..1000 step 100) f.go(north.toDouble(), 0.0)
        f.go(1000.0, 200.0)
        assertTrue(f.done!! > 5000)                                     // taken for a short cut
        for (north in 1100..2500 step 100) {
            assertTrue(f.go(north.toDouble(), 0.0))
            assertEquals(north.toDouble(), f.done!!, 15.0)
        }
        assertEquals(25.0, f.climbedSoFar, 1.0)                         // without the climb of the part in between
    }

    @Test fun beforeTheRouteItSaysHowFarAwayItIs() {
        val f = RouteFollower(route(line(0 to 0, 3000 to 0)))
        f.go(-800.0, 0.0)
        assertNull(f.done)
        assertEquals(800.0, f.offBy!!, 5.0)
    }

    @Test fun theFinishAllowsForTheClimbThatIsLeft() {
        // 10 km: flat for 5, then 100 m up. A metre climbed counts as 10 on the flat.
        val hill = line(0 to 0, 10_000 to 0) { max(0.0, (it - 5000) / 50) }
        val f = RouteFollower(route(hill, RoutePace(0.2, 2.0)))
        f.go(4000.0, 0.0)
        assertEquals(1400.0, f.secondsLeft(2000.0 to 400.0)!!, 5.0)
        assertEquals(1400.0, f.secondsLeft(null)!!, 5.0)
        for (along in 4100..7500 step 100) f.go(along.toDouble(), 0.0)
        assertEquals(50.0, f.climbedSoFar, 1.0)
        assertEquals(750.0, f.secondsLeft(7500.0 to 2000.0)!!, 5.0)
        assertNull(RouteFollower(route(hill)).apply { go(4000.0, 0.0) }.secondsLeft(null))
    }

    private fun MovingSoFar.add(north: Double, second: Int) = at(north, 0.0).let { (lat, lon) -> add(lat, lon, START + second * 1000L) }

    @Test fun theMovingSoFarLeavesOutStopsAndGpsThatWanders() {
        val ride = MovingSoFar()
        for (i in 0..30) ride.add(i * 50.0, i * 10)
        for (i in 31..60) ride.add(1500.0, i * 10)                     // a café
        assertEquals(300.0, ride.moving!!.second, 1.0)
        assertEquals(1500.0, ride.moving!!.first, 10.0)
        assertNull(MovingSoFar().apply { add(0.0, 0); add(22.0, 30) }.moving)      // under a minute
        assertNull(MovingSoFar().apply { for (i in 0..599) add(if (i % 2 == 0) 0.0 else 3.0, i) }.moving)
        val each = MovingSoFar().apply { for (i in 0..300) add(i * 5.0, i) }.moving!!
        assertEquals(300.0, each.second, 1.0)
        assertEquals(1500.0, each.first, 10.0)
    }

    @Test fun theAlarmWaitsSomeSecondsThenSaysOffAndBack() {
        val alarm = OffRouteAlarm(30.0)
        fun at(s: Int, offBy: Double, joined: Boolean = true) = alarm.update(offBy, joined, s * 1000L)
        assertNull(at(0, 500.0, joined = false))
        assertEquals(listOf(null, null, null, null), listOf(at(0, 40.0), at(3, 45.0), at(4, 10.0), at(10, 60.0)))
        assertEquals(OffRouteAlarm.Event.Off, at(15, 70.0))
        assertNull(at(20, 90.0))                                       // one time
        assertEquals(OffRouteAlarm.Event.Back, at(25, 20.0))
    }

    private val turns = listOf(RouteTurn(1000.0, "left", "Turn left"), RouteTurn(1030.0, "right", "Turn right"), RouteTurn(2000.0, "around", "Turn around"))

    @Test fun aTurnHasOneAlertAtTheDistanceForTheSpeed() {
        val alarm = TurnAlarm()
        assertNull(alarm.update(turns, 800.0, 8.0))
        val event = alarm.update(turns, 925.0, 8.0)!!
        assertEquals(75.0 to "Turn left, then turn right", event.metres to event.words)
        assertNull(alarm.update(turns, 990.0, 8.0))
        assertNull(alarm.update(turns, 1010.0, 8.0))                   // the second was in the first alert
        assertNull(alarm.update(turns, 1960.0, 1.0))                   // on foot: only from 30 m
        assertEquals("Turn around", alarm.update(turns, 1975.0, 1.0)?.words)
        assertEquals("Turn left, then turn right", alarm.update(turns, 990.0, 1.0)?.words)   // back on an earlier part
        val fast = TurnAlarm()
        assertNull(fast.update(turns, 840.0, 25.0))                    // never farther than 150 m
        assertNotNull(fast.update(turns, 851.0, 25.0))
    }

    @Test fun nearDistancesAreInMetresOrYards() {
        val (metric, imperial) = Units("metric") to Units("imperial")
        assertEquals("80 m" to metric.distance(1500.0), metric.nearby(83.0) to metric.nearby(1500.0))
        assertEquals("90 yd" to imperial.distance(1609.344), imperial.nearby(83.0) to imperial.nearby(1609.344))
    }

    private fun store(prefs: MemoryPrefs = MemoryPrefs()) = RouteStore(folder.root.resolve("routes"), prefs)
    private fun RouteGuide.fix(second: Int, north: Double, east: Double) = at(north, east).let { (lat, lon) -> fix(RidePoint(START + second * 1000L, lat, lon)) }

    @Test fun theGuideFollowsTheChosenRouteAndLetsItGoAtTheEnd() {
        val prefs = MemoryPrefs()
        val store = store(prefs)
        val r = route(line(0 to 0, 3000 to 0)).copy(fetchedAt = START)
        store.choose(r)
        assertEquals(r, store(prefs).chosen)                            // after a restart, and without a signal
        val alarms = mutableListOf<OffRouteAlarm.Event>()
        val guide = RouteGuide(store, { e, _, _ -> alarms += e })
        val id = UUID.randomUUID()
        guide.begin(id, Sport.Ride)
        listOf(0, 100, 200, 300).forEachIndexed { i, north -> guide.fix(i * 20, north.toDouble(), 0.0) }
        assertEquals(300.0, guide.progress!!.done!!, 2.0)
        for (i in 4..8) guide.fix(i * 20, 300.0, 200.0)
        assertTrue(guide.progress!!.isOff)
        assertEquals(listOf(OffRouteAlarm.Event.Off), alarms)
        guide.end(id)
        assertTrue(guide.progress == null && store.chosen == null)
        assertEquals(r, store.stored(1))                                // still on the phone, to choose again
    }

    @Test fun theNextTurnShowsOnlyOnTheRouteAndTheSwitchStopsItsAlert() {
        for (on in listOf(true, false)) {
            val store = store()
            assertTrue(store.turnAlerts)
            store.switchTurnAlerts(on)
            store.choose(route(line(0 to 0, 1000 to 0, 1000 to -500), turns = listOf(RouteTurn(1000.0, "left", "Turn left"))))
            val told = mutableListOf<String>()
            val guide = RouteGuide(store, onTurn = { told += it.words })
            guide.begin(UUID.randomUUID(), Sport.Ride)
            guide.fix(0, 300.0, 200.0)
            assertNull(guide.progress!!.nextTurn)
            for (i in 0..60) guide.fix(i + 1, 500.0 + i * 8, 0.0)
            assertEquals(20.0, guide.progress!!.toTurn!!, 3.0)
            assertEquals(if (on) listOf("Turn left") else emptyList<String>(), told)
            guide.fix(65, 1000.0, -50.0)
            assertNull(guide.progress!!.nextTurn)
        }
    }

    @Test fun aTimedSessionFollowsNothingAndKeepsTheChoice() {
        val store = store()
        store.choose(route(line(0 to 0, 3000 to 0)))
        val guide = RouteGuide(store)
        val id = UUID.randomUUID()
        guide.begin(id, Sport.IndoorRide)
        assertNull(guide.progress)
        guide.end(id)
        assertNotNull(store.chosen)
    }

    @Test fun itReadsWhatTheServerSends() {
        val r = read("""{"id": 7, "name": "Hill loop", "sport": "Ride", "distance_m": 1000, "climb_m": 12, "created_at": "2026-12-01 10:00:00",
            "line": [[51.5, -0.1, 0, 0], [51.509, -0.1, 1000, 12]], "pace": {"flat_s_per_m": 0.1565, "climb_s_per_m": 5.538}, "predicted_s": 240, "turns": [{"at": 5, "lat": 1, "lng": 2, "way": "left", "text": "Turn left"}]}""")
        assertTrue(r.isUsable && r.turns!!.single().text == "Turn left")
        assertEquals(35.4, r.pace!!.climbCost, 0.1)
        assertEquals("1.0 km · 12 m up · about 4m", r.summary.figures(Units("metric"), r.predictedS))
        assertNull(read("""{"id":1,"name":"A","distance_m":5,"line":[[1,2,0],[1,3,5]]}""").turns)
    }
}
