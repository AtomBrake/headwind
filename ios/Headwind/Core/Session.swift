import Foundation
import Observation
import UIKit

/// App-wide state: which server this phone is paired with, and what that server told us about itself.
@MainActor
@Observable
final class Session {
    private(set) var pairing: Pairing?
    private(set) var info: PingInfo?
    /// Set when the server rejects the token, so the pairing screen can say why the user is back there.
    var wasRevoked = false
    /// A pairing link opened (e.g. from the Camera app) while already paired; waits for the user to confirm the switch.
    var pendingLink: String?
    /// While the owner has not allowed this phone yet: the number that Settings → Phones shows too.
    private(set) var pairingNumber: String?
    /// How long to wait between two tries while it isn't allowed yet.
    @ObservationIgnored var askEvery: Duration = .seconds(2)
    /// Counts the pairings that were started or stopped: an earlier one ends.
    @ObservationIgnored private var attempt = 0
    /// A friend's code opened as a headwind://friend link; MainTabs offers to add them (once paired, if this phone isn't yet).
    var pendingFriendCode: String?
    /// The server this phone was last paired with, kept through unpair(): a ride finished after the phone was unpaired mid-ride still
    /// belongs to the server it was recorded under (RideStore.serverForNewRides).
    private(set) var lastServer: URL?
    /// A new address the server gave that the user said "Not now" to, so it isn't offered again.
    private var declinedMove: String?

    private let store: PairingStore
    private let defaults: UserDefaults
    private static let infoKey = "ping-info"
    private static let lastServerKey = "last-server"
    private static let declinedMoveKey = "declined-server-move"
    /// Whose activities the Activities list shows (ActivitiesView): a friend's rider id, which means someone else on another server.
    static let whoseKey = "activities-whose"

    init(store: PairingStore = KeychainPairingStore.shared, defaults: UserDefaults = .standard) {
        self.store = store
        self.defaults = defaults
        pairing = store.load()
        lastServer = pairing?.server ?? defaults.url(forKey: Self.lastServerKey)
        if let lastServer { defaults.set(lastServer, forKey: Self.lastServerKey) }   // paired before this was kept
        declinedMove = defaults.string(forKey: Self.declinedMoveKey)
        if pairing != nil, let data = defaults.data(forKey: Self.infoKey) {
            info = try? JSONDecoder().decode(PingInfo.self, from: data)
        }
    }

    var units: Units { Units(system: info?.units) }
    /// The paired server answered /ping with an `api` older than this app works with (APIClient.minimumAPI): MainTabs says so.
    var serverTooOld: Bool { info.map(Self.tooOld) ?? false }

    nonisolated static func tooOld(_ ping: PingInfo) -> Bool { (ping.api ?? 0) < APIClient.minimumAPI }
    /// The bike pickers' bikes (the phone's and the Watch's): none with Gear switched off, so neither picker shows.
    var bikes: [Bike] { isOn(.gear) ? info?.bikes ?? [] : [] }
    /// The kit pickers' shoes and other kit, the same way; none from a server before api 8.
    var kit: [Kit] { isOn(.gear) ? info?.kit ?? [] : [] }
    /// The favourite sports picked on the web, for the Activities tab's one-tap filters: none from an older server.
    var favouriteSports: [FavouriteSport] { info?.favouriteSports ?? [] }

    /// Whether a switch in the server's Settings → Features is on (PingInfo.isOn). Everything is on before the first /ping answers.
    func isOn(_ feature: Feature) -> Bool { info?.isOn(feature) ?? true }
    func anyOn(_ features: Feature...) -> Bool { features.contains(where: isOn) }

    /// Validates the link, gets a token for its code, checks the server accepts the token, and only then stores it.
    func pair(link: String) async throws(AppError) {
        try await pair(with: allowed(PairLink.offer(link)))
    }

    /// The user no longer waits for the owner's answer.
    func stopPairing() {
        attempt += 1
        pairingNumber = nil
    }

    /// The pairing for a link: for a one-time code, once the owner has allowed this phone in Settings → Phones. The claim is a secret for this one
    /// exchange, and goes with each try, so only this phone gets the token, also when a reply was lost (services/pairing.py).
    private func allowed(_ offer: PairOffer) async throws(AppError) -> Pairing {
        let code: String
        switch offer.key {
        case .token(let token): return Pairing(server: offer.server, token: token)
        case .code(let text): code = text
        }
        attempt += 1
        let mine = attempt
        defer { if attempt == mine { pairingNumber = nil } }
        var random = SystemRandomNumberGenerator()
        let claim = Data((0..<32).map { _ in UInt8.random(in: .min ... .max, using: &random) }).base64EncodedString()
            .replacing("+", with: "-").replacing("/", with: "_").replacing("=", with: "")
        let client = APIClient(pairing: Pairing(server: offer.server, token: ""))
        let body = ["code": code, "claim": claim, "name": UIDevice.current.name]
        var failures = 0
        while true {
            do throws(AppError) {
                let reply = try await client.post("/api/pair", json: body, as: PairReply.self)
                guard attempt == mine else { throw .pairingStopped }
                failures = 0
                if let token = reply.token { return try PairLink.make(server: offer.server.absoluteString, token: token) }
                guard let number = reply.number else { throw .unexpectedResponse }
                pairingNumber = number
            } catch {
                // No connection for a moment (also when the user opens the page on this phone), or the server is busy: the code is still this phone's
                failures += 1
                guard attempt == mine, Self.canAskAgain(error), failures <= (pairingNumber == nil ? 1 : Self.patience) else {
                    AppLog.sync.error("Pairing with a code: \(why: error)")
                    throw error
                }
            }
            try? await Task.sleep(for: askEvery)
            guard attempt == mine else { throw .pairingStopped }
        }
    }

    /// Tries with no answer, one after the other, before the app stops asking whether it is allowed.
    private static let patience = 30

    private nonisolated static func canAskAgain(_ error: AppError) -> Bool {
        if case .serverError(let status, _) = error { return status == 429 || status >= 500 }
        return error.isNetworkError
    }

    func pair(with candidate: Pairing) async throws(AppError) {
        try await pair(with: candidate, moving: false)
    }

    private func pair(with candidate: Pairing, moving: Bool) async throws(AppError) {
        let ping: PingInfo
        do throws(AppError) {
            ping = try await APIClient(pairing: candidate).get("ping", as: PingInfo.self)
            guard !Self.tooOld(ping) else { throw .serverTooOld }
        } catch {
            AppLog.sync.error("Pairing\(fixed: moving ? " at the server's new address" : ""): \(why: error)")
            throw error
        }
        AppLog.sync.info("Paired\(fixed: moving ? " at the server's new address" : ""), server API \(count: ping.api ?? 0)")
        store.save(candidate)
        if !moving, lastServer?.isSameServer(as: candidate.server) != true { defaults.removeObject(forKey: Self.whoseKey) }
        pairing = candidate
        lastServer = candidate.server
        defaults.set(candidate.server, forKey: Self.lastServerKey)
        remember(ping)
        wasRevoked = false
        pendingLink = nil
    }

    /// The server's outside address (PingInfo.serverUrl) when it isn't the address this phone paired with: it moved, or the phone paired over
    /// the home network. nil once the user has said no to that address, and for one the app couldn't pair with (not https).
    var movedServer: URL? {
        guard let pairing, let text = info?.serverUrl, text != declinedMove,
              let url = try? PairLink.make(server: text, token: pairing.token).server, !url.isSameServer(as: pairing.server) else { return nil }
        return url
    }

    /// Pair with the same server at its new address, with the same token. Session.pair stores it only once the new address answers /ping
    /// with that token, so an address that doesn't work from here leaves the pairing as it is.
    func move(to server: URL) async throws(AppError) {
        guard let pairing else { throw .notPaired }
        try await pair(with: Pairing(server: server, token: pairing.token), moving: true)
    }

    func declineMove() {
        guard let text = info?.serverUrl else { return }
        declinedMove = text
        defaults.set(text, forKey: Self.declinedMoveKey)
    }

    func unpair() {
        AppLog.sync.info("Unpaired")
        store.clear()
        defaults.removeObject(forKey: Self.infoKey)
        pairing = nil
        info = nil
    }

    /// Opened via the headwind:// URL scheme. A pairing link waits for the user to confirm its server, since any web page or message can
    /// open one: PairingView asks when unpaired, RootView when it would replace the current server. A friend's code goes to MainTabs instead.
    func handle(url: URL) {
        if let code = FriendLink.code(in: url.absoluteString) {
            pendingFriendCode = code
        } else {
            pendingLink = url.absoluteString
        }
    }

    /// Every screen loads through here so a revoked token sends the user back to pairing, wherever it's noticed.
    func load<T: Decodable & Sendable>(_ path: String, query: [URLQueryItem] = [], as type: T.Type = T.self) async throws(AppError) -> T {
        try await call { client async throws(AppError) in try await client.get(path, query: query, as: type) }
    }

    /// With `server`, the request goes only if the phone is still paired with that one: for what was made for one server, such as a recording.
    /// The pairing can change while earlier requests are on their way.
    func call<T: Sendable>(on server: URL? = nil, _ request: (APIClient) async throws(AppError) -> T) async throws(AppError) -> T {
        guard let pairing, server.map(pairing.server.isSameServer) ?? true else { throw .notPaired }
        do {
            return try await request(APIClient(pairing: pairing))
        } catch .unauthorised {
            AppLog.sync.error("The server refused this phone's token (HTTP 401)")
            if self.pairing == pairing {                    // and not paired with another one meanwhile
                unpair()
                wasRevoked = true
            }
            throw .unauthorised
        }
    }

    func refreshInfo() async {
        do throws(AppError) {
            remember(try await load("ping", as: PingInfo.self))
        } catch {
            if pairing != nil { AppLog.sync.error("Asking the server for its settings: \(why: error)") }
        }
    }

    private func remember(_ ping: PingInfo) {
        info = ping
        if let data = try? JSONEncoder().encode(ping) {
            defaults.set(data, forKey: Self.infoKey)
        }
    }
}
