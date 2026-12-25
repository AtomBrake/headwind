import Foundation

/// What a recording is, chosen before Start and locked once recording. The raw value is what's stored on the device (journal, recordings, Watch
/// metadata); `serverSport` is the server's name for it (services/sports.TREE, which tests/test_watch_sports.py compares with these).
///
/// Most sports record a GPS track and go up as GPX. The rest (an indoor ride, a treadmill, a pool swim, the gym, a court) are timed only: they go
/// to POST /api/v1/activities with their time, distance (where the Watch measures one) and calories.
enum Sport: String, Codable, CaseIterable, Identifiable, Sendable {
    case ride = "Ride"
    case ebike = "EBikeRide"
    case run = "Run"
    case walk = "Walk"
    case hike = "Hike"
    case indoorRide = "VirtualRide"
    case treadmill = "VirtualRun"
    case poolSwim = "Swim"
    case openWaterSwim = "OpenWaterSwim"
    case strength = "Strength"
    case hiit = "HIIT"
    case yoga = "Yoga"
    // The rest of the web's list (services/sports.TREE), which the Watch records and the iPhone doesn't offer yet.
    case gravelRide = "GravelRide"
    case mountainBikeRide = "MountainBikeRide"
    case eMountainBikeRide = "EMountainBikeRide"
    case trailRun = "TrailRun"
    case surf = "Surf"
    case kitesurf = "Kitesurf"
    case wingfoil = "Wingfoil"
    case windsurf = "Windsurf"
    case sail = "Sail"
    case standUpPaddle = "StandUpPaddle"
    case kayak = "Kayak"
    case canoe = "Canoe"
    case row = "Row"
    case indoorRow = "VirtualRow"
    case paddle = "Paddle"
    case waterSport = "WaterSport"
    case alpineSki = "AlpineSki"
    case backcountrySki = "BackcountrySki"
    case nordicSki = "NordicSki"
    case snowboard = "Snowboard"
    case snowshoe = "Snowshoe"
    case ski = "Ski"
    case pilates = "Pilates"
    case elliptical = "Elliptical"
    case stairStepper = "StairStepper"
    case workout = "Workout"
    case tennis = "Tennis"
    case padel = "Padel"
    case pickleball = "Pickleball"
    case squash = "Squash"
    case badminton = "Badminton"
    case racquetball = "Racquetball"
    case tableTennis = "TableTennis"
    case climb = "Climb"
    case golf = "Golf"
    case iceSkate = "IceSkate"
    case inlineSkate = "InlineSkate"
    case skate = "Skate"
    case other = "Other"

    var id: Self { self }

    var title: String {
        switch self {
        case .ride: "Ride"
        case .ebike: "E-bike ride"
        case .run: "Run"
        case .walk: "Walk"
        case .hike: "Hike"
        case .indoorRide: "Indoor ride"
        case .treadmill: "Indoor run"
        case .poolSwim: "Pool swim"
        case .openWaterSwim: "Open-water swim"
        case .strength: "Strength"
        case .hiit: "HIIT"
        case .yoga: "Yoga"
        case .gravelRide: "Gravel ride"
        case .mountainBikeRide: "Mountain bike ride"
        case .eMountainBikeRide: "E-mountain bike ride"
        case .trailRun: "Trail run"
        case .surf: "Surf"
        case .kitesurf: "Kitesurf"
        case .wingfoil: "Wingfoil"
        case .windsurf: "Windsurf"
        case .sail: "Sail"
        case .standUpPaddle: "Stand-up paddle"
        case .kayak: "Kayak"
        case .canoe: "Canoe"
        case .row: "Row"
        case .indoorRow: "Indoor row"
        case .paddle: "Paddle"
        case .waterSport: "Water sport"
        case .alpineSki: "Alpine ski"
        case .backcountrySki: "Backcountry ski"
        case .nordicSki: "Nordic ski"
        case .snowboard: "Snowboard"
        case .snowshoe: "Snowshoe"
        case .ski: "Ski"
        case .pilates: "Pilates"
        case .elliptical: "Elliptical"
        case .stairStepper: "Stair stepper"
        case .workout: "Workout"
        case .tennis: "Tennis"
        case .padel: "Padel"
        case .pickleball: "Pickleball"
        case .squash: "Squash"
        case .badminton: "Badminton"
        case .racquetball: "Racquetball"
        case .tableTennis: "Table tennis"
        case .climb: "Climb"
        case .golf: "Golf"
        case .iceSkate: "Ice skate"
        case .inlineSkate: "Inline skate"
        case .skate: "Skate"
        case .other: "Other"
        }
    }

    /// The end of the activity's name: "Morning Ride", "Evening E-bike Ride", "Night Run", "Morning Swim".
    var nameWord: String {
        switch self {
        case .ride: "Ride"
        case .ebike: "E-bike Ride"
        case .run: "Run"
        case .walk: "Walk"
        case .hike: "Hike"
        case .indoorRide: "Indoor Ride"
        case .treadmill: "Indoor Run"
        case .poolSwim, .openWaterSwim: "Swim"
        case .strength: "Strength Session"
        case .hiit: "HIIT"
        case .yoga: "Yoga"
        case .other: "Activity"
        default: title.split(separator: " ").map { $0.prefix(1).uppercased() + $0.dropFirst() }.joined(separator: " ")     // "Trail Run", "Stand-up Paddle"
        }
    }

    var systemImage: String {
        switch self {
        case .ride: "bicycle"
        case .ebike: "bolt.fill"
        case .run: "figure.run"
        case .walk: "figure.walk"
        case .hike: "figure.hiking"
        case .indoorRide: "figure.indoor.cycle"
        case .treadmill: "figure.run.circle"
        case .poolSwim: "figure.pool.swim"
        case .openWaterSwim: "figure.open.water.swim"
        case .strength: "figure.strengthtraining.traditional"
        case .hiit: "figure.highintensity.intervaltraining"
        case .yoga: "figure.yoga"
        case .gravelRide: "figure.outdoor.cycle"
        case .mountainBikeRide: "mountain.2.fill"
        case .eMountainBikeRide: "bolt.circle.fill"
        case .trailRun: "figure.run"
        case .surf: "figure.surfing"
        case .kitesurf: "wind"
        case .wingfoil: "wind"
        case .windsurf: "wind"
        case .sail: "figure.sailing"
        case .standUpPaddle: "figure.rower"
        case .kayak: "figure.rower"
        case .canoe: "figure.rower"
        case .row: "figure.rower"
        case .indoorRow: "figure.rower"
        case .paddle: "figure.rower"
        case .waterSport: "figure.water.fitness"
        case .alpineSki: "figure.skiing.downhill"
        case .backcountrySki: "figure.skiing.crosscountry"
        case .nordicSki: "figure.skiing.crosscountry"
        case .snowboard: "figure.snowboarding"
        case .snowshoe: "snowflake"
        case .ski: "figure.skiing.downhill"
        case .pilates: "figure.pilates"
        case .elliptical: "figure.elliptical"
        case .stairStepper: "figure.stair.stepper"
        case .workout: "figure.mixed.cardio"
        case .tennis: "figure.tennis"
        case .padel: "figure.tennis"
        case .pickleball: "figure.pickleball"
        case .squash: "figure.squash"
        case .badminton: "figure.badminton"
        case .racquetball: "figure.racquetball"
        case .tableTennis: "figure.table.tennis"
        case .climb: "figure.climbing"
        case .golf: "figure.golf"
        case .iceSkate: "figure.skating"
        case .inlineSkate: "figure.skating"
        case .skate: "figure.skating"
        case .other: "figure.mixed.cardio"
        }
    }

    /// The server's sport name (services/sports.py). Both swims go up as a Swim, which every server takes, unless the server lists them
    /// apart (RideSummary.listedSport).
    var serverSport: String {
        switch self {
        case .openWaterSwim: "Swim"
        default: rawValue
        }
    }

    /// Rides have a bike.
    var isRide: Bool { [.ride, .ebike, .indoorRide, .gravelRide, .mountainBikeRide, .eMountainBikeRide].contains(self) }

    /// Records a GPS track, written as GPX. The others are timed only.
    var usesGPS: Bool {
        switch self {
        case .indoorRide, .treadmill, .poolSwim, .strength, .hiit, .yoga, .pilates, .elliptical, .stairStepper, .workout, .indoorRow,
             .tennis, .padel, .pickleball, .squash, .badminton, .racquetball, .tableTennis, .climb, .other: false
        default: true
        }
    }

    /// Has a distance at all. Of the timed-only ones, an indoor ride has one only from a sensor, a treadmill and a pool swim from the Watch.
    var hasDistance: Bool { usesGPS || [.indoorRide, .treadmill, .poolSwim].contains(self) }

    var isSwim: Bool { self == .poolSwim || self == .openWaterSwim }

    /// On foot: pace per km or mile.
    var isOnFoot: Bool { [.run, .trailRun, .walk, .hike, .treadmill].contains(self) }

    /// What the iPhone's Record screen offers. No swims: it stays on the side of the pool. A treadmill or indoor ride is a timer there.
    var phoneCanRecord: Bool {
        [.ride, .ebike, .run, .walk, .hike, .indoorRide, .treadmill, .strength, .hiit, .yoga].contains(self)
    }

    /// What the iPhone records it as: itself, else the nearest it offers (a gravel ride is a ride), or nil.
    var onPhone: Sport? {
        if phoneCanRecord { return self }
        switch self {
        case .eMountainBikeRide: return .ebike
        case .gravelRide, .mountainBikeRide: return .ride
        case .trailRun: return .run
        case .workout: return .strength
        default: return nil
        }
    }

    static var phoneSports: [Sport] { allCases.filter(\.phoneCanRecord) }

    /// The GPX <type>, which services/parser.py _SPORT_MAP turns back into this sport. Only GPS sports are written as GPX.
    var gpxType: String {
        switch self {
        case .ride: "cycling"
        case .ebike: "ebike"
        case .run: "running"
        case .walk: "walking"
        case .hike: "hiking"
        case .indoorRide: "vride"
        case .treadmill: "virtualrun"
        case .poolSwim, .openWaterSwim: "swimming"
        case .strength: "strength_training"
        case .hiit: "hiit"
        case .yoga: "yoga"
        default: rawValue          // services/sports.from_type reads the server's own names back
        }
    }

    /// Unknown or missing values (an older app's recording, a sport this build doesn't know) are rides, as every recording used to be.
    init(stored raw: String?) {
        self = raw.flatMap(Sport.init(rawValue:)) ?? .ride
    }

    /// The sport for a name in the server's list. Its plain "Swim" is none: the Watch must know whether it's in a pool or open water.
    init?(listed name: String) {
        guard name != "Swim", let sport = name == "PoolSwim" ? Sport.poolSwim : Sport(rawValue: name) else { return nil }
        self = sport
    }
}

/// A family of sports and the sports in it, from /ping (routes/api_v1.py ping, services/sports.TREE): the list every sport menu of the web
/// shows. The phone passes it on to the Watch, whose list is this one, in its order and words.
struct SportFamily: Codable, Equatable, Identifiable, Sendable {
    struct Item: Codable, Equatable, Sendable {
        /// The server's name ("AlpineSki"), and what a menu under the family calls it ("Alpine ski"; "Road ride" for a Ride).
        var sport: String
        var label: String
        /// Nil for one this version can't record.
        var recordAs: Sport? { Sport(listed: sport) }
    }

    var key: String
    var label: String
    var icon: String
    var sports: [Item]

    var id: String { key }

    /// The families with only what can be recorded, those with nothing left out.
    static func recordable(_ families: [SportFamily]) -> [SportFamily] {
        families.compactMap { f in
            var f = f
            f.sports.removeAll { $0.recordAs == nil }
            return f.sports.isEmpty ? nil : f
        }
    }

    /// Before the phone has sent a list, and with a server too old to have one: only the sports that every server takes.
    static let builtIn: [SportFamily] = [
        SportFamily(key: "ride", label: "Rides", icon: "🚴", sports: [Item(sport: "Ride", label: "Road ride"), Item(sport: "EBikeRide", label: "E-bike ride"),
                                                                      Item(sport: "VirtualRide", label: "Indoor ride")]),
        SportFamily(key: "run", label: "Runs", icon: "🏃", sports: [Item(sport: "Run", label: "Run"), Item(sport: "VirtualRun", label: "Indoor run")]),
        SportFamily(key: "walk", label: "Walks and hikes", icon: "🥾", sports: [Item(sport: "Walk", label: "Walk"), Item(sport: "Hike", label: "Hike")]),
        SportFamily(key: "swim", label: "Swims", icon: "🏊", sports: [Item(sport: "PoolSwim", label: "Pool swim"),
                                                                      Item(sport: "OpenWaterSwim", label: "Open-water swim")]),
        SportFamily(key: "gym", label: "Gym sessions", icon: "🏋️", sports: [Item(sport: "Strength", label: "Strength"), Item(sport: "HIIT", label: "HIIT"),
                                                                             Item(sport: "Yoga", label: "Yoga")]),
    ]
}

/// Icons and groups for any sport the server sends (an activity from Garmin, Strava or Apple Health: a paddle, a ski day), the way
/// services/sports.py icon() and stat_group() read them. The app records only `Sport`, but shows everything.
enum ActivitySport {
    static func systemImage(_ sport: String?) -> String {
        if let known = sport.flatMap(Sport.init(rawValue:)) { return known.systemImage }
        let s = (sport ?? "").lowercased()
        if s.isEmpty || s.contains("ride") || s.contains("cycl") { return s.contains("virtual") || s.contains("indoor") ? "figure.indoor.cycle" : "bicycle" }
        if s.contains("run") { return "figure.run" }
        if s.contains("swim") { return "figure.pool.swim" }
        if s.contains("surf") { return "figure.surfing" }
        if s.contains("paddl") || s.contains("kayak") || s.contains("canoe") || s.contains("row") || s.contains("water") { return "figure.rower" }
        if s.contains("ski") { return "figure.skiing.downhill" }
        if s.contains("skat") { return "figure.skating" }
        if s.contains("golf") { return "figure.golf" }
        if s.contains("climb") { return "figure.climbing" }
        if s.contains("walk") || s.contains("hike") || s.contains("snowshoe") { return "figure.walk" }
        if s.contains("yoga") { return "figure.yoga" }
        if s.contains("strength") || s.contains("weight") { return "figure.strengthtraining.traditional" }
        if s.contains("hiit") { return "figure.highintensity.intervaltraining" }
        return "figure.mixed.cardio"
    }

    /// The system image for a stat group: 'ride', 'foot', 'swim', or a sport's own name.
    static func groupImage(_ key: String) -> String {
        switch key {
        case "ride": "bicycle"
        case "foot": "figure.run"
        case "swim": "figure.pool.swim"
        default: systemImage(key)
        }
    }

    /// services/sports.stat_group: 'ride', 'foot', 'swim', or the sport itself.
    static func group(_ sport: String?) -> String {
        let s = (sport ?? "").lowercased()
        if s.isEmpty || s.contains("ride") || s.contains("cycl") { return "ride" }
        let squashed = s.filter(\.isLetter)
        if ["walk", "run", "hike", "trailrun", "virtualrun"].contains(squashed) { return "foot" }
        if squashed.contains("swim") { return "swim" }
        return sport ?? ""
    }
}

/// One of the rider's bikes, from /ping (routes/api_v1.py _bikes). The phone keeps the last list with the ping info, so the
/// picker works offline, and passes it on to the Watch.
struct Bike: Codable, Equatable, Identifiable, Sendable {
    var id: Int
    var name: String
    var kind: String?
    var isDefault: Bool?
    /// The kinds of ride it's the default for, as the server keys them ("EBikeRide", "VirtualRide", "Commute"); nil from a server before
    /// per-sport defaults.
    var defaultFor: [String]?

    var isEbike: Bool { kind == "ebike" }

    /// The bike to record a sport on: the one last chosen for that sport if it's still in the list, else the one the server would give the
    /// sport (services/gear.pick_bike: the sport's own default, else the rider's default bike), else none.
    static func pick(_ chosen: Int?, from bikes: [Bike], for sport: Sport) -> Int? {
        if let chosen, bikes.contains(where: { $0.id == chosen }) { return chosen }
        return bikes.first { ($0.defaultFor ?? []).contains(sport.gearKey) }?.id ?? bikes.first { $0.isDefault == true }?.id
    }

    // WatchConnectivity application context must be property-list types.
    var dictionary: [String: Any] {
        var d: [String: Any] = ["id": id, "name": name, "default": isDefault ?? false]
        if let kind { d["kind"] = kind }
        if let defaultFor { d["defaultFor"] = defaultFor }
        return d
    }

    init(id: Int, name: String, kind: String? = nil, isDefault: Bool? = nil, defaultFor: [String]? = nil) {
        self.id = id
        self.name = name
        self.kind = kind
        self.isDefault = isDefault
        self.defaultFor = defaultFor
    }

    init?(dictionary d: [String: Any]) {
        guard let id = d["id"] as? Int, let name = d["name"] as? String else { return nil }
        self.init(id: id, name: name, kind: d["kind"] as? String, isDefault: d["default"] as? Bool, defaultFor: d["defaultFor"] as? [String])
    }
}

/// Shoes, a wetsuit or other kit that isn't a bike (services/kit.py), from /ping (routes/api_v1.py _kit, api 8), for the kit picker beside the
/// bike picker. Passed on to the Watch as bikes are.
struct Kit: Codable, Equatable, Identifiable, Sendable {
    var id: Int
    var name: String
    var kind: String?
    /// The sports whose new activities the server gives it ("Run", "VirtualRun", "Swim", and "Commute"), its family fallback worked out.
    var defaultFor: [String]?

    /// The item to record a sport in: the one last chosen for that sport if it's still in the list, else the server's for the sport, else none.
    static func pick(_ chosen: Int?, from kit: [Kit], for sport: Sport) -> Int? {
        if let chosen, kit.contains(where: { $0.id == chosen }) { return chosen }
        // A server that tells the two swims apart can have a wetsuit for one of them; an older one has only a Swim's.
        let own = sport == .poolSwim ? "PoolSwim" : sport.rawValue
        return [own, sport.gearKey].lazy.compactMap { key in kit.first { ($0.defaultFor ?? []).contains(key) }?.id }.first
    }

    /// Whether the kit picker shows for a sport: never for a ride (it has a bike), always for one on foot or in the water, and for the rest
    /// (strength, yoga) only when the rider has kit for it.
    static func picker(for sport: Sport, kit: [Kit]) -> Bool {
        guard !sport.isRide, !kit.isEmpty else { return false }
        return sport.hasDistance || kit.contains { ($0.defaultFor ?? []).contains(sport.gearKey) }
    }

    var dictionary: [String: Any] {
        var d: [String: Any] = ["id": id, "name": name]
        if let kind { d["kind"] = kind }
        if let defaultFor { d["defaultFor"] = defaultFor }
        return d
    }

    init(id: Int, name: String, kind: String? = nil, defaultFor: [String]? = nil) {
        self.id = id
        self.name = name
        self.kind = kind
        self.defaultFor = defaultFor
    }

    init?(dictionary d: [String: Any]) {
        guard let id = d["id"] as? Int, let name = d["name"] as? String else { return nil }
        self.init(id: id, name: name, kind: d["kind"] as? String, defaultFor: d["defaultFor"] as? [String])
    }
}

extension Sport {
    /// The sport as the server keeps a default bike or kit under it (services/kit.sport_key): its server name, letters and digits only.
    var gearKey: String { serverSport.filter { $0.isLetter || $0.isNumber } }
}

/// The last sport, and the bike or kit chosen for each sport, on this device, so the pickers start where the user left them.
struct RecordChoices {
    var defaults: UserDefaults = .standard
    private static let sportKey = "record-sport", bikeKey = "record-bike", kitKey = "record-kit", lapKey = "record-pool-length"

    var sport: Sport {
        get { Sport(stored: defaults.string(forKey: Self.sportKey)) }
        nonmutating set { defaults.set(newValue.rawValue, forKey: Self.sportKey) }
    }

    /// The bike last chosen for this sport; nil until one is (the picker then starts on the server's for the sport).
    func bike(for sport: Sport) -> Int? { defaults.object(forKey: "\(Self.bikeKey)-\(sport.rawValue)") as? Int }

    func setBike(_ id: Int?, for sport: Sport) { defaults.set(id, forKey: "\(Self.bikeKey)-\(sport.rawValue)") }

    /// The kit last chosen for this sport; nil until one is.
    func kit(for sport: Sport) -> Int? { defaults.object(forKey: "\(Self.kitKey)-\(sport.rawValue)") as? Int }

    func setKit(_ id: Int?, for sport: Sport) { defaults.set(id, forKey: "\(Self.kitKey)-\(sport.rawValue)") }

    /// The pool's length in metres for a pool swim (the Watch counts lengths), 25 unless chosen.
    var poolLength: Double {
        get { (defaults.object(forKey: Self.lapKey) as? Double) ?? 25 }
        nonmutating set { defaults.set(newValue, forKey: Self.lapKey) }
    }
}
