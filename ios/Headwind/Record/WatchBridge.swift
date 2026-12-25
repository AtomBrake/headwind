import Foundation
import Observation
import WatchConnectivity

/// iPhone end of the Watch link. Rides recorded on the Watch arrive as GPX file transfers (queued by the
/// system, delivered even if this app wasn't running), timed-only sessions as their summary, and go into the RideStore to upload with
/// the phone's pairing. In the other direction the phone tells the Watch which units to show, whether it's paired, and the rider's bikes
/// for its bike picker, and gives it a token of its own (POST /api/v1/devices/watch) so it can upload a ride itself when the phone isn't
/// with it. Each recording carries the Watch's id for it, so whichever way it arrives the server keeps one copy.
@MainActor
@Observable
final class WatchBridge: NSObject {
    @ObservationIgnored private let store: RideStore
    /// Called after a Watch ride is stored, to start its upload.
    @ObservationIgnored var onRideReceived: (() -> Void)?
    /// Called with a live tracking link the Watch started (or its recording's end), for LiveShareController.
    @ObservationIgnored var onLiveLink: ((LiveLinkMessage) -> Void)?
    /// The last Watch ride that couldn't be stored on the phone, for the Record tab to show.
    private(set) var lastError: AppError?
    /// When the Watch's log last came (LogExport.keepWatchLog), for Settings.
    private(set) var watchLogDate = LogExport.watchLogDate()
    /// The latest units/paired/bikes/kit/server/live-share context for the Watch, kept until the session can take it.
    @ObservationIgnored private var context: (units: String, paired: Bool, bikes: [Bike], shareLive: Bool, liveOn: Bool, kit: [Kit], server: URL?,
                                              sports: Data?)?
    /// Where arriving rides are held (GPX plus a summary .json) until the RideStore takes them. Once a transfer
    /// is received the Watch deletes its copy, so this is in Application Support, not a purgeable temp directory.
    nonisolated let inbox: URL

    static var standardInbox: URL {
        let dir = (try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))
            ?? FileManager.default.temporaryDirectory
        return dir.appending(path: "WatchInbox", directoryHint: .isDirectory)
    }

    init(store: RideStore, inbox: URL = WatchBridge.standardInbox) {
        self.store = store
        self.inbox = inbox
        super.init()
        try? FileManager.default.createDirectory(at: inbox, withIntermediateDirectories: true)
        drainInbox()   // anything a previous launch received but couldn't store
        guard WCSession.isSupported() else { return }
        WCSession.default.delegate = self
        WCSession.default.activate()
    }

    /// `shareLive`: Settings' default for the live tracking link, which the Watch's start screen switch starts from. `liveOn`: false with
    /// Live tracking switched off on the server, when the Watch hides that switch.
    /// `server` is the one the phone is paired with, which the Watch stamps on what it records (RideSummary.server).
    /// `sports` is the server's list of them, for the Watch's; nil from an older server.
    func updateWatch(units: String?, paired: Bool, bikes: [Bike], shareLive: Bool, liveOn: Bool = true, kit: [Kit] = [], server: URL? = nil,
                     sports: [SportFamily]? = nil) {
        context = (units ?? "metric", paired, bikes, shareLive, liveOn, kit, server, sports.flatMap { try? JSONEncoder().encode($0) })
        sendContext()
    }

    // MARK: - The Watch's own pairing

    @ObservationIgnored private let defaults = UserDefaults.standard
    private static let provisionedKey = "watch-pairing-for", lastTryKey = "watch-pairing-tried"

    /// Make sure the Watch has a token of its own for the server this phone is paired with: one is made the first time, and again after
    /// pairing with another server. Unpaired, the Watch is told to forget its token. An older server without the endpoint is asked again a
    /// day later rather than on every launch.
    func provisionWatch(using session: Session) async {
        guard WCSession.isSupported(), WCSession.default.activationState == .activated,
              WCSession.default.isPaired, WCSession.default.isWatchAppInstalled else { return }
        guard let pairing = session.pairing else {
            if defaults.string(forKey: Self.provisionedKey) != nil {
                WCSession.default.transferUserInfo([WatchLink.forgetKey: true])
                defaults.removeObject(forKey: Self.provisionedKey)
            }
            return
        }
        let marker = pairing.server.absoluteString
        guard defaults.string(forKey: Self.provisionedKey) != marker else { return }
        if let tried = defaults.object(forKey: Self.lastTryKey) as? Date, -tried.timeIntervalSinceNow < 24 * 3600 { return }
        defaults.set(Date(), forKey: Self.lastTryKey)
        do throws(AppError) {
            let reply = try await session.call { client async throws(AppError) in
                try await client.post("devices/watch", json: [String: String](), as: WatchToken.self)
            }
            // transferUserInfo is queued and delivered once, encrypted, even if the Watch app isn't running.
            WCSession.default.transferUserInfo([WatchLink.watchServerKey: marker, WatchLink.watchTokenKey: reply.token])
            defaults.set(marker, forKey: Self.provisionedKey)
            defaults.removeObject(forKey: Self.lastTryKey)
            AppLog.watch.info("Made the Watch a token of its own and queued it")
        } catch {
            AppLog.watch.error("Making the Watch a token of its own, tried again in a day: \(why: error)")
            // Offline, or a server from before /devices/watch: the Watch keeps sending through the phone, which always works.
        }
    }

    /// Send the latest context if the session is ready; otherwise activation or the Watch app being installed
    /// sends it later.
    private func sendContext() {
        guard let context, WCSession.isSupported(), WCSession.default.activationState == .activated,
              WCSession.default.isPaired, WCSession.default.isWatchAppInstalled else { return }
        var message: [String: Any] = [WatchLink.unitsKey: context.units, WatchLink.pairedKey: context.paired,
                                      WatchLink.bikesKey: context.bikes.map(\.dictionary), WatchLink.kitKey: context.kit.map(\.dictionary),
                                      WatchLink.shareLiveKey: context.shareLive, WatchLink.liveOnKey: context.liveOn]
        if let server = context.server { message[WatchLink.serverKey] = server.absoluteString }
        if let sports = context.sports { message[WatchLink.sportsKey] = sports }
        if let routeChoice { message[WatchLink.routeKey] = routeChoice }
        if let workouts { message[WatchLink.workoutsKey] = workouts }
        do {
            try WCSession.default.updateApplicationContext(message)
        } catch {
            AppLog.watch.error("Sending the Watch its settings: \(why: error)")
        }
    }

    // MARK: - Planned workouts

    @ObservationIgnored private var workouts: Data?
    /// The system refuses a context that is too large, and the Watch would then get nothing at all.
    static let workoutsLimit = 30_000

    /// The workouts of today and tomorrow that are still to do, for the Watch to start without the phone and without a signal.
    func sendWorkouts(_ all: [PlannedWorkout], at now: Date = .now) {
        workouts = Self.workoutsData(all, at: now)
        sendContext()
    }

    static func workoutsData(_ all: [PlannedWorkout], at now: Date = .now) -> Data? {
        let tomorrow = Calendar.current.date(byAdding: .day, value: 1, to: now) ?? now
        var near = TrainingPage.open(all, on: now) + TrainingPage.open(all, on: tomorrow)
        while !near.isEmpty {
            if let data = try? JSONEncoder().encode(near), data.count <= workoutsLimit { return data }
            near.removeLast()
        }
        return try? JSONEncoder().encode(near)
    }

    // MARK: - The route to follow

    /// The route chosen on the phone, with the sport, for the Watch: {id (0: none), sport, alerts, off, turns}.
    @ObservationIgnored private var routeChoice: [String: Any]?
    /// The route the Watch was last sent, and the copy (when it was fetched), so a sport changed doesn't send it again.
    @ObservationIgnored private var routeSent: (id: Int, fetched: Date?)?

    /// The route chosen on the phone goes to the Watch, which picks it with the sport for its next recording; none clears the Watch's choice
    /// of one the phone sent. The route itself goes as a file, queued and delivered whenever the Watch is next in reach. The alert
    /// settings go with it.
    func sendRoute(_ route: FollowRoute?, sport: Sport, alerts: Bool, offMetres: Double, turnAlerts: Bool) {
        routeChoice = ["id": route?.id ?? 0, "sport": sport.rawValue, "alerts": alerts, "off": offMetres, "turns": turnAlerts]
        sendContext()
        guard let route, routeSent.map({ $0.id != route.id || $0.fetched != route.fetchedAt }) ?? true,
              WCSession.isSupported(), WCSession.default.activationState == .activated, WCSession.default.isPaired,
              WCSession.default.isWatchAppInstalled, let data = try? JSONEncoder().encode(route) else { return }
        let dir = inbox.deletingLastPathComponent().appending(path: "WatchRoutes", directoryHint: .isDirectory)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let file = dir.appending(path: "route-\(route.id).json")
        guard (try? data.write(to: file, options: .atomic)) != nil else { return }
        for old in WCSession.default.outstandingFileTransfers where old.file.metadata?[WatchLink.kindKey] as? String == WatchLink.routeKind {
            old.cancel()
        }
        WCSession.default.transferFile(file, metadata: [WatchLink.kindKey: WatchLink.routeKind, WatchLink.idKey: route.id])
        routeSent = (route.id, route.fetchedAt)
        AppLog.watch.info("Queued the chosen route for the Watch")
    }

    /// Move every held ride and session into the RideStore. One that can't be stored stays in the inbox for the next try.
    func drainInbox() {
        let files = (try? FileManager.default.contentsOfDirectory(at: inbox, includingPropertiesForKeys: nil)) ?? []
        var adopted = false
        for file in files where file.pathExtension == "gpx" || file.pathExtension == WatchLink.sessionKind {
            let sidecar = file.deletingPathExtension().appendingPathExtension("json")
            let id = UUID(uuidString: file.deletingPathExtension().lastPathComponent) ?? UUID()
            let held = (try? Data(contentsOf: file.pathExtension == "gpx" ? sidecar : file))
                .flatMap { try? JSONDecoder().decode(RideSummary.self, from: $0) }
            do throws(AppError) {
                if file.pathExtension == "gpx" {
                    // The summary is only for the list; if it's missing the server still works the ride out from the GPX.
                    try store.adopt(file: file, summary: held ?? RideSummary(start: .now, distance: 0, movingTime: 0, elapsedTime: 0, elevationGain: 0),
                                    source: .watch, id: id)
                    try? FileManager.default.removeItem(at: sidecar)
                } else if let held {
                    try store.addSession(summary: held, source: .watch, id: id)
                    try? FileManager.default.removeItem(at: file)
                } else {
                    AppLog.watch.error("Session \(id: id) from the Watch dropped: it came without its details")
                    try? FileManager.default.removeItem(at: file)     // a session is nothing without its summary
                    continue
                }
                lastError = nil
                adopted = true
            } catch {
                AppLog.watch.error("Storing \(id: id) from the Watch, kept for the next try: \(why: error)")
                lastError = error
            }
        }
        if adopted { onRideReceived?() }
    }

    /// Move a received file into the inbox, named by the Watch's id for the recording, with its summary beside it (a session's file is its
    /// summary). Must be synchronous: the system deletes the received file when the delegate method returns.
    nonisolated func hold(_ file: URL, summary: RideSummary?, id: UUID?, kind: String) throws {
        let name = (id ?? UUID()).uuidString
        if kind == WatchLink.sessionKind {
            guard let summary, let data = try? JSONEncoder().encode(summary) else {
                throw AppError.validationError(message: "A session from the Watch arrived without its details.")
            }
            try data.write(to: inbox.appending(path: "\(name).\(WatchLink.sessionKind)"), options: .atomic)
            return
        }
        // The summary goes first, so a drain running meanwhile never sees the GPX without it.
        let gpx = inbox.appending(path: "\(name).gpx")
        let sidecar = gpx.deletingPathExtension().appendingPathExtension("json")
        if let summary, let data = try? JSONEncoder().encode(summary) {
            try? data.write(to: sidecar, options: .atomic)
        }
        do {
            if FileManager.default.fileExists(atPath: gpx.path(percentEncoded: false)) { try FileManager.default.removeItem(at: gpx) }   // sent twice: the same ride
            try FileManager.default.moveItem(at: file, to: gpx)
        } catch {
            try? FileManager.default.removeItem(at: sidecar)
            throw error
        }
    }
}

extension WatchBridge: WCSessionDelegate {
    nonisolated func session(_ session: WCSession, activationDidCompleteWith state: WCSessionActivationState, error: Error?) {
        if let error { AppLog.watch.error("Starting the link to the Watch: \(why: error)") }
        Self.logState(session)
        Task { @MainActor in self.sendContext() }
    }
    nonisolated private static func logState(_ session: WCSession) {
        AppLog.watch.info("Watch \(fixed: session.isPaired ? "paired with this phone" : "not paired with this phone"), its Headwind app \(fixed: session.isWatchAppInstalled ? "installed" : "not installed")")
    }
    nonisolated func sessionWatchStateDidChange(_ session: WCSession) {
        Self.logState(session)
        Task { @MainActor in self.sendContext() }   // e.g. the Watch app was just installed
    }
    nonisolated func sessionDidBecomeInactive(_ session: WCSession) {}
    nonisolated func sessionDidDeactivate(_ session: WCSession) {
        session.activate()   // the user switched to another Watch
    }

    /// A live tracking link the Watch started, which it can't share itself, or word that its recording ended.
    nonisolated func session(_ session: WCSession, didReceiveUserInfo userInfo: [String: Any] = [:]) {
        guard let d = userInfo[WatchLink.liveLinkKey] as? [String: Any], let message = LiveLinkMessage(dictionary: d) else { return }
        Task { @MainActor in self.onLiveLink?(message) }
    }

    nonisolated func session(_ session: WCSession, didReceive file: WCSessionFile) {
        if file.metadata?[WatchLink.kindKey] as? String == WatchLink.logKind {
            do {
                try LogExport.keepWatchLog(file.fileURL)
                AppLog.watch.info("The Watch's log arrived")
            } catch {
                AppLog.watch.error("Keeping the Watch's log: \(why: error)")
            }
            Task { @MainActor in self.watchLogDate = LogExport.watchLogDate() }
            return
        }
        guard let kind = file.metadata?[WatchLink.kindKey] as? String, kind == WatchLink.rideKind || kind == WatchLink.sessionKind else { return }
        let summary = file.metadata.flatMap(RideSummary.init(dictionary:))
        let id = (file.metadata?[WatchLink.idKey] as? String).flatMap(UUID.init(uuidString:))
        do {
            try hold(file.fileURL, summary: summary, id: id, kind: kind)
            AppLog.watch.info("Recording \(id: id) arrived from the Watch")
        } catch {
            AppLog.watch.error("Recording \(id: id) arrived from the Watch but couldn't be kept: \(why: error)")
            // The Watch has already let go of it, so the least we can do is say so.
            let failure = AppError.storage(underlying: error)
            Task { @MainActor in self.lastError = failure }
            return
        }
        Task { @MainActor in self.drainInbox() }
    }
}

/// POST /api/v1/devices/watch reply.
private struct WatchToken: Decodable, Sendable {
    var token: String
}
