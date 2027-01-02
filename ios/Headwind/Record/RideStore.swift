import Foundation
import Observation
import UIKit

/// A finished recording kept on the phone: its GPX (none for a timed-only session), headline numbers (with its sport and bike), where it came
/// from, which server it's for, whether it reached it, and photos waiting to go up with it.
struct SavedRide: Codable, Identifiable, Equatable {
    enum Source: String, Codable { case phone, watch }
    /// `rejected`: the server refused the recording itself (it can't read it, or it's too large), so it isn't retried by itself.
    enum Status: String, Codable { case pending, uploading, uploaded, failed, rejected }

    var id: UUID
    var summary: RideSummary
    var source: Source
    var status: Status
    /// Why the last upload failed, or the server's note (e.g. "Already on the server").
    var message: String?
    /// Activity id on the server once uploaded.
    var serverId: String?
    /// Photos and videos added on the phone that haven't reached the server yet (file names in RideStore's photo folder for this ride).
    var pendingPhotos: [String]?
    /// The server the phone was paired with when this was recorded (RideStore.serverForNewRides). The recording, its photos and a change of
    /// bike go there and nowhere else, so pairing with another server doesn't send them on unasked. nil for one from before this was kept:
    /// the next server it uploads to takes it.
    var server: URL?

    init(id: UUID, summary: RideSummary, source: Source, status: Status, message: String? = nil, serverId: String? = nil, server: URL? = nil) {
        self.id = id
        self.summary = summary
        self.source = source
        self.status = status
        self.message = message
        self.serverId = serverId
        self.server = server
    }

    var name: String { GPXWriter.rideName(summary) }
    var filename: String { "\(id.uuidString).gpx" }
    /// A GPS recording has a GPX file; a timed-only session is its summary alone.
    var hasTrack: Bool { summary.sport.usesGPS }

    /// Whether this goes to `server`: it was recorded under it, or it's from before recordings kept their server. Never while unpaired.
    func belongs(to server: URL?) -> Bool {
        guard let server else { return false }
        return self.server.map { $0.isSameServer(as: server) } ?? true
    }
}

/// Every finished ride is written here first, then uploaded. Uploads that fail (offline, server down) stay
/// pending and are retried when the app comes back to the foreground or another ride finishes. Ride uploads
/// are idempotent on the server (content-addressed id + near-duplicate guard; client_id for the rest), so a retry after a dropped
/// reply can't create a second copy. Each ride uploads only to the server it was recorded under (`SavedRide.server`); one left waiting for
/// another server goes to the current one only when the user says so (`send(_:toCurrentServerUsing:)`).
@MainActor
@Observable
final class RideStore {
    private(set) var rides: [SavedRide] = []
    private let directory: URL
    private var uploading = false
    /// Set when uploadPending is called mid-upload, so the running pass goes round again for new rides.
    private var uploadAgain = false
    private var backgroundTask: UIBackgroundTaskIdentifier = .invalid
    /// Per ride, the waiting photo being sent now, which can't be removed: it may already be on the server. One pass per ride at a time.
    private(set) var sendingPhoto: [UUID: String] = [:]
    /// The server a new recording belongs to. HeadwindApp gives the paired one, or the last one when a ride finishes after a mid-ride unpair.
    @ObservationIgnored var serverForNewRides: () -> URL? = { nil }
    /// Set by the app: a recording has reached the server.
    @ObservationIgnored var onUploaded: (() -> Void)?
    /// Set by the app: takes over the file of a recording's video once the recording is on the server (VideoUploads.add).
    @ObservationIgnored var takeVideo: ((_ file: URL, _ activity: String, _ id: UUID) throws(AppError) -> Void)?

    init(directory: URL? = nil) {
        let base = (try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))
            ?? FileManager.default.temporaryDirectory
        self.directory = directory ?? base.appending(path: "Recordings", directoryHint: .isDirectory)
        try? FileManager.default.createDirectory(at: self.directory, withIntermediateDirectories: true)
        load()
    }

    var pendingCount: Int { rides.filter { $0.status != .uploaded && $0.status != .rejected }.count }

    /// Recordings still to go up to `server`, e.g. to say they stay with it before pairing with another.
    func waitingCount(for server: URL) -> Int {
        rides.filter { ($0.status == .pending || $0.status == .failed) && $0.belongs(to: server) }.count
    }

    /// `id` is the recording's own, given at Start, so its upload's client_id is the id its live link knew it by. One already here under
    /// that id (saved twice) is kept as it is.
    @discardableResult
    func add(gpx: Data, summary: RideSummary, source: SavedRide.Source, id: UUID = UUID()) throws(AppError) -> SavedRide {
        if let existing = rides.first(where: { $0.id == id }) { return existing }
        let ride = SavedRide(id: id, summary: summary, source: source, status: .pending, server: serverForNewRides())
        do {
            try gpx.write(to: fileURL(ride), options: .atomic)
        } catch {
            throw .storage(underlying: error)
        }
        do throws(AppError) {
            try insert(ride)
        } catch {
            try? FileManager.default.removeItem(at: fileURL(ride))
            throw error
        }
        return ride
    }

    /// A timed-only session (strength, an indoor ride, a pool swim from the Watch): nothing but its summary. `id` is the Watch's own for one
    /// that came from there, so its direct upload and this one are the same recording to the server.
    @discardableResult
    func addSession(summary: RideSummary, source: SavedRide.Source, id: UUID = UUID()) throws(AppError) -> SavedRide {
        if let existing = rides.first(where: { $0.id == id }) { return existing }
        let ride = SavedRide(id: id, summary: summary, source: source, status: .pending, server: summary.server ?? serverForNewRides())
        try insert(ride)
        return ride
    }

    /// Takes ownership of a GPX file (moved, not copied), e.g. one that arrived from the Watch. If it can't be
    /// stored, the file is left where it was. A ride already here under the same id (sent twice) keeps the first copy.
    @discardableResult
    func adopt(file: URL, summary: RideSummary, source: SavedRide.Source, id: UUID = UUID()) throws(AppError) -> SavedRide {
        if let existing = rides.first(where: { $0.id == id }) {
            try? FileManager.default.removeItem(at: file)
            return existing
        }
        let ride = SavedRide(id: id, summary: summary, source: source, status: .pending, server: summary.server ?? serverForNewRides())
        do {
            try FileManager.default.moveItem(at: file, to: fileURL(ride))
        } catch {
            throw .storage(underlying: error)
        }
        do throws(AppError) {
            try insert(ride)
        } catch {
            try? FileManager.default.moveItem(at: fileURL(ride), to: file)
            throw error
        }
        return ride
    }

    /// A ride missing from the index would be orphaned on the next launch, so a failed index write undoes the insert.
    private func insert(_ ride: SavedRide) throws(AppError) {
        rides.insert(ride, at: 0)
        rides.sort { $0.summary.start > $1.summary.start }
        do throws(AppError) {
            try save()
        } catch {
            rides.removeAll { $0.id == ride.id }
            AppLog.upload.error("Keeping \(ride.logged): \(why: error)")
            throw error
        }
        AppLog.upload.info("Kept \(ride.logged) on the phone, to upload")
    }

    func delete(_ ride: SavedRide) {
        AppLog.upload.info("\(ride.logged) deleted from the phone")
        try? FileManager.default.removeItem(at: fileURL(ride))
        try? FileManager.default.removeItem(at: photoFolder(ride.id))
        rides.removeAll { $0.id == ride.id }
        try? save()
    }

    /// The GPX to share, or nil for a timed-only session, which has none.
    func gpxURL(for ride: SavedRide) -> URL? { ride.hasTrack ? fileURL(ride) : nil }

    // MARK: - Photos

    /// Keep a photo (already a shrunk JPEG: see PhotoPrep) with the ride, to go up once the ride is on the server. Never holds the ride up.
    func addPhoto(_ jpeg: Data, to ride: SavedRide, using session: Session) async throws(AppError) {
        let folder = photoFolder(ride.id)
        let name = "\(UUID().uuidString).jpg"
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try jpeg.write(to: folder.appending(path: name), options: .atomic)
        } catch {
            throw .storage(underlying: error)
        }
        await added(name, to: ride, using: session)
    }

    /// The same for a video's file as it was picked, which is moved here. VideoUploads makes it smaller and sends it.
    func addVideo(_ file: URL, to ride: SavedRide, using session: Session) async throws(AppError) {
        let folder = photoFolder(ride.id)
        let name = "\(UUID().uuidString)\(Self.videoSuffix)"
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try FileManager.default.moveItem(at: file, to: folder.appending(path: name))
        } catch {
            throw .storage(underlying: error)
        }
        await added(name, to: ride, using: session)
    }

    private nonisolated static let videoSuffix = ".mov"
    /// Whether a waiting photo is a video.
    nonisolated static func isVideo(_ name: String) -> Bool { name.hasSuffix(videoSuffix) }

    /// "2 photos and 1 video", for the waiting files of a recording.
    nonisolated static func counted(_ names: [String]) -> String {
        let videos = names.filter(isVideo).count
        return [(names.count - videos, "photo"), (videos, "video")].filter { $0.0 > 0 }
            .map { "\($0) \($1)\($0 == 1 ? "" : "s")" }.joined(separator: " and ")
    }

    private func added(_ name: String, to ride: SavedRide, using session: Session) async {
        update(ride.id) { $0.pendingPhotos = ($0.pendingPhotos ?? []) + [name] }
        if let latest = rides.first(where: { $0.id == ride.id }), latest.status == .uploaded, latest.belongs(to: session.pairing?.server) {
            await uploadPhotos(of: latest, using: session)
        }
    }

    /// Each waiting photo of an uploaded ride, one request each, in the ride's order: the list is read again for each, so one removed or moved
    /// meanwhile is followed. One that fails stays for the next pass (with the rest behind it, keeping the order); one the server refuses is dropped.
    /// Only to the server the ride went to: another server's activity with the same id is someone else's. The user can pair the phone with another
    /// one between two photos, so this is looked at before each, and the rest waits.
    private func uploadPhotos(of ride: SavedRide, using session: Session) async {
        guard let serverId = ride.serverId, sendingPhoto[ride.id] == nil else { return }   // the running pass picks up what's added
        defer { sendingPhoto[ride.id] = nil }
        let folder = photoFolder(ride.id)
        while let latest = rides.first(where: { $0.id == ride.id }), let name = latest.pendingPhotos?.first {
            guard !Task.isCancelled, latest.belongs(to: session.pairing?.server) else { return }
            sendingPhoto[ride.id] = name
            let file = folder.appending(path: name)
            if Self.isVideo(name) {
                if FileManager.default.fileExists(atPath: file.path(percentEncoded: false)) {
                    do throws(AppError) {
                        guard let takeVideo, let id = UUID(uuidString: String(name.dropLast(Self.videoSuffix.count))) else { return }
                        try takeVideo(file, ActivityPath.of(serverId), id)
                    } catch {
                        AppLog.upload.error("A video of \(id: ride.id), waiting: \(why: error)")
                        return
                    }
                } else {
                    AppLog.upload.error("A video of \(id: ride.id): its file is missing")
                }
                update(ride.id) { $0.pendingPhotos?.removeAll { $0 == name } }
                continue
            }
            guard let data = try? Data(contentsOf: file) else {
                AppLog.upload.error("A photo of \(id: ride.id): its file is missing")
                update(ride.id) { $0.pendingPhotos?.removeAll { $0 == name } }
                continue
            }
            do throws(AppError) {
                _ = try await session.call(on: latest.server) { client async throws(AppError) in
                    try await client.upload(ActivityPath.of(serverId) + "/photos", file: data, filename: name, mimeType: "image/jpeg",
                                            fields: ["client_id": String(name.dropLast(4))], as: Ignored.self)
                }
                AppLog.upload.info("A photo of \(id: ride.id) uploaded")
            } catch {
                AppLog.upload.error("A photo of \(id: ride.id), \(fixed: error.isRejection || error.isNotFound ? "dropped" : "waiting"): \(why: error)")
                // Offline or the server down: the rest wait for the next pass. Unreadable, too many, or the activity gone: drop it.
                guard error.isRejection || error.isNotFound else { return }
            }
            try? FileManager.default.removeItem(at: file)
            update(ride.id) { $0.pendingPhotos?.removeAll { $0 == name } }
        }
    }

    func pendingPhotoURLs(for ride: SavedRide) -> [URL] {
        (ride.pendingPhotos ?? []).map { photoFolder(ride.id).appending(path: $0) }
    }

    func pendingPhotoURL(_ name: String, of ride: SavedRide) -> URL { photoFolder(ride.id).appending(path: name) }

    /// A waiting photo taken off the ride before it goes up. Not the one being sent right now (`sendingPhoto`): that one is on its way.
    func removePendingPhoto(_ name: String, from ride: SavedRide) {
        guard name != sendingPhoto[ride.id] else { return }
        try? FileManager.default.removeItem(at: photoFolder(ride.id).appending(path: name))
        update(ride.id) { $0.pendingPhotos?.removeAll { $0 == name } }
    }

    /// The waiting photos in a new order, which is the order they go up in (and so their order on the server).
    func movePendingPhotos(of ride: SavedRide, from source: IndexSet, to destination: Int) {
        update(ride.id) { $0.pendingPhotos?.move(fromOffsets: source, toOffset: destination) }
    }

    private func photoFolder(_ id: UUID) -> URL { directory.appending(path: "Photos", directoryHint: .isDirectory).appending(path: id.uuidString) }

    // MARK: - Upload

    /// Upload everything not yet on the server, oldest first, then any photos waiting. Safe to call often: a call made mid-upload
    /// returns at once, and the running upload picks up any ride added since it started.
    func uploadPending(using session: Session) async {
        guard let server = session.pairing?.server else { return }
        guard !uploading else { uploadAgain = true; return }
        // Recordings from before each kept its server were most likely made under this one.
        for ride in rides where ride.server == nil { update(ride.id) { $0.server = server } }
        uploading = true
        defer { uploading = false }

        // Finish even if the user locks the phone straight after stopping a ride. If iOS runs out of background
        // time first, stop: the ride in flight goes back to pending and the rest wait for the next foreground.
        let work = Task { await uploadAll(using: session) }
        backgroundTask = UIApplication.shared.beginBackgroundTask(withName: "Upload rides") { [weak self] in
            MainActor.assumeIsolated {
                AppLog.upload.error("iOS ended the time to upload in the background: the rest waits for the app to open")
                work.cancel()
                self?.endBackgroundTask()
            }
        }
        await withTaskCancellationHandler { await work.value } onCancel: { work.cancel() }
        endBackgroundTask()
    }

    private func endBackgroundTask() {
        guard backgroundTask != .invalid else { return }
        UIApplication.shared.endBackgroundTask(backgroundTask)
        backgroundTask = .invalid
    }

    private func uploadAll(using session: Session) async {
        var tried = Set<UUID>()
        repeat {
            uploadAgain = false
            let server = session.pairing?.server
            for ride in rides.reversed() where (ride.status == .pending || ride.status == .failed) && ride.belongs(to: server) && !tried.contains(ride.id) {
                guard !Task.isCancelled else { return }
                tried.insert(ride.id)
                guard await upload(ride, using: session) else { return }   // offline: don't burn through the rest
            }
        } while uploadAgain && !Task.isCancelled
        for ride in rides where ride.status == .uploaded && !(ride.pendingPhotos ?? []).isEmpty {
            guard !Task.isCancelled else { return }
            await uploadPhotos(of: ride, using: session)
        }
    }

    /// Returns false if the phone looks offline or the upload was cancelled, so the caller stops.
    private func upload(_ queued: SavedRide, using session: Session) async -> Bool {
        let ride = rides.first { $0.id == queued.id } ?? queued   // the latest copy: its bike may have changed since the pass began
        guard ride.belongs(to: session.pairing?.server) else { return true }   // the pairing changed mid-pass
        var gpx: Data?
        if ride.hasTrack {
            guard let data = try? Data(contentsOf: fileURL(ride)) else {
                AppLog.upload.error("Uploading \(ride.logged): its file is missing")
                update(ride.id) { $0.status = .failed; $0.message = "The recording file is missing." }
                return true
            }
            gpx = data
        }
        guard !session.serverTooOld else {                 // it has no /activities to send to: wait for the server to be updated
            AppLog.upload.error("Uploading \(ride.logged): \(why: AppError.serverTooOld)")
            update(ride.id) { $0.status = .failed; $0.message = AppError.serverTooOld.localizedDescription }
            return false
        }
        update(ride.id) { $0.status = .uploading; $0.message = nil }
        AppLog.upload.info("Uploading \(ride.logged), \(count: (gpx?.count ?? 0) / 1024) KB of GPX")
        do throws(AppError) {
            let reply = try await session.call(on: ride.server) { [gpx] client async throws(AppError) in
                try await Uploader.upload(summary: ride.summary, id: ride.id, name: ride.name, gpx: gpx, with: client)
            }
            update(ride.id) {
                $0.status = .uploaded
                $0.serverId = reply.serverId
                $0.message = reply.isNew ? nil : "Already on the server"
            }
            AppLog.upload.info("\(ride.logged) \(fixed: reply.isNew ? "uploaded" : "was already on the server")")
            onUploaded?()
            return true
        } catch {
            AppLog.upload.error("Uploading \(ride.logged), \(fixed: error.isRejection ? "not tried again" : "waiting"): \(why: error)")
            if Task.isCancelled {
                update(ride.id) { $0.status = .pending; $0.message = nil }
                return false
            }
            update(ride.id) { $0.status = error.isRejection ? .rejected : .failed; $0.message = error.localizedDescription }
            return !error.isNetworkError
        }
    }

    /// Where a recording goes (Uploader.destination), kept here for the tests.
    nonisolated static func destination(_ ride: SavedRide) -> (path: String, fields: [String: String]) {
        Uploader.destination(summary: ride.summary, id: ride.id, name: ride.name)
    }

    /// Put a ride on another bike. Before upload it's only noted here and goes up with the ride; after, the server is told
    /// first (POST /api/v1/activities/<id>/bike) and the phone's copy changes only once it agrees.
    func setBike(_ bike: Int?, for ride: SavedRide, using session: Session) async throws(AppError) {
        guard ride.summary.sport.isRide else { return }
        try await tellServer(ride, "/bike", GearChange(key: "bike_id", id: bike), what: "bike", using: session)
        update(ride.id) { $0.summary.bikeId = bike }
    }

    /// Put anything but a ride in other shoes or kit, as setBike does (POST /api/v1/activities/<id>/kit, api 8).
    func setKit(_ kit: Int?, for ride: SavedRide, using session: Session) async throws(AppError) {
        guard !ride.summary.sport.isRide else { return }
        try await tellServer(ride, "/kit", GearChange(key: "kit_id", id: kit), what: "kit", using: session)
        update(ride.id) { $0.summary.kitId = kit }
    }

    /// For a recording on the server, tell it of a change of bike or kit, refusing one that's on another server or still uploading; nothing for
    /// one still waiting to go up, which takes the change with it.
    private func tellServer(_ ride: SavedRide, _ path: String, _ body: GearChange, what: String, using session: Session) async throws(AppError) {
        switch ride.status {
        case .uploaded:
            guard ride.belongs(to: session.pairing?.server) else {
                throw .validationError(message: "This recording is on \(ride.server?.host() ?? "another server"), and this phone is now paired with a different server.")
            }
            guard let serverId = ride.serverId else {
                throw .validationError(message: "Headwind did not tell the app which activity this recording is. Change its \(what) on the page of the activity.")
            }
            _ = try await session.call(on: ride.server) { client async throws(AppError) in
                try await client.post(ActivityPath.of(serverId) + path, json: body, as: Ignored.self)
            }
        case .uploading:
            throw .validationError(message: "The app is uploading this recording. Change its \(what) after it is on the server.")
        case .pending, .failed, .rejected:
            break
        }
    }

    /// Try a refused upload again, e.g. after the server was updated to read it.
    func retry(_ ride: SavedRide, using session: Session) async {
        guard ride.belongs(to: session.pairing?.server) else { return }
        update(ride.id) { $0.status = .pending; $0.message = nil }
        await uploadPending(using: session)
    }

    /// Give a recording that's waiting for another server to the one this phone is paired with now, and upload it there. Only when the user
    /// asks (Recordings): it was made under the other server. One already uploaded stays where it went.
    func send(_ ride: SavedRide, toCurrentServerUsing session: Session) async {
        guard let server = session.pairing?.server, ride.status != .uploaded, ride.status != .uploading else { return }
        update(ride.id) { $0.server = server; $0.status = .pending; $0.message = nil }
        await uploadPending(using: session)
    }

    /// The same server moved to a new address (Session.move): its recordings, uploaded or not, go to it there, with their photos and bikes.
    func serverMoved(from old: URL, to new: URL) {
        var changed = false
        for i in rides.indices where rides[i].server.map({ $0.isSameServer(as: old) }) == true {
            rides[i].server = new
            changed = true
        }
        if changed { try? save() }
    }

    private func update(_ id: UUID, _ change: (inout SavedRide) -> Void) {
        guard let i = rides.firstIndex(where: { $0.id == id }) else { return }
        change(&rides[i])
        try? save()
    }

    private func fileURL(_ ride: SavedRide) -> URL { directory.appending(path: ride.filename) }
    private var indexURL: URL { directory.appending(path: "index.json") }

    private func load() {
        guard let data = try? Data(contentsOf: indexURL) else { return }        // none yet
        guard let saved = try? JSONDecoder().decode([SavedRide].self, from: data) else {
            AppLog.upload.error("The list of recordings can't be read")
            return
        }
        // An upload interrupted by the app being killed is just pending again.
        rides = saved.map { var r = $0; if r.status == .uploading { r.status = .pending }; return r }
    }

    private func save() throws(AppError) {
        do {
            try JSONEncoder().encode(rides).write(to: indexURL, options: .atomic)
        } catch {
            AppLog.upload.error("Saving the list of recordings: \(why: error)")
            throw .storage(underlying: error)
        }
    }
}

extension SavedRide {
    /// How the log names it: "Run 1A2B3C4D".
    fileprivate var logged: LogLine { "\(word: summary.sport) \(id: id)\(fixed: source == .watch ? " from the Watch" : "")" }
}

/// Body of POST /api/v1/activities/<id>/bike ({bike_id}) or .../kit ({kit_id}); a nil id is sent as null (none).
private struct GearChange: Encodable, Sendable {
    var key: String
    var id: Int?

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: Key.self)
        try c.encode(id, forKey: Key(stringValue: key))
    }

    private struct Key: CodingKey {
        var stringValue: String
        var intValue: Int? { nil }
        init(stringValue: String) { self.stringValue = stringValue }
        init?(intValue: Int) { nil }
    }
}
