import CoreLocation
import Foundation
import OSLog
import Testing
@testable import Headwind

/// What must never reach the log, and turns up in what the code around it handles.
private enum Secret {
    static let token = "hw_LogTestToken0123456789abcdefghijklmnop"
    static let host = "logtest-private.example.com"
    static let link = "https://logtest-private.example.com/live/LogTestShareLink"
    static let friendCode = "hwfc_LogTestFriendCode0123456789"
    static let latitude = "51.987654", longitude = "-2.123456"
    static let contact = "Zebedee"
    static let heartRate = "173"
    static let all = [token, "LogTestToken", host, "logtest-private", link, "LogTestShareLink", friendCode, "hwfc_", latitude, "51.98", longitude, contact,
                      heartRate + " "]
}

/// With a space in its name, as Application Support has.
private func tempFolder() -> URL { FileManager.default.temporaryDirectory.appending(path: "logs \(UUID().uuidString)", directoryHint: .isDirectory) }

private func expectNoSecrets(_ text: String, _ location: SourceLocation = #_sourceLocation) {
    for secret in Secret.all { #expect(!text.contains(secret), "The log has \(secret)", sourceLocation: location) }
}

struct AppLogTests {
    /// The worst errors the app can meet: a system error that names the server, and a server's message quoting what it was sent.
    @Test func anErrorIsLoggedByItsCodeAndNeverItsMessage() {
        let system = NSError(domain: NSURLErrorDomain, code: NSURLErrorServerCertificateUntrusted, userInfo: [
            NSLocalizedDescriptionKey: "You might be connecting to a server that is pretending to be “\(Secret.host)”",
            NSURLErrorFailingURLStringErrorKey: Secret.link,
            NSUnderlyingErrorKey: NSError(domain: "kCFErrorDomainCFNetwork", code: -1202, userInfo: [NSLocalizedDescriptionKey: Secret.token]),
        ])
        let quoted = "\(Secret.token) \(Secret.link) \(Secret.friendCode) \(Secret.latitude),\(Secret.longitude) \(Secret.heartRate) bpm \(Secret.contact)"
        let network: LogLine = "Uploading: \(why: AppError.networkError(underlying: system))"
        #expect(network.text == "Uploading: no answer from the server: NSURLErrorDomain -1202 (certificate not trusted) < kCFErrorDomainCFNetwork -1202")
        let errors: [any Error] = [system, AppError.networkError(underlying: system), AppError.serverError(status: 422, message: quoted),
                                   AppError.validationError(message: quoted), AppError.storage(underlying: system), AppError.health(underlying: system),
                                   AppError.unauthorised, AppError.unexpectedResponse, AppError.notPaired]
        for error in errors { expectNoSecrets(LogReason.of(error)) }
        #expect(LogReason.of(AppError.serverError(status: 422, message: quoted)) == "the server answered HTTP 422")
        #expect(LogReason.of(AppError.rideTooShort) == "too little GPS")
    }

    @Test func aLineSaysWhichRecordingAndHowLong() {
        let id = UUID(uuidString: "1A2B3C4D-0000-0000-0000-000000000000")
        let line: LogLine = "\(word: Sport.run) \(id: id) after \(seconds: 61.7), \(count: 3) tries\(fixed: id == nil ? "" : ", waiting")"
        #expect(line.text == "Run 1A2B3C4D after 62 s, 3 tries, waiting")
        let odd: LogLine = "\(id: nil) \(seconds: .infinity)"
        #expect(odd.text == "(no id) ? s")
    }

    @Test func theFileIsKeptAcrossLaunchesAndCapped() throws {
        let folder = tempFolder()
        defer { try? FileManager.default.removeItem(at: folder) }
        LogFile(folder: folder, limit: 1000).append("from the run before")
        let file = LogFile(folder: folder, limit: 1000)
        file.append("from this run")
        #expect(file.text == "from the run before\nfrom this run\n")

        for i in 0..<500 { file.append("line \(i)") }
        let size = try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
            .reduce(0) { $0 + (try Data(contentsOf: $1)).count }
        #expect(size <= 2000)
        #expect(file.text.hasSuffix("line 498\nline 499\n") && !file.text.contains("from the run before"))
        let kept = file.text.split(separator: "\n").compactMap { Int($0.dropFirst(5)) }
        #expect(kept == Array(kept[0]...499))                       // no line lost or cut where the files change over
    }

    @Test func writersOnSeveralThreadsDontCutEachOthersLines() async {
        let folder = tempFolder()
        defer { try? FileManager.default.removeItem(at: folder) }
        let file = LogFile(folder: folder)
        await withTaskGroup(of: Void.self) { group in
            for i in 0..<200 { group.addTask { file.append("line \(i) end") } }
        }
        let lines = file.text.split(separator: "\n")
        #expect(lines.count == 200 && lines.allSatisfy { $0.hasPrefix("line ") && $0.hasSuffix(" end") })
    }

    @Test func theExportHasTheVersionsAndBothLogs() throws {
        let folder = tempFolder()
        defer { try? FileManager.default.removeItem(at: folder) }
        let log = LogFile(folder: folder)
        log.append("the phone's line")
        let sent = folder.appending(path: "sent.txt"), kept = folder.appending(path: "watch.log")
        #expect(LogExport.watchLogDate(kept) == nil)
        #expect(!(try String(contentsOf: LogExport.write(log: log, watchLog: kept), encoding: .utf8)).contains("Apple Watch"))

        let watch = LogFile(folder: folder.appending(path: "watch"))
        watch.append("the Watch's line")
        try Data(LogExport.text(device: "Apple Watch", log: watch).utf8).write(to: sent)
        try LogExport.keepWatchLog(sent, as: kept)
        #expect(LogExport.watchLogDate(kept) != nil)
        let file = try LogExport.write(log: log, watchLog: kept)
        let text = try String(contentsOf: file, encoding: .utf8)
        #expect(file.pathExtension == "txt")
        #expect(text.contains("App \(AppVersion.display), iOS \(ProcessInfo.processInfo.operatingSystemVersion.majorVersion)."))
        let phone = try #require(text.range(of: "the phone's line")), other = try #require(text.range(of: "== Apple Watch =="))
        #expect(phone.lowerBound < other.lowerBound && text.contains("the Watch's line"))
    }

    @Test func aSilenceIsNotedOnceItsOver() {
        var spell = QuietSpell()
        let start = Date(timeIntervalSince1970: 1_760_000_000)
        #expect(spell.quiet(at: start) == nil && spell.heard(at: start, limit: 20) == nil)
        #expect(spell.heard(at: start.addingTimeInterval(5), limit: 20) == nil)
        #expect(spell.quiet(at: start.addingTimeInterval(45)) == 40)
        #expect(spell.heard(at: start.addingTimeInterval(45), limit: 20) == 40)
        #expect(spell.heard(at: start.addingTimeInterval(46), limit: 20) == nil)
    }

    /// Lines go to the system's log too, for Console. OSLogStore gives the app back those of its own run only, which is why there's a file. To see
    /// that, run this where the app has been opened before (not on a clone: `-parallel-testing-enabled NO`) with TEST_RUNNER_HW_OPENED_BEFORE=1.
    @Test func linesReachTheSystemsLog() throws {
        let id = UUID()
        AppLog.sync.info("A test's line \(id: id)")
        let store = try OSLogStore(scope: .currentProcessIdentifier)
        let mine = try store.getEntries(matching: NSPredicate(format: "subsystem == %@", "io.github.atombrake.headwind"))
            .compactMap { $0 as? OSLogEntryLog }
        #expect(mine.contains { $0.category == "sync" && $0.composedMessage == "A test's line \(id.uuidString.prefix(8))" })
        #expect(mine.allSatisfy { $0.processIdentifier == getpid() })
        if ProcessInfo.processInfo.environment["HW_OPENED_BEFORE"] == "1" {
            let launches = AppLog.file.text.components(separatedBy: "[app] Started").count - 1
            #expect(launches > 1, "The file has only this launch")
        }
    }
}

/// The app's own code, against a server that answers with everything the log must not have.
@MainActor
@Suite(.serialized)
struct AppLogFlowTests {
    private let pairing = Pairing(server: URL(string: "https://\(Secret.host)")!, token: Secret.token)

    init() { _ = URLProtocol.registerClass(TalkativeServer.self) }

    private func defaults() -> UserDefaults { UserDefaults(suiteName: "log-tests-\(UUID().uuidString)")! }

    /// What the app has logged about this recording.
    private func lines(_ id: UUID) -> [String] {
        AppLog.file.text.split(separator: "\n").map(String.init).filter { $0.contains(id.uuidString.prefix(8)) }
    }

    @Test func aFailedUploadIsTraceableAndSaysNothingPrivate() async throws {
        let folder = tempFolder()
        defer { try? FileManager.default.removeItem(at: folder) }
        let store = RideStore(directory: folder)
        store.serverForNewRides = { [pairing] in pairing.server }
        let summary = RideSummary(start: Date(timeIntervalSince1970: 1_760_000_000), distance: 5000, movingTime: 1500, elapsedTime: 1500, elevationGain: 10,
                                  averageHeartRate: Int(Secret.heartRate), sport: .run)
        let gpx = Data("<trkpt lat=\"\(Secret.latitude)\" lon=\"\(Secret.longitude)\"/>".utf8)
        let ride = try store.add(gpx: gpx, summary: summary, source: .phone)
        let session = Session(store: MemoryPairingStore(pairing), defaults: defaults())
        await store.uploadPending(using: session)

        #expect(store.rides.first?.status == .rejected)
        #expect(store.rides.first?.message?.contains(Secret.token) == true)        // the server did say it, and the screen shows it
        let log = lines(ride.id)
        #expect(log.contains { $0.contains("[upload] Uploading Run \(ride.id.uuidString.prefix(8))") })
        #expect(log.contains { $0.contains("[upload] FAILED") && $0.hasSuffix("HTTP 422") })
        expectNoSecrets(AppLog.file.text)
    }

    @Test func aLiveLinkIsLoggedWithoutTheLinkOrWhoGotIt() async throws {
        let recorder = PhoneRideRecorder(journal: RideJournal(url: tempFolder().appendingPathExtension("jsonl")), choices: RecordChoices(defaults: defaults()))
        recorder.choose(sport: .run)
        recorder.start()
        let id = try #require(recorder.recordingID)
        let live = LiveShareController(defaults: defaults())
        await live.start(recorder: recorder, pairing: pairing)
        #expect(live.link?.url.absoluteString == Secret.link)
        LivePostLog.shared.note(LiveUpdate(state: "riding", recording: id.uuidString, lat: Double(Secret.latitude), lng: Double(Secret.longitude), speed_mps: 3,
                                           distance_m: 10, elapsed_s: 5, sport: "Run"),
                                error: .serverError(status: 500, message: Secret.link))
        await live.stop(recorder: recorder, pairing: pairing)
        recorder.discard()

        let log = lines(id)
        #expect(log.contains { $0.contains("[recording] Run") && $0.contains("started") })
        #expect(log.contains { $0.contains("[live] Link running") })
        #expect(log.contains { $0.contains("1 sent, 0 going, 0 failed") })
        #expect(log.contains { $0.contains("[live] FAILED") && $0.hasSuffix("HTTP 500") })
        #expect(log.contains { $0.contains("[recording]") && $0.contains("discarded") })
        expectNoSecrets(AppLog.file.text)
    }

    @Test func pairingAndAFriendsCodeLeaveNoTrace() async throws {
        let session = Session(store: MemoryPairingStore(), defaults: defaults())
        await #expect(throws: AppError.self) {
            try await session.pair(link: "headwind://pair?u=https%3A%2F%2F\(Secret.host)&t=\(Secret.token)")
        }
        session.handle(url: URL(string: "headwind://friend?c=\(Secret.friendCode)")!)
        session.handle(url: URL(string: "headwind://pair?u=https%3A%2F%2F\(Secret.host)&t=\(Secret.token)")!)
        #expect(AppLog.file.text.contains("[sync] FAILED Pairing"))
        expectNoSecrets(AppLog.file.text)
    }

    /// The readings go every few seconds: only what changes is a line.
    @Test func liveReadingsAreLoggedOnlyWhenSomethingChanges() {
        let posts = LivePostLog(), id = UUID()
        let riding = LiveUpdate(state: "riding", recording: id.uuidString, speed_mps: 0, distance_m: 0, elapsed_s: 0, sport: "Run")
        let offline = AppError.networkError(underlying: URLError(.notConnectedToInternet))
        for _ in 0..<50 { posts.note(riding, error: nil) }
        for _ in 0..<20 { posts.note(riding, error: offline) }
        for _ in 0..<50 { posts.note(riding, error: nil) }
        posts.note(.idle(recording: id, sport: .run, distance: 0, elapsed: 0, battery: nil), error: nil)
        let log = lines(id)
        #expect(log.count == 4)
        #expect(log[1].contains("offline") && log[2].contains("after 20 failed") && log[3].contains("Last reading"))
    }
}

/// Answers for the made-up host only: every reply is full of what must not be logged.
private final class TalkativeServer: URLProtocol {
    override class func canInit(with request: URLRequest) -> Bool { request.url?.host() == Secret.host }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        let url = request.url!
        let (status, body): (Int, String) = switch (request.httpMethod ?? "", url.path()) {
        case ("POST", "/api/v1/live/share"):
            (200, """
            {"id": 1, "url": "\(Secret.link)", "recording": "x", "expires_at": \(Date().timeIntervalSince1970 + 3600), "ended": false, "send_every_s": 5,
             "contacts": [{"name": "\(Secret.contact)", "state": "sent"}]}
            """)
        case ("DELETE", "/api/v1/live/share"):
            (200, #"{"stopped": 1}"#)
        default:
            (422, """
            {"error": "Refused \(Secret.token) \(Secret.link) \(Secret.friendCode) at \(Secret.latitude),\(Secret.longitude), \(Secret.heartRate) bpm"}
            """)
        }
        let reply = HTTPURLResponse(url: url, statusCode: status, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!
        client?.urlProtocol(self, didReceive: reply, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}
