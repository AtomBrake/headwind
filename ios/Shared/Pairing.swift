import Foundation

/// One paired server: its base address and the per-device token minted under Settings → Phones on the server (see services/device_auth.py).
struct Pairing: Codable, Hashable, Sendable {
    var server: URL
    var token: String
}

/// What a pairing link holds: a server, with a one-time code that its owner must allow (Session.pair), or the token itself for an older app.
struct PairOffer: Hashable, Sendable {
    enum Key: Hashable, Sendable { case code(String), token(String) }

    var server: URL
    var key: Key
}

/// The server's reply to a code (POST /api/pair): `state` is waiting, with the number that the Phones page shows too, or allowed, with the token.
struct PairReply: Decodable, Sendable {
    var state: String
    var number: String?
    var token: String?
}

/// Parses and validates `headwind://pair?u=<server>&c=<code>`, the link routes/phones.py puts in the QR code, and the one with `t=<token>` in
/// place of the code.
enum PairLink {
    static let tokenPrefix = "hw_"
    static let codePrefix = "hwp_"

    /// Plain http is only tolerated for a server on this machine, in debug builds, so the simulator can talk to a dev server.
    #if DEBUG
    static let allowsLocalHTTP = true
    #else
    static let allowsLocalHTTP = false
    #endif

    static func offer(_ text: String) throws(AppError) -> PairOffer {
        guard let comps = URLComponents(string: text.trimmingCharacters(in: .whitespacesAndNewlines)),
              comps.scheme?.lowercased() == "headwind", comps.host?.lowercased() == "pair" else {
            throw .notAPairingLink
        }
        let items = comps.queryItems ?? []
        let server = items.first { $0.name == "u" }?.value ?? ""
        if let code = items.first(where: { $0.name == "c" })?.value?.trimmingCharacters(in: .whitespacesAndNewlines) {
            let url = try address(server)
            guard code.hasPrefix(codePrefix), code.count > codePrefix.count + 16 else { throw .notAPairingLink }
            return PairOffer(server: url, key: .code(code))
        }
        let pairing = try make(server: server, token: items.first { $0.name == "t" }?.value ?? "")
        return PairOffer(server: pairing.server, key: .token(pairing.token))
    }

    static func make(server: String, token: String) throws(AppError) -> Pairing {
        let url = try address(server)
        let t = token.trimmingCharacters(in: .whitespacesAndNewlines)
        guard t.hasPrefix(tokenPrefix), t.count > tokenPrefix.count + 16 else {
            throw .badToken
        }
        return Pairing(server: url, token: t)
    }

    private static func address(_ server: String) throws(AppError) -> URL {
        var address = server.trimmingCharacters(in: .whitespacesAndNewlines)
        while address.hasSuffix("/") { address.removeLast() }
        guard let url = URL(string: address), let scheme = url.scheme?.lowercased(),
              let host = url.host(), !host.isEmpty else {
            throw .missingServer
        }
        let isLocal = ["localhost", "127.0.0.1", "::1"].contains(host.lowercased())
        guard scheme == "https" || (scheme == "http" && isLocal && allowsLocalHTTP) else {
            throw .insecureServer
        }
        return url
    }
}

extension URL {
    /// Whether two server addresses are the same server (PairLink.make has already dropped any trailing slash). The case of the scheme and host
    /// makes no difference; the case of a path does, because a proxy can have two servers there. A server reached by two addresses counts as two.
    func isSameServer(as other: URL) -> Bool { serverAddress == other.serverAddress }

    private var serverAddress: String {
        guard var parts = URLComponents(url: self, resolvingAgainstBaseURL: true) else { return absoluteString }
        parts.scheme = parts.scheme?.lowercased()
        parts.encodedHost = parts.encodedHost?.lowercased()
        return parts.string ?? absoluteString
    }
}
