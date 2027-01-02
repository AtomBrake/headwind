import Foundation

/// One paired server: its base address and the per-device token minted under Settings → Phones on the server (see services/device_auth.py).
struct Pairing: Codable, Hashable, Sendable {
    var server: URL
    var token: String
}

/// Parses and validates `headwind://pair?u=<server>&t=<token>`, the link routes/phones.py puts in the QR code.
enum PairLink {
    static let tokenPrefix = "hw_"

    /// Plain http is only tolerated for a server on this machine, in debug builds, so the simulator can talk to a dev server.
    #if DEBUG
    static let allowsLocalHTTP = true
    #else
    static let allowsLocalHTTP = false
    #endif

    static func parse(_ text: String) throws(AppError) -> Pairing {
        guard let comps = URLComponents(string: text.trimmingCharacters(in: .whitespacesAndNewlines)),
              comps.scheme?.lowercased() == "headwind", comps.host?.lowercased() == "pair" else {
            throw .notAPairingLink
        }
        let items = comps.queryItems ?? []
        let server = items.first { $0.name == "u" }?.value ?? ""
        let token = items.first { $0.name == "t" }?.value ?? ""
        return try make(server: server, token: token)
    }

    static func make(server: String, token: String) throws(AppError) -> Pairing {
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
        let t = token.trimmingCharacters(in: .whitespacesAndNewlines)
        guard t.hasPrefix(tokenPrefix), t.count > tokenPrefix.count + 16 else {
            throw .badToken
        }
        return Pairing(server: url, token: t)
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
