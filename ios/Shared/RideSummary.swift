import Foundation

/// The headline numbers of a finished recording, with its sport and bike or kit. Travels with the GPX from the Watch to the
/// iPhone (as WatchConnectivity file metadata) and is kept in the iPhone's list of recordings. A timed-only session (strength, a pool
/// swim) is nothing but this: its moving time is the time recorded, and its distance the Watch's (0 for strength).
struct RideSummary: Codable, Equatable, Sendable {
    var start: Date
    var distance: Double
    var movingTime: TimeInterval
    var elapsedTime: TimeInterval
    var elevationGain: Double
    var averageHeartRate: Int?
    var sport: Sport
    /// The bike chosen for a ride (Bike.id on the server); nil leaves it to the server's default.
    var bikeId: Int?
    /// Active calories as the Watch measured them; nil from the phone, which leaves them to the server's estimate.
    var calories: Double?
    var averagePower: Int?
    var averageCadence: Int?
    /// The shoes or other kit chosen for anything but a ride (Kit.id on the server); nil leaves it to the server's default.
    var kitId: Int?
    /// The Watch's: the server the phone was paired with when the recording was saved (WatchLink.serverKey), so it goes there and nowhere
    /// else (SavedRide.server) even if the phone moves to another before it arrives. Nil from the phone, and from a Watch that didn't know.
    var server: URL?
    /// The planned workout that it was recorded as (PlannedWorkout.id), sent with the upload.
    var workoutId: Int?
    /// The Watch's: the sport's name in the server's own list (SportFamily), for a server that tells a pool swim from an open-water one. Nil
    /// goes up as Sport.serverSport.
    var listedSport: String?

    init(start: Date, distance: Double, movingTime: TimeInterval, elapsedTime: TimeInterval, elevationGain: Double,
         averageHeartRate: Int? = nil, sport: Sport = .ride, bikeId: Int? = nil, calories: Double? = nil,
         averagePower: Int? = nil, averageCadence: Int? = nil, kitId: Int? = nil, server: URL? = nil) {
        self.start = start
        self.distance = distance
        self.movingTime = movingTime
        self.elapsedTime = elapsedTime
        self.elevationGain = elevationGain
        self.averageHeartRate = averageHeartRate
        self.sport = sport
        self.bikeId = sport.isRide ? bikeId : nil
        self.calories = calories
        self.averagePower = averagePower
        self.averageCadence = averageCadence
        self.kitId = sport.isRide ? nil : kitId
        self.server = server
    }

    init(start: Date, tracker: RideTracker, elapsed: TimeInterval, sport: Sport = .ride, bikeId: Int? = nil, calories: Double? = nil,
         kitId: Int? = nil) {
        self.init(start: start, distance: tracker.distance, movingTime: tracker.movingTime, elapsedTime: elapsed,
                  elevationGain: tracker.elevationGain, averageHeartRate: tracker.averageHeartRate, sport: sport, bikeId: bikeId,
                  calories: calories, averagePower: tracker.averagePower, averageCadence: tracker.averageCadence, kitId: kitId)
    }

    /// A timed-only session: moving for all the time recorded.
    static func session(start: Date, elapsed: TimeInterval, sport: Sport, distance: Double = 0, averageHeartRate: Int? = nil,
                        calories: Double? = nil, bikeId: Int? = nil, averagePower: Int? = nil, averageCadence: Int? = nil,
                        kitId: Int? = nil) -> RideSummary {
        RideSummary(start: start, distance: distance, movingTime: elapsed, elapsedTime: elapsed, elevationGain: 0,
                    averageHeartRate: averageHeartRate, sport: sport, bikeId: bikeId, calories: calories,
                    averagePower: averagePower, averageCadence: averageCadence, kitId: kitId)
    }

    /// A timed session recorded on the phone, with what its Bluetooth sensors measured (distance by a wheel sensor or trainer, for an indoor ride).
    static func session(start: Date, elapsed: TimeInterval, sport: Sport, track: SessionTrack, bikeId: Int? = nil,
                        kitId: Int? = nil) -> RideSummary {
        .session(start: start, elapsed: elapsed, sport: sport, distance: sport.hasDistance ? track.distance : 0,
                 averageHeartRate: track.averageHeartRate, bikeId: bikeId, averagePower: track.averagePower,
                 averageCadence: track.averageCadence, kitId: kitId)
    }

    /// Recordings saved before the sport was chosen have none: they're rides. Calories, power and cadence came later still, then kit and server.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(start: try c.decode(Date.self, forKey: .start), distance: try c.decode(Double.self, forKey: .distance),
                  movingTime: try c.decode(Double.self, forKey: .movingTime), elapsedTime: try c.decode(Double.self, forKey: .elapsedTime),
                  elevationGain: try c.decode(Double.self, forKey: .elevationGain),
                  averageHeartRate: try c.decodeIfPresent(Int.self, forKey: .averageHeartRate),
                  sport: Sport(stored: try? c.decodeIfPresent(String.self, forKey: .sport)),
                  bikeId: try? c.decodeIfPresent(Int.self, forKey: .bikeId),
                  calories: try? c.decodeIfPresent(Double.self, forKey: .calories),
                  averagePower: try? c.decodeIfPresent(Int.self, forKey: .averagePower),
                  averageCadence: try? c.decodeIfPresent(Int.self, forKey: .averageCadence),
                  kitId: try? c.decodeIfPresent(Int.self, forKey: .kitId),
                  server: try? c.decodeIfPresent(URL.self, forKey: .server))
        workoutId = try? c.decodeIfPresent(Int.self, forKey: .workoutId)
        listedSport = try? c.decodeIfPresent(String.self, forKey: .listedSport)
    }

    // WatchConnectivity metadata must be property-list types, so round-trip through a plain dictionary.
    var dictionary: [String: Any] {
        var d: [String: Any] = ["start": start.timeIntervalSince1970, "distance": distance, "movingTime": movingTime,
                                "elapsedTime": elapsedTime, "elevationGain": elevationGain, "sport": sport.rawValue]
        if let averageHeartRate { d["averageHeartRate"] = averageHeartRate }
        if let bikeId { d["bikeId"] = bikeId }
        if let calories { d["calories"] = calories }
        if let averagePower { d["averagePower"] = averagePower }
        if let averageCadence { d["averageCadence"] = averageCadence }
        if let kitId { d["kitId"] = kitId }
        if let server { d["server"] = server.absoluteString }
        if let workoutId { d["workoutId"] = workoutId }
        if let listedSport { d["listedSport"] = listedSport }
        return d
    }

    init?(dictionary d: [String: Any]) {
        guard let start = d["start"] as? Double, let distance = d["distance"] as? Double else { return nil }
        self.init(start: Date(timeIntervalSince1970: start), distance: distance,
                  movingTime: d["movingTime"] as? Double ?? 0, elapsedTime: d["elapsedTime"] as? Double ?? 0,
                  elevationGain: d["elevationGain"] as? Double ?? 0, averageHeartRate: d["averageHeartRate"] as? Int,
                  sport: Sport(stored: d["sport"] as? String), bikeId: d["bikeId"] as? Int, calories: d["calories"] as? Double,
                  averagePower: d["averagePower"] as? Int, averageCadence: d["averageCadence"] as? Int, kitId: d["kitId"] as? Int,
                  server: (d["server"] as? String).flatMap(URL.init(string:)))
        workoutId = d["workoutId"] as? Int
        listedSport = d["listedSport"] as? String
    }

    /// Long enough for the server to keep a timed-only session (services/manual_activity: at least a minute).
    static let minimumSession: TimeInterval = 60
}

/// Keys shared by both ends of the WatchConnectivity link.
enum WatchLink {
    /// iPhone → Watch application context: "metric" or "imperial", from the server's /ping.
    static let unitsKey = "units"
    /// iPhone → Watch application context: whether the iPhone is paired with a server (the Watch warns if not).
    static let pairedKey = "paired"
    /// iPhone → Watch application context: the rider's bikes (Bike.dictionary), for the Watch's bike picker.
    static let bikesKey = "bikes"
    /// iPhone → Watch application context: the rider's kit (Kit.dictionary), for the Watch's kit picker.
    static let kitKey = "kit"
    /// iPhone → Watch application context: the server's families of sports ([SportFamily] as JSON), for the Watch's list. Missing from a
    /// server too old to send them.
    static let sportsKey = "sports"
    /// iPhone → Watch application context: the server the phone is paired with now (absent while unpaired), which the Watch stamps on each
    /// recording it saves (RideSummary.server).
    static let serverKey = "server"
    /// iPhone → Watch application context: whether a recording shares a live tracking link unless switched off (the phone's Settings).
    static let shareLiveKey = "share-live"
    /// iPhone → Watch application context: false when Live tracking is switched off in the server's Settings → Features, so the Watch shows
    /// no switch and starts no link. Missing (an older iPhone app) means on.
    static let liveOnKey = "live-on"
    /// iPhone → Watch user info: the Watch's own pairing (server and token, from POST /api/v1/devices/watch), or `forgetKey` to drop it.
    static let watchServerKey = "watch-server"
    static let watchTokenKey = "watch-token"
    static let forgetKey = "watch-forget"
    /// Watch → iPhone file metadata: marks a transferred file as a recorded ride (a GPX) or a timed-only session (the summary alone, as JSON).
    static let kindKey = "kind"
    static let rideKind = "ride"
    static let sessionKind = "session"
    /// Watch → iPhone file metadata: the Watch app's log (LogExport), for the phone's Export logs.
    static let logKind = "log"
    /// Watch → iPhone file metadata: the recording's own id, so the phone's upload and the Watch's direct one are the same client_id.
    static let idKey = "id"
    /// Watch → iPhone user info: a live tracking link the Watch started, or its recording's end (LiveLinkMessage.dictionary).
    static let liveLinkKey = "live-link"
    /// iPhone → Watch application context: the route chosen on the phone and the sport to follow it on, with the off-route alert settings
    /// ({id (0 for none), sport, alerts, off}); the route itself goes as a file of `routeKind` (FollowRoute as JSON), with its id as `idKey`.
    static let routeKey = "route"
    /// iPhone → Watch application context: the planned workouts of today and tomorrow, as JSON data ([PlannedWorkout]).
    static let workoutsKey = "workouts"
    static let routeKind = "route"
}
