import Foundation
import Observation

/// A live tracking link for the recording in progress: a page anyone the rider sends it to opens in a browser, with no account, to see where
/// they are, the track so far and their figures (services/live_share.py on the server).
///
/// Sharing starts at Start when the Record screen's switch is on (its default is in Settings), or when it's switched on mid-recording, with
/// the track so far. The server answers with the link, which goes to the share sheet. While the link runs the recorder posts every
/// `send_every_s` (5 s) instead of every 15 s. The recorder's idle post at Stop ends the link, which then works for an hour more, and the link
/// stays on the Record screen until then, to send again, copy or stop. Stop sharing ends it at once (DELETE).
///
/// A refusal (409: the server has no outside https address) is shown with the server's reason and its Settings page. The recording goes on
/// without the link.
///
/// A Watch recording's link is started by the Watch, which has no share sheet, and handed over (WatchBridge, `LiveLinkMessage`): it's kept
/// here like the phone's own, announced in a notification (LiveLinkNotifier) whose tap opens the share sheet, shown as finished when
/// the Watch says its recording has ended, and dropped when it was stopped on the Watch.
///
/// The server emails each new link to the rider's contacts chosen beforehand (Settings → Contacts), in the background: the link keeps who
/// they are and how it went (`recipients`), asked for again until the server has finished, and the Record screen says "Sent to Sam and
/// Alex". When someone is getting it, Start doesn't open the share sheet: Send is there for anyone else.
@MainActor
@Observable
final class LiveShareController {
    /// A link this phone (or its Watch) started, kept across launches until it expires.
    struct Link: Codable, Equatable, Sendable {
        var recording: String
        var url: URL
        var expiresAt: Date
        /// The recording has finished: the link shows it as finished, and ends an hour after.
        var ended = false
        /// The Sport rawValue, for the share sheet's words; nil for the phone's own (the recorder knows it).
        var sport: String?
        /// Started by the Watch for its recording.
        var fromWatch: Bool?
        /// The contacts the server emailed it to, and how it went; nil from an older server or Watch.
        var recipients: [LiveShareRecipient]?
        /// It was started following a route the server didn't take (no longer the rider's, or deleted): the page has no distance to go.
        var routeMissing: Bool?
    }

    /// A link to show in the share sheet.
    struct Outgoing: Identifiable, Equatable {
        var url: URL
        var sport: Sport
        var id: URL { url }
    }

    /// Why a link couldn't be started, and where to fix it.
    struct Problem: Identifiable, Equatable {
        var message: String
        var settings: URL?
        var id: String { message }
    }

    /// Settings: share a link at every Start.
    var shareByDefault: Bool {
        didSet {
            defaults.set(shareByDefault, forKey: Self.defaultKey)
            wanted = shareByDefault             // read only at Start, so changing it mid-recording changes the next one
            if shareByDefault { notifier?.askPermission() }     // the Watch's links arrive as notifications
        }
    }
    /// The Record screen's switch before Start. Back to the default after each recording.
    var wanted: Bool
    /// "Show my route": whether the link's page draws the route being followed. Off to begin with, and again after each recording.
    private(set) var showRoute = false
    /// Set by the app: the id of the route the recording follows (or will), sent with the share so the page has the distance to go and
    /// the finish time.
    @ObservationIgnored var followedRoute: (() -> Int?)?
    private(set) var link: Link? {
        didSet { save() }
    }
    /// Asking the server for a link, or to stop one.
    private(set) var busy = false
    /// The link to put in the share sheet now.
    var outgoing: Outgoing?
    var problem: Problem?

    @ObservationIgnored private let defaults: UserDefaults
    /// Set by the app: the notification for a link from the Watch. Nil in tests and previews.
    @ObservationIgnored var notifier: LiveLinkNotifier?
    /// Asking the server how emailing the link to the contacts has gone.
    @ObservationIgnored private var following: Task<Void, Never>?
    private static let defaultKey = "live-share-default", linkKey = "live-share-link"
    /// How long a link works after its recording ends (services/live_share.AFTER_END_S).
    static let afterEnd: TimeInterval = 3600

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        let on = defaults.bool(forKey: Self.defaultKey)
        shareByDefault = on
        wanted = on
        link = defaults.data(forKey: Self.linkKey).flatMap { try? JSONDecoder().decode(Link.self, from: $0) }
        if let link, link.expiresAt <= .now { self.link = nil }
    }

    /// The link still working (it may be for a finished recording), or nil.
    func current(at now: Date = .now) -> Link? {
        guard let link, link.expiresAt > now else { return nil }
        return link
    }

    /// Whether this recording's link is running.
    func isSharing(_ recording: UUID?) -> Bool {
        guard let recording, let link = current() else { return false }
        return link.recording == recording.uuidString && !link.ended
    }

    /// The share request for the recorder's recording: with the track so far, thinned, when sharing starts after it.
    nonisolated static func request(recording: UUID, sport: Sport, track: [RidePoint]) -> LiveShareStart {
        LiveShareStart.make(recording: recording, sport: sport, track: track)
    }

    /// Start sharing the recording in progress and offer the link in the share sheet.
    func start(recorder: PhoneRideRecorder, pairing: Pairing?) async {
        guard let id = recorder.recordingID, recorder.sport.usesGPS, !busy else { return }
        guard let pairing else {
            problem = Problem(message: AppError.notPaired.localizedDescription, settings: nil)
            return
        }
        busy = true
        defer { busy = false }
        let sport = recorder.sport
        let client = APIClient(pairing: pairing)
        let outcome: LiveShareOutcome
        let route = followedRoute?()
        var body = Self.request(recording: id, sport: sport, track: recorder.tracker.points)
        body.route = route
        body.show_route = route == nil ? nil : showRoute
        do throws(AppError) {
            outcome = try await client.startLiveShare(body)
        } catch {
            AppLog.live.error("Starting a link for \(id: id): \(why: error)")
            wanted = false
            problem = Problem(message: "Headwind could not start the live link: \(error.localizedDescription) The recording continues.", settings: nil)
            return
        }
        switch outcome {
        case .refused(let refusal):
            AppLog.live.error("The server won't make a link for \(id: id) (HTTP 409)")
            wanted = false
            problem = Problem(message: refusal.error, settings: refusal.settings(on: pairing.server))
        case .shared(let reply):
            guard recorder.recordingID == id else {
                // Finished while the server answered: its idle post may have come first, so end the link rather than leave it running.
                AppLog.live.info("The link for \(id: id) came after the recording ended: ending it")
                _ = try? await client.stopLiveShare(recording: id.uuidString)
                return
            }
            link = Link(recording: id.uuidString, url: reply.url, expiresAt: Date(timeIntervalSince1970: reply.expiresAt), ended: reply.ended,
                        recipients: reply.contacts, routeMissing: route != nil && reply.route == nil)
            recorder.sharingEvery = reply.sendEveryS ?? LiveCadence.sharing
            AppLog.live.info("Link running for \(id: id), a reading every \(seconds: recorder.liveInterval)\(fixed: route != nil && reply.route == nil ? ", without its route" : "")")
            LiveRecipients.log(reply.contacts, recording: id)
            if !LiveRecipients.anyReached(reply.contacts) {
                outgoing = Outgoing(url: reply.url, sport: sport)       // nobody else is getting it: the share sheet, to send it
            }
            follow(recording: id.uuidString, client: client, now: reply.contacts ?? [])
        }
    }

    /// Ask the server again until it has finished emailing the link to the contacts, keeping each answer on the link.
    private func follow(recording: String, client: APIClient, now recipients: [LiveShareRecipient]) {
        following?.cancel()
        guard !LiveRecipients.settled(recipients) else { return }
        following = Task {
            await client.followRecipients(recording: recording) { [weak self] recipients in
                self?.update(recipients: recipients, recording: recording)
            }
        }
    }

    private func update(recipients: [LiveShareRecipient], recording: String) {
        guard var l = link, l.recording == recording, l.recipients != recipients else { return }
        l.recipients = recipients
        link = l
        LiveRecipients.log(recipients, recording: UUID(uuidString: recording))
    }

    /// "Show my route" switched: before Start it's kept for the link to come; with the link running, the server is told (asking for the
    /// running share again with show_route changes it, and gives a share that has no route yet the one being followed).
    func setShowRoute(_ on: Bool, recorder: PhoneRideRecorder, pairing: Pairing?) async {
        let was = showRoute
        showRoute = on
        guard let id = recorder.recordingID, isSharing(id), let pairing, !busy else { return }
        busy = true
        defer { busy = false }
        var body = LiveShareStart(recording: id.uuidString, sport: recorder.sport.rawValue)
        body.route = followedRoute?()
        body.show_route = on
        do throws(AppError) {
            if case .shared(let reply) = try await APIClient(pairing: pairing).startLiveShare(body), var l = link, l.recording == id.uuidString {
                showRoute = reply.route?.shown ?? false
                l.routeMissing = body.route != nil && reply.route == nil
                link = l
            }
        } catch {
            AppLog.live.error("Changing the link for \(id: id): \(why: error)")
            showRoute = was
            problem = Problem(message: "Headwind could not change the live link: \(error.localizedDescription)", settings: nil)
        }
    }

    /// Stop sharing: the link ends at once for everyone who has it.
    func stop(recorder: PhoneRideRecorder, pairing: Pairing?) async {
        guard !busy else { return }
        guard let link = current() else {
            self.link = nil
            return
        }
        guard let pairing else {
            problem = Problem(message: AppError.notPaired.localizedDescription, settings: nil)
            return
        }
        busy = true
        defer { busy = false }
        do throws(AppError) {
            try await APIClient(pairing: pairing).stopLiveShare(recording: link.recording)
            AppLog.live.info("Stopped the link for \(id: UUID(uuidString: link.recording))")
            following?.cancel()
            self.link = nil
            notifier?.withdraw(recording: link.recording)
            if recorder.recordingID?.uuidString == link.recording { recorder.sharingEvery = nil }
            wanted = false
        } catch {
            AppLog.live.error("Stopping the link for \(id: UUID(uuidString: link.recording)): \(why: error)")
            problem = Problem(message: "Headwind could not stop the live link: \(error.localizedDescription) Try again, or stop it on the server.",
                              settings: nil)
        }
    }

    /// The recorder has finished (or discarded) this recording and posted its idle reading: the link now ends within the hour.
    func recordingEnded(_ recording: UUID) {
        ended(recording.uuidString)
        wanted = shareByDefault
        showRoute = false
    }

    private func ended(_ recording: String) {
        guard var l = link, l.recording == recording, !l.ended else { return }
        l.ended = true
        l.expiresAt = min(l.expiresAt, Date().addingTimeInterval(Self.afterEnd))
        link = l
    }

    /// A link the Watch started for its recording, or word that the recording has ended. A new link is kept and announced; the share
    /// sheet opens when the notification is tapped (`offer`). One sent again (the Watch's message delivered twice, or again once the server
    /// has emailed the contacts) isn't announced again, but brings who it was sent to.
    func adopt(fromWatch message: LiveLinkMessage) {
        AppLog.live.info("The Watch says the link for \(id: UUID(uuidString: message.recording)) \(fixed: message.stopped ? "was stopped" : message.ended ? "has ended" : "is running")")
        if message.stopped {                    // stopped on the Watch: gone for everyone, so from here too
            if link?.recording == message.recording {
                following?.cancel()
                link = nil
            }
            notifier?.withdraw(recording: message.recording)
            return
        }
        if message.ended {
            ended(message.recording)
            notifier?.withdraw(recording: message.recording)
            return
        }
        if link?.recording == message.recording {
            if let recipients = message.recipients { update(recipients: recipients, recording: message.recording) }
            return
        }
        guard let url = message.url else { return }
        let expires = message.expiresAt.map(Date.init(timeIntervalSince1970:)) ?? Date().addingTimeInterval(6 * 3600)
        guard expires > .now else { return }
        let new = Link(recording: message.recording, url: url, expiresAt: expires, sport: message.sport, fromWatch: true,
                       recipients: message.recipients)
        link = new
        notifier?.askPermission()
        notifier?.announce(new)
    }

    /// Open the share sheet with this recording's link, if it still works (the notification was tapped).
    func offer(recording: String) {
        guard let link = current(), link.recording == recording else { return }
        outgoing = Outgoing(url: link.url, sport: Sport(stored: link.sport))
    }

    private func save() {
        if let link, let data = try? JSONEncoder().encode(link) {
            defaults.set(data, forKey: Self.linkKey)
        } else {
            defaults.removeObject(forKey: Self.linkKey)
        }
    }
}
