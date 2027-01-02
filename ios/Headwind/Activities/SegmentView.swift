import Charts
import MapKit
import SwiftUI

/// One segment (GET /api/v1/segments/<id>), pushed from an activity's segment list: its line on a map, distance, climb, gradient and
/// difficulty, your PR and averages, your times on it over the months, the leaderboard (each athlete's fastest) and your efforts, each opening
/// its own screen (SegmentEffortView). On a ride segment with e-bike efforts too, All / Bike / E-bike picks which count, as the web page's chips do. A friend's
/// segment is only shown, like everything here: renaming, privacy and deleting are on the web.
struct SegmentView: View {
    var id: Int
    var name: String
    @Environment(Session.self) private var session
    @State private var page: SegmentPage?
    @State private var error: AppError?
    /// "" for every effort, bike or ebike: sent as ?only=.
    @State private var only: String
    @State private var allMine = false

    init(id: Int, name: String, only: String = "") {
        self.id = id
        self.name = name
        _only = State(initialValue: only)
    }

    private static let shortList = 10

    var body: some View {
        Loaded(value: page, error: error, retry: load) { p in
            ScrollView {
                VStack(spacing: 16) {
                    if p.start != nil || p.end != nil || (p.line?.count ?? 0) > 1 {
                        SegmentMap(page: p)
                            .frame(height: 240)
                            .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                        if (p.line?.count ?? 0) < 2 {
                            Text("Headwind could not find the line of this segment in the activity that it came from. Thus the map shows only its start and finish.")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                    }
                    if let classes = p.classes, (classes["bike"] ?? 0) > 0, (classes["ebike"] ?? 0) > 0 {
                        Picker("Which efforts", selection: $only) {
                            Text("All (\((classes["bike"] ?? 0) + (classes["ebike"] ?? 0)))").tag("")
                            Text("Bike (\(classes["bike"] ?? 0))").tag("bike")
                            Text("E-bike (\(classes["ebike"] ?? 0))").tag("ebike")
                        }
                        .pickerStyle(.segmented)
                    }
                    CardColumns {
                        ForEach(notes(p), id: \.self) { note in
                            Card(title: nil) {
                                Label { Text(note.text).font(.subheadline) } icon: {
                                    Image(systemName: note.icon).foregroundStyle(Color.accentColor)
                                }
                            }
                        }
                        Card(title: p.sportLabel.map { "\($0) segment" }) {
                            SegmentStats(page: p, units: session.units)
                        }
                        if p.own.count > 1 {
                            Card(title: "Your times") { TimesChart(efforts: p.own) }
                        }
                        if p.efforts.isEmpty {
                            Card(title: nil) {
                                if let why = p.noEfforts { NoEffortsReason(why: why) } else { Text(emptyText(p)).foregroundStyle(.secondary) }
                            }
                        }
                        if p.leaderboard.count > 1 {
                            Card(title: "Leaderboard") {
                                EffortRows(efforts: p.leaderboard, page: p, showWho: true, reload: load)
                            }
                        }
                        if !p.efforts.isEmpty {
                            Card(title: "Your efforts") {
                                if p.own.isEmpty {
                                    Text(p.isMine ? "None of your efforts are in this list." : "You have no efforts on this segment yet.").foregroundStyle(.secondary)
                                } else {
                                    EffortRows(efforts: allMine ? p.own : Array(p.own.prefix(Self.shortList)), page: p, showWho: false, reload: load)
                                    if p.own.count > Self.shortList {
                                        Button(allMine ? "Show the fastest \(Self.shortList)" : "Show all \(p.own.count)") { allMine.toggle() }
                                            .font(.subheadline)
                                    }
                                }
                            }
                        }
                    }
                }
                .padding(16)
            }
            .background(Color(.systemGroupedBackground))
            .refreshable { await load() }
        }
        .navigationTitle(page?.name ?? name)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if let server = session.pairing?.server {
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        Link(destination: server.appending(path: "segments/\(id)")) { Label("Open in Safari", systemImage: "safari") }
                    } label: {
                        Label("More", systemImage: "ellipsis.circle")
                    }
                }
            }
        }
        .task(id: only) { await load() }
    }

    private struct Note: Hashable {
        var icon: String
        var text: String
    }

    /// Whose it is, and what the web page says above it: private, in a race, still being matched.
    private func notes(_ p: SegmentPage) -> [Note] {
        var out: [Note] = []
        let friends = p.friends ?? []
        if p.challengeOnly == true {
            out.append(Note(icon: "flag.2.crossed", text: "Here only for the race \(Self.names(p.races ?? [])). It is a segment of a friend that came with the race."))
        } else if !p.isMine, let label = p.heldLabel {
            out.append(Note(icon: "person.2", text: "\(label). You see it as they share it. They make changes on their Headwind."))
        } else if let label = p.heldLabel, !friends.isEmpty {
            out.append(Note(icon: "person.2", text: "\(label). \(Self.names(friends)) \(friends.count == 1 ? "sends" : "send") you this segment too. Thus it is one segment here, with one leaderboard and one PR for each person."))
        }
        if p.private == true {
            out.append(Note(icon: "lock", text: "Private. The Headwinds of your friends do not get it."))
        }
        if p.challengeOnly != true, let races = p.races, !races.isEmpty {
            out.append(Note(icon: "flag.2.crossed", text: "In the race \(Self.names(races))."))
        }
        if p.matching == true {
            out.append(Note(icon: "hourglass", text: "Headwind now finds the efforts of this segment on your activities. Pull down to update this page."))
        }
        return out
    }

    private func emptyText(_ p: SegmentPage) -> String {
        if p.matching == true { return "No efforts found yet." }
        if let only = p.only { return "No \(only == "ebike" ? "e-bike" : "bike") efforts on this segment yet." }
        return "No efforts yet."
    }

    /// "Sam", "Sam and Alex", "Sam, Alex and Jo".
    static func names(_ xs: [String]) -> String {
        xs.count <= 1 ? (xs.first ?? "") : xs.dropLast().joined(separator: ", ") + " and " + xs[xs.count - 1]
    }

    private func load() async {
        do throws(AppError) {
            page = try await session.load("segments/\(id)", query: only.isEmpty ? [] : [URLQueryItem(name: "only", value: only)],
                                          as: SegmentPage.self)
            error = nil
        } catch {
            self.error = error
        }
    }
}

/// Why a segment has no efforts, as its web page says it, with the segment in the other direction if there is one.
private struct NoEffortsReason: View {
    var why: SegmentPage.NoEfforts

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("No efforts yet.").font(.headline)
            Text(why.rule).foregroundStyle(.secondary)
            ForEach(why.reasons, id: \.self) { Text($0) }
            if let other = why.reverseId {
                NavigationLink("Open the segment in the other direction") { SegmentView(id: other, name: "Segment") }
                    .accessibilityIdentifier("segment-reverse")
            }
            if let web = why.onWeb { Text(web).font(.footnote).foregroundStyle(.secondary) }
        }
        .font(.subheadline)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("no-efforts-reason")
    }
}

/// Distance, climb, gradient and difficulty; your PR and its speed or pace; every effort's average; and how many efforts there are.
struct SegmentStats: View {
    var page: SegmentPage
    var units: Units

    private struct Item: Identifiable {
        var value: String
        var caption: String
        var tint: Color?
        var id: String { caption }
    }

    private var items: [Item] {
        let p = page
        var out: [Item] = []
        let speedWord = p.rate == "speed" || p.rate == nil ? "speed" : "pace"
        if let m = p.distanceM, m > 0 {
            out.append(Item(value: p.sport == "swim" ? units.distance(metres: m, sport: .openWaterSwim) : Self.distance(metres: m, units: units),
                            caption: "Distance"))
        }
        if let e = p.elevGainM, e > 0 { out.append(Item(value: units.elevation(metres: e), caption: "Climb")) }
        if let g = p.gradientPct { out.append(Item(value: g.formatted(.number.precision(.fractionLength(1))) + "%", caption: "Avg gradient")) }
        if let d = p.difficulty { out.append(Item(value: d, caption: "Difficulty", tint: Self.tint(d))) }
        let pr = p.own.first { $0.pr == true }
        out.append(Item(value: pr.map { Units.clock(seconds: $0.elapsedS) } ?? "–", caption: "Your PR", tint: pr == nil ? nil : .accentColor))
        out.append(Item(value: pr?.avgSpeedMps.flatMap { units.rate(metresPerSecond: $0, style: p.rate) } ?? "–", caption: "PR \(speedWord)"))
        out.append(Item(value: p.stats?.avgS.map { Units.clock(seconds: $0) } ?? "–", caption: "Avg time"))
        out.append(Item(value: p.stats?.avgSpeedMps.flatMap { units.rate(metresPerSecond: $0, style: p.rate) } ?? "–", caption: "Avg \(speedWord)"))
        out.append(Item(value: "\(p.stats?.total ?? p.efforts.count)", caption: "Efforts"))
        return out
    }

    /// Two decimals, as the web page has it: a segment is often well under a mile ("0.04 mi", not "0.0 mi").
    static func distance(metres m: Double, units: Units) -> String {
        let value = units.metric ? m / 1000 : m / 1609.344
        return value.formatted(.number.precision(.fractionLength(value >= 10 ? 1 : 2))) + (units.metric ? " km" : " mi")
    }

    /// The web page's colours for each rating.
    static func tint(_ difficulty: String) -> Color {
        switch difficulty {
        case "Easy": .green
        case "Moderate": .blue
        case "Hard": .orange
        case "Very Hard": .red
        default: .purple
        }
    }

    var body: some View {
        LazyVGrid(columns: [GridItem(.flexible(), alignment: .leading), GridItem(.flexible(), alignment: .leading)], spacing: 14) {
            ForEach(items) { item in
                VStack(alignment: .leading, spacing: 2) {
                    Text(item.value)
                        .font(.title3.weight(.semibold))
                        .monospacedDigit()
                        .lineLimit(1)
                        .minimumScaleFactor(0.7)
                        .foregroundStyle(item.tint ?? .primary)
                    Text(item.caption).font(.caption).foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }
}

/// Rows of efforts, ranked as given: 🥇🥈🥉 then numbers. Each opens its own screen (or its activity, with a server before api 40), pushed on the
/// same stack, so Back returns here.
private struct EffortRows: View {
    var efforts: [SegmentPage.Effort]
    var page: SegmentPage
    /// The leaderboard names the athlete; your own list names the activity.
    var showWho: Bool
    var reload: () async -> Void
    @Environment(Session.self) private var session

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(efforts.enumerated()), id: \.element.id) { i, e in
                if i > 0 { Divider().padding(.vertical, 10) }
                NavigationLink {
                    if session.info?.hasEffortScreen == true {
                        SegmentEffortView(segmentId: page.id, effortId: e.id) { Task { await reload() } }
                    } else {
                        PushedActivity(item: ActivityItem(id: e.activityId, name: e.activityName, sport: e.sport, date: e.date ?? "",
                                                          rider: e.rider, own: e.own)) {
                            Task { await reload() }
                        }
                    }
                } label: {
                    row(rank: i + 1, e)
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier(showWho ? "leaderboard-row" : "effort-row")
            }
        }
    }

    private func row(rank: Int, _ e: SegmentPage.Effort) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Text(rank <= 3 ? ["🥇", "🥈", "🥉"][rank - 1] : "\(rank)")
                .font(.subheadline)
                .foregroundStyle(.secondary)
                .frame(minWidth: 24, alignment: .leading)
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    if e.ebike == true { Image(systemName: "bolt.fill").font(.caption).foregroundStyle(.caution) }
                    Text(showWho ? (e.rider ?? "Unknown") : (e.activityName ?? "Activity"))
                        .font(.subheadline.weight(.medium))
                        .lineLimit(1)
                    if let lap = e.lap { Text("lap \(lap)").font(.caption).foregroundStyle(.secondary) }
                    if e.pr == true { PRBadge() }
                }
                Text(details(e)).font(.caption).foregroundStyle(.secondary).lineLimit(1)
            }
            Spacer(minLength: 8)
            VStack(alignment: .trailing, spacing: 3) {
                Text((e.approx == true ? "≈ " : "") + Units.clock(seconds: e.elapsedS))
                    .font(.subheadline.weight(.semibold))
                    .monospacedDigit()
                    .foregroundStyle(e.pr == true && e.own != false ? Color.accentColor : .primary)
                if let paused = e.pausedText {
                    Text(paused)
                        .font(.caption)
                        .monospacedDigit()
                        .foregroundStyle(.secondary)
                        .accessibilityLabel("\(paused). The time includes the stop.")
                }
            }
            .fixedSize()
            Image(systemName: "chevron.right").font(.caption2).foregroundStyle(.tertiary)
        }
        .contentShape(Rectangle())
    }

    /// "12 Oct 26 · 18.4 km/h", with the activity's name on the leaderboard.
    private func details(_ e: SegmentPage.Effort) -> String {
        [e.date.map(SegmentDates.short), showWho ? e.activityName : nil,
         e.avgSpeedMps.flatMap { $0 > 0 ? session.units.rate(metresPerSecond: $0, style: page.rate) : nil }]
            .compactMap { $0 }.joined(separator: " · ")
    }
}

/// An effort's activity, pushed from the segment. Deleting it there comes back to the segment, which loads again without it.
struct PushedActivity: View {
    var item: ActivityItem
    var onDelete: () -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ActivityDetailView(item: item) { _ in
            dismiss()
            onDelete()
        }
    }
}

/// Your times on it in the order done, a dot each, with the 3-effort average the web page draws as a line.
private struct TimesChart: View {
    var efforts: [SegmentPage.Effort]

    private struct Point: Identifiable {
        var id: Int
        var date: Date
        var seconds: Double
        var average: Double
    }

    private var points: [Point] {
        let dated = efforts.compactMap { e in e.date.flatMap(SegmentDates.day).map { (e, $0) } }
            .sorted { ($0.1, $0.0.lap ?? 0) < ($1.1, $1.0.lap ?? 0) }
        return dated.enumerated().map { i, pair in
            let window = dated[max(0, i - 2)...i].map(\.0.elapsedS)
            return Point(id: pair.0.id, date: pair.1, seconds: pair.0.elapsedS, average: window.reduce(0, +) / Double(window.count))
        }
    }

    var body: some View {
        let points = points
        Chart {
            ForEach(points) { p in
                LineMark(x: .value("Date", p.date), y: .value("3-effort average", p.average), series: .value("Line", "average"))
                    .foregroundStyle(.secondary)
                    .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [4, 3]))
                PointMark(x: .value("Date", p.date), y: .value("Time", p.seconds))
                    .foregroundStyle(Color.accentColor)
                    .symbolSize(30)
            }
        }
        .dateAxis(points.map(\.date))
        .chartYScale(domain: .automatic(includesZero: false))
        .chartYAxis {
            AxisMarks { value in
                AxisGridLine()
                AxisValueLabel { if let s = value.as(Double.self) { Text(Units.clock(seconds: s)) } }
            }
        }
        .frame(height: 160)
    }
}

private struct SegmentMap: View {
    var page: SegmentPage

    private static func coordinate(_ p: [Double]?) -> CLLocationCoordinate2D? {
        guard let p, p.count >= 2 else { return nil }
        return CLLocationCoordinate2D(latitude: p[0], longitude: p[1])
    }

    var body: some View {
        let line = (page.line ?? []).compactMap { Self.coordinate($0) }
        Map(initialPosition: .automatic, interactionModes: [.pan, .zoom]) {
            if line.count > 1 {
                MapPolyline(coordinates: line)
                    .stroke(Color.accentColor, style: StrokeStyle(lineWidth: 5, lineCap: .round, lineJoin: .round))
            }
            if let start = Self.coordinate(page.start) {
                Annotation("Start", coordinate: start) {
                    Circle().fill(.green).frame(width: 14, height: 14).overlay(Circle().stroke(.white, lineWidth: 2))
                }
            }
            if let end = Self.coordinate(page.end) {
                Annotation("Finish", coordinate: end) {
                    Image(systemName: "flag.checkered")
                        .font(.caption.weight(.bold))
                        .padding(5)
                        .background(.white, in: Circle())
                        .foregroundStyle(.black)
                }
            }
        }
        .mapStyle(.standard(elevation: .flat, pointsOfInterest: .excludingAll))
    }
}

/// The efforts' dates are days ("2026-10-12"), read here as local midnight.
enum SegmentDates {
    static func day(_ text: String) -> Date? {
        let parts = text.prefix(10).split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3 else { return nil }
        return Calendar.current.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2]))
    }

    static func short(_ text: String) -> String {
        day(text)?.formatted(.dateTime.day().month(.abbreviated).year(.twoDigits)) ?? String(text.prefix(10))
    }

    /// The days below a chart: the first, the one halfway and the last, each one time. Left to itself, a chart of a few days shows only hours.
    static func marks(_ days: [Date]) -> [Date] {
        guard let first = days.min(), let last = days.max() else { return [] }
        let between = Calendar.current.dateComponents([.day], from: first, to: last).day ?? 0
        let halfway = Calendar.current.date(byAdding: .day, value: between / 2, to: first) ?? first
        return Set([first, halfway, last]).sorted()
    }

    /// "12 Oct", with the year on a chart of many months.
    static func mark(_ day: Date, in marks: [Date]) -> String {
        let long = (marks.last ?? day).timeIntervalSince(marks.first ?? day) > 300 * 86400
        let style = Date.FormatStyle.dateTime.day().month(.abbreviated)
        return day.formatted(long ? style.year(.twoDigits) : style)
    }
}

extension View {
    /// Dates below a chart whose x values are days, with room at its sides for the first and the last one.
    func dateAxis(_ days: [Date]) -> some View {
        let marks = SegmentDates.marks(days)
        return chartXScale(range: .plotDimension(padding: 24))
            .chartXAxis {
                AxisMarks(values: marks) { value in
                    AxisGridLine()
                    AxisValueLabel(anchor: .top) { if let day = value.as(Date.self) { Text(SegmentDates.mark(day, in: marks)) } }
                }
            }
    }
}
