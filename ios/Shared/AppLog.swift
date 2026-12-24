import Foundation
import os

/// What the iPhone and Watch apps log, a category each, so a failed upload or a dropped sensor can be traced afterwards. Every line goes to the
/// system's log (Console on a Mac, subsystem io.github.atombrake.headwind) and to a small file on the device (`LogFile`), because OSLogStore
/// gives an app the lines of its current run only. Settings → Export logs shares the file (`LogExport`).
///
/// Say what happened and why it failed, not every GPS point or reading. Never a token, a link, a friend's code, a position, a health figure, a
/// name or a server's address: `LogLine` takes only the kinds of value listed there, so most of those don't compile.
enum AppLog {
    /// Pairing, the server's /ping, Apple Health and the food diary's queue.
    static let sync = LogChannel("sync")
    static let recording = LogChannel("recording")
    static let sensors = LogChannel("sensors")
    /// Recordings and their photos on their way to the server.
    static let upload = LogChannel("upload")
    /// Live readings and the live tracking link.
    static let live = LogChannel("live")
    /// What passes between the iPhone and the Watch.
    static let watch = LogChannel("watch")

    /// This device's log. The first line a run writes says which version it is.
    static let file: LogFile = {
        let file = LogFile(folder: LogFile.standardFolder)
        file.append(LogChannel.stamped("app", "Started: Headwind \(AppVersion.display), \(LogExport.system)"))
        return file
    }()
}

struct LogChannel: Sendable {
    let name: String
    private let logger: Logger

    init(_ name: String) {
        self.name = name
        logger = Logger(subsystem: "io.github.atombrake.headwind", category: name)
    }

    func info(_ line: LogLine) {
        logger.notice("\(line.text, privacy: .public)")         // notice: the system keeps it, where info may stay in memory
        AppLog.file.append(Self.stamped(name, line.text))
    }

    func error(_ line: LogLine) {
        logger.error("\(line.text, privacy: .public)")
        AppLog.file.append(Self.stamped(name, "FAILED " + line.text))
    }

    static func stamped(_ category: String, _ text: String, at date: Date = .now) -> String {
        let time = date.formatted(Date.ISO8601FormatStyle(includingFractionalSeconds: true, timeZone: .current))
        return "\(time) [\(category)] \(text)"
    }
}

/// A line to log. Its words are written in the code; a value goes in only through one of the labels below, so a string from a server, a sensor
/// or the user can't get in by mistake.
struct LogLine: ExpressibleByStringInterpolation, Sendable {
    let text: String

    init(stringLiteral value: String) { text = value }
    init(stringInterpolation: Parts) { text = stringInterpolation.text }

    struct Parts: StringInterpolationProtocol {
        fileprivate var text = ""

        init(literalCapacity: Int, interpolationCount: Int) {}

        mutating func appendLiteral(_ literal: String) { text += literal }

        /// How many of something. Not a health figure.
        mutating func appendInterpolation(count: Int) { text += String(count) }

        /// A length of time, to the second.
        mutating func appendInterpolation(seconds: TimeInterval) {
            text += seconds.isFinite && abs(seconds) < 1e9 ? "\(Int(seconds.rounded())) s" : "? s"
        }

        /// The first part of a recording's or a sensor's id: enough to follow it through the log, and to find a recording's on the server.
        mutating func appendInterpolation(id: UUID?) { text += id.map { String($0.uuidString.prefix(8)) } ?? "(no id)" }

        /// One of an enum's own words: a sport, a kind of sensor.
        mutating func appendInterpolation<Word: RawRepresentable & CaseIterable>(word: Word) where Word.RawValue == String { text += word.rawValue }

        /// Another line, for a phrase used in several.
        mutating func appendInterpolation(_ line: LogLine) { text += line.text }

        /// Words written in the code, for a choice between two.
        mutating func appendInterpolation(fixed: StaticString) { text += fixed.description }

        /// Why something failed: `LogReason`.
        mutating func appendInterpolation(why error: any Error) { text += LogReason.of(error) }
    }
}

/// An error as the log gives it: its kind and code, never its message. A system message can name the server ("pretending to be bike.example.com"),
/// and the server's own can quote what it was sent.
enum LogReason {
    static func of(_ error: any Error) -> String {
        guard let error = error as? AppError else { return code(error) }
        switch error {
        case .networkError(let underlying): return "no answer from the server: \(code(underlying))"
        case .validationError(let message): return own[message] ?? "the app wouldn't take it"
        case .notPaired: return "not paired"
        case .unauthorised: return "the server refused the token (HTTP 401)"
        case .serverError(let status, _): return "the server answered HTTP \(status)"
        case .unexpectedResponse: return "the reply wasn't Headwind's"
        case .storage(let underlying): return "couldn't write on this device: \(code(underlying))"
        case .health(let underlying): return "Apple Health: \(code(underlying))"
        }
    }

    /// The app's own refusals worth telling apart.
    private static let own: [String: String] = {
        let known: [(AppError, String)] = [(.rideTooShort, "too little GPS"), (.sessionTooShort, "under a minute"), (.serverTooOld, "the server is too old"),
                                           (.notAPairingLink, "not a pairing link"), (.missingServer, "no address"), (.insecureServer, "not https"),
                                           (.badToken, "not a token")]
        return Dictionary(known.map { ($0.0.localizedDescription, $0.1) }, uniquingKeysWith: { first, _ in first })
    }()

    /// "NSURLErrorDomain -1009 (offline)", with the errors under it.
    static func code(_ error: any Error, depth: Int = 0) -> String {
        if error is AppError { return of(error) }
        let e = error as NSError
        var text = "\(e.domain) \(e.code)"
        if e.domain == NSURLErrorDomain, let words = network[e.code] { text += " (\(words))" }
        if depth < 2, let under = e.userInfo[NSUnderlyingErrorKey] as? NSError { text += " < " + code(under, depth: depth + 1) }
        return text
    }

    private static let network: [Int: String] = [
        NSURLErrorNotConnectedToInternet: "offline", NSURLErrorTimedOut: "timed out", NSURLErrorCannotFindHost: "address not found",
        NSURLErrorDNSLookupFailed: "address not found", NSURLErrorCannotConnectToHost: "couldn't connect",
        NSURLErrorNetworkConnectionLost: "connection lost", NSURLErrorCancelled: "cancelled", NSURLErrorDataNotAllowed: "no mobile data allowed",
        NSURLErrorSecureConnectionFailed: "TLS failed", NSURLErrorServerCertificateUntrusted: "certificate not trusted",
        NSURLErrorServerCertificateHasBadDate: "certificate out of date", NSURLErrorBackgroundSessionWasDisconnected: "background session lost",
    ]
}

/// The log on the device: one line after another, kept across launches. Capped: at `limit` bytes the file becomes the previous one, in place of
/// the one before it, so there are never more than two of them.
final class LogFile: Sendable {
    private let folder: URL
    private let limit: Int
    private let lock = NSLock()

    static let standardLimit = 512 * 1024

    static var standardFolder: URL {
        let dir = (try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))
            ?? FileManager.default.temporaryDirectory
        return dir.appending(path: "Logs", directoryHint: .isDirectory)
    }

    init(folder: URL, limit: Int = standardLimit) {
        self.folder = folder
        self.limit = limit
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        var made = folder
        try? made.setResourceValues(values)
    }

    private var current: URL { folder.appending(path: "headwind.log") }
    private var previous: URL { folder.appending(path: "headwind.1.log") }

    /// Written before this returns, so the last line before a crash is there. A log that can't be written is no reason to stop anything.
    func append(_ line: String) {
        let data = Data((line + "\n").utf8)
        lock.withLock {
            guard let handle = try? FileHandle(forWritingTo: current) else {
                try? data.write(to: current)
                return
            }
            defer { try? handle.close() }
            let size = (try? handle.seekToEnd()) ?? 0
            if size > 0, size + UInt64(data.count) > UInt64(limit) {
                try? FileManager.default.removeItem(at: previous)
                if (try? FileManager.default.moveItem(at: current, to: previous)) != nil {
                    try? data.write(to: current)
                    return
                }
                try? handle.truncate(atOffset: 0)               // couldn't be moved: the cap still holds
            }
            try? handle.write(contentsOf: data)
        }
    }

    /// Everything kept, oldest first.
    var text: String {
        lock.withLock {
            [previous, current].compactMap { try? Data(contentsOf: $0) }.map { String(decoding: $0, as: UTF8.self) }.joined()
        }
    }
}

/// The log as a text file to share: this device's, and on the iPhone the Watch's last sent one after it.
enum LogExport {
    /// "iOS 27.2 (24B8117), iPhone18,1".
    static var system: String {
        #if os(watchOS)
        let name = "watchOS"
        #else
        let name = "iOS"
        #endif
        let version = ProcessInfo.processInfo.operatingSystemVersionString
            .replacingOccurrences(of: "Version ", with: "").replacingOccurrences(of: "Build ", with: "")
        var info = utsname()
        uname(&info)
        let model = withUnsafeBytes(of: &info.machine) { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) }
        return "\(name) \(version), \(model)"
    }

    static func text(device: String, log: LogFile = AppLog.file, now: Date = .now) -> String {
        """
        == \(device) ==
        App \(AppVersion.display), \(system)
        Written \(now.formatted(Date.ISO8601FormatStyle(timeZone: .current)))

        \(log.text)
        """
    }

    /// The Watch's log as it last arrived, whole: it has a header of its own.
    static var watchLog: URL { LogFile.standardFolder.appending(path: "watch.log") }

    /// Keep a log file the Watch sent, in place of the last. Before returning, as the system deletes a received file then.
    static func keepWatchLog(_ file: URL, as kept: URL = watchLog) throws {
        try Data(contentsOf: file).write(to: kept, options: .atomic)
    }

    static func watchLogDate(_ kept: URL = watchLog) -> Date? {
        (try? FileManager.default.attributesOfItem(atPath: kept.path(percentEncoded: false)))?[.modificationDate] as? Date
    }

    /// The iPhone's file for the share sheet.
    static func write(log: LogFile = AppLog.file, watchLog: URL = watchLog, now: Date = .now) throws(AppError) -> URL {
        var text = text(device: "iPhone", log: log, now: now)
        if let watch = try? Data(contentsOf: watchLog) { text += "\n" + String(decoding: watch, as: UTF8.self) }
        let day = now.formatted(Date.ISO8601FormatStyle(timeZone: .current).year().month().day())
        let file = FileManager.default.temporaryDirectory.appending(path: "Headwind log \(day).txt")
        do {
            try Data(text.utf8).write(to: file, options: .atomic)
        } catch {
            throw .storage(underlying: error)
        }
        return file
    }
}

/// Says when something that should keep arriving (GPS fixes, a strap's readings) starts again after a silence.
struct QuietSpell {
    private var last: Date?

    /// The silence that ended with this arrival, if it was longer than `limit`.
    mutating func heard(at now: Date = .now, limit: TimeInterval) -> TimeInterval? {
        defer { last = now }
        guard let last else { return nil }
        let quiet = now.timeIntervalSince(last)
        return quiet > limit ? quiet : nil
    }

    /// How long since the last one; nil if none ever came.
    func quiet(at now: Date = .now) -> TimeInterval? { last.map { now.timeIntervalSince($0) } }
}

/// The live readings, sent every few seconds: only the first that gets through, the first that fails, when they get through again and the last
/// are logged.
@MainActor
final class LivePostLog {
    static let shared = LivePostLog()
    private var recording: String?
    private var through = false
    private var failed = 0

    func note(_ update: LiveUpdate, error: AppError?) {
        if recording != update.recording {
            recording = update.recording
            through = false
            failed = 0
        }
        let id = update.recording.flatMap(UUID.init(uuidString:))
        let last = update.state == "idle"
        if let error {
            failed += 1
            if last {
                AppLog.live.error("The last reading of \(id: id), which ends its link: \(why: error)")
            } else if failed == 1 {
                AppLog.live.error("Reading of \(id: id) not taken: \(why: error)")
            }
            return
        }
        if failed > 0 {
            AppLog.live.info("Readings of \(id: id) get through again after \(count: failed) failed")
        } else if !through {
            AppLog.live.info("The server takes the readings of \(id: id)")
        }
        if last { AppLog.live.info("Last reading of \(id: id) sent, which ends its link") }
        through = true
        failed = 0
    }
}
