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
    /** The rider's shoes and other kit, for the kit picker (api 8). */
    val kit: List<Kit>? = null,
    /** The https address the server is reached on from outside (Settings → Address and login), or null when none is set. */
    val serverUrl: String? = null,
    /** What's turned off in the server's Settings → Features, e.g. ["nutrition"]; null from an older server, which has everything on. */
    val featuresOff: List<String>? = null,
    /** Whether the server has an AI provider set up (api 22); null from an older server. */
    val ai: Boolean? = null,
) {
    /** POST /api/v1/activities/<id>/analysis' button (api 25): the AI coach is on, and the server has an AI provider to write with. */
    val canWriteAnalysis: Boolean get() = (api ?: 0) >= 25 && ai == true && isOn(Feature.Coach)

    /** Whether a switch in the server's Settings → Features is on. The server lists a part of an upper switch that's off as off itself. */
    fun isOn(feature: Feature): Boolean = feature.key !in featuresOff.orEmpty()

    /** GET /api/v1/weight is there (api 5) and Weight isn't switched off. */
    val hasWeightTrend: Boolean get() = (api ?: 0) >= 5 && isOn(Feature.Weight)

    /** Food can be logged and changed (api 19), and Nutrition isn't switched off. */
    val canLogFood: Boolean get() = (api ?: 0) >= 19 && isOn(Feature.Nutrition)

    /** The rest of the food diary (api 24): other days, Copy yd, saved meals, drinks, and a food's own figures and photo. */
    val hasWholeDiary: Boolean get() = (api ?: 0) >= 24 && isOn(Feature.Nutrition)

    /** A meal from photos or a description (api 22: what it logs, a retry can't log twice). Without an AI provider the screen says so. */
    val canEstimateMeal: Boolean get() = (api ?: 0) >= 22 && canLogFood

    /** GET /api/v1/segments/<id> is there (api 6), for the segment screen; a segment of an older server opens on the web. */
    val hasSegmentScreen: Boolean get() = (api ?: 0) >= 6 && isOn(Feature.Segments)

    /** GET /api/v1/segments/<id>/efforts/<effort> is there (api 40): an effort opens its own screen, and not its activity. */
    val hasEffortScreen: Boolean get() = (api ?: 0) >= 40 && isOn(Feature.Segments)

    /** GET /api/v1/segments is there (api 43), for the list of segments. */
    val hasSegmentList: Boolean get() = (api ?: 0) >= 43 && isOn(Feature.Segments)

    /** GET /api/v1/routes is there (api 7), for Follow a route. */
    val canFollowRoutes: Boolean get() = (api ?: 0) >= 7 && isOn(Feature.Routes)

    /** Share, on a route in the list. */
    val canShareRoutes: Boolean get() = (api ?: 0) >= 20 && isOn(Feature.Routes)

    /** GET /api/v1/activities/<id>/matched is there (api 8), for the Same route card. */
    val hasSameRoute: Boolean get() = (api ?: 0) >= 8

    /** GET /api/v1/gallery is there (api 31) and Gallery isn't switched off. */
    val hasGallery: Boolean get() = (api ?: 0) >= 31 && isOn(Feature.Gallery)

    /** GET /api/v1/training is there (api 29) and Training isn't switched off. */
    val hasTraining: Boolean get() = (api ?: 0) >= 29 && isOn(Feature.Training)

    /** POST /api/v1/activities/<id>/photos takes a video (api 33). */
    val canAddVideos: Boolean get() = (api ?: 0) >= 33

    /** An activity has photo_span and its photos have taken_ms (api 34), to offer those on the phone (PhotoSuggestions). */
    val canSuggestPhotos: Boolean get() = (api ?: 0) >= 34

    /** A friend's code can share your photos (api 23). */
    val hasFriendPhotos: Boolean get() = (api ?: 0) >= 23 && isOn(Feature.Friends)

    /** POST /api/v1/friends/tokens/<id>/code is there (api 23). */
    val canRenewFriendCode: Boolean get() = (api ?: 0) >= 23 && isOn(Feature.Friends)
}

enum class Feature(val key: String) {
    Health("health"), Nutrition("nutrition"), Steps("steps"), Weight("weight"), Recovery("recovery"), Gear("gear"),
    Segments("segments"), Goals("goals"), Challenges("challenges"), Friends("friends"), Live("live"),
    Coach("coach"), Routes("routes"), Gallery("gallery"), Training("training"),
}

@Serializable
data class Bike(
    val id: Int,
    val name: String,
    val kind: String? = null,
    val isDefault: Boolean? = null,
    /** The kinds of ride it is the default for ("EBikeRide", "VirtualRide", "Commute"). */
    val defaultFor: List<String>? = null,
) {
    companion object {
        /** The bike to record on: the one last chosen for the sport if the server still has it, else the server's for the sport (services/gear.pick_bike). */
        fun pick(chosen: Int?, bikes: List<Bike>, sport: Sport): Int? = chosen?.takeIf { id -> bikes.any { it.id == id } }
            ?: bikes.firstOrNull { sport.gearKey in it.defaultFor.orEmpty() }?.id ?: bikes.firstOrNull { it.isDefault == true }?.id
    }
}

/** Shoes, a wetsuit or other kit that isn't a bike (services/kit.py). */
@Serializable
data class Kit(
    val id: Int,
    val name: String,
    val kind: String? = null,
    /** The sports whose new activities the server gives it. */
    val defaultFor: List<String>? = null,
) {
    companion object {
        /** The one last chosen for the sport if the server still has it, else the server's for the sport. */
        fun pick(chosen: Int?, kit: List<Kit>, sport: Sport): Int? =
            chosen?.takeIf { id -> kit.any { it.id == id } } ?: kit.firstOrNull { sport.gearKey in it.defaultFor.orEmpty() }?.id

        /** Never for a ride, which has a bike; for strength and yoga only when there is kit for them. */
        fun hasPicker(sport: Sport, kit: List<Kit>): Boolean =
            !sport.isRide && kit.isNotEmpty() && (sport.hasDistance || kit.any { sport.gearKey in it.defaultFor.orEmpty() })
    }
}

/** GET /api/v1/activities: a page of every activity, newest first. */
@Serializable
data class ActivityPage(
    val total: Int,
    val offset: Int,
    val items: List<ActivityItem>,
    /** What ?gear= and ?with= can be: on the first page only, empty when there's nothing to offer, null from an older server. */
    val gearChoices: List<ListChoiceGroup>? = null,
    val withChoices: List<ListChoice>? = null,
    /** What ?world= can be: the Zwift worlds of these activities (api 35). */
    val worldChoices: List<ListChoice>? = null,
)

/** One choice of the Activities list's Gear or Done with menu: the value goes back as it is, "bike-3", "kit-none", "any" or a rider id. */
@Serializable
data class ListChoice(val value: String, val label: String)

/** The Gear menu's choices under one heading (Bikes, Shoes and other gear); the first group has none. */
@Serializable
data class ListChoiceGroup(val group: String, val choices: List<ListChoice>)

/** A choice still in the list, else "" for no filter (a bike deleted on the web since). */
fun List<ListChoice>.keeping(value: String): String = if (any { it.value == value }) value else ""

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
    /** Who it was done with, by name (api 10): empty when done alone, null from an older server. */
    val with: List<String>? = null,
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

@Serializable
data class Today(
    val date: String,
    val goals: NutritionGoals? = null,
    val eaten: Macros? = null,
    val remaining: Remaining? = null,
    val waterMl: Double? = null,
    val waterGoalMl: Double? = null,
    val burned: Double? = null,
    val burnSource: String? = null,
    val steps: Steps? = null,
    val weight: WeightSnapshot? = null,
    val entries: List<FoodEntry>? = null,
    /** The meals of the day, in the server's order (api 19). */
    val meals: List<Meal>? = null,
    val lastWater: WaterEntry? = null,
    /** Drink's presets, and the calories of a unit of alcohol (api 24). */
    val drinks: List<Drink>? = null,
    val kcalPerUnit: Double? = null,
    /** Foods logged most and latest, whatever the meal, and the Go-Tos: what the add screen has to show before it has loaded its own lists. */
    val recent: List<Food>? = null,
    val favourites: List<Food>? = null,
    val workouts: List<Workout>? = null,
    val activityGoals: List<ActivityGoal>? = null,
    val challenges: List<ChallengeStanding>? = null,
) {
    @Serializable data class NutritionGoals(
        val cal: Double? = null, val protein: Double? = null, val carbs: Double? = null,
        val fat: Double? = null, val fibre: Double? = null, val water: Double? = null,
        val satFat: Double? = null, val salt: Double? = null,
    )
    @Serializable data class Macros(
        val calories: Double? = null, val protein: Double? = null, val carbs: Double? = null,
        val fat: Double? = null, val fibre: Double? = null, val satFat: Double? = null, val salt: Double? = null,
    )
    @Serializable data class Remaining(val calories: Double? = null, val protein: Double? = null)
    @Serializable data class Steps(val today: Double? = null, val goal: Double? = null)
    @Serializable data class WeightSnapshot(val raw: Double? = null, val trend: Double? = null, val unit: String? = null, val bodyFat: Double? = null)
    @Serializable data class Meal(val key: String, val label: String)
    @Serializable data class Drink(val name: String, val ml: Double, val abv: Double)
    @Serializable data class WaterEntry(val id: Int, val ml: Double)
    @Serializable data class Workout(
        val id: String, val sport: String? = null, val name: String? = null, val label: String? = null,
        val group: String? = null, val distance: Double? = null, val movingTime: Double? = null,
        val calories: Double? = null, val steps: Double? = null,
    )
    @Serializable data class ActivityGoal(
        val id: Int, val title: String, val icon: String? = null, val pct: Double? = null,
        val status: String? = null, val doneText: String? = null, val toGoText: String? = null,
        val daysLeft: Int? = null, val period: String? = null, val streak: Int? = null, val rolling: Boolean? = null,
    ) {
        val reached: Boolean get() = status == "done"

        /** "Reached · 3 weeks in a row", or "12.4 mi to go · 3 days left". The past 7 or 28 days move on each day: "Currently met". */
        val caption: String get() {
            if (reached) {
                val row = (streak ?: 0) + 1
                val met = if (rolling == true) "Currently met" else "Reached"
                return if (row > 1) "$met · $row ${period ?: "period"}s in a row" else met
            }
            val left = daysLeft?.takeIf { rolling != true }?.let { if (it == 1) "last day" else "$it days left" }      // the past 7 or 28 days have no end
            return listOfNotNull(toGoText?.let { "$it to go" }, left).joinToString(" · ")
        }
    }
    @Serializable data class ChallengeStanding(
        val id: Int, val name: String, val icon: String? = null, val invitation: Boolean? = null,
        val creator: String? = null, val daysLeft: Int? = null, val place: Int? = null, val of: Int? = null,
        val text: String? = null, val leader: String? = null, val leaderText: String? = null, val leaderIsMe: Boolean? = null,
        /** Who leads in the server's words, a tie too: "You are tied with Sam for first place · 18 pts" (api 30). */
        val leadLine: String? = null,
    ) {
        /** "2nd of 3 · 45.2 mi", or "Invitation from Sam"; null when you are not on its board. */
        val standing: String? get() {
            if (invitation == true) return creator?.let { "Invitation from $it" } ?: "Invitation"
            val rank = place?.let { if ((of ?: 0) > 1) "${Units.ordinal(it)} of $of" else Units.ordinal(it) } ?: return null
            return listOfNotNull(rank, text).joinToString(" · ")
        }

        /** "You lead", "Sam leads · 60.1 mi", or null when no person has a total yet. */
        val leaderLine: String? get() = when {
            invitation == true -> null
            leadLine != null -> leadLine
            leader == null -> null
            leaderIsMe == true -> "You lead"
            else -> listOfNotNull("$leader leads", leaderText).joinToString(" · ")
        }
    }
}

@Serializable
data class WeightHistory(
    val raw: List<WeighIn> = emptyList(),
    val trend: List<TrendDay> = emptyList(),
    val unit: String? = null,
    val dietStartDate: String? = null,
    val periodStart: String? = null,
    val periodEnd: String? = null,
    val summary: Summary? = null,
    val milestones: List<Milestone>? = null,
    val goalWeightKg: Double? = null,
) {
    @Serializable data class WeighIn(val date: String, val kg: Double, val trendKg: Double? = null, val changeKg: Double? = null,
        val source: String? = null, val scale: Boolean? = null) {
        /** Where the weigh-in came from, in the words of the Weight page on the web. */
        val from: String get() = when (source ?: "manual") {
            "manual" -> "Entered by hand"
            "settings" -> "Entered in Settings"
            "backfill" -> "Backfill"
            "homeassistant" -> "Scale (Home Assistant)"
            "garmin" -> if (scale == true) "Scale (Garmin)" else "Entered in Garmin"
            "apple_health" -> "Apple Health"
            else -> source.orEmpty()
        }
    }
    @Serializable data class TrendDay(val date: String, val kg: Double)
    @Serializable data class Summary(
        val changeKg: Double, val periodDays: Int, val weeklyRateKg: Double,
        val changeSinceDietStartKg: Double? = null, val dietWeeklyRateKg: Double? = null,
    )
    @Serializable data class Milestone(val kg: Double, val label: String)

    /** The trend on the last day of the period. */
    val latestTrendKg: Double? get() = trend.lastOrNull()?.kg

    /** How far the trend is above the goal weight ("9.1 lb"); "Reached" when it is at the goal or below. */
    val toGoal: String? get() {
        val goal = goalWeightKg ?: return null
        val now = latestTrendKg ?: return null
        return if (now > goal) Units.weightChange(now - goal, unit).removePrefix("+") else "Reached"
    }
}

@Serializable
data class Overview(
    val rider: String? = null,
    val recovery: Recovery? = null,
    val groups: List<SportGroup> = emptyList(),
    val weeklyAll: List<WeekAll> = emptyList(),
    val periods: Map<String, PeriodInfo>? = null,
) {
    @Serializable data class PeriodInfo(val label: String, val short: String, val dates: String) {
        /** "Past 7 days · 17–23 Nov", or only "November 2026" when the two are the same. */
        val caption: String get() = if (label == dates) label else "$label · $dates"
    }
    @Serializable data class Recovery(
        val date: String? = null, val restingHR: Double? = null, val hrv: Double? = null,
        val sleepHours: Double? = null, val sleepScore: Double? = null, val bodyBattery: Double? = null,
        val steps: Double? = null, val hrvKind: String? = null, val source: String? = null,
        /**
         * Headwind's own figure for the morning, 0 to 100, against the athlete's last 30 days (services/readiness.py). null if it does not have
         * sufficient days, or from an older server.
         */
        val readiness: Double? = null,
        /** "Low", "Below usual", "Usual" or "High" (api 27). */
        val readinessWord: String? = null,
        /** What moved it, the most first. */
        val readinessReasons: List<String>? = null,
        /** The vitals of the night. */
        val vitals: List<Vital>? = null,
    ) {
        /** The readiness to show. Body Battery is a different figure from Garmin, and has priority, as on the web. */
        val shownReadiness: Double? get() = readiness.takeIf { (bodyBattery ?: 0.0) <= 0 }
    }
    @Serializable data class Vital(
        val key: String, val label: String,
        /** The value with its unit, as the server writes it: "14.2 breaths/min", "+0.3 °C". */
        val text: String,
        /** "high" or "low" when it is out of the athlete's usual range. */
        val unusual: String? = null,
    )
    @Serializable data class SportGroup(
        val key: String, val label: String, val style: String? = null, val hasDistance: Boolean? = null,
        val totals: Map<String, GroupTotals> = emptyMap(),
    )
    @Serializable data class GroupTotals(
        val count: Int = 0, val distanceM: Double = 0.0, val movingS: Double = 0.0,
        val elevM: Double = 0.0, val calories: Double = 0.0,
    )
    @Serializable data class WeekAll(val label: String, val current: Boolean, val by: Map<String, GroupWeek> = emptyMap())
    @Serializable data class GroupWeek(val distanceM: Double = 0.0, val movingS: Double = 0.0, val elevM: Double = 0.0, val calories: Double = 0.0)
}

/** The averages of what the Watch measures about the steps of a run. */
@Serializable
data class RunningForm(val strideM: Double? = null, val contactMs: Double? = null, val oscillationCm: Double? = null)

@Serializable
data class ActivityDetail(
    val id: String,
    val own: Boolean? = null,
    /** Your own, with a GPS track outdoors: its line can go on a link anyone can open (api 20, ShareTrackScreen); null from an older server. */
    val canShare: Boolean? = null,
    val rider: String? = null,
    val synced: String? = null,
    val name: String? = null,
    val sport: String? = null,
    val label: String? = null,
    val date: String? = null,
    val city: String? = null,
    val commute: Boolean? = null,
    val distanceM: Double? = null,
    val movingS: Double? = null,
    val elapsedS: Double? = null,
    val elevM: Double? = null,
    val avgSpeedMps: Double? = null,
    val maxSpeedMps: Double? = null,
    val avgHr: Double? = null,
    val maxHr: Double? = null,
    val avgWatts: Double? = null,
    val maxWatts: Double? = null,
    val cadence: Double? = null,
    val calories: Double? = null,
    val steps: Double? = null,
    /** How a run went, from the Watch (api 39); null without it, and from an older server. */
    val runningForm: RunningForm? = null,
    val weather: Weather? = null,
    val description: String? = null,
    val notes: String? = null,
    /** The AI coach's analysis, as plain text with blank lines between its paragraphs; null when Headwind has not analysed it. */
    val kudos: String? = null,
    /** The coach writes the analysis of this new activity now (api 25), thus there is nothing to press yet. */
    val analysing: Boolean? = null,
    /** It has a recording to cut the start or the end off (CropScreen, api 25); null from an older server, which has no such endpoint. */
    val canCrop: Boolean? = null,
    val track: List<List<Double>>? = null,
    /** Where each point of the track is in the recording, as [Point.i] (api 42); null from an older server. */
    val trackI: List<Double>? = null,
    val zwiftWorld: ZwiftWorld? = null,
    /** The route of Zwift it was on (api 35); null when the server can't tell. */
    val zwiftRoute: ZwiftRoute? = null,
    val series: Series? = null,
    val photos: List<Photo>? = null,
    /** When a photo on the phone was taken during it (api 34); null for a friend's, one with no length, and from an older server. */
    val photoSpan: PhotoSpan? = null,
    val segments: List<SegmentEffort>? = null,
    val segmentRate: String? = null,
    /** What was checked on your own activity that wants an answer or can be undone (api 9): empty for a friend's, null from an older server. */
    val findings: List<Finding>? = null,
    /** Its history, newest first (api 17): what the checks changed and what you answered; null from an older server. */
    val changes: List<ActivityChange>? = null,
    /** Who it was done with, longest together first (api 10), found from the tracks on the server. Null from an older server. */
    val with: List<DoneWith>? = null,
    /** The colour of its athlete's line (api 11, PersonColour): "accent" for the owner's; null from an older server. */
    val trackColour: String? = null,
) {
    /** The analysis to show, as on the web: only on your own activity, with the AI coach on in Settings, and when there is a text. */
    fun analysis(coachOn: Boolean): String? = kudos?.trim()?.takeIf { coachOn && own != false && it.isNotEmpty() }

    /** Where on the map a place in the recording is, as [lat, lng]; null with no track, and from an older server. */
    fun spot(place: Double): List<Double>? =
        if (track == null || trackI?.size != track.size) null else ChartPlace.nearest(trackI, place)?.let(track::get)

    /** Another athlete's activity done together with this one: text is "Together for 1 h 10 of 2 h 05" when only part of it was; colour and
     * track (api 11) draw theirs over this one's on the map. */
    @Serializable data class DoneWith(
        val activityId: String, val riderId: Int? = null, val rider: String? = null, val own: Boolean? = null,
        val sharedS: Double? = null, val sharedM: Double? = null, val text: String? = null,
        val colour: String? = null, val track: List<List<Double>>? = null,
    )
    @Serializable data class Weather(val summary: String? = null, val tempC: Double? = null, val windKph: Double? = null, val rainMm: Double? = null)
    /** [d]: metres along, or the place in the recording if it has no distance. [i]: the place in the recording (api 42), null from an older server. */
    @Serializable data class Point(val d: Double, val v: Double, val i: Double? = null) {
        /** What the charts of one activity have in common: two points with the same place are the same moment. */
        val place: Double get() = i ?: d
    }
    @Serializable data class Series(val elevation: List<Point>? = null, val speed: List<Point>? = null, val heartrate: List<Point>? = null, val watts: List<Point>? = null)
    /** In milliseconds since 1970, with a few minutes on each side. */
    @Serializable data class PhotoSpan(val fromMs: Long, val toMs: Long)
    @Serializable data class Photo(
        val id: Int, val caption: String? = null, val url: String,
        /** For a video, a frame of it (api 33); null from an older server, and for one that it can't decode. */
        val thumbUrl: String? = null,
        val lat: Double? = null, val lng: Double? = null, val placedBy: String? = null,
        /** A video from a Strava export (api 21, for a request with videos=1); null from an older server, which sends the pictures only. */
        val video: Boolean? = null,
        /** On a friend's activity (api 23): fetched from their Headwind each time, to look at only. Null from an older server. */
        val friend: Boolean? = null,
        /** When it was taken, in milliseconds since 1970 (api 34); null when the server doesn't know. */
        val takenMs: Long? = null,
    ) {
        val isVideo get() = video == true
        val noun get() = if (isVideo) "video" else "photo"
    }
    @Serializable data class SegmentEffort(
        val id: Int, val segmentId: Int, val name: String, val distanceM: Double? = null,
        val elapsedS: Double, val avgSpeedMps: Double? = null, val pr: Boolean? = null,
        val approx: Boolean? = null, val lap: Int? = null, val trend: Trend? = null, val rivals: List<Rival>? = null,
    )
    @Serializable data class Trend(val dir: String, val deltaS: Double)
    @Serializable data class Rival(val name: String, val elapsedS: Double, val pr: Boolean? = null, val trend: Trend? = null)
    /** A route of Zwift, in the server's words: "Volcano Flat · 3 laps". */
    @Serializable data class ZwiftRoute(val text: String)

    @Serializable data class ZwiftWorld(val slug: String, val name: String, val bounds: List<List<Double>>, val url: String, val credit: String? = null)
}

/**
 * Something checked on an activity, with the answers it allows (api 9): GET /api/v1/activities/<id>'s findings, answered at
 * POST /api/v1/activities/<id>/findings/<kind>/<answer>. Every kind has the same title, text and answers, so the card shows one it doesn't
 * know; a kind it knows adds its own part: climb (services/elevation.finding, the climb checked against the map's) and uplift
 * (services/checks/uplift.finding, the climbs a lift or van may have done). show is where it is, to pick out on the map and the charts (api 17).
 * As Finding in ios/Headwind/Core/Models.swift.
 */
@Serializable
data class Finding(
    val kind: String,
    /** A question waiting for an answer; false once answered in a way that can be undone. */
    val waiting: Boolean,
    val canRevert: Boolean? = null,
    val title: String,
    val text: String? = null,
    val answers: List<Answer> = emptyList(),
    val climb: Climb? = null,
    val uplift: Uplift? = null,
    val show: List<Place>? = null,
) {
    /** fromD to toD on the charts (ActivityDetail.Point.d), line the track there: empty with no GPS. */
    @Serializable data class Place(val label: String, val fromD: Double, val toD: Double, val line: List<List<Double>> = emptyList())

    /** What an answer takes, sent back as {"input": ...}: "lifts", the climbs to tick, or "datetime", a local date and time (api 13). */
    @Serializable data class Input(val type: String, val label: String? = null, val options: List<Lift>? = null)

    /** t0 and t1 in seconds into the activity. */
    @Serializable data class Lift(val t0: Double, val t1: Double, val gainM: Double? = null, val ticked: Boolean? = null)

    @Serializable data class Uplift(val snow: Boolean? = null, val climbs: List<UpliftClimb> = emptyList())

    /** why: "fast", "power", "resting", "no pedalling" or "no fix" for one that looks like a lift. */
    @Serializable data class UpliftClimb(val t0: Double, val secs: Double? = null, val why: String? = null)

    /** id is the path's last part: for a climb "stretches", "ground", "keep" or "revert"; confirm is asked first when there's one. */
    @Serializable data class Answer(val id: String, val label: String, val confirm: String? = null, val input: Input? = null)

    /**
     * recordedM: the recording's climb, as the check measured it while it waits, as it was saved once fixed. mapM: the ground's along the track.
     * patchedM: with only the stretches fixed. source: the heights in use, "recorded", "patched" or "ground".
     */
    @Serializable data class Climb(
        val recordedM: Double? = null, val mapM: Double? = null, val patchedM: Double? = null, val source: String? = null,
        val stretches: List<Stretch> = emptyList(),
    )

    /** Where the recording left the ground, by distance; peakM how far it is off, against the recording around it: too high when positive. */
    @Serializable data class Stretch(val startM: Double, val endM: Double, val peakM: Double, val extraM: Double? = null)
}

/** What POST /api/v1/activities/<id>/findings/<kind>/<answer> replies: the climb now and the activity's findings after the answer. */
@Serializable
data class FindingReply(val id: String, val elevM: Double? = null, val findings: List<Finding> = emptyList())

/** One line of an activity's history (api 17, services/phone_checks.changes), in words ready to show. */
@Serializable
data class ActivityChange(
    val id: Int, val kind: String, val what: String, val figures: List<Figure> = emptyList(), val note: String = "",
    val undone: Boolean = false, val canUndo: Boolean = false, val blockedBy: String? = null,
) {
    @Serializable data class Figure(val column: String, val label: String, val before: String, val after: String)
}

/** GET /api/v1/findings (api 17): the activities with something to check, newest first, a page at a time; counts is what waits, by kind. */
@Serializable
data class ToCheckPage(val total: Int = 0, val counts: List<Count> = emptyList(), val items: List<Item> = emptyList()) {
    @Serializable data class Count(val kind: String, val n: Int, val text: String)
    /** says is what was found, in figures; null when the title says it all. */
    @Serializable data class Found(val kind: String, val title: String, val says: String? = null)
    @Serializable data class Item(
        val id: String, val name: String? = null, val sport: String? = null, val label: String? = null, val group: String? = null,
        val date: String, val distanceM: Double? = null, val movingS: Double? = null, val elevM: Double? = null, val city: String? = null,
        val findings: List<Found> = emptyList(),
    ) {
        val activity: ActivityItem get() = ActivityItem(id, name, sport, label, group, date, distanceM, movingS, elevM, city = city)
    }
}

/**
 * GET /api/v1/gallery (api 31): a page of the photos and videos of your activities, the newest activity first. [after] asks for the next page, and
 * is null at the end. The rest comes with the first page only: how many match, the filters that are on, and what each filter offers.
 */
@Serializable
data class GalleryPage(
    val items: List<Item> = emptyList(), val after: String? = null,
    val photos: Int? = null, val videos: Int? = null,
    val sport: String? = null, val year: String? = null, val show: String? = null,
    /** Empty when there are no photos at all. */
    val sportChoices: List<ListChoiceGroup>? = null, val years: List<String>? = null, val showChoices: List<ListChoice>? = null,
) {
    @Serializable data class Item(val photo: ActivityDetail.Photo, val activity: ActivityItem)

    /** The items of one month, "2026-10", or "" for activities without a date. */
    data class Month(val key: String, val items: List<Item>)

    companion object {
        /** The items in their order, by month. */
        fun months(items: List<Item>): List<Month> =
            items.groupBy { it.activity.date.take(7) }.map { (key, these) -> Month(key, these) }

        /** "1,204 photos and 1 video", in words as on the web. */
        fun counted(photos: Int, videos: Int): String = listOfNotNull(
            "%,d %s".format(photos, if (photos == 1) "photo" else "photos").takeIf { photos > 0 || videos == 0 },
            "%,d %s".format(videos, if (videos == 1) "video" else "videos").takeIf { videos > 0 },
        ).joinToString(" and ")
    }
}

/** The same point on all the charts of a page and on its map, as on the web (static/js/chart_link.js). */
object ChartPlace {
    /** The index of the value nearest to [at] in a list that never falls; null for an empty one. */
    fun nearest(values: List<Double>, at: Double): Int? {
        if (values.isEmpty()) return null
        val next = values.binarySearch(at).let { if (it >= 0) return it else -it - 1 }
        return if (next == 0) 0 else if (next == values.size || at - values[next - 1] <= values[next] - at) next - 1 else next
    }

    /** The point of a chart at a place in the recording. Null where the chart has none near: past its ends, or while its sensor gave no value. */
    fun on(points: List<ActivityDetail.Point>, place: Double): ActivityDetail.Point? {
        val near = nearest(points.map { it.place }, place)?.let(points::get) ?: return null
        val step = (points.last().place - points.first().place) / (points.size - 1).coerceAtLeast(1)
        return near.takeIf { kotlin.math.abs(it.place - place) <= 2 * step }
    }

    /** False for a recording with no distance, whose points have only their place. */
    fun hasDistance(points: List<ActivityDetail.Point>): Boolean = points.any { it.i == null || it.i != it.d }
}

/** The part of a chart to shade for a finding's place, as fractions of its width (the chart's points are evenly spaced). */
object ChartSpan {
    /** At least 1.5% wide, so that one bad reading is still seen. Null where the chart doesn't reach. */
    fun of(place: Finding.Place, points: List<ActivityDetail.Point>): Pair<Float, Float>? {
        if (points.size < 2 || place.fromD > points.last().d || place.toD < points.first().d) return null
        val from = points.indexOfFirst { it.d >= place.fromD }.toFloat() / points.lastIndex
        val to = (points.indexOfFirst { it.d >= place.toD }.takeIf { it >= 0 } ?: points.lastIndex).toFloat() / points.lastIndex
        if (to - from >= 0.015f) return from to to
        val middle = ((from + to) / 2).coerceIn(0.0075f, 1 - 0.0075f)
        return middle - 0.0075f to middle + 0.0075f
    }
}

/** The words the web cards use (templates/_check_climb.html, _uplift_lifts.html), as FindingWords in the iPhone app. */
object FindingWords {
    /** "+8:42 · 240 m up in 6:10" */
    fun lift(lift: Finding.Lift, climb: Finding.UpliftClimb?, units: Units): String =
        "+" + Units.clock(lift.t0) + (lift.gainM?.let { " · ${units.elevation(it)} up" } ?: "") + (climb?.secs?.let { " in " + Units.clock(it) } ?: "")

    /** Why a climb looks like a lift, or that it was climbed (snow) or ridden for one that doesn't. */
    fun why(why: String?, snow: Boolean): String = when (why) {
        "fast" -> "faster than a person ${if (snow) "climbs" else "rides"}"
        "power" -> "needs more power than a rider has"
        "resting" -> "heart rate lower than on the descents"
        "no pedalling" -> "no pedalling"
        "no fix" -> "climbed while the track almost did not move"
        else -> if (snow) "climbed" else "ridden"
    }

    /**
     * "The recording leaves the ground from 7.9 to 9.1 km (302 m too high at the maximum, compared with the recording near it). If you use
     * the ground's heights only for that stretch, and keep all other recorded heights, the climb is approximately 608 m." null with no stretches.
     */
    fun stretches(climb: Finding.Climb, units: Units, places: List<Finding.Place> = emptyList()): String? {
        if (climb.stretches.isEmpty()) return null
        val parts = climb.stretches.mapIndexed { i, s ->
            val start = Units.number(if (units.metric) s.startM / 1000 else s.startM / 1609.344, 1)
            "from ${if (places.size == climb.stretches.size) places[i].label else "$start to ${units.distance(s.endM)}"} (${units.elevation(kotlin.math.abs(s.peakM))} " +
                "too ${if (s.peakM > 0) "high" else "low"} at the maximum, compared with the recording near it)"
        }
        val listed = if (parts.size == 1) parts[0] else parts.dropLast(1).joinToString(", ") + " and " + parts.last()
        var out = "The recording leaves the ground $listed."
        climb.patchedM?.let {
            out += " If you use the ground's heights only for ${if (climb.stretches.size == 1) "that stretch" else "those stretches"}, and keep " +
                "all other recorded heights, the climb is approximately ${units.elevation(it)}."
        }
        return out
    }
}

/** Two activities done together side by side (GET /api/v1/activities/<id>/together/<other>, api 11; services/together.side_by_side), as the
 * web's compare view: every second on the first one's clock (0 at its start; clockS is that start's second of the local day). */
@Serializable
data class Together(
    val stretches: List<Stretch> = emptyList(),
    val clockS: Double = 0.0,
    /** The moments speed and heart rate are given at. */
    val grid: List<Double> = emptyList(),
    /** "speed", "pace" or "swim". */
    val style: String? = null,
    /** This activity's athlete, then the other's. */
    val people: List<Person> = emptyList(),
) {
    @Serializable data class Stretch(val fromS: Double, val toS: Double, val secs: Double)
    @Serializable data class Person(
        val activityId: String, val activityName: String? = null, val sport: String? = null, val riderId: Int? = null,
        val rider: String? = null, val own: Boolean? = null, val colour: String? = null,
        val track: List<List<Double>> = emptyList(), val trackS: List<Double> = emptyList(),
        /** Metres a second at each grid moment, null where they weren't recording; hr the same in bpm, null without a heart rate. */
        val speed: List<Double?> = emptyList(), val hr: List<Double?>? = null,
        /** Over the stretches together. */
        val distM: Double? = null, val secs: Double? = null, val avgMps: Double? = null, val avgHr: Double? = null, val maxHr: Double? = null,
    )

    val sharedS: Double get() = stretches.sumOf { it.secs }

    /** Where a person was at second [s], as [lat, lng]; null when they did not record within a minute of it. */
    fun spot(person: Person, s: Double): List<Double>? {
        val k = ChartPlace.nearest(person.trackS, s)?.takeIf { kotlin.math.abs(person.trackS[it] - s) <= 60 } ?: return null
        return person.track.getOrNull(k)
    }

    fun together(s: Double): Boolean = stretches.any { s >= it.fromS && s <= it.toS }

    /** The times in the charts' range when they were apart: before, between and after the stretches. */
    val apart: List<Pair<Double, Double>> get() {
        val first = grid.firstOrNull() ?: return emptyList()
        val last = grid.last()
        val out = mutableListOf<Pair<Double, Double>>()
        var prev = first
        stretches.forEach { w ->
            if (w.fromS > prev) out.add(prev to w.fromS)
            prev = maxOf(prev, w.toS)
        }
        if (prev < last) out.add(prev to last)
        return out
    }

    /** "10:42": second s on the clock. */
    fun clock(s: Double): String {
        val c = (((clockS + Math.round(s)).toLong() % 86400) + 86400) % 86400
        return "%02d:%02d".format(c / 3600, (c % 3600) / 60)
    }
}

/** GET /api/v1/activities/<id>/matched (api 8): the other times on the same route, by moving time; matched is null when there are none. */
@Serializable
data class SameRouteReply(val matched: SameRoute? = null)

@Serializable
data class SameRoute(
    /** How many times this way, with this one. */
    val total: Int,
    /** 1 for the quickest moving time. */
    val rank: Int,
    /** The date of the first time ("2026-10-01"). */
    val first: String,
    /** The middle moving time of the [recentCount] before this one, and this one against it (below 0 is quicker); null the first time. */
    val medianS: Double? = null,
    val deltaS: Double? = null,
    val recentCount: Int = 0,
    val best: Best,
    /** Each time, oldest first, for the chart. */
    val series: List<Point> = emptyList(),
    /** The times before this one, newest first; for the first time, the ones since. */
    val recent: List<Other> = emptyList(),
) {
    /** "your last 5" or "your last time", or "Sam's last 5" on a friend's activity, as the web card says it. */
    fun lastTimes(friend: String?): String = "${friend?.let { "$it's" } ?: "your"} ${if (recentCount == 1) "last time" else "last $recentCount"}"

    /** Above the list: "Your last 5 here, newest first", or "Since then, newest first" for the first time this way. */
    fun listTitle(friend: String?): String {
        val times = lastTimes(friend)
        val title = if (recentCount == 0) "Since then" else (if (friend == null) times.replaceFirstChar { it.uppercase() } else times) + " here"
        return title + if (recent.size > 1) ", newest first" else ""
    }

    @Serializable data class Best(val id: String, val date: String, val movingS: Double)
    @Serializable data class Point(val id: String, val date: String, val movingS: Double, val current: Boolean = false)
    @Serializable data class Other(
        val id: String, val name: String? = null, val sport: String? = null, val date: String, val movingS: Double, val wind: String? = null,
    )
}

/**
 * GET /api/v1/segments/<id>/efforts/<effort> (api 40): one effort on a segment, and the one that it is compared with. Each list has one value
 * for each place of [gridM] (metres along the segment, whose points are [line]), or null where a recording has nothing.
 */
@Serializable
data class SegmentEffortPage(
    val segment: Info,
    val line: List<List<Double>>? = null,
    val gridM: List<Double> = emptyList(),
    /** This effort, then the other one, if there is one. */
    val efforts: List<Effort> = emptyList(),
    /** Seconds that this effort is ahead of the other one. Less than 0: behind. */
    val aheadS: List<Double?>? = null,
    val gained: Section? = null,
    val lost: Section? = null,
    val summary: String? = null,
    val notes: List<String> = emptyList(),
    val choices: List<Choice> = emptyList(),
) {
    @Serializable data class Info(val id: Int, val name: String, val rate: String? = null)
    @Serializable data class Section(
        val fromM: Double, val toM: Double, val secs: Double,
        /** "12 s", as the summary says it; null from a server before it. */
        val text: String? = null,
    )
    @Serializable data class Choice(val id: Int, val group: String, val label: String)
    @Serializable data class Stop(val secs: Double, val fromS: Double, val atM: Double? = null, val point: List<Double>? = null)
    @Serializable data class Effort(
        val id: Int, val activityId: String, val activityName: String? = null, val sport: String? = null, val date: String? = null,
        val rider: String? = null, val own: Boolean? = null,
        /** What tells the two apart: "You" and "Sam", or the two dates. */
        val label: String,
        val elapsedS: Double, val approx: Boolean? = null, val pr: Boolean? = null, val stops: List<Stop> = emptyList(),
        /** null when the server cannot find the track. */
        val stoppedS: Double? = null, val withoutStopsS: Double? = null,
        val avgSpeedMps: Double? = null, val avgHr: Double? = null, val avgPowerW: Double? = null,
        /** Seconds since the start of the effort at each place. */
        val secs: List<Double?>? = null,
        val speed: List<Double?>? = null, val hr: List<Double?>? = null, val power: List<Double?>? = null,
    ) {
        /** The last place that the athlete had got to after [t] seconds; null in a part that the recording does not have. */
        fun placeAfter(t: Double): Int? {
            val at = secs ?: return null
            val j = at.indexOfLast { it != null && it <= t }
            if (j < 0) return null
            return if (j + 1 < at.size && at[j + 1] == null && t - at[j]!! > 5) null else j
        }
    }

    /** The place nearest to a distance along the segment. */
    fun placeAt(metres: Double): Int? = gridM.indices.minByOrNull { kotlin.math.abs(gridM[it] - metres) }
}

/** GET /api/v1/segments (api 43): the segments of one sport, newest first, as the web's Segments page lists them. */
@Serializable
data class SegmentList(
    /** The family that the list is of: ride, foot, swim, paddle, wind, snow or skate. */
    val sport: String,
    val sports: List<SportChoice> = emptyList(),
    /** "bike" or "ebike", on ride segments; null for every effort. */
    val only: String? = null,
    val segments: List<Item> = emptyList(),
) {
    @Serializable data class SportChoice(val key: String, val label: String, val icon: String, val count: Int)
    @Serializable data class Item(
        val id: Int, val name: String, val distanceM: Double? = null,
        /** Your own efforts, your best time and the day of your PR. */
        val efforts: Int = 0, val bestS: Double? = null, val prDate: String? = null,
        /** Who has the fastest time; more than one if they tie. */
        val fastest: List<String> = emptyList(),
        /** "From Sam", "Yours and Sam's"; null for one that is only yours. */
        val heldLabel: String? = null,
        val private: Boolean = false,
    )

    enum class Order(val label: String) { Newest("Newest"), Name("Name"), Most("Most efforts"), Fewest("Fewest efforts"), Longest("Longest") }

    /** The segments with this text in their name, in this order. Equal ones stay newest first. */
    fun shown(find: String, order: Order): List<Item> {
        val found = segments.filter { it.name.contains(find.trim(), ignoreCase = true) }
        return when (order) {
            Order.Newest -> found
            Order.Name -> found.sortedWith(compareBy(String.CASE_INSENSITIVE_ORDER) { it.name })
            Order.Most -> found.sortedByDescending { it.efforts }
            Order.Fewest -> found.sortedBy { it.efforts }
            Order.Longest -> found.sortedByDescending { it.distanceM ?: 0.0 }
        }
    }
}

/** GET /api/v1/segments/<id> (api 6): one segment, its line, and the efforts of each athlete, fastest first. */
@Serializable
data class SegmentPage(
    val id: Int,
    val name: String,
    val sport: String? = null,
    val sportLabel: String? = null,
    /** "speed", "pace" or "swim". */
    val rate: String? = null,
    val distanceM: Double? = null,
    val elevGainM: Double? = null,
    val gradientPct: Double? = null,
    val difficulty: String? = null,
    /** False for one that only a friend sends. */
    val mine: Boolean? = null,
    val heldLabel: String? = null,
    val friends: List<String>? = null,
    val private: Boolean? = null,
    val challengeOnly: Boolean? = null,
    val races: List<String>? = null,
    /** Headwind now finds its efforts. */
    val matching: Boolean? = null,
    val start: List<Double>? = null,
    val end: List<Double>? = null,
    val line: List<List<Double>>? = null,
    val only: String? = null,
    /** How many "bike" and "ebike" efforts a ride segment has. */
    val classes: Map<String, Int>? = null,
    val stats: Stats? = null,
    val efforts: List<Effort> = emptyList(),
    /** Why it has none (api 41): activities go along it in the other direction or in a different sport. Null if none do. */
    val noEfforts: NoEfforts? = null,
) {
    /** What an effort is, the reasons, the segment in the other direction if there is one, and what you can do on the web (null for a friend's). */
    @Serializable data class NoEfforts(val rule: String, val reasons: List<String> = emptyList(), val reverseId: Int? = null, val onWeb: String? = null)
    @Serializable data class Stats(val total: Int? = null, val avgS: Double? = null, val avgSpeedMps: Double? = null)
    @Serializable data class Effort(
        val id: Int, val activityId: String, val activityName: String? = null, val sport: String? = null, val date: String? = null,
        val elapsedS: Double, val avgSpeedMps: Double? = null, val pr: Boolean? = null, val approx: Boolean? = null, val lap: Int? = null,
        val ebike: Boolean? = null, val rider: String? = null, val own: Boolean? = null,
        /** The time stood still in the effort (api 26), which elapsedS includes: 0 for no stop, null when not known or from an older server. */
        val pausedS: Double? = null,
    ) {
        /** "0:20 paused", below the time; null for no stop. */
        val paused: String? get() = pausedS?.takeIf { it > 0 }?.let { "${Units.clock(it)} paused" }
    }

    val isMine: Boolean get() = mine ?: true

    /** Your own efforts, fastest first. */
    val own: List<Effort> get() = efforts.filter { it.own == true }

    /** The fastest effort of each athlete. */
    val leaderboard: List<Effort> get() = efforts.distinctBy { it.rider }

    /** Whose it is, and what the web page says above it: private, in a race, or still being matched. */
    val notes: List<String> get() = buildList {
        val others = friends.orEmpty()
        when {
            challengeOnly == true -> add("Here only for the race ${names(races.orEmpty())}. It is a segment of a friend that came with the race.")
            !isMine && heldLabel != null -> add("$heldLabel. You see it as they share it. They make changes on their Headwind.")
            heldLabel != null && others.isNotEmpty() -> add("$heldLabel. ${names(others)} ${if (others.size == 1) "sends" else "send"} you this " +
                "segment too. Thus it is one segment here, with one leaderboard and one PR for each person.")
        }
        if (private == true) add("Private. The Headwinds of your friends do not get it.")
        if (challengeOnly != true && !races.isNullOrEmpty()) add("In the race ${names(races)}.")
        if (matching == true) add("Headwind now finds the efforts of this segment on your activities. Pull down to update this page.")
    }

    val emptyText: String get() = when {
        matching == true -> "No efforts found yet."
        only != null -> "No ${if (only == "ebike") "e-bike" else "bike"} efforts on this segment yet."
        else -> "No efforts yet."
    }

    companion object {
        /** "Sam", "Sam and Alex", "Sam, Alex and Jo". */
        fun names(xs: List<String>): String = if (xs.size <= 1) xs.firstOrNull().orEmpty() else xs.dropLast(1).joinToString(", ") + " and " + xs.last()
    }
}
