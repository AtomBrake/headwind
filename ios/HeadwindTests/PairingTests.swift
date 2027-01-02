import Foundation
import Testing
@testable import Headwind

/// Pairing with a one-time code that the owner allows (Session.pair, services/pairing.py), against a made-up server.
@MainActor
@Suite(.serialized)
struct PairingTests {
    private let server = URL(string: "https://pair.example.test")!
    private let token = "hw_TestOnlyNotARealToken0123456789abcdefghij"
    private let link = "headwind://pair?u=https%3A%2F%2Fpair.example.test&c=hwp_TestOnlyNotARealCode0123456789abcdefghij"
    private let waiting = (202, #"{"state": "waiting", "number": "0421"}"#)

    private func session(_ store: MemoryPairingStore) -> Session {
        _ = URLProtocol.registerClass(PairServer.self)
        let session = Session(store: store, defaults: UserDefaults(suiteName: "pairing-\(UUID().uuidString)")!)
        session.askEvery = .milliseconds(20)
        return session
    }

    @Test func aCodeWaitsUntilTheOwnerAllowsThePhone() async throws {
        let store = MemoryPairingStore(), session = session(store)
        PairServer.answer([waiting, (503, "busy"), (200, #"{"state": "allowed", "token": "\#(token)"}"#)])
        try await session.pair(link: link)
        #expect(store.load() == Pairing(server: server, token: token) && session.pairingNumber == nil)
        let asked = PairServer.asked
        #expect(asked.count == 3 && Set(asked.map(\.claim)).count == 1, "the same claim with each try")
        #expect(asked[0].code == "hwp_TestOnlyNotARealCode0123456789abcdefghij" && asked[0].claim.count == 43 && !asked[0].name.isEmpty)
        #expect(asked.allSatisfy { $0.authorization == nil })
    }

    @Test func aPhoneThatIsNotAllowedSaysWhyAndKeepsItsPairing() async throws {
        let old = Pairing(server: URL(string: "https://bike.example.com")!, token: token)
        let session = session(MemoryPairingStore(old))
        PairServer.answer([waiting, (403, #"{"error": "Your Headwind did not allow this phone.", "denied": true}"#)])
        await #expect { try await session.pair(link: link) } throws: { $0.localizedDescription == "Your Headwind did not allow this phone." }
        #expect(session.pairing == old && session.pairingNumber == nil)
    }

    @Test func theUserCanStopWaiting() async throws {
        let store = MemoryPairingStore(), session = session(store)
        PairServer.answer([waiting])
        let pairing = Task { () -> String? in
            do { try await session.pair(link: link); return nil } catch { return error.localizedDescription }
        }
        for _ in 0..<500 where session.pairingNumber == nil { try await Task.sleep(for: .milliseconds(10)) }
        #expect(session.pairingNumber == "0421")
        session.stopPairing()
        #expect(session.pairingNumber == nil)
        #expect(await pairing.value == AppError.pairingStopped.localizedDescription)
        #expect(store.load() == nil)
    }
}

/// Gives its answers to /api/pair in turn, the last one again and again, and answers every /ping.
private final class PairServer: URLProtocol {
    struct Asked { var code, claim, name: String; var authorization: String? }

    nonisolated(unsafe) private static var answers: [(Int, String)] = []
    nonisolated(unsafe) private static var requests: [Asked] = []
    private static let lock = NSLock()

    static func answer(_ all: [(Int, String)]) { lock.withLock { (answers, requests) = (all, []) } }
    static var asked: [Asked] { lock.withLock { requests } }

    override class func canInit(with request: URLRequest) -> Bool { request.url?.host() == "pair.example.test" }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        let url = request.url!
        let (status, body): (Int, String) = if url.path() == "/api/pair" {
            Self.next(request)
        } else {
            (200, #"{"ok": true, "api": \#(APIClient.minimumAPI)}"#)
        }
        let reply = HTTPURLResponse(url: url, statusCode: status, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!
        client?.urlProtocol(self, didReceive: reply, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    private static func next(_ request: URLRequest) -> (Int, String) {
        let sent = (try? JSONDecoder().decode([String: String].self, from: bytes(of: request))) ?? [:]
        return lock.withLock {
            requests.append(Asked(code: sent["code"] ?? "", claim: sent["claim"] ?? "", name: sent["name"] ?? "",
                                  authorization: request.value(forHTTPHeaderField: "Authorization")))
            return answers.count > 1 ? answers.removeFirst() : answers.first ?? (500, "")
        }
    }

    /// URLSession hands a protocol the body as a stream.
    private static func bytes(of request: URLRequest) -> Data {
        if let data = request.httpBody { return data }
        guard let stream = request.httpBodyStream else { return Data() }
        stream.open()
        defer { stream.close() }
        var all = Data(), part = [UInt8](repeating: 0, count: 4096)
        while case let n = stream.read(&part, maxLength: part.count), n > 0 { all.append(contentsOf: part[..<n]) }
        return all
    }
}
