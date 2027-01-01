import CoreLocation
import Foundation
import HealthKit
import Observation
import WatchKit

/// Records any sport on the Watch. A HealthKit workout session of the matching type keeps the app running with the wrist down and supplies
/// heart rate, calories and (from sensors paired with the Watch) power and cadence; Core Location supplies the track for the GPS sports.
/// When it ends it's saved to Apple Health (with its route) and handed to the iPhone, as GPX with heart rate on every point, or for a
/// timed-only session (strength, an indoor ride, a pool swim) as its summary: time, HealthKit's distance, calories and average heart rate.
///
/// One instance, `shared`, so the Action button's intents (WorkoutIntents.swift) drive the same recording the screens show.
///
/// With "Share live location" on and a token of its own, a GPS recording posts /api/v1/live itself every `LiveCadence.watch` (30 s), with
/// the recording's id, and once more, idle, when it ends. It posts whether the phone is with it or not: near the phone the request goes
/// through the phone's connection, away from it over Wi-Fi or cellular. With the first post it asks the server for a link
/// (POST /api/v1/live/share, again with each post until it has one or a refusal), and hands the link to the phone, which offers it in a
/// notification to tap and send: the Watch has no share sheet. The server emails a new link to the rider's contacts itself, so it gets out
/// with the phone at home: the controls page says who it went to, asked for until the server has finished, and the phone is told too. At
/// the end it tells the phone the link is finishing.
@MainActor
@Observable
final class WorkoutManager: NSObject {
    enum State: Equatable { case idle, starting, recording, paused, saving, finished }

    static let shared = WorkoutManager(phone: PhoneLink())

    private(set) var state: State = .idle
    private(set) var tracker = RideTracker()
    /// The track so far, thinned for the map page. Fed from the same fixes as `tracker`; only for the screen.
    private(set) var mapTrack = MapTrack()
    /// Which way you're going, in degrees from north, from the latest fix taken while moving: what the map page turns to.
    private(set) var course: Double?
    private(set) var clock = ActiveClock()
    private(set) var heartRate: Int?
    private(set) var averageHeartRate: Int?
    private(set) var activeEnergy: Double = 0
    /// Watts and rpm, latest, from a power meter or cadence sensor paired with the Watch: what goes on each point.
    private(set) var power: Int?
    private(set) var cadence: Int?
    /// The last 3 s of power readings, for the screen; and when the latest was taken, so one HealthKit hands over again isn't counted twice.
    private var recentPower = RollingAverage()
    @ObservationIgnored private var lastPowerAt: Date?
    /// HealthKit's distance for the sport: what a timed-only session reports (lengths swum, a treadmill's steps), since it has no track.
    private(set) var healthDistance: Double = 0
    private(set) var lastSummary: RideSummary?
    /// Whether the last finished ride was handed to the phone link, for the summary's "Sent to iPhone".
    private(set) var lastSent = false
    private(set) var error: AppError?
    /// A ride left in the journal by a crash, waiting to be saved or discarded.
    private(set) var recovered: RideJournal.Recovered?
    /// The sport for the next recording, or the one recording now. Chosen before Start, remembered for next time.
    private(set) var sport: Sport
    /// The bike last chosen in the picker for the chosen sport, nil until one is; see Bike.pick.
    private(set) var chosenBike: Int?
    /// The kit last chosen for the chosen sport; see Kit.pick.
    private(set) var chosenKit: Int?
    /// The bike the recording in progress is on.
    private(set) var bikeId: Int?
    /// The shoes or other kit the recording in progress is in.
    private(set) var kitId: Int?
    /// The pool's length for a pool swim, in metres.
    private(set) var poolLength: Double
    /// The start screen's "Share live location": the phone's default until changed, and back to it after each recording.
    var shareLive: Bool?
    /// The start screen's "Show my route": whether the live link's page draws the route being followed. Off again after each recording.
    var showRoute = false
    /// The routes kept on the Watch, and following the chosen one through a recording (Shared/Routes.swift).
    let routes = RouteGuide(store: RouteStore())
    /// The planned workout chosen for the next recording, and doing it.
    let workouts = WorkoutGuide()
    /// The live link was asked to follow a route the server didn't take (no longer the rider's, or deleted).
    private(set) var liveRouteMissing = false
    /// The route the phone last chose, so the same choice in its context isn't applied again over one picked here; and one it chose that
    /// hasn't arrived yet, to pick when it does.
    @ObservationIgnored private var phoneRoute: Int {
        get { UserDefaults.standard.integer(forKey: "phone-route") }
        set { UserDefaults.standard.set(newValue, forKey: "phone-route") }
    }
    @ObservationIgnored private var awaitedRoute: Int?
    /// The recording's id, given at Start: its upload's client_id and its live posts' `recording`.
    private(set) var recordingID: UUID?
    /// Whether this recording posts its live readings (the switch was on at Start).
    private(set) var postingLive = false
    /// Where the recording's live tracking link has got to.
    enum LiveLink: Equatable { case none, starting, sent, refused, failed, stopping, stopped }
    private(set) var liveLink = LiveLink.none
    /// The contacts the server is emailing the link to, and how it's gone.
    private(set) var liveRecipients: [LiveShareRecipient] = []
    /// Why the last Stop sharing didn't work (no signal), fit to show; nil once it has.
    private(set) var liveStopProblem: String?
    @ObservationIgnored private var lastLinkTry = Date.distantPast
    @ObservationIgnored private var lastLivePost = Date.distantPast
    @ObservationIgnored private var lastLocation: CLLocation?
    /// What goes on each point besides the position, each only while it's recent; and the altimeter, for the outdoor sports on land and water.
    @ObservationIgnored private var readings = PointReadings()
    @ObservationIgnored private let altimeter = Altimeter()
    @ObservationIgnored private var phoneWasNear: Bool?
    /// For the log: gaps in the GPS, heart rate and power, the fixes left out, and the last GPS error, which Core Location repeats.
    @ObservationIgnored private var gps = QuietSpell()
    @ObservationIgnored private var heartBeats = QuietSpell()
    @ObservationIgnored private var powerReadings = QuietSpell()
    @ObservationIgnored private var leftOut = 0
    @ObservationIgnored private var lastGPSError: Int?

    private let healthStore = HKHealthStore()
    private var session: HKWorkoutSession?
    private var builder: HKLiveWorkoutBuilder?
    private var routeBuilder: HKWorkoutRouteBuilder?
    private let location = CLLocationManager()
    private let journal = RideJournal.standard
    private let choices = RecordChoices()
    private var noteTask: Task<Void, Never>?
    let phone: PhoneLink

    init(phone: PhoneLink) {
        self.phone = phone
        let sport = choices.sport
        self.sport = sport
        chosenBike = choices.bike(for: sport)
        chosenKit = choices.kit(for: sport)
        poolLength = choices.poolLength
        super.init()
        location.delegate = self
        location.desiredAccuracy = kCLLocationAccuracyBest
        location.distanceFilter = kCLDistanceFilterNone
        location.activityType = .fitness
        recovered = journal.load()
        if let recovered { AppLog.recording.info("\(word: recovered.sport) \(id: recovered.id) wasn't finished: offered to save") }
        // Off the route and back on it: a tap and a sound, as the Watch's own directions give.
        routes.onAlarm = { event, _ in WKInterfaceDevice.current().play(event == .off ? .failure : .success) }
        // Before a turn: the taps of the Watch's own directions, different for left and right.
        routes.onTurn = { event in
            WKInterfaceDevice.current().play(event.turn.isLeft ? .navigationLeftTurn : event.turn.isRight ? .navigationRightTurn : .navigationGenericManeuver)
        }
        workouts.read = { [weak self] in self?.workoutReading }
        workouts.onEvent = { WKInterfaceDevice.current().play($0 == .finished ? .success : .notification) }
        workouts.onCue = { WKInterfaceDevice.current().play($0 == .halfway ? .start : .click) }
        workouts.onWarning = { side, _ in WKInterfaceDevice.current().play(side == .low ? .directionUp : .directionDown) }
        phone.onRouteChoice = { [weak self] in self?.phoneChose($0) }
        phone.onRouteFile = { [weak self] in self?.phoneSentRoute($0) }
    }

    private var workoutReading: WorkoutGuide.Reading? {
        guard state == .recording || state == .paused else { return nil }
        let elapsed = clock.elapsed()
        return .init(elapsed: elapsed, distance: sport.usesGPS ? tracker.distance : healthDistance, running: state == .recording,
                     heartRate: readings.heartRate?.value(near: .now, within: PointReadings.heartRateLasts),
                     power: livePower(at: .now), speed: sport.usesGPS ? tracker.currentSpeed : nil)
    }

    /// Do this planned workout next (nil: none), and record its sport.
    func choose(workout: PlannedWorkout?) {
        guard !isActive, state != .saving else { return }
        if let sport = workout?.recordAs { choose(sport: sport) }
        workouts.choose(workout)
    }

    var isActive: Bool { [.starting, .recording, .paused].contains(state) }

    /// The switch as it stands: the choice made on the start screen, else the phone's default. Never with Live tracking off on the server.
    var sharesLive: Bool { phone.liveOn && (shareLive ?? phone.shareLiveDefault) }

    /// Power averaged over the last 3 s, as head units show it: a single reading jumps about with every pedal stroke. Nil once the
    /// readings have stopped.
    func livePower(at now: Date) -> Int? { recentPower.average(at: now) }

    /// What the Watch measures about the steps of a run.
    private static let formTypes: [HKQuantityType] = [HKQuantityType(.runningStrideLength), HKQuantityType(.runningGroundContactTime),
                                                     HKQuantityType(.runningVerticalOscillation)]

    func requestAuthorization() async {
        let share: Set<HKSampleType> = [HKQuantityType.workoutType(), HKSeriesType.workoutRoute()]
        let read: Set<HKObjectType> = [HKQuantityType(.heartRate), HKQuantityType(.activeEnergyBurned),
                                       HKQuantityType(.distanceCycling), HKQuantityType(.distanceWalkingRunning),
                                       HKQuantityType(.distanceSwimming), HKQuantityType(.cyclingPower), HKQuantityType(.cyclingCadence),
                                       HKQuantityType(.cyclingSpeed), HKQuantityType(.runningPower)]
        try? await healthStore.requestAuthorization(toShare: share, read: read.union(Self.formTypes.map { $0 as HKObjectType }))
        if sport.usesGPS, location.authorizationStatus == .notDetermined { location.requestWhenInUseAuthorization() }
    }

    /// Locked once recording: a ride can't become a run halfway.
    func choose(sport: Sport) {
        guard !isActive, state != .saving else { return }
        self.sport = sport
        choices.sport = sport
        chosenBike = choices.bike(for: sport)
        chosenKit = choices.kit(for: sport)
    }

    /// For the chosen sport only: an e-bike ride's bike isn't a ride's.
    func choose(bike: Int?) {
        guard !isActive, state != .saving else { return }
        chosenBike = bike
        choices.setBike(bike, for: sport)
    }

    func choose(kit: Int?) {
        guard !isActive, state != .saving else { return }
        chosenKit = kit
        choices.setKit(kit, for: sport)
    }

    func choose(poolLength: Double) {
        guard !isActive, state != .saving, poolLength >= 10, poolLength <= 100 else { return }
        self.poolLength = poolLength
        choices.poolLength = poolLength
    }

    /// The bike a ride starts on: the picker's choice for the sport if it's still the rider's, else the server's default for the sport.
    var bikeToRide: Int? { Bike.pick(chosenBike, from: phone.bikes, for: sport) }

    /// The kit anything else starts in, the same way.
    var kitToWear: Int? { Kit.pick(chosenKit, from: phone.kit, for: sport) }

    /// `bike` is the one to ride on (Bike.pick of the picker's choice), ignored on foot; `kit` the shoes or other kit, ignored on a ride.
    func start(bike: Int? = nil, kit: Int? = nil) async {
        guard state == .idle || state == .finished else { return }
        error = nil
        lastSent = false
        // Starting replaces the journal, so send an unfinished ride first; if that fails, don't start.
        if recovered != nil {
            saveRecovered()
            guard recovered == nil else { return }
            error = nil   // one too short to keep was dropped: nothing to report as the new ride starts
        }
        state = .starting
        await requestAuthorization()

        let config = configuration(for: sport)
        var started: HKWorkoutSession?
        do {
            let session = try HKWorkoutSession(healthStore: healthStore, configuration: config)
            started = session
            let builder = session.associatedWorkoutBuilder()
            let source = HKLiveWorkoutDataSource(healthStore: healthStore, workoutConfiguration: config)
            if sport.workoutType == .running {              // Apple doesn't say that a run collects these on its own
                for type in Self.formTypes + [HKQuantityType(.runningPower)] { source.enableCollection(for: type, predicate: nil) }
            }
            builder.dataSource = source
            session.delegate = self
            builder.delegate = self
            self.session = session
            self.builder = builder
            routeBuilder = sport.usesGPS ? HKWorkoutRouteBuilder(healthStore: healthStore, device: nil) : nil

            let now = Date()
            let id = UUID()
            recordingID = id
            tracker = RideTracker()
            mapTrack = MapTrack()
            course = nil
            bikeId = sport.isRide ? bike : nil
            kitId = sport.isRide ? nil : kit
            postingLive = sharesLive && sport.usesGPS && phone.pairing != nil
            liveLink = .none
            liveRecipients = []
            liveRouteMissing = false
            liveStopProblem = nil
            lastLinkTry = .distantPast
            lastLivePost = .distantPast
            lastLocation = nil
            gps = QuietSpell()
            heartBeats = QuietSpell()
            powerReadings = QuietSpell()
            leftOut = 0
            readings = PointReadings()
            phoneWasNear = nil
            clock.start(at: now)
            heartRate = nil
            averageHeartRate = nil
            power = nil
            cadence = nil
            recentPower = RollingAverage()
            lastPowerAt = nil
            activeEnergy = 0
            healthDistance = 0
            journal.begin(start: now, sport: sport, bikeId: bikeId, kitId: kitId, id: id, workoutId: workouts.workout(for: sport)?.id)
            session.startActivity(with: now)
            try await builder.beginCollection(at: now)
            // The session can fail or end while collection starts, and has then already been cleaned up or finished.
            guard self.session === session, state == .starting else { return }
            if sport.usesGPS { location.startUpdatingLocation() }
            if sport.usesGPS, !sport.isSwim {               // under water the pressure is the water's
                altimeter.start { [weak self] in self?.heard($0) }
            }
            if sport.isSwim { lockScreen() }
            if !sport.usesGPS { startNotes() }
            state = .recording
            workouts.begin(recording: id, sport: sport)
            AppLog.recording.info("\(word: sport) \(id: id) started on the Watch\(fixed: sport.usesGPS ? ", with GPS" : ", timed")\(fixed: postingLive ? ", sharing live" : "")")
            await ActionButton.donateNextAction()
        } catch {
            AppLog.recording.error("Starting a workout: \(why: error)")
            guard self.session === started else { return }
            self.error = .health(underlying: error)
            // startActivity has already run, so end the session or it keeps the app running as a workout.
            self.session?.end()
            reset()
        }
    }

    /// What Apple Health records it as, where, and for a pool swim the pool's length so the Watch can count lengths.
    private func configuration(for sport: Sport) -> HKWorkoutConfiguration {
        let config = HKWorkoutConfiguration()
        config.activityType = sport.workoutType
        config.locationType = sport.usesGPS ? .outdoor : .indoor
        switch sport {
        case .poolSwim:
            config.swimmingLocationType = .pool
            config.lapLength = HKQuantity(unit: .meter(), doubleValue: poolLength)
        case .openWaterSwim:
            config.swimmingLocationType = .openWater
        default:
            break
        }
        return config
    }

    func pause() {
        guard state == .recording else { return }
        session?.pause()
    }

    func resume() {
        guard state == .paused else { return }
        session?.resume()
    }

    func togglePause() {
        state == .paused ? resume() : pause()
    }

    /// Turn the touch screen off for a swim; the other sports have Headwind's own lock (RecordingView). This is the system's Water Lock: only
    /// holding the Digital Crown ends it (an app can't), and watchOS allows it only with the app on screen during a workout.
    func lockScreen() {
        WKInterfaceDevice.current().enableWaterLock()
    }

    func end() {
        guard isActive else { return }
        state = .saving
        clock.pause()
        location.stopUpdatingLocation()
        altimeter.stop()
        session?.end()   // finishing continues in workoutSession(_:didChangeTo:) once HealthKit confirms
    }

    func dismissSummary() {
        state = .idle
        lastSummary = nil
    }

    /// Keeps the recovered ride, journal and all, if it can't be handed to the phone. One with too little to save, as
    /// finishWorkout would refuse, is discarded.
    func saveRecovered() {
        guard let r = recovered else { return }
        if r.session == nil, RideTracker(segments: r.segments).pointCount < 2 {
            discardRecovered()
            error = .rideTooShort
            return
        }
        let summary = RideJournal.summary(of: r)
        let id = r.id ?? UUID()
        do throws(AppError) {
            if r.session == nil {
                try send(segments: r.segments, summary: summary, id: id)
            } else {
                try phone.send(session: summary, id: id)
            }
            recovered = nil
            journal.clear()
            AppLog.recording.info("Unfinished \(id: r.id) saved")
        } catch {
            AppLog.recording.error("Saving unfinished \(id: r.id): \(why: error)")
            self.error = error
        }
    }

    func discardRecovered() {
        AppLog.recording.info("Unfinished \(id: recovered?.id) discarded")
        recovered = nil
        journal.clear()
    }

    // MARK: - The route to follow

    /// Follow this route next (nil: none), picked here.
    func choose(route: FollowRoute?) {
        guard !isActive, state != .saving else { return }
        awaitedRoute = nil
        routes.store.choose(route)
    }

    /// The phone chose a route (with the sport to follow it on), or none. Applied once per choice, and not mid-recording: a route picked on
    /// the Watch since stays unless the phone clears its own. One not yet here is fetched, or picked when the phone's file arrives.
    private func phoneChose(_ choice: PhoneRouteChoice) {
        if let alerts = choice.alerts { routes.store.alerts = alerts }
        if let turns = choice.turnAlerts { routes.store.turnAlerts = turns }
        if let off = choice.offMetres, off > 0 { routes.store.offMetres = off }
        guard choice.id != phoneRoute, !isActive, state != .saving else { return }
        let was = phoneRoute
        phoneRoute = choice.id
        guard choice.id > 0 else {
            if routes.store.chosen?.id == was { routes.store.choose(nil) }
            awaitedRoute = nil
            return
        }
        if let sport = choice.sport { choose(sport: sport) }
        if let kept = routes.store.stored(choice.id) {
            routes.store.choose(kept)
            return
        }
        awaitedRoute = choice.id
        guard let pairing = phone.pairing else { return }
        let id = choice.id, sport = sport
        Task {
            guard let route = try? await APIClient(pairing: pairing).route(id, for: sport), awaitedRoute == id, !isActive else { return }
            routes.store.keep(route)
            routes.store.choose(route)
            awaitedRoute = nil
        }
    }

    /// The phone's copy of a route arrived: picked if it's the one the phone chose, and refreshed if it's the one chosen.
    private func phoneSentRoute(_ id: Int) {
        guard let route = routes.store.stored(id) else { return }
        if awaitedRoute == id, !isActive, state != .saving {
            awaitedRoute = nil
            routes.store.choose(route)
        } else if routes.store.chosen?.id == id, !isActive {
            routes.store.choose(route)
        }
    }

    // MARK: - Finishing

    /// Runs once per ride, from whichever comes first: HealthKit confirming `end()`, the system ending the
    /// session itself, or the session failing.
    private func finishWorkout(at end: Date) async {
        guard let builder, let start = clock.startedAt else { return }
        self.builder = nil   // claims the finish, so a later .ended or failure for this session does nothing
        let routeBuilder = self.routeBuilder
        state = .saving
        clock.pause(at: end)
        noteTask?.cancel()
        noteTask = nil
        location.stopUpdatingLocation()
        altimeter.stop()
        let elapsed = clock.elapsed(at: end)
        let kcal = activeEnergy > 0 ? activeEnergy : nil
        var summary = sport.usesGPS
            ? RideSummary(start: start, tracker: tracker, elapsed: elapsed, sport: sport, bikeId: bikeId, calories: kcal, kitId: kitId)
            : .session(start: start, elapsed: elapsed, sport: sport, distance: healthDistance, averageHeartRate: averageHeartRate,
                       calories: kcal, bikeId: bikeId, kitId: kitId)
        summary.workoutId = workouts.run?.workout.id
        do {
            try await builder.endCollection(at: end)
            if let workout = try await builder.finishWorkout(), tracker.pointCount >= 2 {
                _ = try? await routeBuilder?.finishRoute(with: workout, metadata: nil)
            }
        } catch {
            AppLog.recording.error("Saving \(id: recordingID) to Apple Health: \(why: error)")
            // Health couldn't save it; the ride still goes to Headwind. A session failure's error is kept.
            self.error = self.error ?? .health(underlying: error)
        }
        endLive(summary: summary)
        let id = recordingID ?? UUID()
        let keep = sport.usesGPS ? tracker.pointCount >= 2 : elapsed >= RideSummary.minimumSession
        AppLog.recording.info("\(id: id) finished after \(seconds: elapsed)\(fixed: keep ? "" : ", too short to keep"): \(count: tracker.pointCount) points kept, \(count: leftOut) left out")
        logSensorsAtEnd()
        if keep {
            do throws(AppError) {
                if sport.usesGPS {
                    try send(segments: tracker.segments, summary: summary, id: id)
                } else {
                    try phone.send(session: summary, id: id)
                }
                lastSent = true
                journal.clear()
            } catch {
                AppLog.recording.error("Queuing \(id: id) for the phone, kept on the Watch: \(why: error)")
                // Couldn't queue it for the phone (e.g. Watch storage full): keep the journal and offer it again.
                self.error = error
                recovered = journal.load()
            }
        } else {
            error = error ?? (sport.usesGPS ? .rideTooShort : .sessionTooShort)
            journal.clear()
        }
        lastSummary = summary
        session = nil
        self.routeBuilder = nil
        if let recordingID {
            routes.end(recording: recordingID)
            workouts.end(recording: recordingID)
        }
        recordingID = nil
        shareLive = nil
        showRoute = false
        state = .finished
    }

    private func send(segments: [[RidePoint]], summary: RideSummary, id: UUID) throws(AppError) {
        let gpx = GPXWriter.gpx(segments: segments, summary: summary, creator: "Headwind watchOS")
        try phone.send(gpx: gpx, summary: summary, id: id)
    }

    // MARK: - Live

    private static var battery: Int? {
        WKInterfaceDevice.current().isBatteryMonitoringEnabled = true
        let level = WKInterfaceDevice.current().batteryLevel
        return level >= 0 ? Int(level * 100) : nil
    }

    /// Every 30 s while recording with the switch on: where the Watch is, with its own token. Fire and forget, as the phone's are.
    private func postLive(force: Bool = false) {
        guard postingLive, let pairing = phone.pairing, let id = recordingID,
              LiveCadence.due(last: lastLivePost, interval: LiveCadence.watch, force: force) else { return }
        lastLivePost = .now
        let l = lastLocation
        let update = LiveUpdate(state: "riding", recording: id.uuidString, lat: l?.coordinate.latitude, lng: l?.coordinate.longitude,
                                speed_mps: state == .recording ? tracker.currentSpeed : 0, distance_m: tracker.distance,
                                elapsed_s: Int(clock.elapsed()), alt_m: l.flatMap { $0.verticalAccuracy >= 0 ? $0.altitude : nil },
                                accuracy_m: l?.horizontalAccuracy, sport: sport.rawValue, battery_pct: Self.battery)
        Task { await Self.post(update, with: pairing) }
        startLink(pairing: pairing, recording: id)
    }

    /// Ask for the recording's link, with the track so far, unless there is one, it's on its way, or the server has refused: then hand it to
    /// the phone. A failure (no signal) tries again with a later post.
    private func startLink(pairing: Pairing, recording id: UUID) {
        guard liveLink == .none || liveLink == .failed, LiveCadence.due(last: lastLinkTry, interval: LiveCadence.watch) else { return }
        lastLinkTry = .now
        liveLink = .starting
        let sport = sport
        let route = routes.route?.id ?? (sport.usesGPS ? routes.store.chosen?.id : nil)
        let body = LiveShareStart.make(recording: id, sport: sport, track: tracker.points, route: route, showRoute: showRoute)
        let client = APIClient(pairing: pairing)
        Task {
            let outcome: LiveShareOutcome
            do throws(AppError) {
                outcome = try await client.startLiveShare(body)
            } catch {
                AppLog.live.error("Starting a link for \(id: id), tried again with a later reading: \(why: error)")
                if recordingID == id { liveLink = .failed }
                return
            }
            switch outcome {
            case .refused:
                AppLog.live.error("The server won't make a link for \(id: id) (HTTP 409)")
                if recordingID == id { liveLink = .refused }
            case .shared(let reply):
                guard recordingID == id, postingLive else {
                    // Ended while the server answered: its idle post may have come first, so end the link rather than leave it running.
                    _ = try? await client.stopLiveShare(recording: id.uuidString)
                    return
                }
                liveLink = .sent
                AppLog.live.info("Link running for \(id: id)")
                LiveRecipients.log(reply.contacts, recording: id)
                liveRecipients = reply.contacts ?? []
                liveRouteMissing = route != nil && reply.route == nil
                phone.send(liveLink: .started(recording: id, reply: reply, sport: sport))
                guard !LiveRecipients.settled(liveRecipients) else { return }
                await client.followRecipients(recording: id.uuidString) { [weak self] recipients in
                    guard let self, self.recordingID == id else { return }
                    self.liveRecipients = recipients
                    if LiveRecipients.settled(recipients) {         // once, with how it went: the phone shows it too
                        LiveRecipients.log(recipients, recording: id)
                        self.phone.send(liveLink: .started(recording: id, reply: reply, sport: sport, recipients: recipients))
                    }
                }
            }
        }
    }

    /// Stop sharing, from the controls page: DELETE /api/v1/live/share with the Watch's own token, so the link ends at once for everyone who
    /// has it, and the phone drops it too. The readings still go on (Home Assistant has them), but no link is started again this recording.
    func stopLink() {
        guard liveLink == .sent, let pairing = phone.pairing, let id = recordingID else { return }
        liveLink = .stopping
        liveStopProblem = nil
        let client = APIClient(pairing: pairing)
        Task {
            do throws(AppError) {
                try await client.stopLiveShare(recording: id.uuidString)
            } catch {
                AppLog.live.error("Stopping the link for \(id: id): \(why: error)")
                guard recordingID == id else { return }
                liveLink = .sent
                liveStopProblem = "Could not stop it: \(error.localizedDescription)"
                return
            }
            guard recordingID == id else { return }
            liveLink = .stopped
            AppLog.live.info("Stopped the link for \(id: id)")
            liveRecipients = []
            phone.send(liveLink: .stopped(recording: id))
        }
    }

    /// The idle reading that ends the recording's link (it then works for an hour more).
    private func endLive(summary: RideSummary) {
        guard postingLive, let pairing = phone.pairing else { return }
        postingLive = false
        if liveLink == .sent, let id = recordingID { phone.send(liveLink: .ended(recording: id)) }
        let idle = LiveUpdate.idle(recording: recordingID, sport: sport, distance: summary.distance, elapsed: summary.elapsedTime,
                                   battery: Self.battery)
        Task { await Self.post(idle, with: pairing) }
    }

    private static func post(_ update: LiveUpdate, with pairing: Pairing) async {
        do throws(AppError) {
            _ = try await APIClient(pairing: pairing).post("live", json: update, as: Ignored.self)
            LivePostLog.shared.note(update, error: nil)
        } catch {
            LivePostLog.shared.note(update, error: error)
        }
    }

    /// What the sensors had come to when the recording ended: one that dropped and never came back shows here.
    private func logSensorsAtEnd() {
        if let quiet = heartBeats.quiet() {
            AppLog.sensors.info("At the recording's end the last heart rate was \(seconds: quiet) before")
        } else {
            AppLog.sensors.info("The recording had no heart rate")
        }
        if let quiet = powerReadings.quiet() { AppLog.sensors.info("At the recording's end the last power reading was \(seconds: quiet) before") }
        if sport.usesGPS, !sport.isSwim {
            let points = tracker.points
            let heights = points.count(where: { $0.altimeter != nil }), pressures = points.count(where: { $0.pressure != nil })
            AppLog.sensors.info("Of \(count: points.count) points, \(count: heights) have the altimeter's height and \(count: pressures) the air pressure")
        }
        if let quiet = gps.quiet(), quiet > 20 { AppLog.recording.info("No GPS for the last \(seconds: quiet)") }
    }

    private func reset() {
        location.stopUpdatingLocation()
        altimeter.stop()
        recordingID = nil
        postingLive = false
        noteTask?.cancel()
        noteTask = nil
        session = nil
        builder = nil
        routeBuilder = nil
        state = .idle
        journal.clear()
    }

    /// A timed-only session has no fixes to journal, so its progress is noted every 30 s instead.
    private func startNotes() {
        noteTask?.cancel()
        noteTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(30))
                self?.noteSession()
            }
        }
    }

    private func noteSession() {
        guard isActive, !sport.usesGPS else { return }
        journal.note(.init(at: .now, active: clock.elapsed(), distance: healthDistance > 0 ? healthDistance : nil,
                           calories: activeEnergy > 0 ? activeEnergy : nil, heartRate: averageHeartRate))
    }

    // MARK: - Events (hopped onto the main actor by the delegate methods below)

    private func sessionChanged(_ changed: HKWorkoutSession, to newState: HKWorkoutSessionState, at date: Date) {
        guard changed === session else { return }   // a session already ended or abandoned
        switch newState {
        case .running where state == .paused:
            state = .recording
            AppLog.recording.info("\(id: recordingID) resumed")
            gps = QuietSpell()
            tracker.resume()
            mapTrack.newSegment()
            clock.resume(at: date)
            readings.resumed(at: .now)
            if sport.usesGPS { journal.newSegment() }
        case .paused where state == .recording:
            state = .paused
            AppLog.recording.info("\(id: recordingID) paused")
            tracker.pause()
            clock.pause(at: date)
            noteSession()
        case .ended:
            Task { await finishWorkout(at: date) }
        default:
            break
        }
    }

    /// A failed session may never reach .ended, so end it and finish the ride here rather than wait.
    private func sessionFailed(_ failed: HKWorkoutSession, error: Error) {
        guard failed === session else { return }
        AppLog.recording.error("The workout session of \(id: recordingID) failed: \(why: error)")
        self.error = .health(underlying: error)
        failed.end()
        switch state {
        case .starting:
            reset()   // start() sees the session is gone and stops there
        case .recording, .paused, .saving:
            Task { await finishWorkout(at: Date()) }
        default:
            break
        }
    }

    private func received(_ locations: [CLLocation]) {
        guard state == .recording, sport.usesGPS else { return }
        lastGPSError = nil
        if let quiet = gps.heard(limit: 20) { AppLog.recording.info("GPS came back after \(seconds: quiet)") }
        let fresh = locations.filter { $0.timestamp >= (clock.startedAt ?? .distantPast) }
        var kept: [CLLocation] = []
        let near = phone.isNear
        if near != phoneWasNear {
            phoneWasNear = near
            AppLog.sensors.info("The iPhone is \(fixed: near ? "near" : "not near")")
        }
        for loc in fresh {
            let point = readings.filled(RidePoint(loc), phoneNear: near)
            if tracker.add(point) {
                journal.append(point)
                mapTrack.add(point)
                if let recordingID { routes.fix(lat: point.lat, lon: point.lon, at: point.time, recording: recordingID, sport: sport) }
                kept.append(loc)
            } else {
                leftOut += 1
            }
        }
        if !kept.isEmpty, let routeBuilder {
            // Best effort: the GPX for Headwind already has these points; only the Health map would miss them.
            Task { try? await routeBuilder.insertRouteData(kept) }
        }
        if let moving = kept.last(where: { $0.course >= 0 && $0.speed >= RideTracker.headingSpeed }) {
            course = moving.course
        }
        if let last = kept.last {
            lastLocation = last
            postLive()
        }
    }

    private func collected(_ statistics: [HKQuantityType: HKStatistics]) {
        let perMinute = HKUnit.count().unitDivided(by: .minute())
        if let hr = statistics[HKQuantityType(.heartRate)] {
            if let quiet = heartBeats.heard(limit: 30) { AppLog.sensors.info("Heart rate again after \(seconds: quiet)") }
            if let latest = hr.mostRecentQuantity() {
                let bpm = Int(latest.doubleValue(for: perMinute).rounded())
                heartRate = bpm
                readings.heartRate = Latest(value: bpm, at: Self.taken(hr))
            }
            if let avg = hr.averageQuantity() { averageHeartRate = Int(avg.doubleValue(for: perMinute).rounded()) }
        }
        if let energy = statistics[HKQuantityType(.activeEnergyBurned)]?.sumQuantity() {
            activeEnergy = energy.doubleValue(for: .kilocalorie())
        }
        // A power meter on the bike, or on a run the Watch's own running power
        if let stats = statistics[HKQuantityType(.cyclingPower)] ?? statistics[HKQuantityType(.runningPower)], let watts = stats.mostRecentQuantity() {
            let reading = Int(watts.doubleValue(for: .watt()).rounded())
            power = reading
            let at = Self.taken(stats)
            readings.power = Latest(value: reading, at: at)
            if at != lastPowerAt {
                lastPowerAt = at
                if let quiet = powerReadings.heard(limit: 30) { AppLog.sensors.info("Power readings again after \(seconds: quiet)") }
                recentPower.add(reading, at: .now)
            }
        }
        if let stats = statistics[HKQuantityType(.cyclingCadence)], let rpm = stats.mostRecentQuantity() {
            let reading = Int(rpm.doubleValue(for: perMinute).rounded())
            cadence = reading
            readings.cadence = Latest(value: reading, at: Self.taken(stats))
        }
        func latest(_ type: HKQuantityTypeIdentifier, _ unit: HKUnit) -> Latest<Double>? {
            guard let stats = statistics[HKQuantityType(type)], let quantity = stats.mostRecentQuantity() else { return nil }
            return Latest(value: quantity.doubleValue(for: unit), at: Self.taken(stats))
        }
        readings.stride = latest(.runningStrideLength, .meter()) ?? readings.stride
        readings.contact = latest(.runningGroundContactTime, .secondUnit(with: .milli)) ?? readings.contact
        readings.oscillation = latest(.runningVerticalOscillation, .meterUnit(with: .centi)) ?? readings.oscillation
        if let type = sport.distanceType, let d = statistics[type]?.sumQuantity() {
            healthDistance = d.doubleValue(for: .meter())
        }
    }

    /// When the latest reading of a sensor was taken, not when HealthKit handed it over.
    private static func taken(_ stats: HKStatistics) -> Date { stats.mostRecentQuantityDateInterval()?.end ?? .now }

    private func heard(_ reading: Altimeter.Reading) {
        switch reading {
        case .altitude(let metres): readings.heard(altitude: metres, at: .now)
        case .pressure(let kilopascals): readings.heard(kilopascals: kilopascals, at: .now)
        }
    }
}

extension WorkoutManager: HKWorkoutSessionDelegate {
    nonisolated func workoutSession(_ workoutSession: HKWorkoutSession, didChangeTo toState: HKWorkoutSessionState,
                                    from fromState: HKWorkoutSessionState, date: Date) {
        Task { @MainActor in self.sessionChanged(workoutSession, to: toState, at: date) }
    }

    nonisolated func workoutSession(_ workoutSession: HKWorkoutSession, didFailWithError error: Error) {
        Task { @MainActor in self.sessionFailed(workoutSession, error: error) }
    }
}

extension WorkoutManager: HKLiveWorkoutBuilderDelegate {
    nonisolated func workoutBuilderDidCollectEvent(_ workoutBuilder: HKLiveWorkoutBuilder) {}

    nonisolated func workoutBuilder(_ workoutBuilder: HKLiveWorkoutBuilder, didCollectDataOf collectedTypes: Set<HKSampleType>) {
        var stats: [HKQuantityType: HKStatistics] = [:]
        for case let type as HKQuantityType in collectedTypes {
            if let s = workoutBuilder.statistics(for: type) { stats[type] = s }
        }
        Task { @MainActor in self.collected(stats) }
    }
}

extension WorkoutManager: CLLocationManagerDelegate {
    nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        Task { @MainActor in self.received(locations) }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: any Error) {
        Task { @MainActor in
            guard self.lastGPSError != (error as NSError).code else { return }
            self.lastGPSError = (error as NSError).code
            AppLog.recording.error("GPS: \(why: error)")
        }
    }
}
