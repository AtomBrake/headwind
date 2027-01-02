import Foundation
import Observation
import os
import UIKit

/// A video on its way to an activity. Its file is VideoUploads' own copy: as it was picked while `preparing`, and then the smaller one.
struct WaitingVideo: Codable, Identifiable, Equatable, Sendable {
    /// `failed`: the server or the phone can't use this video. Only the user can try it again or remove it.
    enum State: String, Codable { case preparing, waiting, sending, failed }

    /// Its client_id on the server too: a second try after a lost reply adds nothing.
    var id: UUID
    /// The path of the activity, "activities/<id>".
    var activity: String
    var server: URL
    var state = State.preparing
    var place = VideoPlace()
    /// Why it didn't go up.
    var message: String?
    var tries = 0
    var added = Date.now
}

/// The videos that go to activities. They stay here until the server has them, also when their page closes or the app stops: a background
/// `URLSession` sends them, one at a time, and iOS wakes the app for the reply. The Android app's VideoUploads.
@MainActor
@Observable
final class VideoUploads {
    private(set) var videos: [WaitingVideo] = []
    /// Per video, how much of it is on the server, from 0 to 1.
    private(set) var progress: [UUID: Double] = [:]
    /// The photos of the activity that got the last video, for its page. The number tells two apart.
    struct Arrival: Equatable {
        var number: Int
        var activity: String
        var photos: [ActivityDetail.Photo]
        static func == (a: Arrival, b: Arrival) -> Bool { a.number == b.number }
    }
    private(set) var arrived: Arrival?

    nonisolated static let sessionID = "io.github.atombrake.headwind.videos"

    @ObservationIgnored private let session: Session
    @ObservationIgnored private let folder: URL
    @ObservationIgnored private let prepare: @Sendable (URL, URL) async throws -> VideoPlace
    @ObservationIgnored private var uploads: URLSession!
    @ObservationIgnored private var working = false
    /// Videos whose upload is being queued, so two calls don't both queue one.
    @ObservationIgnored private var starting: Set<UUID> = []
    @ObservationIgnored private var eventWaiters: [CheckedContinuation<Void, Never>] = []
    @ObservationIgnored private var eventsHandled = false

    init(session: Session, folder: URL? = nil, configuration: URLSessionConfiguration = .background(withIdentifier: VideoUploads.sessionID),
         prepare: @escaping @Sendable (URL, URL) async throws -> VideoPlace = { try await VideoPrep.prepare($0, to: $1) }) {
        self.session = session
        self.prepare = prepare
        let base = (try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))
            ?? FileManager.default.temporaryDirectory
        var made = folder ?? base.appending(path: "Videos", directoryHint: .isDirectory)
        try? FileManager.default.createDirectory(at: made, withIntermediateDirectories: true)
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? made.setResourceValues(values)
        self.folder = made
        load()
        configuration.httpMaximumConnectionsPerHost = 1
        let replies = VideoReplies(
            sent: { [weak self] id, part in Task { @MainActor in self?.sent(id, part) } },
            finished: { [weak self] id, result in Task { @MainActor in self?.finished(id, result) } },
            eventsFinished: { [weak self] in Task { @MainActor in self?.eventsFinished() } })
        uploads = URLSession(configuration: configuration, delegate: replies, delegateQueue: nil)
    }

    func of(_ activity: String) -> [WaitingVideo] { videos.filter { $0.activity == activity && here($0) } }

    private func here(_ video: WaitingVideo) -> Bool { session.pairing.map { video.server.isSameServer(as: $0.server) } ?? false }

    // MARK: - Adding

    /// Takes over a picked video's file (PickedVideo), or one that waited with its recording (RideStore), and sends it. `place`: where and when
    /// it was taken, if that is known already. `on`: the server that has the activity, when the phone can have been paired with another one since.
    func add(_ file: URL, to activity: String, on server: URL? = nil, id: UUID = UUID(), place: VideoPlace = VideoPlace()) throws(AppError) {
        guard !videos.contains(where: { $0.id == id }) else { return }
        guard let server = server ?? session.pairing?.server else { throw .notPaired }
        do {
            try FileManager.default.moveItem(at: file, to: original(id))
        } catch {
            throw .storage(underlying: error)
        }
        videos.append(WaitingVideo(id: id, activity: activity, server: server, place: place))
        save()
        AppLog.upload.info("Kept video \(id: id), \(count: kilobytes(original(id))) KB, to upload")
        Task { await resume() }
    }

    func remove(_ video: WaitingVideo) {
        videos.removeAll { $0.id == video.id }
        progress[video.id] = nil
        for file in [original(video.id), small(video.id), body(video.id)] { try? FileManager.default.removeItem(at: file) }
        save()
        cancel([video.id])
    }

    func retry(_ video: WaitingVideo) {
        update(video.id) {
            $0.state = FileManager.default.fileExists(atPath: self.small(video.id).path(percentEncoded: false)) ? .waiting : .preparing
            $0.message = nil
            $0.tries = 0
        }
        Task { await resume() }
    }

    /// The same server at a new address (Session.move): its videos go there.
    func serverMoved(from old: URL, to new: URL) {
        let moved = Set(videos.filter { $0.server.isSameServer(as: old) }.map(\.id))
        for id in moved { update(id) { $0.server = new; if $0.state == .sending { $0.state = .waiting } } }
        Task {
            await cancelled(moved)
            await resume()
        }
    }

    // MARK: - Sending

    /// Gets every video that can go on its way: when one is added, and when the app opens.
    func resume() async {
        // One that iOS no longer sends (the app was closed from the app switcher), or that waits to be tried again: now
        let queued = Set(await uploads.allTasks.filter { $0.state == .running || $0.state == .suspended }.compactMap(\.video))
        for video in videos where video.state == .sending && !queued.contains(video.id) && !starting.contains(video.id) {
            update(video.id) { $0.state = .waiting }
        }
        let again = Set(videos.filter { $0.state == .waiting && queued.contains($0.id) }.map(\.id))
        if !again.isEmpty { await cancelled(again) }
        for video in videos where video.state == .waiting { await start(video.id) }

        guard !working else { return }                      // the running pass takes the new ones too
        working = true
        // A little longer when the user leaves the app. iOS stops an export that needs more, and the next pass starts it again.
        var time = UIBackgroundTaskIdentifier.invalid
        let end = { @MainActor in
            UIApplication.shared.endBackgroundTask(time)
            time = .invalid
        }
        time = UIApplication.shared.beginBackgroundTask(withName: "Prepare videos") { MainActor.assumeIsolated { end() } }
        defer {
            working = false
            end()
        }
        while let video = videos.first(where: { $0.state == .preparing && here($0) }) {
            guard await prepared(video) else { return }
            await start(video.id)
        }
    }

    /// False when iOS stopped the work: it goes on when the app is next in front.
    private func prepared(_ video: WaitingVideo) async -> Bool {
        do {
            let place = try await prepare(original(video.id), small(video.id))
            guard videos.contains(where: { $0.id == video.id }) else {      // removed meanwhile
                try? FileManager.default.removeItem(at: small(video.id))
                return true
            }
            try? FileManager.default.removeItem(at: original(video.id))
            update(video.id) { $0.state = .waiting; $0.place = $0.place.filled(from: place) }
            AppLog.upload.info("Video \(id: video.id) is ready, \(count: kilobytes(small(video.id))) KB")
        } catch let error as AppError {
            AppLog.upload.error("Preparing video \(id: video.id): \(why: error)")
            try? FileManager.default.removeItem(at: small(video.id))
            update(video.id) { $0.state = .failed; $0.message = error.localizedDescription }
        } catch {
            AppLog.upload.error("Preparing video \(id: video.id), tried again when the app is in front: \(why: error)")
            try? FileManager.default.removeItem(at: small(video.id))
            return false
        }
        return true
    }

    /// Queues one that is ready. `after`: seconds to wait first, after a failure.
    private func start(_ id: UUID, after wait: TimeInterval = 0) async {
        guard let video = videos.first(where: { $0.id == id }), video.state == .waiting, here(video), let pairing = session.pairing,
              !starting.contains(id) else { return }
        starting.insert(id)
        defer { starting.remove(id) }
        let file = small(id), body = body(id), fields = video.place.fields.merging(["client_id": id.uuidString]) { $1 }
        let written = await Task.detached { () -> Result<String, any Error> in
            Result { try APIClient.writeForm(fields: fields, file: file, name: "video.mp4", mimeType: "video/mp4", to: body) }
        }.value
        guard videos.contains(where: { $0.id == id && $0.state == .waiting }) else {
            try? FileManager.default.removeItem(at: body)
            return
        }
        switch written {
        case .failure(let error):
            AppLog.upload.error("Writing the upload of video \(id: id): \(why: error)")
            update(id) { $0.state = .failed; $0.message = AppError.storage(underlying: error).localizedDescription }
        case .success(let contentType):
            var request = APIClient(pairing: pairing).request("\(video.activity)/photos", method: "POST", query: PhotoList.withVideos)
            request.setValue(contentType, forHTTPHeaderField: "Content-Type")
            request.timeoutInterval = 120
            let task = uploads.uploadTask(with: request, fromFile: body)
            task.taskDescription = id.uuidString
            if wait > 0 { task.earliestBeginDate = .now + wait } else { update(id) { $0.state = .sending; $0.message = nil } }
            task.resume()
            AppLog.upload.info("Queued the upload of video \(id: id)")
        }
    }

    private func sent(_ id: UUID, _ part: Double) {
        guard videos.contains(where: { $0.id == id }) else { return }
        update(id) { if $0.state == .waiting { $0.state = .sending; $0.message = nil } }        // one that waited after a failure
        progress[id] = part
    }

    private func finished(_ id: UUID, _ result: Result<PhotoList, AppError>) {
        progress[id] = nil
        guard let video = videos.first(where: { $0.id == id }) else { return }
        switch result {
        case .success(let reply):
            AppLog.upload.info("Video \(id: id) uploaded")
            remove(video)
            if here(video) { arrived = Arrival(number: (arrived?.number ?? 0) + 1, activity: video.activity, photos: reply.photos) }
        case .failure(let error):
            AppLog.upload.error("Uploading video \(id: id): \(why: error)")
            if error.isNotFound {
                remove(video)                               // the activity is gone
            } else if error.isRejection {
                update(id) { $0.state = .failed; $0.message = error.localizedDescription }
            } else {
                update(id) { $0.state = .waiting; $0.message = error.localizedDescription; $0.tries += 1 }
                // A token that the server refuses needs a new pairing: then the app is in front, which tries again
                if case .unauthorised = error { return }
                guard uploads.configuration.identifier != nil else { return }      // only a background session keeps a task for later
                let wait = min(60 * pow(2, Double(video.tries)), 3600)
                Task { await start(id, after: wait) }
            }
        }
    }

    private func cancel(_ ids: Set<UUID>) { Task { await cancelled(ids) } }

    private func cancelled(_ ids: Set<UUID>) async {
        for task in await uploads.allTasks where task.video.map(ids.contains) == true { task.cancel() }
    }

    /// For the app's `backgroundTask(.urlSession)`: returns once the session has handed over its replies, or after 15 s.
    func eventsWereHandled() async {
        guard !eventsHandled else {
            eventsHandled = false
            return
        }
        await withCheckedContinuation { waiter in
            eventWaiters.append(waiter)
            Task {
                try? await Task.sleep(for: .seconds(15))
                self.resumeWaiters()
            }
        }
    }

    private func eventsFinished() {
        if eventWaiters.isEmpty { eventsHandled = true }
        resumeWaiters()
    }

    private func resumeWaiters() {
        let waiters = eventWaiters
        eventWaiters = []
        waiters.forEach { $0.resume() }
    }

    // MARK: - Files

    /// For a frame on the tile.
    func file(_ video: WaitingVideo) -> URL { video.state == .preparing ? original(video.id) : small(video.id) }

    private func original(_ id: UUID) -> URL { folder.appending(path: "\(id.uuidString).original.mov") }
    private func small(_ id: UUID) -> URL { folder.appending(path: "\(id.uuidString).mp4") }
    private func body(_ id: UUID) -> URL { folder.appending(path: "\(id.uuidString).body") }
    private var index: URL { folder.appending(path: "index.json") }

    private func kilobytes(_ file: URL) -> Int { ((try? file.resourceValues(forKeys: [.fileSizeKey]))?.fileSize ?? 0) / 1024 }

    private func update(_ id: UUID, _ change: (inout WaitingVideo) -> Void) {
        guard let i = videos.firstIndex(where: { $0.id == id }) else { return }
        var video = videos[i]
        change(&video)
        guard video != videos[i] else { return }
        videos[i] = video
        save()
    }

    /// One that waits for a month, for a server that this phone left, goes.
    private func load() {
        let saved = (try? Data(contentsOf: index)).flatMap { try? JSONDecoder().decode([WaitingVideo].self, from: $0) } ?? []
        videos = saved.filter { $0.added > .now - 30 * 24 * 3600 }
        let known = Set(videos.map(\.id.uuidString))
        for file in (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)) ?? []
        where file.lastPathComponent != "index.json" && !known.contains(String(file.lastPathComponent.prefix(36))) {
            try? FileManager.default.removeItem(at: file)
        }
    }

    private func save() {
        do {
            try JSONEncoder().encode(videos).write(to: index, options: .atomic)
        } catch {
            AppLog.upload.error("Saving the list of videos: \(why: error)")
        }
    }
}

extension URLSessionTask {
    /// The video that a task of VideoUploads sends. It's in the task itself, so it survives a relaunch.
    fileprivate var video: UUID? { taskDescription.flatMap(UUID.init(uuidString:)) }
}

/// The session's delegate: gathers each reply, which can come in pieces, and hands it over when its task ends. One that was cancelled says nothing.
private final class VideoReplies: NSObject, URLSessionDataDelegate, Sendable {
    private let received = OSAllocatedUnfairLock(initialState: [Int: Data]())
    private let sent: @Sendable (UUID, Double) -> Void
    private let finished: @Sendable (UUID, Result<PhotoList, AppError>) -> Void
    private let eventsFinished: @Sendable () -> Void

    init(sent: @escaping @Sendable (UUID, Double) -> Void, finished: @escaping @Sendable (UUID, Result<PhotoList, AppError>) -> Void,
         eventsFinished: @escaping @Sendable () -> Void) {
        self.sent = sent
        self.finished = finished
        self.eventsFinished = eventsFinished
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didSendBodyData bytesSent: Int64, totalBytesSent: Int64, totalBytesExpectedToSend: Int64) {
        guard let id = task.video, totalBytesExpectedToSend > 0 else { return }
        sent(id, Double(totalBytesSent) / Double(totalBytesExpectedToSend))
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        received.withLock { $0[dataTask.taskIdentifier, default: Data()].append(data) }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: (any Error)?) {
        let data = received.withLock { $0.removeValue(forKey: task.taskIdentifier) } ?? Data()
        guard let id = task.video else { return }
        if let error {
            if (error as? URLError)?.code != .cancelled { finished(id, .failure(.networkError(underlying: error))) }
        } else if let http = task.response as? HTTPURLResponse {
            do throws(AppError) {
                finished(id, .success(try APIClient.reply(data, status: http.statusCode, as: PhotoList.self)))
            } catch {
                finished(id, .failure(error))
            }
        } else {
            finished(id, .failure(.unexpectedResponse))
        }
    }

    func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) { eventsFinished() }
}
