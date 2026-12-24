import SwiftUI

/// Your activities with something to check, newest first (GET /api/v1/findings, api 16): the web's To check, of every kind or of one. Each row
/// says what was found and opens the activity, whose page asks (FindingCard). For a NavigationStack: ToCheckSheet has its own.
struct ToCheckView: View {
    /// One kind of check ("climb", "uplift", "looks_wrong", "sport", "merged_gear"); nil for them all, with a line for each to open it alone.
    var kind: String?
    @Environment(Session.self) private var session
    @State private var items: [ToCheckPage.Item] = []
    @State private var counts: [ToCheckPage.Count] = []
    @State private var total = 0
    @State private var loaded = false
    @State private var loading = false
    @State private var error: AppError?

    private static let pageSize = 30

    var body: some View {
        List {
            if kind == nil, counts.count > 1 {
                Section {
                    ForEach(counts) { c in
                        NavigationLink { ToCheckView(kind: c.kind) } label: { Text(c.text).font(.subheadline) }
                            .accessibilityIdentifier("to-check-kind-\(c.kind)")
                    }
                }
            }
            Section {
                ForEach(items) { item in
                    // Deleted there, it's gone from here when this shows again
                    NavigationLink { Opened(item: item.activity) } label: { ToCheckItemRow(item: item, units: session.units) }
                        .accessibilityIdentifier("to-check-row")
                        .onAppear {
                            if item.id == items.last?.id, items.count < total { Task { await load(more: true) } }
                        }
                }
                if loading, !items.isEmpty { ProgressView().frame(maxWidth: .infinity) }
            } header: {
                if let kind, let c = counts.first(where: { $0.kind == kind }) { Text(c.text).textCase(nil) }
            }
        }
        .overlay {
            if items.isEmpty {
                if let error {
                    ContentUnavailableView {
                        Label("Couldn't load what's to check", systemImage: "wifi.exclamationmark")
                    } description: {
                        Text(error.localizedDescription)
                    } actions: {
                        Button("Try again") { Task { await load() } }
                    }
                } else if loaded {
                    ContentUnavailableView("Nothing to check", systemImage: "checkmark.circle", description: Text("Every question has been answered."))
                } else {
                    ProgressView()
                }
            }
        }
        .navigationTitle("To check")
        .navigationBarTitleDisplayMode(.inline)
        .refreshable { await load() }
        .task { await load() }                              // and again when an activity opened from here is left: it may be answered now
    }

    private func load(more: Bool = false) async {
        guard !loading else { return }
        loading = true
        defer { loading = false }
        // As many as are shown when loading again, so the list stays where it is (100 is the server's most)
        let limit = more ? Self.pageSize : min(100, max(Self.pageSize, items.count))
        var q = [URLQueryItem(name: "offset", value: String(more ? items.count : 0)), URLQueryItem(name: "limit", value: String(limit))]
        if let kind { q.append(URLQueryItem(name: "kind", value: kind)) }
        do throws(AppError) {
            let page = try await session.load("findings", query: q, as: ToCheckPage.self)
            items = more ? items + page.items.filter { new in !items.contains { $0.id == new.id } } : page.items
            counts = page.counts
            total = page.total
            loaded = true
            error = nil
        } catch {
            self.error = error
        }
    }

    /// How many activities wait, for the Activities list's row; 0 when it can't be told (an older server has no such list).
    static func count(using session: Session) async -> Int {
        (try? await session.load("findings", query: [URLQueryItem(name: "limit", value: "0")], as: ToCheckPage.self))?.total ?? 0
    }

    /// An activity pushed from the list, which goes back to it when it's deleted.
    private struct Opened: View {
        var item: ActivityItem
        @Environment(\.dismiss) private var dismiss

        var body: some View { ActivityDetailView(item: item) { _ in dismiss() } }
    }
}

/// ToCheckView on its own, from the Activities list.
struct ToCheckSheet: View {
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            ToCheckView()
                .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Done") { dismiss() } } }
        }
    }
}

/// The Activities list's way in.
struct ToCheckRow: View {
    var count: Int
    var open: () -> Void

    var body: some View {
        Button(action: open) {
            HStack(spacing: 12) {
                Image(systemName: "questionmark.circle").font(.title3).foregroundStyle(.orange).frame(width: 30)
                Text("\(count.formatted()) \(count == 1 ? "activity" : "activities") to check").font(.subheadline.weight(.medium))
                Spacer(minLength: 0)
                Image(systemName: "chevron.right").font(.caption.weight(.semibold)).foregroundStyle(.tertiary)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("to-check")
    }
}

private struct ToCheckItemRow: View {
    var item: ToCheckPage.Item
    var units: Units

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: ActivitySport.systemImage(item.sport))
                .font(.title3)
                .foregroundStyle(Color.accentColor)
                .frame(width: 30)
                .accessibilityLabel(item.label ?? item.sport ?? "Activity")
            VStack(alignment: .leading, spacing: 3) {
                HStack(alignment: .firstTextBaseline) {
                    Text(item.activity.title).font(.headline).lineLimit(1)
                    Spacer(minLength: 8)
                    Text(ActivityDates.short(item.date)).font(.caption).foregroundStyle(.secondary)
                }
                ForEach(item.findings, id: \.kind) { f in
                    Text(f.title).font(.subheadline)
                    if let says = f.says { Text(says).font(.caption).foregroundStyle(.secondary) }
                }
            }
        }
        .padding(.vertical, 2)
    }
}
