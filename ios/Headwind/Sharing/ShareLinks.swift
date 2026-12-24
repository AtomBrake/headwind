import Foundation

/// What Share is for: a saved route, or the way one of your own activities went.
struct ShareTarget: Hashable, Identifiable, Sendable {
    enum Kind: String, Sendable { case route, activity }

    var kind: Kind
    var target: String

    static func route(_ id: Int) -> ShareTarget { .init(kind: .route, target: String(id)) }
    static func activity(_ id: String) -> ShareTarget { .init(kind: .activity, target: id) }

    var id: String { path }
    /// Its place in the phone API (routes/api_v1.shares); its GPX file is under it.
    var path: String { "shares/\(kind.rawValue)/\(target)" }
}

/// GET /api/v1/shares/<kind>/<id> (api 20): the links there are, and what to say before making one.
struct ShareInfo: Decodable, Sendable, Equatable {
    /// The working ones, newest first.
    var links: [SharedLink]
    /// What a new link is called to begin with: empty for an activity, whose own name often says when and with whom.
    var name: String?
    /// How long a link can be made to work for, besides until it's switched off.
    var days: [Int]?
    /// Your privacy zones leave part of it out,
    var cut: Bool?
    /// or all of it, so there's nothing to share.
    var hidden: Bool?
    /// Why no link can be made (no outside address anyone could open), and the web page to put that right on.
    var why: String?
    var settingsUrl: String?
    /// The web page with the privacy zones.
    var zonesUrl: String?
}

/// A link anyone can open until it's switched off, or its time is up.
struct SharedLink: Decodable, Sendable, Equatable, Identifiable {
    var id: Int
    var name: String
    /// nil when the server can't show it again: it can still be switched off.
    var url: URL?
    /// "2026-12-20 08:00:00", UTC, both; expires is nil for one that works until it's switched off.
    var created: String?
    var expires: String?

    var terms: String {
        "Made \(ActivityDates.synced(created)), works until \(expires.map { ActivityDates.synced($0) } ?? "you switch it off")"
    }
}

/// POST's reply.
struct SharedLinkMade: Decodable, Sendable {
    var link: SharedLink
    var links: [SharedLink]
}

/// POST's body. No days: the link works until it's switched off.
struct NewSharedLink: Encodable, Sendable {
    var name: String
    var days: Int?
}

enum ShareWords {
    static func lasts(_ days: Int?) -> String {
        switch days {
        case nil: "Until you switch it off"
        case 1: "For a day"
        case 7: "For a week"
        case let days?: "For \(days) days"
        }
    }

    /// The GPX file's name, from what the link would be called: no character a file system or another app would trip on.
    static func filename(_ name: String) -> String {
        let bad = CharacterSet(charactersIn: "/\\:*?\"<>|").union(.controlCharacters).union(.newlines)
        let words = String(name.unicodeScalars.map { bad.contains($0) ? " " : Character($0) }).split(separator: " ")
        let base = String(words.joined(separator: " ").prefix(60)).trimmingCharacters(in: CharacterSet(charactersIn: ". "))
        return (base.isEmpty ? "Shared route" : base) + ".gpx"
    }
}

extension APIClient {
    func shares(_ target: ShareTarget) async throws(AppError) -> ShareInfo {
        try await get(target.path)
    }

    func makeShare(_ target: ShareTarget, _ new: NewSharedLink) async throws(AppError) -> SharedLinkMade {
        try await post(target.path, json: new)
    }

    func switchOffShare(_ id: Int) async throws(AppError) {
        _ = try await delete("shares/\(id)", as: Ignored.self)
    }

    /// The GPX file a link would serve, privacy zones cut out and all.
    func shareFile(_ target: ShareTarget, name: String) async throws(AppError) -> Data {
        try await data(target.path + "/route.gpx", query: [URLQueryItem(name: "name", value: name)])
    }
}
