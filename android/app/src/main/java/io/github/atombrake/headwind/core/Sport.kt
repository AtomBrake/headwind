package io.github.atombrake.headwind.core

/** The sports the apps record, keyed by the server's sport names (ios/Shared/Sport.swift). */
enum class Sport(val raw: String, val title: String) {
    Ride("Ride", "Ride"),
    EBike("EBikeRide", "E-bike ride"),
    Run("Run", "Run"),
    Walk("Walk", "Walk"),
    Hike("Hike", "Hike"),
    IndoorRide("VirtualRide", "Indoor ride"),
    Treadmill("VirtualRun", "Treadmill run"),
    PoolSwim("Swim", "Pool swim"),
    OpenWaterSwim("OpenWaterSwim", "Open water swim"),
    Strength("Strength", "Strength"),
    Hiit("HIIT", "HIIT"),
    Yoga("Yoga", "Yoga");

    val isRide: Boolean get() = this == Ride || this == EBike || this == IndoorRide
    val isSwim: Boolean get() = this == PoolSwim || this == OpenWaterSwim
    val isOnFoot: Boolean get() = this in setOf(Run, Walk, Hike, Treadmill)
    val usesGps: Boolean get() = this in setOf(Ride, EBike, Run, Walk, Hike, OpenWaterSwim)
    val hasDistance: Boolean get() = this !in setOf(Strength, Hiit, Yoga)

    companion object {
        fun of(raw: String?): Sport? = entries.firstOrNull { it.raw == raw }
    }
}

/**
 * The kind of icon for any sport the server sends (an activity from Garmin, Strava or Apple Health: a paddle, a ski day), the way
 * services/sports.py icon() reads them, and ActivitySport in ios/Shared/Sport.swift. The app maps each kind to a picture.
 */
enum class SportIcon { Ride, EBike, IndoorRide, Run, Treadmill, Walk, Hike, Swim, OpenWater, Surf, Paddle, Ski, Skate, Golf, Climb, Yoga, Strength, Hiit, Other }

object ActivitySport {
    fun icon(sport: String?): SportIcon {
        when (Sport.of(sport)) {
            Sport.Ride -> return SportIcon.Ride
            Sport.EBike -> return SportIcon.EBike
            Sport.Run -> return SportIcon.Run
            Sport.Walk -> return SportIcon.Walk
            Sport.Hike -> return SportIcon.Hike
            Sport.IndoorRide -> return SportIcon.IndoorRide
            Sport.Treadmill -> return SportIcon.Treadmill
            Sport.PoolSwim -> return SportIcon.Swim
            Sport.OpenWaterSwim -> return SportIcon.OpenWater
            Sport.Strength -> return SportIcon.Strength
            Sport.Hiit -> return SportIcon.Hiit
            Sport.Yoga -> return SportIcon.Yoga
            null -> {}
        }
        val s = sport.orEmpty().lowercase()
        return when {
            s.isEmpty() || "ride" in s || "cycl" in s -> if ("virtual" in s || "indoor" in s) SportIcon.IndoorRide else SportIcon.Ride
            "run" in s -> SportIcon.Run
            "swim" in s -> SportIcon.Swim
            "surf" in s -> SportIcon.Surf
            listOf("paddl", "kayak", "canoe", "row", "water").any { it in s } -> SportIcon.Paddle
            "ski" in s -> SportIcon.Ski
            "skat" in s -> SportIcon.Skate
            "golf" in s -> SportIcon.Golf
            "climb" in s -> SportIcon.Climb
            "walk" in s || "hike" in s || "snowshoe" in s -> SportIcon.Walk
            "yoga" in s -> SportIcon.Yoga
            "strength" in s || "weight" in s -> SportIcon.Strength
            "hiit" in s -> SportIcon.Hiit
            else -> SportIcon.Other
        }
    }

    /** services/sports.stat_group: "ride", "foot", "swim", or the sport itself. */
    fun group(sport: String?): String {
        val s = sport.orEmpty().lowercase()
        if (s.isEmpty() || "ride" in s || "cycl" in s) return "ride"
        val squashed = s.filter { it.isLetter() }
        if (squashed in setOf("walk", "run", "hike", "trailrun", "virtualrun")) return "foot"
        if ("swim" in squashed) return "swim"
        return sport.orEmpty()
    }
}
