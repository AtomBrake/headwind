import AVFoundation
import Foundation
import Testing
@testable import Headwind

/// Videos picked in the app: made smaller (VideoPrep), kept and sent (VideoUploads). Fixtures/hevc-4k.mov is generated: 2 s of a test picture.
struct VideoPrepTests {
    private func presets(_ short: Double, _ long: Double, seconds: Double = 20, megabytes: Int64 = 30, plays: Bool = true) throws(AppError) -> [String] {
        try VideoPrep.presets(shortSide: short, longSide: long, seconds: seconds, bytes: megabytes << 20, plays: plays)
    }

    @Test func onlyAVideoThatNeedsItIsMadeSmaller() throws {
        #expect(try presets(1080, 1920).isEmpty)
        #expect(try presets(1080, 1920, plays: false).first == AVAssetExportPreset1920x1080)
        #expect(try presets(2160, 3840).first == AVAssetExportPreset1920x1080)
        #expect(try presets(1080, 1920, megabytes: 150).first == AVAssetExportPreset1920x1080)
        #expect(try presets(720, 1280, megabytes: 150).first == AVAssetExportPreset1280x720, "never made larger")
        #expect(try presets(240, 320, plays: false) == [AVAssetExportPresetMediumQuality])
    }

    @Test func aLongVideoIsRefused() {
        #expect { try presets(2160, 3840, seconds: 601) } throws: { $0.localizedDescription == "That video is too long. The maximum is 10 minutes." }
        #expect(throws: Never.self) { try presets(720, 1280, seconds: 900) }
    }

    @Test func thePlaceIsReadAsPhonesWriteIt() {
        #expect(VideoPlace.position("+51.7000-003.4000+100.000/").map { [$0.lat, $0.lng] } == [51.7, -3.4])
        #expect(VideoPlace.position("nowhere") == nil)
        #expect(VideoPlace(lat: 51.7, lng: -3.4, taken: "2026-10-01T08:30:00+0100").fields == ["lat": "51.7", "lng": "-3.4", "taken": "2026-10-01T08:30:00+0100"])
        #expect(VideoPlace(lat: 51.7).fields.isEmpty)
    }

    @Test func aLargeHEVCVideoBecomesASmallerH264One() async throws {
        let original = try #require(Bundle(for: VideoServer.self).url(forResource: "hevc-4k", withExtension: "mov"))
        let target = FileManager.default.temporaryDirectory.appending(path: "\(UUID().uuidString).mp4")
        defer { try? FileManager.default.removeItem(at: target) }
        let place = try await VideoPrep.prepare(original, to: target)
        #expect(place == VideoPlace(lat: 51.7, lng: -3.4, taken: "2026-10-01T08:30:00+0100"))
        let made = AVURLAsset(url: target)
        let track = try #require(try await made.loadTracks(withMediaType: .video).first)
        #expect(try await track.load(.naturalSize) == CGSize(width: 1920, height: 1080))
        #expect(try await track.load(.formatDescriptions).allSatisfy { $0.mediaSubType == .h264 })
        #expect(try await made.loadTracks(withMediaType: .audio).count == 1)
        let bytes = try Data(contentsOf: target)
        #expect(bytes.range(of: Data("+51.7".utf8)) == nil, "the smaller one doesn't say where it was taken")
        #expect(await VideoPrep.frame(of: target) != nil)
    }

    @Test func aFileThatIsNoVideoIsRefused() async throws {
        let file = FileManager.default.temporaryDirectory.appending(path: "\(UUID().uuidString).mov")
        try Data("no video".utf8).write(to: file)
        defer { try? FileManager.default.removeItem(at: file) }
        await #expect { try await VideoPrep.prepare(file, to: file.appendingPathExtension("mp4")) } throws: {
            $0.localizedDescription == VideoPrep.unreadable.localizedDescription
        }
    }

    @Test func aFormInAFileIsTheSameAsOneInMemory() throws {
        let folder = FileManager.default.temporaryDirectory
        let file = folder.appending(path: UUID().uuidString), target = folder.appending(path: UUID().uuidString)
        defer { for f in [file, target] { try? FileManager.default.removeItem(at: f) } }
        let bytes = Data((0..<3_000_000).map { UInt8(truncatingIfNeeded: $0) })
        try bytes.write(to: file)
        let type = try APIClient.writeForm(fields: ["client_id": "A"], file: file, name: "video.mp4", mimeType: "video/mp4", to: target)
        let boundary = String(type.dropFirst("multipart/form-data; boundary=".count))
        let memory = APIClient.form(fields: ["client_id": "A"], files: [.init(field: "file", name: "video.mp4", mimeType: "video/mp4", data: bytes)])
        let other = String(memory.contentType.dropFirst("multipart/form-data; boundary=".count))
        var expected = memory.body                                      // the same but for its own boundary
        while let at = expected.range(of: Data(other.utf8)) { expected.replaceSubrange(at, with: Data(boundary.utf8)) }
        #expect(try Data(contentsOf: target) == expected)
    }
}

/// The queue, against a made-up server.
@MainActor
@Suite(.serialized)
struct VideoUploadTests {
    private let folder = FileManager.default.temporaryDirectory.appending(path: "videos-\(UUID().uuidString)", directoryHint: .isDirectory)
    private static let server = URL(string: "https://videos.example.com")!

    private func session(_ server: URL? = VideoUploadTests.server) -> Session {
        let defaults = UserDefaults(suiteName: "videos-\(UUID().uuidString)")!
        return Session(store: MemoryPairingStore(server.map { Pairing(server: $0, token: "hw_t") }), defaults: defaults)
    }

    private func uploads(_ session: Session, prepare: @escaping @Sendable (URL, URL) async throws -> VideoPlace = VideoUploadTests.small) -> VideoUploads {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [VideoServer.self]
        return VideoUploads(session: session, folder: folder, configuration: configuration, prepare: prepare)
    }

    private nonisolated static let small: @Sendable (URL, URL) async throws -> VideoPlace = { _, target in
        try Data("small".utf8).write(to: target)
        return VideoPlace(lat: 51.7, lng: -3.4)
    }

    private func picked() throws -> URL {
        let file = FileManager.default.temporaryDirectory.appending(path: "\(UUID().uuidString).mov")
        try Data("original".utf8).write(to: file)
        return file
    }

    private func until(_ done: () -> Bool) async throws {
        for _ in 0..<500 where !done() { try await Task.sleep(for: .milliseconds(10)) }
        try #require(done())
    }

    private var files: [String] { ((try? FileManager.default.contentsOfDirectory(atPath: folder.path(percentEncoded: false))) ?? []).filter { $0 != "index.json" } }

    @Test func aVideoGoesUpAndItsPageGetsThePhotos() async throws {
        VideoServer.answer(200, #"{"photos": [{"id": 7, "url": "/api/v1/photos/a.mp4", "video": true}]}"#)
        let uploads = uploads(session())
        try uploads.add(picked(), to: "activities/5")
        #expect(uploads.of("activities/5").count == 1 && uploads.of("activities/6").isEmpty)
        try await until { uploads.arrived != nil }
        #expect(uploads.arrived?.activity == "activities/5" && uploads.arrived?.photos.map(\.id) == [7])
        #expect(uploads.videos.isEmpty && files.isEmpty)
        #expect(VideoServer.asked == ["POST /api/v1/activities/5/photos?videos=1 Bearer hw_t"])
    }

    @Test func oneThatTheServerRefusesStaysToBeTriedAgain() async throws {
        VideoServer.answer(422, #"{"error": "That is not a video."}"#)
        let uploads = uploads(session())
        try uploads.add(picked(), to: "activities/5")
        try await until { uploads.videos.first?.state == .failed }
        #expect(uploads.videos[0].message?.contains("That is not a video.") == true)
        await uploads.resume()
        #expect(uploads.videos[0].state == .failed, "only the user tries it again")
        VideoServer.answer(200, #"{"photos": []}"#)
        uploads.retry(uploads.videos[0])
        try await until { uploads.videos.isEmpty }
    }

    @Test func oneThatCantReachTheServerWaitsAlsoThroughARestart() async throws {
        VideoServer.answer(503, "")
        let paired = session(), first = uploads(paired)
        try first.add(picked(), to: "activities/5")
        try await until { first.videos.first.map { $0.tries == 1 && $0.state == .waiting } == true }
        let id = first.videos[0].id
        VideoServer.answer(200, #"{"photos": []}"#)
        let second = uploads(paired)
        #expect(second.videos.map(\.id) == [id])
        await second.resume()
        try await until { second.videos.isEmpty }
    }

    @Test func oneWhoseActivityIsGoneIsDropped() async throws {
        VideoServer.answer(404, #"{"error": "Not found"}"#)
        let uploads = uploads(session())
        try uploads.add(picked(), to: "activities/5")
        try await until { uploads.videos.isEmpty }
        #expect(uploads.arrived == nil)
    }

    @Test func aVideoGoesOnlyToTheServerItWasPickedFor() async throws {
        VideoServer.answer(503, "")
        let first = uploads(session())
        try first.add(picked(), to: "activities/5")
        try await until { first.videos.first?.tries == 1 }
        VideoServer.answer(200, #"{"photos": []}"#)
        let other = uploads(session(URL(string: "https://other.example.com")!))
        await other.resume()
        #expect(other.videos.count == 1 && other.of("activities/5").isEmpty && VideoServer.asked.isEmpty)
        // The same server at a new address takes it
        let moved = URL(string: "https://other.example.com")!
        other.serverMoved(from: Self.server, to: moved)
        try await until { other.videos.isEmpty }
    }

    @Test func oneThatThePhoneCantReadSaysSo() async throws {
        VideoServer.answer(200, #"{"photos": []}"#)
        let uploads = uploads(session()) { _, _ in throw VideoPrep.tooLong }
        try uploads.add(picked(), to: "activities/5")
        try await until { uploads.videos.first?.state == .failed }
        #expect(uploads.videos[0].message == "That video is too long. The maximum is 10 minutes." && VideoServer.asked.isEmpty)
        uploads.remove(uploads.videos[0])
        #expect(uploads.videos.isEmpty && files.isEmpty)
    }

    @Test func aRecordingsVideoIsHandedOverOnceItIsOnTheServer() async throws {
        let store = RideStore(directory: folder)
        let summary = RideSummary(start: .now, distance: 0, movingTime: 60, elapsedTime: 60, elevationGain: 0, sport: .strength)
        let ride = try store.addSession(summary: summary, source: .phone)
        try await store.addVideo(picked(), to: ride, using: session(nil))
        let name = try #require(store.rides[0].pendingPhotos?.first)
        #expect(RideStore.isVideo(name) && RideStore.counted([name]) == "1 video")
        #expect(RideStore.counted([name, "a.jpg", "b.jpg"]) == "2 photos and 1 video" && RideStore.counted(["a.jpg"]) == "1 photo")
        #expect(FileManager.default.fileExists(atPath: store.pendingPhotoURL(name, of: ride).path(percentEncoded: false)))
    }
}

/// Answers what a test says, for the made-up hosts only, and keeps what it was asked.
private final class VideoServer: URLProtocol {
    nonisolated(unsafe) private static var status = 200
    nonisolated(unsafe) private static var body = ""
    nonisolated(unsafe) private static var requests: [String] = []
    private static let lock = NSLock()

    static func answer(_ status: Int, _ body: String) { lock.withLock { (Self.status, Self.body, requests) = (status, body, []) } }
    static var asked: [String] { lock.withLock { requests } }

    override class func canInit(with request: URLRequest) -> Bool { request.url?.host()?.hasSuffix("example.com") == true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        let url = request.url!
        let (status, body) = Self.lock.withLock {
            Self.requests.append("\(request.httpMethod ?? "") \(url.path())?\(url.query() ?? "") \(request.value(forHTTPHeaderField: "Authorization") ?? "")")
            return (Self.status, Self.body)
        }
        let reply = HTTPURLResponse(url: url, statusCode: status, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!
        client?.urlProtocol(self, didReceive: reply, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}
