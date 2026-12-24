import SwiftUI

extension Notice {
    /// The web bar's colours: red for something that stopped, amber for what waits, the accent for news and the rest.
    var tint: Color {
        switch level {
        case "broken": .red
        case "person", "todo": .orange
        default: .accentColor
        }
    }
}

/// Opening a row, for the two lists: the app's screen, or the web page in the browser.
private struct NoticeOpener {
    let store: NoticeStore
    let session: Session
    let openURL: OpenURLAction
    /// nil when Today shows no goals.
    let showGoals: (() -> Void)?

    @MainActor
    func open(_ item: NewsItem) async throws(AppError) {
        let path = try await store.open(item, using: session)
        guard let server = session.pairing?.server else { return }
        switch NoticeDestination.of(newsPage: path, showsGoals: showGoals != nil, server: server) {
        case .goals: showGoals?()
        case .web(let url): openURL(url)
        default: break
        }
    }
}

/// The most urgent notice and how many more there are, at the top of Today: the web bar's line. Tapping it opens them all.
struct NoticesCard: View {
    var list: NoticeList
    var open: () -> Void

    var body: some View {
        if let first = list.waiting.first {
            Button(action: open) {
                Card {
                    HStack(spacing: 12) {
                        Image(systemName: first.systemImage)
                            .foregroundStyle(first.tint)
                            .accessibilityHidden(true)
                        Text(first.text)
                            .font(.subheadline)
                            .lineLimit(2)
                            .multilineTextAlignment(.leading)
                        Spacer(minLength: 0)
                        if list.count > 1 {
                            Text("+\(list.count - 1) more")
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(.secondary)
                                .fixedSize()
                        }
                        Image(systemName: "chevron.right")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(.tertiary)
                            .accessibilityHidden(true)
                    }
                }
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("notices-card")
        }
    }
}

/// Everything waiting for the athlete, as the web dashboard lists it, with what was put away below and the way to the news.
struct NoticesView: View {
    @Environment(Session.self) private var session
    @Environment(NoticeStore.self) private var store
    @Environment(\.openURL) private var openURL
    /// Back to Today, at its Goals card; nil when it has none.
    var showGoals: (() -> Void)?
    @State private var showNews = false
    @State private var toCheck: String?
    @State private var error: AppError?

    var body: some View {
        List {
            if let list = store.list {
                Section {
                    ForEach(list.waiting) { row($0, in: list) }
                }
                if !list.putAway.isEmpty {
                    Section {
                        ForEach(list.putAway) { row($0, in: list) }
                    } header: {
                        Text("Put away")
                    } footer: {
                        Text("Each comes back when there's more waiting than when you put it away, or after a day if something has stopped working.")
                    }
                }
                if !list.news.isEmpty {
                    Section {
                        Button { showNews = true } label: {
                            HStack {
                                Label("All news", systemImage: "newspaper")
                                Spacer()
                                if list.unseen > 0 { Text("\(list.unseen) new").foregroundStyle(.secondary) }
                                Image(systemName: "chevron.right").font(.caption.weight(.semibold)).foregroundStyle(.tertiary)
                                    .accessibilityHidden(true)
                            }
                            .contentShape(.rect)
                        }
                        .buttonStyle(.plain)
                        .accessibilityIdentifier("all-news")
                    }
                }
            }
        }
        .overlay {
            if store.list?.notices.isEmpty ?? true, store.list?.news.isEmpty ?? true {
                ContentUnavailableView("Nothing waiting", systemImage: "checkmark.circle",
                                       description: Text("What needs you, and what has happened, is listed here."))
            }
        }
        .navigationTitle("Notices")
        .navigationBarTitleDisplayMode(.inline)
        .navigationDestination(isPresented: $showNews) { NewsView(showGoals: showGoals) }
        .navigationDestination(item: $toCheck) { ToCheckView(kind: $0) }
        .refreshable { await store.load(using: session) }
        .task { await store.load(using: session) }
        .noticeError($error)
    }

    private func row(_ notice: Notice, in list: NoticeList) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                Image(systemName: notice.systemImage)
                    .foregroundStyle(notice.hidden ? Color.secondary : notice.tint)
                    .frame(width: 22)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 4) {
                    Text(notice.text)
                    if !notice.hint.isEmpty {
                        Text(notice.hint).font(.footnote).foregroundStyle(.secondary)
                    }
                }
                Spacer(minLength: 0)
            }
            .contentShape(.rect)
            .onTapGesture { open(notice, in: list) }
            HStack(spacing: 16) {
                if notice.action.url != nil {
                    Button(notice.action.label) { open(notice, in: list) }
                        .buttonStyle(.bordered)
                        .accessibilityIdentifier("notice-open-\(notice.key)")
                }
                if !notice.hidden {
                    Button(notice.away.label) {
                        attempt { () async throws(AppError) in try await store.putAway(notice.key, mark: notice.away.mark, using: session) }
                    }
                    .buttonStyle(.borderless)
                    .accessibilityIdentifier("notice-away-\(notice.key)")
                }
            }
            .font(.subheadline)
            .padding(.leading, 34)
        }
        .padding(.vertical, 4)
    }

    private func open(_ notice: Notice, in list: NoticeList) {
        guard let server = session.pairing?.server else { return }
        switch NoticeDestination.of(notice, in: list, server: server) {
        case .news: showNews = true
        case .item(let item):
            let opener = NoticeOpener(store: store, session: session, openURL: openURL, showGoals: showGoals)
            attempt { () async throws(AppError) in try await opener.open(item) }
        case .toCheck(let kind): toCheck = kind
        case .web(let url): openURL(url)
        case .goals, nil: break
        }
    }

    private func attempt(_ work: @escaping () async throws(AppError) -> Void) {
        Task {
            do throws(AppError) { try await work() } catch { self.error = error }
        }
    }
}

/// The last 90 days' news, newest first, as the web's News page. Looking at it marks nothing seen: opening an item does, or Dismiss.
struct NewsView: View {
    @Environment(Session.self) private var session
    @Environment(NoticeStore.self) private var store
    @Environment(\.openURL) private var openURL
    var showGoals: (() -> Void)?
    @State private var error: AppError?

    var body: some View {
        List(store.list?.news ?? []) { item in
            Button {
                let opener = NoticeOpener(store: store, session: session, openURL: openURL, showGoals: showGoals)
                Task { do throws(AppError) { try await opener.open(item) } catch { self.error = error } }
            } label: {
                VStack(alignment: .leading, spacing: 4) {
                    HStack(alignment: .firstTextBaseline) {
                        Text(item.title).fontWeight(item.seen ? .regular : .semibold)
                        Spacer(minLength: 8)
                        if !item.seen {
                            Text("New").font(.caption2.weight(.semibold)).foregroundStyle(.white)
                                .padding(.horizontal, 7).padding(.vertical, 2)
                                .background(Color.accentColor, in: .capsule)
                        }
                    }
                    Text(item.body).font(.subheadline).foregroundStyle(.secondary)
                    Text(ActivityDates.synced(item.at)).font(.caption).foregroundStyle(.secondary)
                }
                .contentShape(.rect)
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("news-\(item.id)")
        }
        .navigationTitle("News")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if (store.list?.unseen ?? 0) > 0 {
                Button("Dismiss") {
                    Task { do throws(AppError) { try await store.dismissNews(using: session) } catch { self.error = error } }
                }
                .accessibilityHint("Marks all of it as seen")
            }
        }
        .refreshable { await store.load(using: session) }
        .noticeError($error)
    }
}

/// Settings' line for a newer Headwind: the update notice, with its link and Not now.
struct UpdateRow: View {
    @Environment(Session.self) private var session
    @Environment(NoticeStore.self) private var store
    var notice: Notice
    @State private var error: AppError?

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label(notice.text, systemImage: "arrow.down.circle")
            Text(notice.hint).font(.footnote).foregroundStyle(.secondary)
            HStack(spacing: 16) {
                if let server = session.pairing?.server, let path = notice.action.url,
                   let url = NoticeDestination.page(path, external: notice.action.external, server: server) {
                    Link(notice.action.label, destination: url).buttonStyle(.bordered)
                }
                Button(notice.away.label) {
                    Task {
                        do throws(AppError) { try await store.putAway(notice.key, mark: notice.away.mark, using: session) } catch { self.error = error }
                    }
                }
                .buttonStyle(.borderless)
            }
            .font(.subheadline)
        }
        .noticeError($error)
        .accessibilityIdentifier("settings-update")
    }
}

private extension View {
    func noticeError(_ error: Binding<AppError?>) -> some View {
        alert("That didn't work", isPresented: Binding(get: { error.wrappedValue != nil }, set: { if !$0 { error.wrappedValue = nil } }),
              presenting: error.wrappedValue) { _ in
            Button("OK", role: .cancel) {}
        } message: { e in
            Text(e.localizedDescription)
        }
    }
}
