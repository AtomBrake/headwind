import Foundation

/// A friend's share code: `hwfc_…`, or `headwind://friend?c=hwfc_…` as the QR code of an older Headwind holds it (services/feed_tokens.py).
/// The app only recognises it; the server reads the address and token out of it.
enum FriendLink {
    static let codePrefix = "hwfc_"

    /// The code as typed, pasted or scanned, if it looks like one.
    static func code(in text: String) -> String? {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if text.hasPrefix(codePrefix), text.count > codePrefix.count + 16 {
            return text
        }
        guard let comps = URLComponents(string: text), comps.scheme?.lowercased() == "headwind", comps.host?.lowercased() == "friend",
              let code = comps.queryItems?.first(where: { $0.name == "c" })?.value, code.hasPrefix(codePrefix) else {
            return nil
        }
        return code
    }
}

/// Body of POST /api/v1/friends/tokens: what one friend may read, and the address their Headwind should use.
struct FriendTokenRequest: Encodable, Sendable {
    var name: String
    var rides: Bool
    var segments: Bool
    var foods: Bool
    /// Whether their Friends page says you're out now, with your live link (an older server ignores it).
    var out_now: Bool
    /// Whether they get the photos on the activities they can see, but never one inside a privacy zone (the server decides).
    var photos: Bool
    /// "YYYY-MM-DD", or nil for no limit.
    var since: String?
    var until: String?
    var server_url: String
}

/// Body of POST /api/v1/friends/tokens/<id>/code (api 23): a new code for the same friend.
struct FriendCodeRequest: Encodable, Sendable {
    var server_url: String
}

/// A new code for a friend, shown once: only its hash stays on the server. It works once, for `expiresIn` seconds (services/friend_codes.py).
struct FriendShare: Decodable, Sendable {
    let id: Int
    let url: String
    let code: String
    let link: String
    /// nil from a server from before one-time codes, whose codes work until they're revoked.
    let expiresIn: Double?
}

/// A code on the screen, and when it runs out by this phone's clock.
struct MadeCode: Sendable {
    let name: String
    let share: FriendShare
    let ends: Date?

    /// `asked`: when the request went, so the code is never shown for longer than it works.
    init(name: String, share: FriendShare, asked: Date) {
        self.name = name
        self.share = share
        ends = share.expiresIn.map { asked.addingTimeInterval($0) }
    }

    func hasRunOut(at now: Date = .now) -> Bool { ends.map { now >= $0 } ?? false }

    /// "15 min left", then "40 s left" in the last minute, as the web says it; nil for a code that doesn't run out.
    func left(at now: Date = .now) -> String? {
        guard let ends else { return nil }
        let secs = Int(max(0, ends.timeIntervalSince(now)).rounded(.up))
        return secs >= 60 ? "\((secs + 59) / 60) min left" : "\(secs) s left"
    }
}

/// Who a friend's code connects to (POST /api/v1/friends/probe).
struct FriendProbe: Decodable, Sendable {
    struct Rider: Decodable, Sendable, Hashable {
        let name: String
        let isDefault: Bool
    }
    let url: String
    let riders: [Rider]
}

struct FriendAddRequest: Encodable, Sendable {
    var code: String
    var rider: String
    var name: String
}
