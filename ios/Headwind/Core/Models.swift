import Foundation

// Shapes of the routes/api_v1.py responses. Nearly everything is optional: the server omits or nulls fields when the
// rider hasn't set a goal, synced Garmin, logged weight etc., and the app should show a dash rather than fail.

/// GET /api/v1/ping
struct PingInfo: Codable, Equatable {
    var ok: Bool?
    var api: Int?
    var rider: String?
    var units: String?
    var calorieAdjustPct: Double?
    var serverTime: String?
    /// The rider's bikes that aren't archived, for the bike picker (older servers don't send them).
    var bikes: [Bike]?
    /// The rider's kit that isn't retired (shoes, wetsuits, ...), for the kit picker; nil from a server before api 8.
    var kit: [Kit]?
    /// The https address the server is reached on from outside (its Settings → Address and login), or nil when none is set. When it isn't the
    /// address this phone paired with, RootView offers to move there.
    var serverUrl: String?
    /// What's turned off in the server's Settings → Features, e.g. ["nutrition"]; nil from an older server, which has everything on.
    var featuresOff: [String]?
    /// The favourite sports picked on the web (Settings → Display), in their order, as one-tap filters on the Activities tab; nil from an
    /// older server, empty when none are picked.
    var favouriteSports: [FavouriteSport]?
    /// Every sport there is, by family, as the web's menus have them, for the Watch's list; nil from an older server.
    var sports: [SportFamily]?
    /// Whether the server has an AI provider set up, for estimating a meal; nil from a server before api 22.
    var ai: Bool?

    /// GET /api/v1/weight is there (api 5) and Weight isn't switched off.
    var hasWeightTrend: Bool { (api ?? 0) >= 5 && isOn(.weight) }

    /// GET /api/v1/segments/<id> is there (api 6), for the segment screen; an older server's segment opens on the web.
    var hasSegmentScreen: Bool { (api ?? 0) >= 6 && isOn(.segments) }

    /// GET /api/v1/segments/<id>/efforts/<effort> is there (api 40): an effort opens its own screen, and not its activity.
    var hasEffortScreen: Bool { (api ?? 0) >= 40 && isOn(.segments) }

    /// GET /api/v1/segments is there (api 43), for the list of segments.
    var hasSegmentList: Bool { (api ?? 0) >= 43 && isOn(.segments) }

    /// GET /api/v1/activities/<id>/matched is there (api 8), for an activity's Same route card.
    var hasSameRoute: Bool { (api ?? 0) >= 8 }

    /// The server has what food logging needs (api 19): the meals and last water in /today, and a saved meal that a retry can't log twice.
    var canLogFood: Bool { (api ?? 0) >= 19 && isOn(.nutrition) }

    /// GET /api/v1/shares/<kind>/<id> is there (api 20): links anyone can open to a route or an activity's track.
    var hasShareLinks: Bool { (api ?? 0) >= 20 }

    /// A meal from photos or a description (api 22: what it logs, a retry can't log twice). Without an AI provider the screen says so.
    var canEstimateMeal: Bool { (api ?? 0) >= 22 && canLogFood }

    /// POST /api/v1/activities/<id>/photos takes a video too (api 33).
    var canAddVideos: Bool { (api ?? 0) >= 33 }

    /// An activity has photo_span and its photos have taken_ms (api 34), to offer those on the phone (PhotoSuggestions).
    var canSuggestPhotos: Bool { (api ?? 0) >= 34 }

    /// Friends' photos (api 23): theirs on their activities, and the Photos switch in Share with a friend.
    var hasFriendPhotos: Bool { (api ?? 0) >= 23 && isOn(.friends) }

    /// POST /api/v1/friends/tokens/<id>/code is there (api 23): a new friend code in place of one that ran out.
    var canRenewFriendCode: Bool { (api ?? 0) >= 23 && isOn(.friends) }

    /// The rest of the food diary (api 24): other days, Copy yd and Drink's presets, and saved meals and My Foods a retry can't make twice.
    var hasWholeDiary: Bool { (api ?? 0) >= 24 && canLogFood }

    /// POST /api/v1/activities/<id>/analysis' button (api 25): the AI coach is on, and the server has an AI provider to write with.
    var canWriteAnalysis: Bool { (api ?? 0) >= 25 && ai == true && isOn(.coach) }

    /// GET /api/v1/training is there (api 29) and Training isn't switched off.
    var hasTraining: Bool { (api ?? 0) >= 29 && isOn(.training) }

    /// GET /api/v1/gallery is there (api 31) and Gallery isn't switched off.
    var hasGallery: Bool { (api ?? 0) >= 31 && isOn(.gallery) }

    /// Whether a switch in the server's Settings → Features is on. The server lists a part of an upper switch that's off (Nutrition while
    /// Health is) as off itself, so one name is all there is to check.
    func isOn(_ feature: Feature) -> Bool { !(featuresOff ?? []).contains(feature.rawValue) }
}

/// A favourite sport (services/favourites.py): a family of sports (group, "ride", "run", "water", ...) or one sport ("Run", runs without the
/// trail runs), which GET /api/v1/activities takes as group= or sport=. The icon is an emoji.
struct FavouriteSport: Codable, Equatable, Hashable, Identifiable, Sendable {
    var label: String
    var icon: String?
    var group: String?
    var sport: String?

    /// The Activities tab's filter for it: "group:ride" or "sport:Run" (ActivityFilter).
    var id: String { group.map { "group:\($0)" } ?? "sport:\(sport ?? "")" }
    /// Its emoji and name, for its chip and the Sport menu: "🚴 Rides".
    var title: String { [icon, label].compactMap { $0 }.joined(separator: " ") }
}

/// The Activities tab's sport filter, one string so the toolbar menu and the favourites row agree on what's chosen: "" for every sport,
/// "group:<family or stat group>" or "sport:<sport>". It becomes GET /api/v1/activities' group= or sport=.
enum ActivityFilter {
    static func query(_ filter: String) -> URLQueryItem? {
        let parts = filter.split(separator: ":", maxSplits: 1).map(String.init)
        guard parts.count == 2, !parts[1].isEmpty, ["group", "sport"].contains(parts[0]) else { return nil }
        return URLQueryItem(name: parts[0], value: parts[1])
    }
}

/// The switches in the server's Settings → Features (services/features.py) that the app has screens for. A screen whose feature is off isn't
/// shown, as on the web; its data stays on the server, so it comes back when the switch is turned on again.
enum Feature: String, Sendable {
    case health, nutrition, steps, weight, recovery, gear, segments, goals, challenges, friends, live, routes, coach, training, gallery
}

/// GET /api/v1/today: the home screen in one request.
struct Today: Decodable {
    var date: String
    var rider: String?
    var goals: Goals?
    var eaten: Macros?
    var remaining: Remaining?
    var waterMl: Double?
    var waterGoalMl: Double?
    var burned: Double?
    var burnSource: String?
    var steps: Steps?
    var weight: WeightSnapshot?
    var entries: [FoodEntry]?
    /// The diary's meals in its order, and the water entry Undo takes away (api 19).
    var meals: [Meal]?
    var lastWater: WaterEntry?
    /// Drink's presets, and the calories of a unit of alcohol (api 24).
    var drinks: [Drink]?
    var kcalPerUnit: Double?
    /// Foods logged most and latest, whatever the meal, and the Go-Tos: what the add screen has to show before it has loaded its own lists.
    var recent: [Food]?
    var favourites: [Food]?
    var workouts: [Workout]?
    /// The rider's weekly, monthly and yearly goals, and the challenges under way with invitations: nil from a server before api 4, or with
    /// the feature off in Settings → Features. (`goals` above is the nutrition goals.)
    var activityGoals: [ActivityGoal]?
    var challenges: [ChallengeStanding]?

    struct Meal: Decodable, Hashable, Identifiable {
        var key: String
        var label: String
        var id: String { key }
    }

    struct Drink: Decodable, Hashable, Identifiable {
        var name: String
        var ml: Double
        var abv: Double
        var id: String { name }
    }

    struct WaterEntry: Decodable, Equatable {
        var id: Int
        var ml: Double
    }

    struct Goals: Decodable {
        var cal: Double?
        var protein: Double?
        var carbs: Double?
        var fat: Double?
        var fibre: Double?
        var water: Double?
        /// Daily limits (the UK reference intakes unless set): nil from a server before they were added
        var satFat: Double?
        var salt: Double?
    }

    struct Macros: Decodable {
        var calories: Double?
        var protein: Double?
        var carbs: Double?
        var fat: Double?
        var fibre: Double?
        var satFat: Double?
        var salt: Double?
    }

    struct Remaining: Decodable {
        var calories: Double?
        var protein: Double?
    }

    struct Steps: Decodable {
        var today: Double?
        var goal: Double?
    }

    /// raw/trend are always kilograms; `unit` is the rider's display preference (stlb, kg or lb).
    struct WeightSnapshot: Decodable {
        var raw: Double?
        var trend: Double?
        var unit: String?
        var bodyFat: Double?
    }
}

/// GET /api/v1/weight (api 5): the web Weight page's graph for a period (routes/nutrition.weight_graph). Every weight is in kilograms; `unit`
/// is how the rider shows them (stlb, kg or lb). The trend has a point for every day from the first weigh-in to today, weigh-ins only the days
/// that have one.
struct WeightHistory: Decodable {
    var raw: [WeighIn]
    var trend: [TrendDay]
    var unit: String?
    var dietStartDate: String?
    var periodStart: String?
    var periodEnd: String?
    var summary: Summary?
    var milestones: [Milestone]?
    var goalWeightKg: Double?
    /// What the last weigh-in means (services/weighin.py). Nil without one in the last week, and from an older server.
    var verdict: Verdict?

    struct Verdict: Decodable {
        var date: String
        var headline: String
        /// What the days before can explain, only what points the way that the weight went.
        var reasons: [String]?
        var trend: String?
    }

    struct WeighIn: Decodable, Identifiable {
        var date: String
        var kg: Double
        var source: String?
        var scale: Bool?
        var trendKg: Double?
        /// Against the weigh-in before, even one before the period; nil for the very first.
        var changeKg: Double?
        var id: String { date }
    }

    struct TrendDay: Decodable, Identifiable {
        var date: String
        var kg: Double
        var id: String { date }
    }

    /// The trend's change over the period, and since the diet start date when one is set.
    struct Summary: Decodable {
        var changeKg: Double
        var periodDays: Int
        var weeklyRateKg: Double
        var changeSinceDietStartKg: Double?
        var dietWeeklyRateKg: Double?
    }

    /// A line every stone (or 5 kg) below the diet start or the heaviest weigh-in: "-1st", "-5kg".
    struct Milestone: Decodable {
        var kg: Double
        var label: String
    }

    /// The periods the server takes, as ?period=.
    enum Period: String, CaseIterable, Identifiable {
        case week = "W", month = "M", threeMonths = "3M", sixMonths = "6M", year = "Y", all = "ALL"
        var id: String { rawValue }
        var label: String { self == .all ? "All" : rawValue }
    }
}

/// One of the rider's goals as /today sends it (routes/api_v1._goal_json): where it stands this week, month or year. The server words the
/// values in the rider's units, so the app shows its text rather than converting.
struct ActivityGoal: Decodable, Identifiable {
    var id: Int
    var title: String
    var icon: String?
    var metric: String?
    var period: String?
    var pct: Double?
    var expectedPct: Double?
    /// "done", "ahead" or "behind" an even pace.
    var status: String?
    var doneText: String?
    var targetText: String?
    var toGoText: String?
    var daysLeft: Int?
    var periodLabel: String?
    var streak: Int?
    /// The past 7 or 28 days, and not a calendar week or month.
    var rolling: Bool?

    var reached: Bool { status == "done" }

    /// "Reached · 3 weeks in a row", or "12.4 mi to go · 3 days left". The past 7 or 28 days move on each day: "Currently met".
    var caption: String {
        if reached {
            let row = (streak ?? 0) + 1
            let met = rolling == true ? "Currently met" : "Reached"
            return row > 1 ? "\(met) · \(row) \(period ?? "period")s in a row" : met
        }
        let left = rolling == true ? nil : daysLeft.map { $0 == 1 ? "last day" : "\($0) days left" }      // the past 7 or 28 days have no end
        return [toGoText.map { "\($0) to go" }, left].compactMap { $0 }.joined(separator: " · ")
    }
}

/// A challenge with friends as /today sends it (routes/api_v1._challenge_json): the rider's place, their total and the leader's. place is
/// nil when they aren't on its board (an invitation not yet joined); start, end and daysLeft are nil for a challenge open that way.
struct ChallengeStanding: Decodable, Identifiable {
    var id: Int
    var name: String
    var title: String?
    var icon: String?
    var status: String?
    var invitation: Bool?
    var creator: String?
    var daysLeft: Int?
    var place: Int?
    var of: Int?
    var text: String?
    var leader: String?
    var leaderText: String?
    var leaderIsMe: Bool?
    /// Who leads in the server's words, a tie too: "You are tied with Sam for first place · 18 pts" (api 30).
    var leadLine: String?

    /// "1st", "2nd", "3rd", "11th", "22nd".
    nonisolated static func ordinal(_ n: Int) -> String {
        let tens = (n / 10) % 10, ones = n % 10
        let suffix = tens == 1 ? "th" : (ones == 1 ? "st" : ones == 2 ? "nd" : ones == 3 ? "rd" : "th")
        return "\(n)\(suffix)"
    }

    /// "2nd of 3 · 45.2 mi", or for an invitation who it's from.
    var standing: String? {
        if invitation == true { return creator.map { "Invitation from \($0)" } ?? "Invitation" }
        guard let place else { return nil }
        let rank = (of ?? 0) > 1 ? "\(Self.ordinal(place)) of \(of ?? 0)" : Self.ordinal(place)
        return [rank, text].compactMap { $0 }.joined(separator: " · ")
    }

    /// "You lead", "Sam leads · 60.1 mi", or nil when nobody has anything yet.
    var leaderLine: String? {
        guard invitation != true else { return nil }
        if let leadLine { return leadLine }
        guard let leader else { return nil }
        if leaderIsMe == true { return "You lead" }
        return [leader + " leads", leaderText].compactMap { $0 }.joined(separator: " · ")
    }
}

struct Workout: Decodable, Identifiable {
    var id: String
    var sport: String?
    var name: String?
    var startDateLocal: String?
    var distance: Double?
    var movingTime: Double?
    var calories: Double?
    var steps: Double?
    /// What a person reads for the sport ("Indoor run") and its stat group (ride, foot, swim, or the sport); older servers send neither.
    var label: String?
    var group: String?
}

/// GET /api/v1/overview: the web dashboard's numbers, for every sport group (routes/api_v1.py overview).
struct Overview: Decodable {
    var rider: String?
    var recovery: Recovery?
    /// Every sport group the rider has, with its own totals for the week, month, year and all time, rides first.
    var groups: [SportGroup]
    /// The last 12 weeks with each group's figures.
    var weeklyAll: [WeekAll]
    /// What week, month and year mean for this rider (services/periods.py): the past 7 and 28 days, or calendar ones, keyed by
    /// Period.rawValue.
    var periods: [String: PeriodInfo]?

    /// The picker's word for a period: the server's ("7 days", "Week", ...), else the app's own.
    func title(for period: Period) -> String {
        periods?[period.rawValue]?.short ?? period.title
    }

    /// The line under the picker: "Past 7 days · 17–23 Nov", "November · Nov 2026", or nil (all time).
    func caption(for period: Period) -> String? {
        guard let p = periods?[period.rawValue] else { return nil }
        return p.label == p.dates ? p.label : "\(p.label) · \(p.dates)"
    }

    struct PeriodInfo: Decodable {
        var label: String
        var short: String
        var dates: String
        var from: String
        var to: String
    }

    enum Period: String, CaseIterable, Identifiable {
        case week, month, year, all
        var id: Self { self }
        var title: String {
            switch self {
            case .week: "Week"
            case .month: "Month"
            case .year: "Year"
            case .all: "All time"
            }
        }
    }

    struct Recovery: Decodable {
        var date: String?
        var restingHR: Double?
        var hrv: Double?
        var sleepHours: Double?
        var sleepScore: Double?
        var bodyBattery: Double?
        var steps: Double?
        /// "rmssd" (Garmin, overnight) or "sdnn" (Apple Watch, through the day): not comparable, so the card says which.
        var hrvKind: String?
        /// "garmin", "apple_health", or both joined by "+".
        var source: String?
        /// Headwind's own figure for the morning, 0 to 100, against the athlete's last 30 days (services/readiness.py). Nil if it does not have
        /// sufficient days, or from an older server.
        var readiness: Double?
        /// "Low", "Below usual", "Usual" or "High" (api 27).
        var readinessWord: String?
        /// What moved it, the most first.
        var readinessReasons: [String]?
        /// The vitals of the night.
        var vitals: [Vital]?

        struct Vital: Decodable, Identifiable {
            var key: String
            var label: String
            /// The value with its unit, as the server writes it: "14.2 breaths/min", "+0.3 °C".
            var text: String
            /// "high" or "low" when it is out of the athlete's usual range.
            var unusual: String?
            var id: String { key }
        }

        /// The readiness to show. Body Battery is a different figure from Garmin, and has priority, as on the web.
        var shownReadiness: Double? { (bodyBattery ?? 0) > 0 ? nil : readiness }
    }

    /// One stat group's totals (routes/api_v1.py _group_totals).
    struct SportGroup: Decodable, Identifiable {
        var key: String
        var label: String
        var style: String?
        var hasDistance: Bool?
        var totals: [String: GroupTotals]
        var id: String { key }
    }

    struct GroupTotals: Decodable {
        var count: Int
        var distanceM: Double
        var movingS: Double
        var elevM: Double
        var calories: Double
    }

    struct WeekAll: Decodable, Identifiable {
        var label: String
        var current: Bool
        var by: [String: GroupWeek]
        var id: String { label }
    }

    struct GroupWeek: Decodable {
        var distanceM: Double
        var movingS: Double
        var elevM: Double
        var calories: Double
    }
}

/// GET /api/v1/activities: one page of every activity, newest first.
struct ActivityPage: Decodable {
    var total: Int
    var offset: Int
    var items: [ActivityItem]
    /// What ?gear= and ?with= can be, in the web list's words: on the first page only, empty when there's nothing to offer (Gear switched off,
    /// a friend's list, nothing done together), and nil from an older server, which can't filter by either.
    var gearChoices: [ListChoiceGroup]?
    var withChoices: [ListChoice]?
    /// What ?world= can be: the Zwift worlds of these activities (api 35).
    var worldChoices: [ListChoice]?
}

/// One choice of the Activities list's Gear or Done with menu: the value goes back as it is, "bike-3", "kit-none", "any" or a rider id.
struct ListChoice: Decodable, Hashable, Identifiable, Sendable {
    var value: String
    var label: String
    var id: String { value }
}

/// The Gear menu's choices under one heading (Bikes, Shoes and other gear); the first group has none.
struct ListChoiceGroup: Decodable, Hashable, Identifiable, Sendable {
    var group: String
    var choices: [ListChoice]
    var id: String { group }
}

extension [ListChoice] {
    /// A choice still in the list, else "" for no filter: a bike deleted on the web since, or a friend who isn't one of someone else's list's.
    func keeping(_ value: String) -> String { contains { $0.value == value } ? value : "" }
}

struct ActivityItem: Decodable, Identifiable, Hashable {
    var id: String
    var name: String?
    var sport: String?
    var label: String?
    var group: String?
    var date: String
    var distanceM: Double?
    var movingS: Double?
    var elevM: Double?
    var avgSpeedMps: Double?
    var avgHr: Double?
    var calories: Double?
    var city: String?
    /// Whose it is: your rider's name, or the friend's as they're shown here. A server from before friends' activities sends neither.
    var rider: String?
    var own: Bool?
    /// Who it was done with, by name (api 10): empty when done alone, nil from an older server.
    var with: [String]?

    var title: String { (name?.isEmpty == false ? name : nil) ?? label ?? sport ?? "Activity" }
    var isOwn: Bool { own ?? true }
}

/// GET /api/v1/friends: the friends synced to this server, for the Activities list's Whose picker (sent back as ?rider=<riderId>).
struct FriendList: Decodable, Sendable {
    struct Friend: Decodable, Sendable, Hashable, Identifiable {
        var riderId: Int
        var name: String
        var lastSynced: String?
        var id: Int { riderId }
    }
    var friends: [Friend]
}

/// GET /api/v1/segments (api 43): the segments of one sport, newest first, as the web's Segments page lists them.
struct SegmentList: Decodable {
    /// The family that the list is of: ride, foot, swim, paddle, wind, snow or skate.
    var sport: String
    var sports: [SportChoice]
    /// bike or ebike, on ride segments; nil for every effort.
    var only: String?
    var segments: [Item]

    struct SportChoice: Decodable, Identifiable {
        var key: String
        var label: String
        var icon: String
        var count: Int
        var id: String { key }
    }

    struct Item: Decodable, Identifiable, Hashable {
        var id: Int
        var name: String
        var distanceM: Double?
        /// Your own efforts, your best time and the day of your PR.
        var efforts: Int
        var bestS: Double?
        var prDate: String?
        /// Who has the fastest time; more than one if they tie.
        var fastest: [String]
        /// "From Sam", "Yours and Sam's"; nil for one that is only yours.
        var heldLabel: String?
        var `private`: Bool
    }

    enum Order: String, CaseIterable, Identifiable {
        case newest = "Newest", name = "Name", most = "Most efforts", fewest = "Fewest efforts", longest = "Longest"
        var id: String { rawValue }
    }

    /// The segments with this text in their name, in this order. Equal ones stay newest first.
    func shown(find: String, order: Order) -> [Item] {
        let text = find.trimmingCharacters(in: .whitespaces)
        let found = text.isEmpty ? segments : segments.filter { $0.name.localizedCaseInsensitiveContains(text) }
        func sorted(_ before: (Item, Item) -> Bool) -> [Item] {
            found.enumerated().sorted { a, b in
                before(a.element, b.element) || (!before(b.element, a.element) && a.offset < b.offset)
            }.map(\.element)
        }
        return switch order {
        case .newest: found
        case .name: sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
        case .most: sorted { $0.efforts > $1.efforts }
        case .fewest: sorted { $0.efforts < $1.efforts }
        case .longest: sorted { ($0.distanceM ?? 0) > ($1.distanceM ?? 0) }
        }
    }
}

/// GET /api/v1/segments/<id> (api 6): one segment as its web page has it (routes/segments.detail), with every shown athlete's efforts,
/// fastest first. A friend's (mine false) is only shown: it's changed on their Headwind.
struct SegmentPage: Decodable {
    var id: Int
    var name: String
    /// The segment's family: ride, foot, swim, paddle, wind, snow or skate.
    var sport: String
    var sportLabel: String?
    /// How its speed reads: speed, pace or swim (Units.rate(metresPerSecond:style:)).
    var rate: String?
    var distanceM: Double?
    var elevGainM: Double?
    var gradientPct: Double?
    /// The web page's rating: Easy, Moderate, Hard, Very Hard or Brutal; nil with no climb.
    var difficulty: String?
    /// False for one only a friend sends.
    var mine: Bool?
    /// "From Sam", "Yours and Sam's"; nil for one that's only yours.
    var heldLabel: String?
    var friends: [String]?
    var `private`: Bool?
    /// Here only because a race has it.
    var challengeOnly: Bool?
    var races: [String]?
    /// Its efforts are being found on the activities in the background.
    var matching: Bool?
    var start: [Double]?
    var end: [Double]?
    /// [[lat, lng]]; nil when there's no line to draw, only its ends.
    var line: [[Double]]?
    /// The ?only= in force on a ride segment: bike, ebike or nil for every effort.
    var only: String?
    /// On a ride segment, how many efforts each class has: {bike: n, ebike: n}.
    var classes: [String: Int]?
    var stats: Stats?
    var efforts: [Effort]
    /// Why it has none (api 41): activities go along it in the other direction or in a different sport. Nil if none do.
    var noEfforts: NoEfforts?

    struct NoEfforts: Decodable {
        /// What counts as an effort on this segment.
        var rule: String
        var reasons: [String]
        /// The segment in the other direction, if there is one.
        var reverseId: Int?
        /// What you can do about it on the web; nil for a segment of a friend.
        var onWeb: String?
    }

    struct Stats: Decodable {
        var total: Int
        var avgS: Double?
        var avgSpeedMps: Double?
    }

    struct Effort: Decodable, Identifiable {
        var id: Int
        var activityId: String
        var activityName: String?
        var sport: String?
        var date: String?
        var elapsedS: Double
        /// The seconds that the athlete stood still in it, which elapsedS includes (api 26). 0 for no stop, nil if the server does not know.
        var pausedS: Double?
        var avgSpeedMps: Double?
        var pr: Bool?
        /// A close match whose time is estimated, shown with ≈.
        var approx: Bool?
        /// Which time round, when the activity did the segment more than once.
        var lap: Int?
        var ebike: Bool?
        var rider: String?
        /// This athlete's, not a friend's.
        var own: Bool?

        /// "0:20 paused", as the leaderboard of the web shows it below the time. Nil without a stop.
        var pausedText: String? {
            guard let pausedS, pausedS > 0 else { return nil }
            return Units.clock(seconds: pausedS) + " paused"
        }
    }

    var isMine: Bool { mine ?? true }
    var own: [Effort] { efforts.filter { $0.own ?? true } }

    /// Each athlete's fastest, fastest first: the leaderboard.
    var leaderboard: [Effort] {
        var seen = Set<String>()
        return efforts.filter { seen.insert($0.rider ?? "").inserted }
    }
}

/// GET /api/v1/segments/<id>/efforts/<effort> (api 40): one effort on a segment, and the one that it is compared with. Each list has one value
/// for each place of gridM (metres along the segment, whose points are line), or nil where a recording has nothing.
struct SegmentEffortPage: Decodable {
    var segment: Info
    var line: [[Double]]?
    var gridM: [Double]
    /// This effort, then the other one, if there is one.
    var efforts: [Effort]
    /// Seconds that this effort is ahead of the other one. Less than 0: behind.
    var aheadS: [Double?]?
    var gained: Section?
    var lost: Section?
    var summary: String?
    var notes: [String]?
    var choices: [Choice]?

    struct Info: Decodable {
        var id: Int
        var name: String
        var rate: String?
    }

    struct Section: Decodable {
        var fromM: Double
        var toM: Double
        var secs: Double
        /// "12 s", as the summary says it; nil from a server before it.
        var text: String?
    }

    struct Choice: Decodable, Identifiable {
        var id: Int
        var group: String
        var label: String
    }

    struct Stop: Decodable {
        var secs: Double
        var fromS: Double
        var atM: Double?
        var point: [Double]?
    }

    struct Effort: Decodable, Identifiable {
        var id: Int
        var activityId: String
        var activityName: String?
        var sport: String?
        var date: String?
        var rider: String?
        var own: Bool?
        /// What tells the two apart: "You" and "Sam", or the two dates.
        var label: String
        var elapsedS: Double
        var approx: Bool?
        var pr: Bool?
        var stops: [Stop]
        /// nil when the server cannot find the track.
        var stoppedS: Double?
        var withoutStopsS: Double?
        var avgSpeedMps: Double?
        var avgHr: Double?
        var avgPowerW: Double?
        /// Seconds since the start of the effort at each place.
        var secs: [Double?]?
        var speed: [Double?]?
        var hr: [Double?]?
        var power: [Double?]?

        /// The last place that the athlete had got to after t seconds; nil in a part that the recording does not have.
        func place(after t: Double) -> Int? {
            guard let secs, let j = secs.lastIndex(where: { $0.map { $0 <= t } ?? false }), let at = secs[j] else { return nil }
            return j + 1 < secs.count && secs[j + 1] == nil && t - at > 5 ? nil : j
        }
    }

    /// The groups of the choices, in their sequence.
    var groups: [String] {
        (choices ?? []).reduce(into: []) { if $0.last != $1.group { $0.append($1.group) } }
    }

    /// The place nearest to a distance along the segment.
    func place(at metres: Double) -> Int? {
        gridM.indices.min { abs(gridM[$0] - metres) < abs(gridM[$1] - metres) }
    }
}

/// GET /api/v1/activities/<id>: one activity with its track, series and photos.
struct ActivityDetail: Decodable {
    var id: String
    /// False for a friend's, synced from their instance: shown here, changed only there (the server refuses any change).
    var own: Bool?
    /// Your own, with a GPS track outdoors: its line can go on a link anyone can open (api 20, ShareTrackSheet); nil from an older server.
    var canShare: Bool?
    var rider: String?
    /// When a friend's was last synced ("2026-10-20 08:00:00", the server's UTC); nil for your own.
    var synced: String?
    var name: String?
    var sport: String?
    var label: String?
    var date: String?
    var city: String?
    var source: String?
    /// Ticked as a commute (POST .../commute changes it).
    var commute: Bool?
    var distanceM: Double?
    var movingS: Double?
    var elapsedS: Double?
    var elevM: Double?
    var avgSpeedMps: Double?
    var maxSpeedMps: Double?
    var avgHr: Double?
    var maxHr: Double?
    var avgWatts: Double?
    var maxWatts: Double?
    var cadence: Double?
    var calories: Double?
    var steps: Double?
    /// How a run went, from the Watch (api 39); nil without it, and from an older server.
    var runningForm: RunningForm?
    var weather: Weather?
    var description: String?
    var notes: String?
    /// The AI coach's analysis, as plain text with blank lines between its paragraphs; nil when Headwind has not analysed it.
    var kudos: String?
    /// The coach writes the analysis of this new activity now (api 25), thus there is nothing to press yet.
    var analysing: Bool?
    /// It has a recording to cut the start or the end off (CropView, api 25); nil from an older server, which has no such endpoint.
    var canCrop: Bool?
    var track: [[Double]]?
    /// Where each point of the track is in the recording, as Point.i (api 42); nil from an older server.
    var trackI: [Double]?
    /// The Zwift world a virtual ride's track is in (services/zwift), to draw it over that world's map; nil for a real ride.
    var zwiftWorld: ZwiftWorld?
    /// The route of Zwift it was on (api 35); nil when the server can't tell.
    var zwiftRoute: ZwiftRoute?
    var series: Series?
    var photos: [Photo]?
    /// When a photo in the phone's library was taken during it (api 34); nil for a friend's, one with no length, and from an older server.
    var photoSpan: PhotoSpan?
    /// Its segment efforts in the order done, as the web page's segment table has them; nil where the web shows none (Segments switched off, no
    /// map, a sport with no segments) and from an older server.
    var segments: [SegmentEffort]?
    /// How the efforts' speed reads: speed, pace or swim (Units.rate(metresPerSecond:style:)).
    var segmentRate: String?
    /// What was checked on your own activity that wants an answer or can be undone (api 9): empty for a friend's, nil from an older server.
    var findings: [Finding]?
    /// Its history, newest first (api 17): what the checks changed and what you answered; nil from an older server.
    var changes: [ActivityChange]?
    /// Who it was done with, longest together first (api 10): found from the tracks on the server (services/together.py). Nil from an older
    /// server.
    var with: [Companion]?
    /// The colour of its athlete's line (api 11, PersonColour): "accent" for the owner's; nil from an older server.
    var trackColour: String?

    /// The analysis to show, as on the web: only on your own activity, with the AI coach on in Settings, and when there is a text.
    func analysis(coachOn: Bool) -> String? {
        guard coachOn, own != false, let text = kudos?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty else { return nil }
        return text
    }

    /// Where on the map a place in the recording is, as [lat, lng]; nil with no track, and from an older server.
    func spot(_ place: Double) -> [Double]? {
        guard let track, let trackI, trackI.count == track.count else { return nil }
        return ChartPlace.nearest(trackI, to: place).map { track[$0] }
    }

    /// Another athlete's activity done together with this one.
    struct Companion: Decodable, Identifiable {
        var activityId: String
        var riderId: Int?
        var rider: String?
        /// True when it's the phone's athlete's own (on a friend's activity).
        var own: Bool?
        var sharedS: Double?
        var sharedM: Double?
        /// "Together for 1 h 10 of 2 h 05" when only part of it was; nil when it was all of it.
        var text: String?
        /// Their colour (api 11, PersonColour) and their track, drawn over this one's on its map.
        var colour: String?
        var track: [[Double]]?
        var id: String { activityId }
    }

    struct SegmentEffort: Decodable, Identifiable {
        var id: Int
        var segmentId: Int
        var name: String
        var distanceM: Double?
        var elapsedS: Double
        var avgSpeedMps: Double?
        var pr: Bool?
        /// A close match whose time is estimated, shown with ≈.
        var approx: Bool?
        /// Which time round, when the segment was done more than once on this activity.
        var lap: Int?
        /// Against the effort before: an earlier lap, else the last time on the segment.
        var trend: Trend?
        /// The other riders' fastest that day, fastest first.
        var rivals: [Rival]?
    }

    struct Trend: Decodable {
        /// up is faster, down slower, flat the same.
        var dir: String
        var deltaS: Double
    }

    struct Rival: Decodable, Identifiable {
        var name: String
        var elapsedS: Double
        var pr: Bool?
        var trend: Trend?
        var id: String { name }
    }

    struct RunningForm: Decodable {
        var strideM: Double?
        var contactMs: Double?
        var oscillationCm: Double?
    }

    struct Weather: Decodable {
        var summary: String?
        var tempC: Double?
        var windKph: Double?
        var rainMm: Double?
    }

    struct Series: Decodable {
        var elevation: [Point]?
        var speed: [Point]?
        var heartrate: [Point]?
        var watts: [Point]?
    }

    struct Point: Decodable, Identifiable, Equatable {
        /// Metres along, or the place in the recording if it has no distance.
        var d: Double
        var v: Double
        /// The place in the recording (api 42); nil from an older server.
        var i: Double?
        var id: Double { d }
        /// What the charts of one activity have in common: two points with the same place are the same moment.
        var place: Double { i ?? d }
    }

    /// In milliseconds since 1970, with a few minutes on each side.
    struct PhotoSpan: Decodable, Equatable, Sendable {
        var fromMs: Int
        var toMs: Int
    }

    struct Photo: Decodable, Identifiable, Hashable {
        var id: Int
        var caption: String?
        var url: String
        /// For a video, a frame of it (api 33); nil from an older server, and for one that it can't decode.
        var thumbUrl: String?
        /// A video from a Strava export (api 21, for a request with videos=1); nil from an older server, which sends the pictures only.
        var video: Bool?
        /// Where it's pinned on the activity's map, or nil for nowhere; placedBy is "exif", "time" or "manual" (services/photos.place).
        var lat: Double?
        var lng: Double?
        var placedBy: String?
        /// When it was taken, in milliseconds since 1970 (api 34); nil when the server doesn't know.
        var takenMs: Int?
        /// On a friend's activity (api 23): fetched from their Headwind each time, to look at and not to keep. nil from an older server.
        var friend: Bool?

        var isFriends: Bool { friend == true }
        var isVideo: Bool { video == true }
        var noun: String { isVideo ? "video" : "photo" }
        /// What VoiceOver calls it: its caption, saying so when it's a video.
        var spoken: String { isVideo ? caption.map { "Video: \($0)" } ?? "Video" : caption ?? "Photo" }

        /// "photos", "videos" or "photos and videos", for what's in `these`.
        static func nouns(_ these: [Photo]) -> String {
            let videos = these.filter(\.isVideo).count
            return videos == 0 ? "photos" : videos == these.count ? "videos" : "photos and videos"
        }
    }

    /// A Zwift world: its map (GET /api/v1/zwift/<slug>.png) covers `bounds` exactly, [[south, west], [north, east]].
    struct ZwiftWorld: Decodable {
        var slug: String
        var name: String
        var bounds: [[Double]]
        var url: String
        var credit: String?
    }

    /// A route of Zwift, in the server's words: "Volcano Flat · 3 laps".
    struct ZwiftRoute: Decodable {
        var text: String
    }
}

/// Something checked on an activity, with the answers it allows (api 9): GET /api/v1/activities/<id>'s findings, answered at
/// POST /api/v1/activities/<id>/findings/<kind>/<answer>. Every kind has the same title, text and answers, so FindingsCard shows one it doesn't
/// know; a kind it knows adds its own part: `climb` (services/elevation.finding, the climb checked against the map's) and `uplift`
/// (services/checks/uplift.finding, the climbs a lift or van may have done).
struct Finding: Decodable, Identifiable, Hashable {
    var kind: String
    /// A question waiting for an answer; false once answered in a way that can be undone.
    var waiting: Bool
    var canRevert: Bool?
    var title: String
    var text: String?
    var answers: [Answer]
    var climb: Climb?
    var uplift: Uplift?
    /// Where it is, to pick out on the map and the charts (api 17): a climb's stretches, a spike's readings, an uplift day's climbs in order.
    var show: [Place]?
    var id: String { kind }

    /// `fromD` to `toD` on the charts (ActivityDetail.Point.d), `line` the track there: empty with no GPS.
    struct Place: Decodable, Hashable {
        var label: String
        var fromD: Double
        var toD: Double
        var line: [[Double]]
    }

    /// What an answer takes (sent back as {"input": ...}): "lifts", the climbs to tick, or "datetime", a local date and time. The app asks for
    /// those with no default with ?inputs=1 (api 13).
    struct Input: Decodable, Hashable {
        var type: String
        var label: String?
        var options: [Lift]?
    }

    struct Lift: Decodable, Hashable {
        /// Seconds into the activity.
        var t0: Double
        var t1: Double
        var gainM: Double?
        var ticked: Bool?
    }

    struct Uplift: Decodable, Hashable {
        var snow: Bool?
        var climbs: [Climb]

        struct Climb: Decodable, Hashable {
            var t0: Double
            var secs: Double?
            /// "fast", "power", "resting", "no pedalling" or "no fix" for one that looks like a lift.
            var why: String?
        }
    }

    struct Answer: Decodable, Identifiable, Hashable {
        /// The path's last part: for a climb "stretches", "ground", "keep" or "revert".
        var id: String
        var label: String
        /// Asked before it's sent, when there's one.
        var confirm: String?
        var input: Input?
    }

    struct Climb: Decodable, Hashable {
        /// The recording's climb: as the check measured it while it waits, as it was saved once fixed.
        var recordedM: Double?
        /// The ground's along the track, from the map.
        var mapM: Double?
        /// With only the stretches fixed; nil when there are none.
        var patchedM: Double?
        /// The heights in use: "recorded", "patched" (the stretches from the map) or "ground".
        var source: String?
        var stretches: [Stretch]

        struct Stretch: Decodable, Hashable {
            var startM: Double
            var endM: Double
            /// How far the recording is off there, against the recording around the stretch: too high when positive.
            var peakM: Double
            var extraM: Double?
        }
    }
}

/// What POST /api/v1/activities/<id>/findings/<kind>/<answer> replies: the climb now and the activity's findings after the answer.
struct FindingReply: Decodable {
    var id: String
    var elevM: Double?
    var findings: [Finding]
}

/// An answer's body: {"input": ...} for one that takes an input, {} for the rest.
struct FindingAnswerBody: Encodable, Hashable {
    enum Input: Encodable, Hashable {
        case lifts([Tick])
        /// "2026-10-20T18:30", the wall clock where it happened.
        case datetime(String)

        func encode(to encoder: Encoder) throws {
            var c = encoder.singleValueContainer()
            switch self {
            case .lifts(let ticks): try c.encode(ticks)
            case .datetime(let when): try c.encode(when)
            }
        }
    }

    struct Tick: Encodable, Hashable {
        var t0: Double
        var t1: Double
        var ticked: Bool
    }

    var input: Input?
}

/// One line of an activity's history (api 17, services/phone_checks.changes), in words ready to show.
struct ActivityChange: Decodable, Identifiable, Hashable {
    var id: Int
    var kind: String
    var what: String
    var figures: [Figure]
    /// "You chose this, 24 Oct 2026, 14:05", or "Done automatically, ...".
    var note: String
    var undone: Bool
    var canUndo: Bool
    /// The later change to undo first, when that's what is in the way.
    var blockedBy: String?

    struct Figure: Decodable, Hashable {
        var column: String
        var label: String
        var before: String
        var after: String
    }
}

/// GET /api/v1/findings (api 17): the activities with something to check, newest first, a page at a time.
struct ToCheckPage: Decodable {
    var total: Int
    /// What waits, by kind, whatever kind the page is of.
    var counts: [Count]
    var items: [Item]

    struct Count: Decodable, Hashable, Identifiable {
        var kind: String
        var n: Int
        var text: String
        var id: String { kind }
    }

    struct Item: Decodable, Identifiable {
        var id: String
        var name: String?
        var sport: String?
        var label: String?
        var group: String?
        var date: String
        var distanceM: Double?
        var movingS: Double?
        var elevM: Double?
        var city: String?
        var findings: [Found]

        struct Found: Decodable, Hashable {
            var kind: String
            var title: String
            /// What was found, in figures; nil when the title says it all.
            var says: String?
        }

        var activity: ActivityItem {
            ActivityItem(id: id, name: name, sport: sport, label: label, group: group, date: date, distanceM: distanceM, movingS: movingS,
                         elevM: elevM, city: city)
        }
    }
}

/// GET /api/v1/gallery (api 31): a page of the photos and videos of your activities, the newest activity first. `after` asks for the next page,
/// and is nil at the end. The rest comes with the first page only: how many match, the filters that are on, and what each filter offers.
struct GalleryPage: Decodable {
    var items: [Item]
    var after: String?
    var photos: Int?
    var videos: Int?
    var sport: String?
    var year: String?
    var show: String?
    /// Empty when there are no photos at all.
    var sportChoices: [ListChoiceGroup]?
    var years: [String]?
    var showChoices: [ListChoice]?

    struct Item: Decodable, Identifiable {
        var photo: ActivityDetail.Photo
        var activity: ActivityItem
        var id: Int { photo.id }

        /// What VoiceOver calls it: its caption, else the activity it's from.
        var spoken: String { photo.caption == nil ? "\(photo.spoken) from \(activity.title)" : photo.spoken }
    }

    /// The items of one month, "2026-10", or "" for activities without a date.
    struct Month: Identifiable {
        var id: String
        var items: [Item]
    }

    /// The items in their order, by month.
    static func months(_ items: [Item]) -> [Month] {
        items.reduce(into: []) { months, item in
            let key = String(item.activity.date.prefix(7))
            if months.last?.id == key { months[months.count - 1].items.append(item) } else { months.append(Month(id: key, items: [item])) }
        }
    }

    /// "1,204 photos and 1 video", in words as on the web.
    static func counted(photos: Int, videos: Int) -> String {
        var parts: [String] = []
        if photos > 0 || videos == 0 { parts.append("\(photos.formatted()) \(photos == 1 ? "photo" : "photos")") }
        if videos > 0 { parts.append("\(videos.formatted()) \(videos == 1 ? "video" : "videos")") }
        return parts.joined(separator: " and ")
    }
}

/// GET /api/v1/activities/<id>/matched (api 8): the activity against the others on its route, as the web page's Same route card has it
/// (services/matched.compare). `matched` is nil when it has no route or nobody else has been that way.
struct SameRouteReply: Decodable {
    var matched: SameRoute?
}

struct SameRoute: Decodable {
    /// How many times this way, this one too.
    var total: Int
    /// 1 for the quickest moving time.
    var rank: Int
    /// The date of the first time ("2026-10-01").
    var first: String
    /// The middle moving time of the `recentCount` before this one, and this one's against it (below 0 is quicker); nil the first time.
    var medianS: Double?
    var deltaS: Double?
    /// How many of those this one beat.
    var wins: Int
    var recentCount: Int
    var best: Best
    /// Every time, oldest first, for the chart.
    var series: [Point]
    /// The times before this one, newest first; the first time, the ones since.
    var recent: [Other]

    struct Best: Decodable {
        var id: String
        var date: String
        var movingS: Double
    }

    struct Point: Decodable, Identifiable {
        var id: String
        var date: String
        var movingS: Double
        var speedMps: Double?
        var current: Bool
    }

    struct Other: Decodable, Identifiable {
        var id: String
        var name: String?
        var sport: String?
        var date: String
        var distanceM: Double?
        var movingS: Double
        /// How the wind blew along the way ("headwind", "tailwind", ...) when the weather was looked up.
        var wind: String?
    }
}

/// GET /api/v1/health: what Apple Health has sent, per metric.
struct HealthSummary: Decodable {
    var metrics: [String: Metric?]

    struct Metric: Decodable {
        var last: String?
        var days: Int
    }
}


/// Two activities done together side by side (GET /api/v1/activities/<id>/together/<other>, api 11; services/together.side_by_side), as the
/// web's compare view: every second on the first one's clock (0 at its start; clockS is that start's second of the local day).
struct Together: Decodable {
    var stretches: [Stretch]
    var clockS: Double
    /// The moments the speed and heart rate are given at.
    var grid: [Double]
    /// How speed reads: "speed", "pace" or "swim" (Units.rate(metresPerSecond:style:)).
    var style: String?
    /// This activity's athlete, then the other's.
    var people: [Person]

    struct Stretch: Decodable {
        var fromS: Double
        var toS: Double
        var secs: Double
    }

    struct Person: Decodable, Identifiable {
        var activityId: String
        var activityName: String?
        var sport: String?
        var riderId: Int?
        var rider: String?
        var own: Bool?
        var colour: String?
        var track: [[Double]]
        var trackS: [Double]
        /// Metres a second at each grid moment, nil where they weren't recording.
        var speed: [Double?]
        /// Beats a minute at each grid moment; nil without a heart rate.
        var hr: [Double?]?
        /// Over the stretches together.
        var distM: Double?
        var secs: Double?
        var avgMps: Double?
        var avgHr: Double?
        var maxHr: Double?
        var id: String { activityId }
    }

    var sharedS: Double { stretches.reduce(0) { $0 + $1.secs } }

    /// Where a person was at second s, as [lat, lng]; nil when they did not record within a minute of it.
    func spot(_ person: Person, at s: Double) -> [Double]? {
        guard let k = ChartPlace.nearest(person.trackS, to: s), abs(person.trackS[k] - s) <= 60, k < person.track.count else { return nil }
        return person.track[k]
    }

    func together(_ s: Double) -> Bool { stretches.contains { s >= $0.fromS && s <= $0.toS } }

    /// The times in the charts' range when they were apart: before, between and after the stretches.
    var apart: [(Double, Double)] {
        guard let first = grid.first, let last = grid.last else { return [] }
        var out: [(Double, Double)] = [], prev = first
        for w in stretches {
            if w.fromS > prev { out.append((prev, w.fromS)) }
            prev = max(prev, w.toS)
        }
        if prev < last { out.append((prev, last)) }
        return out
    }

    /// "10:42": second s on the clock.
    func clock(_ s: Double) -> String {
        let c = ((Int(clockS + s.rounded()) % 86400) + 86400) % 86400
        return String(format: "%02d:%02d", c / 3600, (c % 3600) / 60)
    }
}

/// The same point on all the charts of a page and on its map, as on the web (static/js/chart_link.js).
enum ChartPlace {
    /// The index of the value nearest to `at` in a list that never falls; nil for an empty one.
    static func nearest(_ values: [Double], to at: Double) -> Int? {
        guard !values.isEmpty else { return nil }
        var low = 0, high = values.count
        while low < high {
            let middle = (low + high) / 2
            if values[middle] < at { low = middle + 1 } else { high = middle }
        }
        if low == 0 { return 0 }
        return low == values.count || at - values[low - 1] <= values[low] - at ? low - 1 : low
    }

    /// The point of a chart at a place in the recording. Nil where the chart has none near: past its ends, or while its sensor gave no value.
    static func on(_ points: [ActivityDetail.Point], _ place: Double) -> ActivityDetail.Point? {
        guard let k = nearest(points.map(\.place), to: place), let first = points.first, let last = points.last else { return nil }
        let step = (last.place - first.place) / Double(max(points.count - 1, 1))
        return abs(points[k].place - place) <= 2 * step ? points[k] : nil
    }

    /// False for a recording with no distance, whose points have only their place.
    static func hasDistance(_ points: [ActivityDetail.Point]) -> Bool { points.contains { $0.i == nil || $0.i != $0.d } }
}
