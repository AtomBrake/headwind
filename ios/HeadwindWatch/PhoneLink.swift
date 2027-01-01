import Foundation
import Observation
import os
import WatchConnectivity
import WidgetKit

/// Watch end of the iPhone link. Finished rides go to the phone with transferFile, which the system queues and
/// delivers whenever the phone is reachable, even hours later, so riding without the phone is fine.
/// The phone sends back the server's units, whether it's paired, which server, the rider's bikes and kit, and a token of the Watch's own.
///
/// With that token the Watch also uploads a ride itself, over Wi-Fi or cellular, when the phone hasn't taken it within `directGrace`
/// (it's out of range). The upload goes through a background `URLSession`, queued at once to start when the grace period ends, so it goes
/// with the app suspended (wrist down, another app opened) and watchOS wakes the app for the reply. Whichever gets there first, the server
/// keeps one copy: both send the recording's id as its client_id, a ride's GPX is matched by content, and once the Watch's own upload
/// succeeds the queued transfer is cancelled so the phone doesn't send it again; once the phone has it, the Watch's upload is cancelled.
///
/// Each recording keeps the server the phone was paired with when it was saved (RideSummary.server), and goes there and nowhere else: when the
/// phone moves to another server, a recording still in the outbox isn't uploaded to the new one with the Watch's new token, and the phone
/// files it under its own server (SavedRide.server), where Recordings offers to send it to the new one instead.
@MainActor
@Observable
final class PhoneLink: NSObject {
    private(set) var units = Units(system: "metric")
    private(set) var phonePaired = true
    private(set) var bikes: [Bike] = []
    private(set) var kit: [Kit] = []
    /// The server's list of sports, from the phone, kept for a start without it; nil from an older server or iPhone app.
    private var listed: [SportFamily]? = PhoneLink.families(UserDefaults.standard.data(forKey: PhoneLink.sportsKey))
    private static let sportsKey = "sport-families"
    /// The sports to choose from, by family, in the web's order and words.
    var sports: [SportFamily] { listed.map(SportFamily.recordable) ?? SportFamily.builtIn }
    /// The server the phone is paired with, stamped on each recording saved here; nil from an older iPhone app, or while it's unpaired.
    private(set) var server: URL?
    /// The phone's Settings default for the live tracking link, which the start screen's switch starts from.
    private(set) var shareLiveDefault = false
    /// False with Live tracking switched off in the server's Settings → Features: no switch on the start screen, and no link.
    private(set) var liveOn = true
    /// Rides in the outbox: not yet confirmed delivered to the phone or the server.
    private(set) var waitingToSend = 0
    /// Whether the iPhone is in reach now, as far as watchOS tells.
    var isNear: Bool { WCSession.isSupported() && WCSession.default.activationState == .activated && WCSession.default.isReachable }
    /// Why rides are stuck in the outbox (e.g. Headwind isn't installed on the iPhone); nil while sending normally.
    private(set) var sendProblem: String?
    /// The Watch's own pairing, from the phone; nil until the phone has made one (or on an older server).
    private(set) var pairing: Pairing?
    /// Set by WorkoutManager: the route chosen on the phone (or none), and a route the phone sent, now kept in RouteStore's folder.
    /// The planned workouts of today and tomorrow, from the phone or from the server.
    let workouts = WatchWorkouts()
    /// How the exercises look: from the server, with the token of the Watch.
    let pictures = ExercisePictures()
    @ObservationIgnored var onRouteChoice: ((PhoneRouteChoice) -> Void)?
    @ObservationIgnored var onRouteFile: ((Int) -> Void)?
    /// Where the log last sent to the phone has got to (WatchLogButton), and which one that is.
    enum LogTransfer { case none, waiting, sent, failed }
    private(set) var logTransfer = LogTransfer.none
    @ObservationIgnored private var logSending: String?
    /// Set when the last ride went straight to the server from the Watch.
    private(set) var lastDirect: Date?
    /// Failed attempts per outbox file, for backing off, and the files waiting out a backoff.
    @ObservationIgnored private var failures: [String: Int] = [:]
    @ObservationIgnored private var retrying: Set<String> = []
    /// Outbox files being checked for an upload already queued, so two calls don't both queue one.
    @ObservationIgnored private var directPending: Set<String> = []
    /// The Watch's own uploads; created in init so a relaunch to finish them is ready to hear their replies.
    @ObservationIgnored private var uploads: URLSession!
    /// Waiting in `uploadEventsHandled` for the upload session's replies; `eventsHandled` is set if they came before anyone waited.
    @ObservationIgnored private var eventWaiters: [CheckedContinuation<Void, Never>] = []
    @ObservationIgnored private var eventsHandled = false
    @ObservationIgnored private let keychain = KeychainPairingStore.watch

    /// How long the phone has to take a ride before the Watch sends it itself: long enough for a phone in the jersey pocket, short enough
    /// that a ride from a run without the phone is on the server before the Watch is back on its charger.
    static let directGrace: Duration = {
        #if DEBUG
        // WatchRecordRideUITests doesn't wait the whole of it out.
        if let seconds = ProcessInfo.processInfo.environment["HW_WATCH_GRACE"].flatMap(Int.init) { return .seconds(seconds) }
        #endif
        return .seconds(45)
    }()

    /// The upload session's identifier, which watchOS wakes the app with when its uploads have replies (`backgroundTask(.urlSession)`).
    static let uploadSessionID = "io.github.atombrake.headwind.watch.uploads"

    private let outbox: URL = {
        let dir = (try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))
            ?? FileManager.default.temporaryDirectory
        let url = dir.appending(path: "Outbox", directoryHint: .isDirectory)
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }()

    /// Each upload's body, written out for the background session, which only sends from a file.
    private let bodies: URL = {
        let dir = (try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))
            ?? FileManager.default.temporaryDirectory
        let url = dir.appending(path: "Uploads", directoryHint: .isDirectory)
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }()

    override init() {
        super.init()
        pairing = keychain.load()         // moves one from before the complications to where they can read it
        if pairing != nil { WidgetStore.shared.markOpened() }
        AppLog.watch.info("\(fixed: pairing == nil ? "No token of its own: recordings go through the phone" : "The Watch has a token of its own"), \(count: outboxRides().count) recordings waiting")
        let replies = UploadReplies(
            finished: { [weak self] task, authorization, result in
                Task { @MainActor in self?.finishedDirect(task, authorization: authorization, result) }
            },
            eventsFinished: { [weak self] in
                Task { @MainActor in self?.uploadEventsFinished() }
            })
        uploads = URLSession(configuration: .background(withIdentifier: Self.uploadSessionID), delegate: replies, delegateQueue: nil)
        #if DEBUG
        // WatchRecordRideUITests' server, in place of the pairing the phone would send. Not kept. The link to the phone stays off: a simulator says
        // the phone has a recording at once, even with the iPhone shut, and the Watch's own upload is cancelled.
        let env = ProcessInfo.processInfo.environment
        if let server = env["HW_WATCH_SERVER"], let token = env["HW_WATCH_TOKEN"] {
            pairing = try? PairLink.make(server: server, token: token)
            return
        }
        #endif
        guard WCSession.isSupported() else { return }
        WCSession.default.delegate = self
        WCSession.default.activate()
    }

    /// Queue a ride's GPX for the phone (and, after the grace period, the server). The file is named by the recording's id, given at Start,
    /// so its upload's client_id is the id its live posts carried.
    func send(gpx: Data, summary: RideSummary, id: UUID = UUID()) throws(AppError) {
        let summary = stamped(summary)
        let file = outbox.appending(path: "\(id.uuidString).gpx")
        do {
            try gpx.write(to: file, options: .atomic)
        } catch {
            throw .storage(underlying: error)
        }
        // Kept so the ride can be sent again on a later launch; without it the phone falls back to the GPX alone.
        try? JSONEncoder().encode(summary).write(to: sidecar(file), options: .atomic)
        transfer(file, summary: summary)
        scheduleDirect(file)
    }

    /// Queue a timed-only session: its file is its summary.
    func send(session summary: RideSummary, id: UUID = UUID()) throws(AppError) {
        let summary = stamped(summary)
        let file = outbox.appending(path: "\(id.uuidString).\(WatchLink.sessionKind)")
        do {
            try JSONEncoder().encode(summary).write(to: file, options: .atomic)
        } catch {
            throw .storage(underlying: error)
        }
        transfer(file, summary: summary)
        scheduleDirect(file)
    }

    /// The recording with the phone's server on it, unless it has one already, and the sport's name in that server's list.
    private func stamped(_ summary: RideSummary) -> RideSummary {
        var s = summary
        if s.server == nil {
            s.server = server
            s.listedSport = listed?.lazy.flatMap(\.sports).first { $0.recordAs == summary.sport }?.sport
        }
        return s
    }

    /// A live tracking link this Watch started, or its recording's end, for the phone to offer (or show as finished). Queued and delivered
    /// once, even if the phone app isn't running, whenever the two are next in reach.
    func send(liveLink message: LiveLinkMessage) {
        guard WCSession.isSupported(), WCSession.default.activationState == .activated else { return }
        WCSession.default.transferUserInfo([WatchLink.liveLinkKey: message.dictionary])
    }

    /// Send the phone this Watch's log, for its Export logs. The system queues it as it does recordings; one still waiting is replaced.
    func sendLog() {
        guard WCSession.isSupported(), WCSession.default.activationState == .activated else {
            AppLog.watch.error("Sending the log to the phone: the link to it hasn't started")
            logTransfer = .failed
            return
        }
        for transfer in WCSession.default.outstandingFileTransfers where transfer.file.metadata?[WatchLink.kindKey] as? String == WatchLink.logKind {
            transfer.cancel()
        }
        let id = UUID().uuidString
        let file = FileManager.default.temporaryDirectory.appending(path: "log-\(id).txt")
        AppLog.watch.info("Sending this log to the phone")
        do {
            try Data(LogExport.text(device: "Apple Watch").utf8).write(to: file, options: .atomic)
        } catch {
            AppLog.watch.error("Writing the log for the phone: \(why: error)")
            logTransfer = .failed
            return
        }
        logSending = id
        logTransfer = .waiting
        WCSession.default.transferFile(file, metadata: [WatchLink.kindKey: WatchLink.logKind, WatchLink.idKey: id])
    }

    private func logSent(_ id: String?, file: URL, failed: Bool) {
        try? FileManager.default.removeItem(at: file)
        if id == logSending { logTransfer = failed ? .failed : .sent }          // not one replaced since
    }

    private func transfer(_ file: URL, summary: RideSummary?) {
        AppLog.watch.info("Queued \(id: Self.id(of: file)) for the phone")
        var metadata = summary?.dictionary ?? [:]
        metadata[WatchLink.kindKey] = file.pathExtension == WatchLink.sessionKind ? WatchLink.sessionKind : WatchLink.rideKind
        metadata[WatchLink.idKey] = file.deletingPathExtension().lastPathComponent
        WCSession.default.transferFile(file, metadata: metadata)
        refreshCount()
    }

    /// Queue every outbox ride the system isn't already sending: ones given up on after a permanent error, or
    /// left waiting out a backoff when the app was last closed. Each also gets its direct upload again.
    private func resendOutbox() {
        let queued = Set(WCSession.default.outstandingFileTransfers.map { $0.file.fileURL.lastPathComponent })
        for file in outboxRides() {
            if !queued.contains(file.lastPathComponent) && !retrying.contains(file.lastPathComponent) {
                transfer(file, summary: summary(of: file))
            }
            scheduleDirect(file)
        }
        // Bodies whose upload finished while the app wasn't there to tidy up; an hour old, so not one being queued now.
        Task {
            let live = Set(await uploads.allTasks.compactMap { DirectTask($0)?.body })
            let files = (try? FileManager.default.contentsOfDirectory(at: bodies, includingPropertiesForKeys: [.creationDateKey])) ?? []
            for body in files where !live.contains(body.lastPathComponent) {
                let made = (try? body.resourceValues(forKeys: [.creationDateKey]))?.creationDate ?? .distantPast
                if made < .now - 3600 { try? FileManager.default.removeItem(at: body) }
            }
        }
    }

    /// Try a failed transfer again after 15 s, doubling each time up to 30 min, so a phone that keeps refusing
    /// doesn't keep the radio busy.
    private func retry(_ file: URL, summary: RideSummary?) {
        let name = file.lastPathComponent
        let attempt = failures[name, default: 0] + 1
        failures[name] = attempt
        let delay = Self.backoff(attempt)
        retrying.insert(name)
        Task { [weak self] in
            try? await Task.sleep(for: .seconds(delay))
            guard let self else { return }
            self.retrying.remove(name)
            guard FileManager.default.fileExists(atPath: file.path) else { return }
            self.transfer(file, summary: summary)
        }
    }

    /// 15 s, 30 s, 1 min… up to 30 min.
    nonisolated static func backoff(_ attempt: Int) -> Double {
        min(15 * Double(1 << min(max(attempt, 1) - 1, 7)), 30 * 60)
    }

    // MARK: - Straight to the server

    /// Queue the Watch's own upload of an outbox file, to start after the grace period (or a failure's backoff) unless the phone takes it
    /// first. The background session keeps it across launches, so only one per file is ever queued. Cellular on the Watch is expensive,
    /// so each failure backs off as transfers do.
    private func scheduleDirect(_ file: URL, after attempt: Int = 0) {
        let name = file.lastPathComponent
        guard pairing != nil, !directPending.contains(name) else { return }
        directPending.insert(name)
        Task {
            defer { directPending.remove(name) }
            let queued = await uploads.allTasks.contains { $0.state != .canceling && DirectTask($0)?.file == name }
            guard !queued else { return }
            let wait = attempt == 0 ? Self.directGrace : .seconds(Self.backoff(attempt))
            queueDirect(file, attempt: attempt, at: .now + TimeInterval(wait.components.seconds))
        }
    }

    private func queueDirect(_ file: URL, attempt: Int, at begin: Date) {
        guard let pairing, FileManager.default.fileExists(atPath: file.path(percentEncoded: false)) else { return }   // the phone took it meanwhile
        let isSession = file.pathExtension == WatchLink.sessionKind
        guard let summary = summary(of: file), let id = UUID(uuidString: file.deletingPathExtension().lastPathComponent) else { return }
        // Made for another server than this pairing's (the phone has moved since): the phone's copy waits for that one.
        if let made = summary.server, !made.isSameServer(as: pairing.server) { return }
        let gpx = isSession ? nil : try? Data(contentsOf: file)
        guard isSession || gpx != nil else { return }      // a ride whose GPX can't be read isn't sent as a session: the phone's copy will do
        var request: URLRequest
        do throws(AppError) {
            request = try Uploader.request(summary: summary, id: id, name: GPXWriter.rideName(summary), gpx: gpx,
                                           with: APIClient(pairing: pairing))
        } catch {
            AppLog.upload.error("\(id: id) isn't sent by the Watch itself: \(why: error)")
            return                                         // too short to keep: the phone's copy will say so
        }
        let direct = DirectTask(file: file.lastPathComponent, attempt: attempt, body: "\(UUID().uuidString).body")
        let body = bodies.appending(path: direct.body)
        guard let data = request.httpBody, (try? data.write(to: body, options: .atomic)) != nil else { return }
        request.httpBody = nil
        let task = uploads.uploadTask(with: request, fromFile: body)
        task.taskDescription = direct.description
        task.earliestBeginDate = begin
        task.countOfBytesClientExpectsToSend = Int64(data.count)
        task.countOfBytesClientExpectsToReceive = 4096
        task.resume()
        AppLog.upload.info("Queued the Watch's own upload of \(id: id), try \(count: attempt + 1), in \(seconds: begin.timeIntervalSinceNow) unless the phone takes it")
    }

    /// An upload's reply, or nil for one cancelled because the phone took the ride (or the pairing changed).
    private func finishedDirect(_ direct: DirectTask, authorization: String?, _ result: Result<UploadReply, AppError>?) {
        try? FileManager.default.removeItem(at: bodies.appending(path: direct.body))
        let file = outbox.appending(path: direct.file)
        switch result {
        case nil:
            AppLog.upload.info("The Watch's own upload of \(id: Self.id(of: file)) cancelled: the phone took it, or the pairing changed")
        case .success:
            AppLog.upload.info("The Watch uploaded \(id: Self.id(of: file)) itself")
            // On the server: stop the phone sending it again, and let it go here.
            for transfer in WCSession.default.outstandingFileTransfers where transfer.file.fileURL.lastPathComponent == direct.file {
                transfer.cancel()
            }
            lastDirect = .now
            WidgetCenter.shared.reloadTimelines(ofKind: WidgetKind.week)
            delivered(file)
            refreshCount()
        case .failure(.unauthorised):
            AppLog.upload.error("The Watch's own upload of \(id: Self.id(of: file)): \(why: AppError.unauthorised)")
            // Revoked under Settings → Phones: back to sending through the phone only. A pairing the phone has replaced since is kept.
            if let pairing, authorization == "Bearer \(pairing.token)" { forgetPairing() }
        case .failure(let error) where error.isRejection:
            AppLog.upload.error("The Watch's own upload of \(id: Self.id(of: file)), left to the phone: \(why: error)")
            // The server can't read it; the phone's copy will say so in its list.
        case .failure(let error):
            AppLog.upload.error("The Watch's own upload of \(id: Self.id(of: file)), trying again: \(why: error)")
            scheduleDirect(file, after: direct.attempt + 1)
        }
    }

    /// Cancel the Watch's queued uploads: of one file, or all of them.
    private func cancelDirect(_ name: String? = nil) {
        uploads.getAllTasks { tasks in
            for task in tasks where name == nil || DirectTask(task)?.file == name { task.cancel() }
        }
    }

    /// For the app's `backgroundTask(.urlSession)`: returns once the upload session has handed over its replies, or after 15 s.
    func uploadEventsHandled() async {
        guard !eventsHandled else {
            eventsHandled = false
            return
        }
        await withCheckedContinuation { waiter in
            eventWaiters.append(waiter)
            Task {
                try? await Task.sleep(for: .seconds(15))
                self.resumeEventWaiters()
            }
        }
    }

    private func uploadEventsFinished() {
        if eventWaiters.isEmpty { eventsHandled = true }
        resumeEventWaiters()
    }

    private func resumeEventWaiters() {
        let waiters = eventWaiters
        eventWaiters = []
        waiters.forEach { $0.resume() }
    }

    /// The pairing the phone made for the Watch, checked as a pairing link is (https only, a well-formed token).
    private func adopt(server: String, token: String) {
        guard let made = try? PairLink.make(server: server, token: token) else {
            AppLog.watch.error("The phone sent a pairing the Watch can't use")
            return
        }
        AppLog.watch.info("The Watch has a token of its own from the phone")
        keychain.save(made)
        pairing = made
        WidgetStore.shared.markOpened()
        WidgetCenter.shared.reloadAllTimelines()
        // Uploads queued with an earlier pairing carry its token: queue them again with this one, those made for this server only.
        Task {
            for task in await uploads.allTasks { task.cancel() }
            resendOutbox()
        }
    }

    private func forgetPairing() {
        AppLog.watch.info("The Watch forgot its own token: recordings go through the phone")
        keychain.clear()
        pairing = nil
        WidgetStore.shared.clear()
        workouts.forget()
        WidgetCenter.shared.reloadAllTimelines()
        cancelDirect()
    }

    // MARK: - Outbox

    private func delivered(_ file: URL) {
        try? FileManager.default.removeItem(at: file)
        try? FileManager.default.removeItem(at: sidecar(file))
        failures[file.lastPathComponent] = nil
        cancelDirect(file.lastPathComponent)
        sendProblem = nil
    }

    private func outboxRides() -> [URL] {
        let files = (try? FileManager.default.contentsOfDirectory(at: outbox, includingPropertiesForKeys: nil)) ?? []
        return files.filter { $0.pathExtension == "gpx" || $0.pathExtension == WatchLink.sessionKind }
    }

    nonisolated private static func id(of file: URL) -> UUID? { UUID(uuidString: file.deletingPathExtension().lastPathComponent) }

    /// A ride's summary sits beside its GPX; a session's file is its summary.
    private func sidecar(_ file: URL) -> URL {
        file.pathExtension == WatchLink.sessionKind ? file : file.deletingPathExtension().appendingPathExtension("json")
    }

    private func summary(of file: URL) -> RideSummary? {
        (try? Data(contentsOf: sidecar(file))).flatMap { try? JSONDecoder().decode(RideSummary.self, from: $0) }
    }

    private func refreshCount() {
        waitingToSend = outboxRides().count
    }

    /// Errors no retry will fix, e.g. Headwind isn't installed on the iPhone. Anything else (out of range,
    /// session not active yet, timed out) is worth trying again.
    nonisolated private static func isPermanent(_ error: Error) -> Bool {
        guard let code = (error as? WCError)?.code else { return false }
        switch code {
        case .sessionNotSupported, .sessionMissingDelegate, .deviceNotPaired, .companionAppNotInstalled,
             .watchAppNotInstalled, .invalidParameter, .payloadTooLarge, .payloadUnsupportedTypes, .fileAccessDenied:
            return true
        default:
            return false
        }
    }

    private func apply(units system: String?, paired: Bool?, bikes: [Bike]?, shareLive: Bool?, liveOn: Bool?, kit: [Kit]? = nil,
                       server: URL?? = nil, sports: Data?? = nil) {
        if let sports {
            listed = Self.families(sports)
            UserDefaults.standard.set(listed == nil ? nil : sports, forKey: Self.sportsKey)
        }
        if let kit { self.kit = kit }
        if let server { self.server = server }
        if let shareLive { shareLiveDefault = shareLive }
        liveOn.map { self.liveOn = $0 }
        if let system { units = Units(system: system) }
        if let paired { phonePaired = paired }
        if let bikes { self.bikes = bikes }
    }

    /// The bikes in an application context, or nil if it has none (an older iPhone app).
    nonisolated private static func bikes(in context: [String: Any]) -> [Bike]? {
        (context[WatchLink.bikesKey] as? [[String: Any]])?.compactMap(Bike.init(dictionary:))
    }

    /// The kit in an application context, or nil if it has none (an older iPhone app).
    nonisolated private static func kit(in context: [String: Any]) -> [Kit]? {
        (context[WatchLink.kitKey] as? [[String: Any]])?.compactMap(Kit.init(dictionary:))
    }

    nonisolated private static func families(_ data: Data?) -> [SportFamily]? {
        data.flatMap { try? JSONDecoder().decode([SportFamily].self, from: $0) }
    }

    /// The server's list of sports in an application context: .some(nil) from a server without one, nil when the phone has sent nothing yet.
    nonisolated private static func sports(in context: [String: Any]) -> Data?? {
        guard context[WatchLink.unitsKey] != nil else { return nil }
        return .some(context[WatchLink.sportsKey] as? Data)
    }

    /// The phone's server in an application context: .some(nil) while it's unpaired, nil from an older iPhone app that doesn't say.
    nonisolated private static func server(in context: [String: Any]) -> URL?? {
        guard context[WatchLink.kitKey] != nil else { return nil }       // sent with the kit, by an app that knows the key
        return .some((context[WatchLink.serverKey] as? String).flatMap(URL.init(string:)))
    }
}

extension PhoneLink: WCSessionDelegate {
    nonisolated func session(_ session: WCSession, activationDidCompleteWith state: WCSessionActivationState, error: Error?) {
        if let error {
            AppLog.watch.error("Starting the link to the phone: \(why: error)")
        } else {
            AppLog.watch.info("Link to the phone started, its Headwind app \(fixed: session.isCompanionAppInstalled ? "installed" : "not installed")")
        }
        let context = session.receivedApplicationContext
        let units = context[WatchLink.unitsKey] as? String, paired = context[WatchLink.pairedKey] as? Bool
        let bikes = Self.bikes(in: context), share = context[WatchLink.shareLiveKey] as? Bool, liveOn = context[WatchLink.liveOnKey] as? Bool
        let kit = Self.kit(in: context), server = Self.server(in: context), sports = Self.sports(in: context)
        let activated = state == .activated
        let route = PhoneRouteChoice(context[WatchLink.routeKey])
        let workouts = context[WatchLink.workoutsKey] as? Data
        Task { @MainActor in
            self.apply(units: units, paired: paired, bikes: bikes, shareLive: share, liveOn: liveOn, kit: kit, server: server, sports: sports)
            if let route { self.onRouteChoice?(route) }
            if let workouts { self.workouts.take(data: workouts) }
            if activated { self.resendOutbox() }
            self.refreshCount()
        }
    }

    nonisolated func session(_ session: WCSession, didReceiveApplicationContext context: [String: Any]) {
        let units = context[WatchLink.unitsKey] as? String, paired = context[WatchLink.pairedKey] as? Bool
        let bikes = Self.bikes(in: context), share = context[WatchLink.shareLiveKey] as? Bool, liveOn = context[WatchLink.liveOnKey] as? Bool
        let kit = Self.kit(in: context), server = Self.server(in: context), sports = Self.sports(in: context)
        let route = PhoneRouteChoice(context[WatchLink.routeKey])
        let workouts = context[WatchLink.workoutsKey] as? Data
        Task { @MainActor in
            self.apply(units: units, paired: paired, bikes: bikes, shareLive: share, liveOn: liveOn, kit: kit, server: server, sports: sports)
            if let route { self.onRouteChoice?(route) }
            if let workouts { self.workouts.take(data: workouts) }
        }
    }

    /// A route the phone sent to follow: kept with the Watch's routes (RouteStore), named by its id. Moved before returning, as the system
    /// deletes the received file then.
    nonisolated func session(_ session: WCSession, didReceive file: WCSessionFile) {
        guard file.metadata?[WatchLink.kindKey] as? String == WatchLink.routeKind, let id = file.metadata?[WatchLink.idKey] as? Int,
              let data = try? Data(contentsOf: file.fileURL), (try? JSONDecoder().decode(FollowRoute.self, from: data))?.isUsable == true
        else { return }
        let dir = RouteStore.standardDirectory
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        guard (try? data.write(to: dir.appending(path: "route-\(id).json"), options: .atomic)) != nil else { return }
        Task { @MainActor in self.onRouteFile?(id) }
    }

    /// The Watch's own pairing (or word to forget it), sent once by the phone with transferUserInfo.
    nonisolated func session(_ session: WCSession, didReceiveUserInfo userInfo: [String: Any] = [:]) {
        let forget = userInfo[WatchLink.forgetKey] as? Bool == true
        let server = userInfo[WatchLink.watchServerKey] as? String, token = userInfo[WatchLink.watchTokenKey] as? String
        Task { @MainActor in
            if forget {
                self.forgetPairing()
            } else if let server, let token {
                self.adopt(server: server, token: token)
            }
        }
    }

    /// A transfer the Watch cancelled after uploading the ride itself has already let go of its file, so a retry finds nothing to send.
    nonisolated func session(_ session: WCSession, didFinish fileTransfer: WCSessionFileTransfer, error: Error?) {
        let url = fileTransfer.file.fileURL
        if fileTransfer.file.metadata?[WatchLink.kindKey] as? String == WatchLink.logKind {
            if let error { AppLog.watch.error("Sending the log to the phone: \(why: error)") }
            let id = fileTransfer.file.metadata?[WatchLink.idKey] as? String, failed = error != nil
            Task { @MainActor in self.logSent(id, file: url, failed: failed) }
            return
        }
        if let error {
            AppLog.watch.error("Handing \(id: Self.id(of: url)) to the phone, \(fixed: Self.isPermanent(error) ? "tried again when the app next starts" : "trying again"): \(why: error)")
        } else {
            AppLog.watch.info("The phone has \(id: Self.id(of: url))")
        }
        let summary = fileTransfer.file.metadata.flatMap(RideSummary.init(dictionary:))
        let permanent = error.map(Self.isPermanent), message = error?.localizedDescription
        Task { @MainActor in
            switch permanent {
            case nil:
                self.delivered(url)
            case true?:
                // Retrying won't help; the ride stays in the outbox and is sent again on the next launch.
                self.sendProblem = message
            case false?:
                self.retry(url, summary: summary)
            }
            self.refreshCount()
        }
    }
}

/// One of the Watch's own uploads, kept in its task's `taskDescription` so it survives a relaunch: the outbox file it sends, which attempt
/// it is (for the backoff) and its body's file.
private struct DirectTask: Sendable, CustomStringConvertible {
    var file: String
    var attempt: Int
    var body: String

    init(file: String, attempt: Int, body: String) {
        self.file = file
        self.attempt = attempt
        self.body = body
    }

    init?(_ task: URLSessionTask) {
        let parts = task.taskDescription?.split(separator: "/").map(String.init) ?? []
        guard parts.count == 3, let attempt = Int(parts[1]) else { return nil }
        self.init(file: parts[0], attempt: attempt, body: parts[2])
    }

    /// File names have no slash.
    var description: String { "\(file)/\(attempt)/\(body)" }
}

/// The upload session's delegate: gathers each reply, which can come in pieces, and hands it over when its task completes.
private final class UploadReplies: NSObject, URLSessionDataDelegate, Sendable {
    private let received = OSAllocatedUnfairLock(initialState: [Int: Data]())
    private let finished: @Sendable (DirectTask, String?, Result<UploadReply, AppError>?) -> Void
    private let eventsFinished: @Sendable () -> Void

    init(finished: @escaping @Sendable (DirectTask, String?, Result<UploadReply, AppError>?) -> Void,
         eventsFinished: @escaping @Sendable () -> Void) {
        self.finished = finished
        self.eventsFinished = eventsFinished
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        received.withLock { $0[dataTask.taskIdentifier, default: Data()].append(data) }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        let data = received.withLock { $0.removeValue(forKey: task.taskIdentifier) } ?? Data()
        guard let direct = DirectTask(task) else { return }
        let authorization = task.originalRequest?.value(forHTTPHeaderField: "Authorization")
        let result: Result<UploadReply, AppError>?
        if let error {
            result = (error as? URLError)?.code == .cancelled ? nil : .failure(.networkError(underlying: error))
        } else if let http = task.response as? HTTPURLResponse {
            do throws(AppError) {
                result = .success(try APIClient.reply(data, status: http.statusCode, as: UploadReply.self))
            } catch {
                result = .failure(error)
            }
        } else {
            result = .failure(.unexpectedResponse)
        }
        finished(direct, authorization, result)
    }

    func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) {
        eventsFinished()
    }
}

/// The route chosen on the phone, from its application context (WatchLink.routeKey): the route's id (0 for none), the sport to follow it on,
/// and the alert settings.
struct PhoneRouteChoice: Sendable, Equatable {
    var id: Int
    var sport: Sport?
    var alerts: Bool?
    var offMetres: Double?
    var turnAlerts: Bool?

    init?(_ value: Any?) {
        guard let d = value as? [String: Any], let id = d["id"] as? Int else { return nil }
        self.id = id
        sport = (d["sport"] as? String).flatMap(Sport.init(rawValue:))
        alerts = d["alerts"] as? Bool
        offMetres = d["off"] as? Double
        turnAlerts = d["turns"] as? Bool
    }
}
