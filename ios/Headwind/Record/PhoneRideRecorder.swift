import CoreLocation
import Foundation
import Observation
import UIKit

/// Records a ride, walk, run or hike with the iPhone's GPS. Keeps running with the screen locked (UIBackgroundModes: location,
/// started from the foreground with When-In-Use permission), journals every fix so a crash loses nothing,
/// and reports live position to the server's /api/v1/live for Home Assistant, as the Android app does, and for the recording's live
/// tracking link while one is shared (LiveShareController), more often then.
///
/// A sport without GPS (an indoor ride, a treadmill, strength, HIIT, yoga) is a timer: no location at all, and a note in the journal every
/// `sessionNoteInterval` so a crash keeps all but the last few seconds.
///
/// Paired Bluetooth sensors (`SensorFeed`) add heart rate, power and cadence to each GPS point. A timed session takes a sample of them every
/// second instead (`SessionTrack`), journalled like the points, and an indoor ride its distance from a trainer or wheel sensor. A sport that
/// isn't a ride takes only heart rate from them.
@MainActor
@Observable
final class PhoneRideRecorder {
    enum State: Equatable { case idle, recording, paused }

    private(set) var state: State = .idle
    private(set) var tracker = RideTracker()
    private(set) var clock = ActiveClock()
    /// Latest fix, kept even when idle, for the map and the GPS-ready indicator.
    private(set) var lastLocation: CLLocation?
    private(set) var authorization: CLAuthorizationStatus
    /// A ride left in the journal by a crash or a killed app, waiting for the user to save or discard it.
    private(set) var recovered: RideJournal.Recovered?
    /// The sport for the next recording, or the one recording now. Chosen before Start, remembered for next time.
    private(set) var sport: Sport
    /// The bike last chosen in the picker for the chosen sport, nil until one is (it may since have gone from the server's list: see Bike.pick).
    private(set) var chosenBike: Int?
    /// The kit last chosen for the chosen sport, the same way (Kit.pick).
    private(set) var chosenKit: Int?
    /// The bike the recording in progress is on.
    private(set) var bikeId: Int?
    /// The shoes or other kit the recording in progress is in.
    private(set) var kitId: Int?
    /// The planned workout that the recording in progress is.
    private(set) var workoutId: Int?
    /// A timed session's sensor samples (empty without sensors).
    private(set) var session = SessionTrack()
    /// The recording's id, given at Start: the client_id its upload sends, and the `recording` of its live posts and link. Nil when idle.
    private(set) var recordingID: UUID?
    /// While a live tracking link is shared, how often the server wants a reading (`send_every_s`); nil when not sharing.
    var sharingEvery: Double? {
        didSet { if sharingEvery != nil, oldValue == nil { sendLive(force: true) } }    // the page has a position at once
    }

    private let feed = LocationFeed()
    private let journal: RideJournal
    private let choices: RecordChoices
    /// The phone's Bluetooth sensors; nil records without them (previews).
    private let sensors: (any SensorFeed)?
    @ObservationIgnored private var sensorDistance = DistanceFollower()
    @ObservationIgnored private var lastSample = Date.distantPast
    @ObservationIgnored private var lastNote = Date.distantPast
    /// Whether the Record screen is showing, so finishing a ride goes back to the map's foreground feed rather than off.
    private var onScreen = false
    /// For the log: gaps in the GPS, and the fixes this recording left out.
    @ObservationIgnored private var gps = QuietSpell()
    @ObservationIgnored private var leftOut = 0
    private var lastLivePost = Date.distantPast
    private var liveTask: Task<Void, Never>?
    private var tickTask: Task<Void, Never>?
    /// Set by the app: posts JSON to /api/v1/live. Nil (e.g. in previews) skips live updates.
    var postLive: ((LiveUpdate) async -> Void)?
    /// Set by the app: a recording (or a recovered one) has been saved or discarded, and its idle reading sent.
    var onRecordingEnded: ((UUID) -> Void)?
    /// Set by the app: each fix the recording kept, for following a route (RouteGuide).
    @ObservationIgnored var onFix: ((RidePoint, UUID, Sport) -> Void)?

    static let livePostInterval: TimeInterval = LiveCadence.phone
    static let sessionNoteInterval: TimeInterval = 30
    static let sampleInterval: TimeInterval = 1
    /// A gap in the fixes worth a line in the log.
    private static let quietGPS: TimeInterval = 20

    init(journal: RideJournal = .standard, choices: RecordChoices = RecordChoices(), sensors: (any SensorFeed)? = nil) {
        self.journal = journal
        self.choices = choices
        self.sensors = sensors
        let sport = choices.sport
        self.sport = sport
        chosenBike = choices.bike(for: sport)
        chosenKit = choices.kit(for: sport)
        authorization = feed.manager.authorizationStatus
        recovered = journal.load()
        if let recovered { AppLog.recording.info("\(word: recovered.sport) \(id: recovered.id) wasn't finished: offered to save") }
        feed.onLocations = { [weak self] in self?.received($0) }
        feed.onAuthorization = { [weak self] in
            if self?.authorization != $0 { AppLog.recording.info("Location is now \($0.logged)") }
            self?.authorization = $0
        }
        // Bluetooth wakes a backgrounded app for each reading, where a timer alone wouldn't run: sample from there too.
        sensors?.onReading = { [weak self] in self?.tick() }
    }

    /// Whether there are sensors to read (paired, if not necessarily connected).
    var hasSensors: Bool { sensors?.hasPaired ?? false }

    /// What the sensors say now, as far as it suits the sport: a run takes a strap's heart rate, not a trainer's power. Nil with none paired.
    func liveSensors(at date: Date = .now) -> SensorReadings? {
        guard let sensors, sensors.hasPaired else { return nil }
        let r = sensors.readings(at: date)
        return sport.isRide ? r : r.heartRateOnly
    }

    var isRecording: Bool { state != .idle }

    /// Good enough to start: a recent fix within the tracker's accuracy limit.
    var gpsReady: Bool {
        guard let l = lastLocation else { return false }
        return l.horizontalAccuracy >= 0 && l.horizontalAccuracy <= RideTracker.maxAccuracy && -l.timestamp.timeIntervalSinceNow < 10
    }

    /// Start watching location for the map before a ride (foreground only). Mid-ride the feed is already
    /// running in the background, and restarting it here would switch that off.
    func warmUp() {
        if authorization == .notDetermined { feed.manager.requestWhenInUseAuthorization() }
        onScreen = true
        sensors?.use(.recordScreen)
        guard state == .idle else { return }
        feed.start(background: false)
    }

    func coolDown() {
        onScreen = false
        sensors?.stopUsing(.recordScreen)
        if state == .idle { feed.stop() }
    }

    /// Locked once recording: a ride can't become a run halfway.
    func choose(sport: Sport) {
        guard state == .idle else { return }
        self.sport = sport
        choices.sport = sport
        chosenBike = choices.bike(for: sport)
        chosenKit = choices.kit(for: sport)
    }

    /// For the chosen sport only: an e-bike ride's bike isn't a ride's.
    func choose(bike: Int?) {
        guard state == .idle else { return }
        chosenBike = bike
        choices.setBike(bike, for: sport)
    }

    func choose(kit: Int?) {
        guard state == .idle else { return }
        chosenKit = kit
        choices.setKit(kit, for: sport)
    }

    /// Refuses while a recovered ride is waiting: the new ride's journal would replace the one it lives in.
    /// `bike` is the one to ride on (Bike.pick of the picker's choice), ignored on foot; `kit` the shoes or other kit (Kit.pick), ignored on a ride.
    func start(bike: Int? = nil, kit: Int? = nil, workout: Int? = nil) {
        guard state == .idle, recovered == nil else { return }
        tracker = RideTracker()
        session = SessionTrack()
        sensorDistance = DistanceFollower()
        bikeId = sport.isRide ? bike : nil
        kitId = sport.isRide ? nil : kit
        workoutId = workout
        let id = UUID()
        recordingID = id
        let now = Date()
        clock.start(at: now)
        lastSample = .distantPast
        lastNote = now
        journal.begin(start: now, sport: sport, bikeId: bikeId, kitId: kitId, id: id, workoutId: workoutId)
        state = .recording
        gps = QuietSpell()
        leftOut = 0
        AppLog.recording.info("\(word: sport) \(id: id) started\(fixed: sport.usesGPS ? ", with GPS" : ", timed"), location \(authorization.logged)\(fixed: hasSensors ? ", with sensors" : "")")
        if !journal.exists { AppLog.recording.error("\(id: id) has no journal: a crash would lose it") }
        sensors?.use(.recording)
        if sport.usesGPS {
            if authorization == .notDetermined { feed.manager.requestWhenInUseAuthorization() }
            feed.start(background: true)
        } else {
            feed.stop()                     // a timer needs no location, and shouldn't keep the GPS on
            tickTask = Task { [weak self] in
                while !Task.isCancelled {
                    try? await Task.sleep(for: .seconds(Self.sampleInterval))
                    self?.tick()
                }
            }
        }
        sendLive(force: true)
    }

    /// A timed session's second: a sample of the sensors, and every `sessionNoteInterval` a progress note. Called by a timer in the foreground
    /// and on each sensor reading (in the background too), so it checks the time itself.
    func tick(at now: Date = .now) {
        guard state == .recording, !sport.usesGPS else { return }
        if now.timeIntervalSince(lastSample) >= Self.sampleInterval * 0.95 { sample(at: now) }
        if now.timeIntervalSince(lastNote) >= Self.sessionNoteInterval { noteSession(at: now) }
    }

    private func sample(at now: Date) {
        guard let r = liveSensors(at: now) else { return }
        let distance = sensorDistance.update(r)
        guard !r.isEmpty else { return }
        lastSample = now
        let sample = SessionSample(time: now, hr: r.heartRate, power: r.power, cadence: r.cadence, speed: r.speed,
                                   distance: sport.hasDistance ? distance : nil)
        if session.add(sample) { journal.append(sample) }
    }

    private func noteSession(at now: Date = .now) {
        guard state != .idle, !sport.usesGPS else { return }
        lastNote = now
        journal.note(.init(at: now, active: clock.elapsed(at: now), distance: session.distance > 0 ? session.distance : nil,
                           heartRate: session.averageHeartRate))
    }

    func pause() {
        guard state == .recording else { return }
        state = .paused
        AppLog.recording.info("\(id: recordingID) paused")
        tracker.pause()
        clock.pause()
        sensorDistance.pause()      // distance ridden while paused isn't the session's
        noteSession()
    }

    func resume() {
        guard state == .paused else { return }
        state = .recording
        AppLog.recording.info("\(id: recordingID) resumed")
        gps = QuietSpell()
        tracker.resume()
        clock.resume()
        if sport.usesGPS { journal.newSegment() }
    }

    /// Hands the ride, as GPX plus its summary (the summary alone for a timed-only session) and its id, to `keep` (which stores it), and
    /// only once that succeeds stops recording and clears the journal. Throws, and keeps recording, if there's no usable track yet (or under
    /// a minute of a session) or `keep` fails, so the user can retry or discard rather than lose the ride.
    func finish<T>(into keep: (Data?, RideSummary, UUID) throws(AppError) -> T) throws(AppError) -> T {
        let id = recordingID, points = tracker.pointCount, active = clock.elapsed(), quiet = gps.quiet()
        do throws(AppError) {
            let kept = try save(into: keep)
            AppLog.recording.info("\(id: id) finished after \(seconds: active): \(count: points) points kept, \(count: leftOut) left out")
            if let quiet, quiet > Self.quietGPS { AppLog.recording.info("\(id: id) had no GPS for its last \(seconds: quiet)") }
            return kept
        } catch {
            AppLog.recording.error("Finishing \(id: id), \(count: points) points, still recording: \(why: error)")
            throw error
        }
    }

    private func save<T>(into keep: (Data?, RideSummary, UUID) throws(AppError) -> T) throws(AppError) -> T {
        guard state != .idle, let start = clock.startedAt else { throw .rideTooShort }
        let id = recordingID ?? UUID()
        guard sport.usesGPS else {
            let elapsed = clock.elapsed()
            guard elapsed >= RideSummary.minimumSession else { throw .sessionTooShort }
            var summary = RideSummary.session(start: start, elapsed: elapsed, sport: sport, track: session, bikeId: bikeId, kitId: kitId)
            summary.workoutId = workoutId
            let kept = try keep(nil, summary, id)
            endRecording()
            return kept
        }
        guard tracker.pointCount >= 2 else { throw .rideTooShort }
        var summary = RideSummary(start: start, tracker: tracker, elapsed: clock.elapsed(), sport: sport, bikeId: bikeId, kitId: kitId)
        summary.workoutId = workoutId
        let kept = try keep(GPXWriter.gpx(segments: tracker.segments, summary: summary), summary, id)
        endRecording()
        return kept
    }

    func discard() {
        AppLog.recording.info("\(id: recordingID) discarded")
        endRecording()
    }

    /// Like `finish(into:)` for the recovered ride: it stays recovered, journal and all, unless `keep` succeeds.
    /// One with too little track to save, as `finish` would refuse, is discarded.
    func saveRecovered<T>(into keep: (Data?, RideSummary, UUID) throws(AppError) -> T) throws(AppError) -> T {
        guard let r = recovered else { throw .rideTooShort }
        let summary = RideJournal.summary(of: r)
        if r.session == nil {
            guard RideTracker(segments: r.segments).pointCount >= 2 else {
                discardRecovered()
                throw .rideTooShort
            }
        }
        let kept = try keep(r.session == nil ? GPXWriter.gpx(segments: r.segments, summary: summary) : nil, summary, r.id ?? UUID())
        AppLog.recording.info("Unfinished \(id: r.id) saved")
        endRecovered(r, summary: summary)
        return kept
    }

    func discardRecovered() {
        guard let r = recovered else { return }
        AppLog.recording.info("Unfinished \(id: r.id) discarded")
        endRecovered(r, summary: RideJournal.summary(of: r))
    }

    /// The recovered recording is settled: its journal goes, and an idle reading ends any link it was shared on (the app stopped before
    /// it could send one), which then works for the usual hour.
    private func endRecovered(_ r: RideJournal.Recovered, summary: RideSummary) {
        recovered = nil
        journal.clear()
        guard let id = r.id else { return }
        onRecordingEnded?(id)
        guard let postLive else { return }
        let idle = LiveUpdate.idle(recording: id, sport: r.sport, distance: summary.distance, elapsed: summary.elapsedTime, battery: Self.battery)
        liveTask = Task { await postLive(idle) }
    }

    /// Back to the foreground feed if the Record screen is still showing, so the map keeps following; off otherwise.
    private func endRecording() {
        state = .idle
        tickTask?.cancel()
        tickTask = nil
        sensors?.stopUsing(.recording)
        journal.clear()
        if onScreen { feed.start(background: false) } else { feed.stop() }
        sendLive(force: true)                   // idle, with the recording's id: ends its link
        if let recordingID { onRecordingEnded?(recordingID) }
        recordingID = nil
        sharingEvery = nil
    }

    private func received(_ locations: [CLLocation]) {
        guard let latest = locations.last else { return }
        lastLocation = latest
        guard state == .recording, sport.usesGPS else { return }
        if let quiet = gps.heard(limit: Self.quietGPS) { AppLog.recording.info("GPS came back after \(seconds: quiet)") }
        let r = liveSensors()
        for location in locations where location.timestamp >= (clock.startedAt ?? .distantPast) {
            let point = RidePoint(location, hr: r?.heartRate, power: r?.power, cadence: r?.cadence)
            if tracker.add(point) {
                journal.append(point)
                if let recordingID { onFix?(point, recordingID, sport) }
            } else {
                leftOut += 1
            }
        }
        sendLive()
    }

    /// How long between live posts now: more often while a link is shared.
    var liveInterval: TimeInterval { LiveCadence.phone(sharing: sharingEvery != nil, sendEvery: sharingEvery) }

    /// What a workout needs each second (WorkoutGuide); nil when idle.
    var workoutReading: WorkoutGuide.Reading? {
        guard state != .idle else { return nil }
        let r = liveSensors()
        return .init(elapsed: clock.elapsed(), distance: sport.usesGPS ? tracker.distance : session.distance, running: state == .recording,
                     heartRate: r?.heartRate, power: r?.power, speed: sport.usesGPS ? tracker.currentSpeed : r?.speed)
    }

    private static var battery: Int? {
        UIDevice.current.isBatteryMonitoringEnabled = true
        let level = UIDevice.current.batteryLevel
        return level >= 0 ? Int(level * 100) : nil
    }

    private func sendLive(force: Bool = false) {
        guard let postLive, LiveCadence.due(last: lastLivePost, interval: liveInterval, force: force) else { return }
        lastLivePost = Date()
        let l = lastLocation
        let update = LiveUpdate(
            state: state == .idle ? "idle" : "riding",   // services/live.py's state, whatever the sport
            recording: recordingID?.uuidString,
            lat: l?.coordinate.latitude, lng: l?.coordinate.longitude,
            speed_mps: state == .recording ? (sport.usesGPS ? tracker.currentSpeed : session.latest?.speed ?? 0) : 0,
            distance_m: sport.usesGPS ? tracker.distance : session.distance, elapsed_s: Int(clock.elapsed()),
            alt_m: l.flatMap { $0.verticalAccuracy >= 0 ? $0.altitude : nil },
            accuracy_m: l?.horizontalAccuracy,
            sport: sport.rawValue,
            battery_pct: Self.battery
        )
        // Fire and forget: Home Assistant or the link missing one update doesn't matter, the ride itself is journalled.
        liveTask = Task { await postLive(update) }
    }
}

/// CLLocationManager wrapper; delegate callbacks arrive on the main thread because the manager is made there.
@MainActor
private final class LocationFeed: NSObject, CLLocationManagerDelegate {
    let manager = CLLocationManager()
    var onLocations: (([CLLocation]) -> Void)?
    var onAuthorization: ((CLAuthorizationStatus) -> Void)?
    /// The last error logged: Core Location repeats one for as long as it lasts.
    private var lastError: Int?

    override init() {
        super.init()
        manager.delegate = self
        manager.desiredAccuracy = kCLLocationAccuracyBest
        manager.distanceFilter = kCLDistanceFilterNone
        manager.activityType = .fitness
        manager.pausesLocationUpdatesAutomatically = false
    }

    func start(background: Bool) {
        manager.allowsBackgroundLocationUpdates = background
        manager.showsBackgroundLocationIndicator = background
        manager.startUpdatingLocation()
    }

    func stop() {
        manager.stopUpdatingLocation()
        manager.allowsBackgroundLocationUpdates = false
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        MainActor.assumeIsolated {
            lastError = nil
            onLocations?(locations)
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: any Error) {
        MainActor.assumeIsolated {
            guard lastError != (error as NSError).code else { return }
            lastError = (error as NSError).code
            AppLog.recording.error("GPS: \(why: error)")
        }
    }

    nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        let status = manager.authorizationStatus
        MainActor.assumeIsolated { onAuthorization?(status) }
    }
}

extension CLAuthorizationStatus {
    fileprivate var logged: LogLine {
        switch self {
        case .authorizedAlways, .authorizedWhenInUse: "allowed"
        case .denied, .restricted: "refused"
        case .notDetermined: "not asked for yet"
        @unknown default: "unknown"
        }
    }
}
