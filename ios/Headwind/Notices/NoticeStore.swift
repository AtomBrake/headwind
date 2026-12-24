import Foundation
import Observation

/// GET /api/v1/notices (api 16; services/notices.for_phone): what's waiting for the athlete, most urgent first, and the last 90 days' news.
/// The words, the order, what's switched off and what's put away are all the server's, so the app says what the web's bar says.
struct NoticeList: Decodable, Sendable, Equatable {
    /// How many aren't put away: the Today tab's badge.
    var count: Int
    var notices: [Notice]
    var news: [NewsItem]

    var waiting: [Notice] { notices.filter { !$0.hidden } }
    var putAway: [Notice] { notices.filter(\.hidden) }
    var unseen: Int { news.count { !$0.seen } }
    /// A newer Headwind, which the Settings tab says too.
    var update: Notice? { notices.first { $0.key == "update" } }
}

struct Notice: Decodable, Sendable, Equatable, Identifiable {
    struct Action: Decodable, Sendable, Equatable {
        /// A path on the server, or a whole address when external.
        var url: String?
        var label: String
        var external: Bool
    }
    /// Not now, or Dismiss on the news. mark goes back as it came: it says what this list showed, so anything newer isn't put away with it.
    struct Away: Decodable, Sendable, Equatable {
        var label: String
        var mark: String
    }

    var key: String
    var level: String
    var text: String
    var hint: String
    var count: Int
    var hidden: Bool
    var action: Action
    var away: Away

    var id: String { key }

    var systemImage: String {
        switch level {
        case "broken": "exclamationmark.triangle.fill"
        case "person": "person.fill"
        case "news": "newspaper.fill"
        case "todo": "checklist"
        default: "info.circle.fill"
        }
    }
}

struct NewsItem: Decodable, Sendable, Equatable, Identifiable {
    var id: Int
    var kind: String
    var title: String
    var body: String
    /// When it happened: "2026-12-20 08:00:00", UTC.
    var at: String
    var seen: Bool
}

/// Where a row goes. The app's own screen when it has one for it, else the web page.
enum NoticeDestination: Equatable {
    /// The News list (several unseen).
    case news
    /// One piece of news, marked seen as it's opened.
    case item(NewsItem)
    /// The Goals card on Today.
    case goals
    /// The To check list, of one kind of check.
    case toCheck(kind: String)
    case web(URL)

    static func of(_ notice: Notice, in list: NoticeList, server: URL) -> NoticeDestination? {
        if notice.key.hasPrefix("check:") { return .toCheck(kind: String(notice.key.dropFirst("check:".count))) }
        if notice.key == "news" {
            if notice.count == 1, let item = list.news.first(where: { !$0.seen }) { return .item(item) }
            return .news
        }
        return notice.action.url.flatMap { page($0, external: notice.action.external, server: server) }.map(NoticeDestination.web)
    }

    /// Where an opened piece of news goes: a goal to Today's Goals card, when it's showing one. A challenge's or a race's standings are only
    /// on the web.
    static func of(newsPage path: String, showsGoals: Bool, server: URL) -> NoticeDestination? {
        if path == "/goals", showsGoals { return .goals }
        return page(path, external: false, server: server).map(NoticeDestination.web)
    }

    static func page(_ url: String, external: Bool, server: URL) -> URL? {
        if external { return URL(string: url).flatMap { ["https", "http"].contains($0.scheme?.lowercased()) ? $0 : nil } }
        guard url.hasPrefix("/") else { return nil }
        var base = server.absoluteString
        while base.hasSuffix("/") { base.removeLast() }
        return URL(string: base + url)
    }
}

/// The notices as the server last gave them, for the Today tab's badge and card, the Notices screen and Settings.
@MainActor
@Observable
final class NoticeStore {
    /// nil until the server has answered, and for one from before api 16 (it answers 404): nothing about notices shows.
    private(set) var list: NoticeList?
    /// Goes up when the list is replaced by an answer, so a slower load that began before it doesn't put the old list back.
    private var answered = 0

    var count: Int { list?.count ?? 0 }

    func load(using session: Session) async {
        let (began, pairing) = (answered, session.pairing)
        do throws(AppError) {
            let fresh = try await session.load("notices", as: NoticeList.self)
            if answered == began, session.pairing == pairing { list = fresh }
        } catch {
            // Offline: what was last known stays.
            if error.isNotFound, session.pairing == pairing { list = nil }
        }
    }

    /// Not now or Dismiss. The reply is the list as it is after.
    func putAway(_ key: String, mark: String, using session: Session) async throws(AppError) {
        let fresh = try await session.call { client async throws(AppError) in
            try await client.post("notices/away", json: ["key": key, "mark": mark], as: NoticeList.self)
        }
        answered += 1
        list = fresh
    }

    /// Everything seen, up to the newest item in the list.
    func dismissNews(using session: Session) async throws(AppError) {
        guard let newest = list?.news.first else { return }
        try await putAway("news", mark: String(newest.id), using: session)
    }

    /// Marks an item seen and gives the path of the page it's about.
    func open(_ item: NewsItem, using session: Session) async throws(AppError) -> String {
        let page = try await session.call { client async throws(AppError) in
            try await client.post("news/\(item.id)/open", json: [String: String](), as: NewsPage.self)
        }
        await load(using: session)
        return page.url
    }

    /// Paired with another server, or with none: the old one's notices go.
    func forget() {
        answered += 1
        list = nil
    }
}

private struct NewsPage: Decodable, Sendable {
    let url: String
}
