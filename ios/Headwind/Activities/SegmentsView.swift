import SwiftUI

/// Every segment of one sport (GET /api/v1/segments, api 43), as the web's Segments page lists them: your efforts, your best time, and who is
/// the fastest. Each opens its screen (SegmentView), also one with no efforts, which says why it has none. The web has the map, makes segments,
/// and exports and imports them.
struct SegmentsView: View {
    @Environment(Session.self) private var session
    @State private var list: SegmentList?
    @State private var error: AppError?
    /// The sport that you picked; "" until then, and the server opens on one that has segments.
    @State private var sport = ""
    /// "" for every effort, bike or ebike: sent as ?only=.
    @State private var only = ""
    @State private var find = ""
    @State private var order = SegmentList.Order.newest

    var body: some View {
        Loaded(value: list, error: error, retry: load) { page in
            let shown = page.shown(find: find, order: order)
            List {
                if page.sport == "ride", !page.segments.isEmpty {
                    Picker("Which efforts", selection: $only) {
                        Text("All").tag("")
                        Text("Bike").tag("bike")
                        Text("E-bike").tag("ebike")
                    }
                    .pickerStyle(.segmented)
                    .listRowSeparator(.hidden)
                }
                if page.segments.isEmpty {
                    ContentUnavailableView("No segments yet", systemImage: "flag.checkered",
                                           description: Text("To make a segment, open an activity that has a map on the web."))
                } else if shown.isEmpty {
                    ContentUnavailableView("Nothing found", systemImage: "magnifyingglass")
                }
                ForEach(shown) { s in
                    NavigationLink { SegmentView(id: s.id, name: s.name, only: page.only ?? "") } label: { SegmentListRow(item: s, sport: page.sport, units: session.units) }
                        .accessibilityIdentifier("segment-list-row")
                }
            }
            .listStyle(.plain)
            .refreshable { await load() }
        }
        .navigationTitle("Segments")
        .navigationBarTitleDisplayMode(.inline)
        .searchable(text: $find, prompt: "Part of a name")
        .toolbar {
            if let list {
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        Picker("Sport", selection: Binding(get: { list.sport }, set: { sport = $0 })) {
                            ForEach(list.sports) { Text("\($0.icon) \($0.label) (\($0.count))").tag($0.key) }
                        }
                    } label: {
                        Label("Sport", systemImage: "line.3.horizontal.decrease.circle")
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        Picker("Sort by", selection: $order) { ForEach(SegmentList.Order.allCases) { Text($0.rawValue).tag($0) } }
                    } label: {
                        Label("Sort by", systemImage: "arrow.up.arrow.down")
                    }
                }
            }
        }
        .task(id: [sport, only]) { await load() }
    }

    private func load() async {
        let asked = [sport, only]
        var q: [URLQueryItem] = []
        if !sport.isEmpty { q.append(URLQueryItem(name: "sport", value: sport)) }
        if !only.isEmpty { q.append(URLQueryItem(name: "only", value: only)) }
        do throws(AppError) {
            let page = try await session.load("segments", query: q, as: SegmentList.self)
            guard asked == [sport, only] else { return }
            list = page
            error = nil
        } catch {
            if asked == [sport, only] { self.error = error }
        }
    }
}

/// "1.20 km · 3 efforts · PR 2 Oct 26", with your best time at the right, and who is the fastest below.
private struct SegmentListRow: View {
    var item: SegmentList.Item
    var sport: String
    var units: Units

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text(item.name).font(.headline).lineLimit(1)
                    if item.private { Image(systemName: "lock.fill").font(.caption).foregroundStyle(.secondary).accessibilityLabel("Private") }
                }
                Text(details).font(.subheadline).foregroundStyle(.secondary).monospacedDigit().lineLimit(1)
                if let below { Text(below).font(.caption).foregroundStyle(.secondary).lineLimit(1) }
            }
            Spacer(minLength: 8)
            if let best = item.bestS {
                Text(Units.clock(seconds: best)).font(.subheadline.weight(.semibold)).monospacedDigit().foregroundStyle(Color.accentColor).fixedSize()
            }
        }
        .padding(.vertical, 2)
    }

    private var details: String {
        [item.distanceM.flatMap { $0 > 0 ? (sport == "swim" ? units.distance(metres: $0, sport: .openWaterSwim) : SegmentStats.distance(metres: $0, units: units)) : nil },
         item.efforts == 1 ? "1 effort" : "\(item.efforts) efforts",
         item.prDate.map { "PR " + SegmentDates.short($0) }]
            .compactMap { $0 }.joined(separator: " · ")
    }

    private var below: String? {
        let parts = [item.heldLabel, item.fastest.isEmpty ? nil : "Fastest: " + item.fastest.joined(separator: ", ")].compactMap { $0 }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }
}

/// SegmentsView on its own, from the Activities list.
struct SegmentsSheet: View {
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            SegmentsView()
                .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Done") { dismiss() } } }
        }
    }
}

/// The Activities list's way in.
struct SegmentsRow: View {
    var open: () -> Void

    var body: some View {
        Button(action: open) {
            HStack(spacing: 12) {
                Image(systemName: "flag.checkered").font(.title3).foregroundStyle(Color.accentColor).frame(width: 30)
                Text("Segments").font(.subheadline.weight(.medium))
                Spacer(minLength: 0)
                Image(systemName: "chevron.right").font(.caption.weight(.semibold)).foregroundStyle(.tertiary)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("segments-row")
    }
}
