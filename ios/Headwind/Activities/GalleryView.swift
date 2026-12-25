import SwiftUI

/// Every photo and video of your activities, the newest activity first, by month, with the filters of the web's Gallery page
/// (GET /api/v1/gallery, api 30). A tile opens the photo or video large, and from there its activity. For a NavigationStack: GallerySheet has its own.
struct GalleryView: View {
    @Environment(Session.self) private var session
    @State private var items: [GalleryPage.Item] = []
    /// The last first page: its counts and what the filters offer. nil until one came.
    @State private var first: GalleryPage?
    @State private var after: String?
    /// The filters, sent as ?sport=, ?year= and ?show=, "" for none.
    @State private var sport = ""
    @State private var year = ""
    @State private var show = ""
    /// The filters that `items` came with.
    @State private var loadedFor: [String]?
    @State private var loadingMore = false
    @State private var error: AppError?
    @State private var viewing: GalleryPage.Item?
    /// The activity to push once the viewer has closed: a push from under a sheet can be lost.
    @State private var next: ActivityItem?
    @State private var opened: ActivityItem?

    private static let pageSize = 60
    /// The server's most in one page.
    private static let most = 100
    private static let top = "top"

    var body: some View {
        ScrollViewReader { reader in
            ScrollView {
                if let first, !items.isEmpty {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 100), spacing: 8, alignment: .top)], alignment: .leading, spacing: 8) {
                        Section {} header: {
                            Text(GalleryPage.counted(photos: first.photos ?? 0, videos: first.videos ?? 0))
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                                .accessibilityIdentifier("gallery-count")
                                .id(Self.top)
                        }
                        ForEach(GalleryPage.months(items)) { month in
                            Section {
                                ForEach(month.items) { item in
                                    tile(item).onAppear {
                                        if item.id == items.last?.id { Task { await loadMore() } }
                                    }
                                }
                            } header: {
                                Text(ActivityDates.month(month.id)).font(.headline).padding(.top, 8).accessibilityAddTraits(.isHeader)
                            }
                        }
                    }
                    .padding(.horizontal, 16)
                    if let error {
                        VStack(spacing: 8) {
                            Text(error.localizedDescription).font(.footnote).foregroundStyle(.red)
                            Button("Try again") { Task { if after == nil { await load() } else { await loadMore() } } }
                        }
                        .padding()
                    } else if loadingMore {
                        ProgressView().padding()
                    }
                }
            }
            .onChange(of: loadedFor) { reader.scrollTo(Self.top, anchor: .top) }        // another filter's photos start at their top
        }
        .overlay { if items.isEmpty { empty } }
        .navigationTitle("Gallery")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { filters }
        .refreshable { await load() }
        .task(id: asked) { await load() }                   // and again when an activity opened from here is left: a photo may be gone
        .sheet(item: $viewing, onDismiss: { opened = next; next = nil }) { item in
            PhotoViewer(photo: item.photo, activity: item.activity, openActivity: { next = item.activity; viewing = nil })
        }
        .navigationDestination(item: $opened) { OpenedActivity(item: $0) }
    }

    private func tile(_ item: GalleryPage.Item) -> some View {
        Button { viewing = item } label: {
            VStack(alignment: .leading, spacing: 2) {
                PhotoThumb(photo: item.photo)
                Label(item.activity.title, systemImage: ActivitySport.systemImage(item.activity.sport))
                    .labelStyle(.titleAndIcon)
                    .font(.caption)
                    .lineLimit(1)
                Text(ActivityDates.short(item.activity.date)).font(.caption2).foregroundStyle(.secondary)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .ignore)
        .accessibilityAddTraits(.isButton)
        .accessibilityLabel(item.spoken)
        .accessibilityIdentifier("gallery-\(item.photo.noun)")
    }

    @ViewBuilder
    private var empty: some View {
        if let error {
            ContentUnavailableView {
                Label("Could not load the gallery", systemImage: "wifi.exclamationmark")
            } description: {
                Text(error.localizedDescription)
            } actions: {
                Button("Try again") { Task { await load() } }
            }
        } else if let first, loadedFor == asked {
            if (first.sportChoices ?? []).isEmpty {
                ContentUnavailableView("No photos yet", systemImage: "photo.on.rectangle.angled",
                                       description: Text("Open an activity to add photos. Photos and videos that you add on the web, or from a Strava export, also show here."))
            } else {
                ContentUnavailableView {
                    Label("Nothing matches these filters", systemImage: "photo.on.rectangle.angled")
                } actions: {
                    Button("Show them all") { (sport, year, show) = ("", "", "") }
                }
            }
        } else {
            ProgressView()
        }
    }

    @ToolbarContentBuilder
    private var filters: some ToolbarContent {
        if let first, let sports = first.sportChoices, !sports.isEmpty {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    // Toggles, not pickers: a menu leaves out the heading of a section with only a picker in it
                    sportChoice("All sports", "")
                    ForEach(sports) { g in
                        Section {
                            ForEach(g.choices) { sportChoice($0.label, $0.value) }
                        } header: {
                            if !g.group.isEmpty { Text(g.group) }
                        }
                    }
                } label: {
                    Label("Sport", systemImage: sport.isEmpty ? "line.3.horizontal.decrease.circle" : "line.3.horizontal.decrease.circle.fill")
                }
            }
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Picker("Year", selection: $year) {
                        Text("All years").tag("")
                        ForEach(first.years ?? [], id: \.self) { Text($0).tag($0) }
                    }
                } label: {
                    Label("Year", systemImage: year.isEmpty ? "calendar.circle" : "calendar.circle.fill")
                }
            }
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Picker("Show", selection: $show) {
                        Text("Photos and videos").tag("")
                        ForEach(first.showChoices ?? []) { Text($0.label).tag($0.value) }
                    }
                } label: {
                    Label("Show", systemImage: show.isEmpty ? "photo.circle" : "photo.circle.fill")
                }
            }
        }
    }

    private func sportChoice(_ label: String, _ value: String) -> some View {
        Toggle(label, isOn: Binding(get: { sport == value }, set: { _ in sport = value }))
    }

    private var asked: [String] { [sport, year, show] }

    private func page(after: String? = nil, limit: Int) async throws(AppError) -> GalleryPage {
        var q = [URLQueryItem(name: "limit", value: String(min(limit, Self.most)))]
        for (name, value) in [("sport", sport), ("year", year), ("show", show)] where !value.isEmpty { q.append(URLQueryItem(name: name, value: value)) }
        if let after { q.append(URLQueryItem(name: "after", value: after)) }
        return try await session.load("gallery", query: q, as: GalleryPage.self)
    }

    /// The first page, or as many as are shown when the same is loaded again, so that the grid stays where it is.
    private func load() async {
        let asked = asked
        let want = loadedFor == asked ? max(Self.pageSize, items.count) : Self.pageSize
        do throws(AppError) {
            let top = try await page(limit: want)
            var all = top.items, next = top.after
            while let from = next, all.count < want, asked == self.asked {
                let more = try await page(after: from, limit: want - all.count)
                all += more.items
                next = more.after
            }
            guard asked == self.asked, !Task.isCancelled else { return }
            items = all
            after = next
            first = top
            // One no longer offered is no filter: set back, so nothing is chosen in a menu that doesn't show it
            (sport, year, show) = (top.sport ?? "", top.year ?? "", top.show ?? "")
            loadedFor = [top.sport ?? "", top.year ?? "", top.show ?? ""]
            error = nil
        } catch {
            if asked == self.asked, !Task.isCancelled { self.error = error }
        }
    }

    private func loadMore() async {
        guard !loadingMore, let from = after else { return }
        loadingMore = true
        defer { loadingMore = false }
        let asked = asked
        do throws(AppError) {
            let more = try await page(after: from, limit: Self.pageSize)
            guard asked == self.asked, after == from else { return }        // the filters changed, or it was loaded again
            items += more.items.filter { new in !items.contains { $0.id == new.id } }
            after = more.after
            error = nil
        } catch {
            if asked == self.asked { self.error = error }
        }
    }
}

/// GalleryView on its own, from the Activities list.
struct GallerySheet: View {
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            GalleryView()
                .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Done") { dismiss() } } }
        }
    }
}

/// The Activities list's way in.
struct GalleryRow: View {
    var open: () -> Void

    var body: some View {
        Button(action: open) {
            HStack(spacing: 12) {
                Image(systemName: "photo.on.rectangle.angled").font(.title3).foregroundStyle(Color.accentColor).frame(width: 30)
                Text("Gallery").font(.subheadline.weight(.medium))
                Spacer(minLength: 0)
                Image(systemName: "chevron.right").font(.caption.weight(.semibold)).foregroundStyle(.tertiary)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("gallery-row")
    }
}
