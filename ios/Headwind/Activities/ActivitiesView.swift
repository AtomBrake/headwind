import SwiftUI

/// Every activity on the server, of every sport, newest first (GET /api/v1/activities, a page at a time), with a sport filter, search, Gear, Done with
/// and Zwift world menus (what they offer comes with the first page), and a Whose picker for a friend's activities (synced to the server from theirs, GET /api/v1/friends) or everyone's together.
/// A list beside the chosen activity when there's room (a phone on its side, the iPhone Duo's inner screen); one above the other otherwise.
/// The selection lives here, so folding or unfolding the Duo keeps the activity that's open.
struct ActivitiesView: View {
    @Environment(Session.self) private var session
    @State private var items: [ActivityItem] = []
    @State private var total = 0
    @State private var error: AppError?
    @State private var loading = false
    @State private var query = ""
    /// The sport filter (ActivityFilter): "" for every sport, "group:ride", "sport:Run". Set from the toolbar's Sport menu or a favourite's chip.
    @State private var filter = ""
    /// The Gear, Done with and Zwift world menus' choices, sent as ?gear=, ?with= and ?world=, "" for none; and what they offer, as the last first page said: empty,
    /// and no menu, when there's nothing to choose or the server is older.
    @State private var gear = ""
    @State private var with = ""
    @State private var world = ""
    @State private var gearChoices: [ListChoiceGroup] = []
    @State private var withChoices: [ListChoice] = []
    @State private var worldChoices: [ListChoice] = []
    @State private var selection: ActivityItem?
    /// "" for your own, a friend's rider id, or "all": sent as ?rider=.
    @AppStorage(Session.whoseKey) private var whose = ""
    /// nil until asked; empty when there are none, or the server is older than GET /api/v1/friends.
    @State private var friends: [FriendList.Friend]?
    /// How many of your activities have something to check (ToCheckView); 0 from a server before GET /api/v1/findings.
    @State private var toCheck = 0
    @State private var showToCheck = false
    @State private var showGallery = false
    @State private var showSegments = false

    private static let pageSize = 30

    var body: some View {
        NavigationSplitView {
            list
                .navigationTitle("Activities")
                .toolbar {
                    if !(friends ?? []).isEmpty {
                        ToolbarItem(placement: .topBarTrailing) {
                            Menu {
                                Picker("Whose", selection: $whose) {
                                    Label("Me", systemImage: "person").tag("")
                                    ForEach(friends ?? []) { Text($0.name).tag(String($0.riderId)) }
                                    Label("Everyone", systemImage: "person.3").tag("all")
                                }
                            } label: {
                                Label("Whose", systemImage: whose.isEmpty ? "person.2" : "person.2.fill")
                            }
                        }
                    }
                    ToolbarItem(placement: .topBarTrailing) {
                        Menu {
                            Picker("Sport", selection: $filter) {
                                Text("Every sport").tag("")
                                Label("Rides", systemImage: "bicycle").tag("group:ride")
                                Label("On foot", systemImage: "figure.run").tag("group:foot")
                                Label("Swims", systemImage: "figure.pool.swim").tag("group:swim")
                                ForEach(Self.menuSports, id: \.self) { Label($0, systemImage: ActivitySport.systemImage($0)).tag("group:\($0)") }
                            }
                            // The favourites the menu doesn't already have (Walks and hikes, Water sports, one sport), so it shows which is
                            // chosen: a picker of their own on the same filter, under a divider, as their emoji don't line up with the symbols.
                            let more = favourites.filter { !Self.menuFilters.contains(Self.tag($0)) }
                            if !more.isEmpty {
                                Section {
                                    Picker("Favourites", selection: $filter) { ForEach(more) { Text($0.title).tag(Self.tag($0)) } }
                                }
                            }
                        } label: {
                            Label("Sport", systemImage: filter.isEmpty ? "line.3.horizontal.decrease.circle" : "line.3.horizontal.decrease.circle.fill")
                        }
                    }
                    if !gearChoices.isEmpty, session.isOn(.gear) {
                        ToolbarItem(placement: .topBarTrailing) {
                            Menu {
                                // A picker for each group on the same choice: inside one picker, a menu runs the sections together
                                Picker("Gear", selection: $gear) { Text("Any gear").tag("") }
                                ForEach(gearChoices) { g in
                                    Section(g.group) {
                                        Picker(g.group, selection: $gear) { ForEach(g.choices) { Text($0.label).tag($0.value) } }
                                    }
                                }
                            } label: {
                                Label("Gear", systemImage: gear.isEmpty ? "wrench.adjustable" : "wrench.adjustable.fill")
                            }
                        }
                    }
                    if !withChoices.isEmpty {
                        ToolbarItem(placement: .topBarTrailing) {
                            Menu {
                                Picker("Done with", selection: $with) {
                                    Text("With or without others").tag("")
                                    ForEach(withChoices) { Text($0.label).tag($0.value) }
                                }
                            } label: {
                                Label("Done with", systemImage: with.isEmpty ? "figure.2.circle" : "figure.2.circle.fill")
                            }
                        }
                    }
                    if !worldChoices.isEmpty {
                        ToolbarItem(placement: .topBarTrailing) {
                            Menu {
                                Picker("Zwift world", selection: $world) {
                                    Text("Any world or none").tag("")
                                    ForEach(worldChoices) { Text($0.label).tag($0.value) }
                                }
                            } label: {
                                Label("Zwift world", systemImage: world.isEmpty ? "globe.europe.africa" : "globe.europe.africa.fill")
                            }
                        }
                    }
                }
        } detail: {
            if let selection {
                // A stack of its own, so a segment (and an activity from its leaderboard) is pushed over the activity and Back returns to it
                NavigationStack {
                    ActivityDetailView(item: selection) { deleted in
                        items.removeAll { $0.id == deleted }
                        total = max(0, total - 1)
                        self.selection = nil
                    }
                }
                .id(selection.id)
            } else {
                ContentUnavailableView("Select an activity", systemImage: "list.bullet.rectangle",
                                       description: Text("Select a ride, run, swim or session to see it here."))
            }
        }
        .searchable(text: $query, prompt: "Name or place")
        .sheet(isPresented: $showToCheck, onDismiss: { Task { await load(reset: true) } }) { ToCheckSheet() }
        .sheet(isPresented: $showGallery, onDismiss: { Task { await load(reset: true) } }) { GallerySheet() }
        .sheet(isPresented: $showSegments, onDismiss: { Task { await load(reset: true) } }) { SegmentsSheet() }
        .onChange(of: favourites) {
            // A favourite unpicked on the web since: back to every sport rather than a filter nothing shows as chosen
            if !filter.isEmpty, !Self.menuFilters.contains(filter), !favourites.contains(where: { Self.tag($0) == filter }) { filter = "" }
        }
        .task(id: asked) {
            if friends == nil { await loadFriends() }
            // Typing: wait for a pause before asking the server.
            if !query.isEmpty { try? await Task.sleep(for: .milliseconds(350)) }
            guard !Task.isCancelled else { return }
            await load(reset: true)
        }
    }

    /// What the list is of: a change asks the server again, and a page asked for before it isn't added to the new list.
    private var asked: [String] { [whose, filter, gear, with, world, query] }
    private var narrowed: Bool { ![filter, gear, with, world, query].allSatisfy(\.isEmpty) }

    /// The toolbar menu's own filters: a favourite that is one of them isn't listed in the menu a second time.
    private static let menuSports = ["Strength", "HIIT", "Yoga"]
    private static let menuFilters = Set(["group:ride", "group:foot", "group:swim"] + menuSports.map { "group:\($0)" })

    /// A favourite's filter: the menu's own for a sport the menu has (Yoga, the same activities either way), so the two light up together.
    private static func tag(_ f: FavouriteSport) -> String {
        if let s = f.sport, menuSports.contains(s) { return "group:\(s)" }
        return f.id
    }

    private var favourites: [FavouriteSport] { session.favouriteSports }

    /// The favourite sports picked on the web, a tap each: one tap shows only that sport, a second shows every sport again.
    private var favouritesRow: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(favourites) { f in
                    let on = filter == Self.tag(f)
                    Button { filter = on ? "" : Self.tag(f) } label: {
                        Text(f.title)
                            .font(.subheadline.weight(on ? .semibold : .regular))
                            .padding(.horizontal, 12)
                            .padding(.vertical, 6)
                            .background(on ? Color.accentColor : Color.secondary.opacity(0.15), in: Capsule())
                            .foregroundStyle(on ? Color.white : Color.primary)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(f.label)
                    .accessibilityAddTraits(on ? .isSelected : [])
                    .accessibilityIdentifier("favourite-\(f.id)")
                }
            }
            .padding(.vertical, 2)
        }
        .listRowInsets(EdgeInsets(top: 4, leading: 16, bottom: 4, trailing: 16))
        .listRowSeparator(.hidden)
    }

    private var list: some View {
        List(selection: $selection) {
            if !favourites.isEmpty { favouritesRow }
            if toCheck > 0, whose.isEmpty, query.isEmpty { ToCheckRow(count: toCheck) { showToCheck = true } }
            if session.info?.hasGallery == true, whose.isEmpty, query.isEmpty { GalleryRow { showGallery = true } }
            if session.info?.hasSegmentList == true, whose.isEmpty, query.isEmpty { SegmentsRow { showSegments = true } }
            if let error, items.isEmpty {
                ContentUnavailableView {
                    Label("Could not connect to Headwind", systemImage: "wifi.exclamationmark")
                } description: {
                    Text(error.localizedDescription)
                } actions: {
                    Button("Try again") { Task { await load(reset: true) } }
                }
            } else if items.isEmpty && !loading {
                ContentUnavailableView(narrowed ? "Nothing found" : emptyTitle, systemImage: "figure.mixed.cardio")
            }
            ForEach(items) { item in
                NavigationLink(value: item) { ActivityRow(item: item, units: session.units, showWhose: whose == "all") }
                    .onAppear {
                        if item.id == items.last?.id, items.count < total { Task { await load(reset: false) } }
                    }
            }
            if loading { ProgressView().frame(maxWidth: .infinity) }
        }
        .refreshable {
            await session.refreshInfo()                     // favourites picked on the web since
            await loadFriends()
            await load(reset: true)
        }
    }

    private var emptyTitle: String {
        guard let friend = friends?.first(where: { String($0.riderId) == whose }) else { return "No activities yet" }
        return "No activities synced from \(friend.name) yet"
    }

    /// The friends to pick from. A saved choice of a friend who's gone (unlinked on the web) goes back to your own.
    private func loadFriends() async {
        guard session.isOn(.friends) else {                 // switched off on the server: your own activities only, with no Whose picker
            friends = []
            whose = ""
            return
        }
        do throws(AppError) {
            friends = try await session.load("friends", as: FriendList.self).friends
        } catch {
            if friends == nil { friends = [] }
            return
        }
        if !whose.isEmpty, whose != "all", !(friends ?? []).contains(where: { String($0.riderId) == whose }) { whose = "" }
    }

    private func load(reset: Bool) async {
        guard !loading || reset else { return }
        loading = true
        defer { loading = false }
        if reset { Task { toCheck = await ToCheckView.count(using: session) } }
        var q = [URLQueryItem(name: "offset", value: String(reset ? 0 : items.count)), URLQueryItem(name: "limit", value: String(Self.pageSize))]
        if let f = ActivityFilter.query(filter) { q.append(f) }
        if !query.isEmpty { q.append(URLQueryItem(name: "q", value: query)) }
        if !whose.isEmpty { q.append(URLQueryItem(name: "rider", value: whose)) }
        if !gear.isEmpty { q.append(URLQueryItem(name: "gear", value: gear)) }
        if !with.isEmpty { q.append(URLQueryItem(name: "with", value: with)) }
        if !world.isEmpty { q.append(URLQueryItem(name: "world", value: world)) }
        let asked = asked
        do throws(AppError) {
            let page = try await session.load(ActivityPath.list, query: q, as: ActivityPage.self)
            guard asked == self.asked else { return }
            if reset {
                gearChoices = page.gearChoices ?? []
                withChoices = page.withChoices ?? []
                worldChoices = page.worldChoices ?? []
                // One no longer offered is no filter: set back, so nothing is chosen in a menu that doesn't show it
                gear = gearChoices.flatMap(\.choices).keeping(gear)
                with = withChoices.keeping(with)
                world = worldChoices.keeping(world)
                items = page.items
            } else { items += page.items.filter { new in !items.contains { $0.id == new.id } } }
            total = page.total
            error = nil
        } catch {
            if asked == self.asked { self.error = error }
        }
    }
}

private struct ActivityRow: View {
    var item: ActivityItem
    var units: Units
    /// Under Everyone: a friend's row starts with their name, so it's clear whose is whose.
    var showWhose = false

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: ActivitySport.systemImage(item.sport))
                .font(.title3)
                .foregroundStyle(Color.accentColor)
                .frame(width: 30)
                .accessibilityLabel(item.label ?? item.sport ?? "Activity")
            VStack(alignment: .leading, spacing: 3) {
                Text(item.title).font(.headline).lineLimit(1)
                Text(details.joined(separator: " · "))
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
                    .lineLimit(1)
            }
            Spacer(minLength: 0)
            Text(ActivityDates.short(item.date))
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .padding(.vertical, 2)
    }

    private var details: [String] {
        let sport = Sport(rawValue: item.sport ?? "")
        var parts: [String] = []
        if showWhose, !item.isOwn, let rider = item.rider { parts.append(rider) }
        if let d = item.distanceM, d > 0 { parts.append(sport.map { units.distance(metres: d, sport: $0) } ?? units.distance(metres: d)) }
        if let t = item.movingS, t > 0 { parts.append(Units.duration(seconds: t)) }
        if item.group == "ride" || item.group == "foot", let e = item.elevM, e > 0 { parts.append(units.elevation(metres: e)) }
        if let with = item.with, !with.isEmpty { parts.append("with " + ListFormatter.localizedString(byJoining: with)) }    // api 10
        return parts
    }
}

/// The server's local start times ("2026-10-20T18:30:00", no zone: the wall-clock time where it happened), read as such.
enum ActivityDates {
    static func parse(_ s: String) -> Date? {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = .current
        f.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
        return f.date(from: String(s.prefix(19)))
    }

    static func short(_ s: String) -> String {
        guard let d = parse(s) else { return String(s.prefix(10)) }
        return d.formatted(.dateTime.day().month(.abbreviated).year(.twoDigits))
    }

    /// "October 2026" for "2026-10", a month of the gallery.
    static func month(_ key: String) -> String {
        guard let d = parse("\(key)-01T00:00:00") else { return "No date" }
        return d.formatted(.dateTime.month(.wide).year())
    }

    /// A time the server stamped itself (SQLite datetime('now'): "2026-10-20 08:00:00", UTC), here: "20 Oct 2026 at 09:00".
    static func synced(_ s: String?) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "UTC")
        f.dateFormat = "yyyy-MM-dd HH:mm:ss"
        guard let s, let d = f.date(from: String(s.replacingOccurrences(of: "T", with: " ").prefix(19))) else { return "" }
        return d.formatted(date: .abbreviated, time: .shortened)
    }

    static func long(_ s: String?) -> String {
        guard let s, let d = parse(s) else { return "" }
        return d.formatted(date: .complete, time: .shortened)
    }
}
