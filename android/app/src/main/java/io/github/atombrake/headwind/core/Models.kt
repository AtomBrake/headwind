package io.github.atombrake.headwind.core

import kotlinx.serialization.Serializable

// The replies of the phone API (routes/api_v1.py). Keys arrive snake_case and camelCase both; ApiClient turns them all to camelCase first,
// as the iPhone app's decoder does (ios/Shared/APIClient.swift), so these names match the Swift ones in ios/Headwind/Core/Models.swift.

/** GET /api/v1/ping. */
@Serializable
data class PingInfo(
    val ok: Boolean? = null,
    val api: Int? = null,
    val rider: String? = null,
    val units: String? = null,
    val calorieAdjustPct: Double? = null,
    val serverTime: String? = null,
    /** The rider's bikes that aren't archived, for the bike picker. */
    val bikes: List<Bike>? = null,
    /** The https address the server is reached on from outside (Settings → Outside address), or null when none is set. */
    val serverUrl: String? = null,
    /** What's turned off in the server's Settings → Features, e.g. ["nutrition"]; null from an older server, which has everything on. */
    val featuresOff: List<String>? = null,
) {
    /** Whether a switch in the server's Settings → Features is on. The server lists a part of an upper switch that's off as off itself. */
    fun isOn(feature: Feature): Boolean = feature.key !in featuresOff.orEmpty()

    /** GET /api/v1/weight is there (api 5) and Weight isn't switched off. */
    val hasWeightTrend: Boolean get() = (api ?: 0) >= 5 && isOn(Feature.Weight)
}

enum class Feature(val key: String) {
    Health("health"), Nutrition("nutrition"), Steps("steps"), Weight("weight"), Recovery("recovery"), Gear("gear"),
    Segments("segments"), Goals("goals"), Challenges("challenges"), Friends("friends"), Live("live"),
}

@Serializable
data class Bike(
    val id: Int,
    val name: String,
    val kind: String? = null,
    val isDefault: Boolean? = null,
)

/** GET /api/v1/activities: a page of every activity, newest first. */
@Serializable
data class ActivityPage(
    val total: Int,
    val offset: Int,
    val items: List<ActivityItem>,
)

@Serializable
data class ActivityItem(
    val id: String,
    val name: String? = null,
    val sport: String? = null,
    val label: String? = null,
    val group: String? = null,
    val date: String,
    val distanceM: Double? = null,
    val movingS: Double? = null,
    val elevM: Double? = null,
    val avgSpeedMps: Double? = null,
    val avgHr: Double? = null,
    val calories: Double? = null,
    val city: String? = null,
    /** Whose it is: your athlete's name, or the friend's as they're shown here. */
    val rider: String? = null,
    val own: Boolean? = null,
) {
    val title: String get() = name?.takeIf { it.isNotEmpty() } ?: label ?: sport ?: "Activity"
    val isOwn: Boolean get() = own ?: true
}

/** GET /api/v1/friends: the friends synced to here, for the Activities list's Whose picker. */
@Serializable
data class FriendList(val friends: List<Friend>) {
    @Serializable
    data class Friend(val riderId: Int, val name: String, val lastSynced: String? = null)
}

object ActivityPath {
    /** Every activity, a page at a time. */
    const val LIST = "activities"

    /** One activity; the paths under it add "/photos", "/bike" and so on. */
    fun of(id: String) = "activities/$id"
}
