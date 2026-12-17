package io.github.atombrake.headwind.core

import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Test
import java.util.Locale

/** The same output as UnitsTests in ios/HeadwindTests/HeadwindTests.swift. */
class UnitsTest {
    @Before fun britishNumbers() = Locale.setDefault(Locale.UK)

    @Test fun distanceFollowsTheServerSetting() {
        assertEquals("42.2 km", Units("metric").distance(42_195.0))
        assertEquals("100 mi", Units("imperial").distance(160_934.4))
        assertEquals("328 ft", Units("imperial").elevation(100.0))
        assertEquals("1,500 m", Units("metric").distance(1500.0, Sport.PoolSwim))
        assertEquals("1.5 km", Units("metric").distance(1500.0, Sport.Run))
    }

    @Test fun durationsAndPace() {
        assertEquals("1h 30m", Units.duration(5400.0))
        assertEquals("45m", Units.duration(2700.0))
        assertEquals("40s", Units.duration(40.0))
        assertEquals("1:03:27", Units.clock(3807.0))
        assertEquals("5:00 /km", Units("metric").pace(1000.0 / 300))
        assertEquals("– /km", Units("metric").pace(0.0))
    }

    @Test fun sportGroupsAndIcons() {
        assertEquals("ride", ActivitySport.group("MountainBikeRide"))
        assertEquals("foot", ActivitySport.group("TrailRun"))
        assertEquals("swim", ActivitySport.group("OpenWaterSwim"))
        assertEquals("Kayaking", ActivitySport.group("Kayaking"))
        assertEquals(SportIcon.IndoorRide, ActivitySport.icon("VirtualRide"))
        assertEquals(SportIcon.Paddle, ActivitySport.icon("StandUpPaddling"))
        assertEquals(SportIcon.Ski, ActivitySport.icon("AlpineSki"))
        assertEquals(SportIcon.Other, ActivitySport.icon("Crossfit"))
    }

    @Test fun shortDatesFallBackWhenAndroidIsAbsent() {
        // On the JVM Android's DateFormat answers null, so the British order is used.
        assertEquals("20 Oct 26", ActivityDates.short("2026-10-20T08:30:00", Locale.UK))
        assertEquals("2026-1x-xx", ActivityDates.short("2026-1x-xxT08:30:00"))
    }
}
