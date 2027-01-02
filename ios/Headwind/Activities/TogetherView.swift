import Charts
import MapKit
import SwiftUI

/// A person's colour, as the server names it (whose.colours: the owner's "accent", everyone else's one of a few), the same wherever they
/// are drawn: the activity's map, the compare screen, and on the web the heatmap.
enum PersonColour {
    static func color(_ name: String?) -> Color {
        switch name {
        case "blue": .blue
        case "green": .green
        case "pink": .pink
        case "yellow": .yellow
        case "violet": .indigo
        case "teal": .teal
        case "sky": .cyan
        case "lime": .mint
        case "purple": .purple
        case "red": .red
        case "grey": .gray
        default: .accentColor
        }
    }
}

/// An activity done with someone side by side with theirs (GET /api/v1/activities/<id>/together/<other>, api 11), as the web's compare
/// view: the time together, each one's distance, speed or pace and heart rate over it, both tracks on a map (bold where they were
/// together, theirs as beads over this one's), and their speed and heart rate along the way against the time of day, the times apart shaded.
struct TogetherView: View {
    var activityId: String
    var other: ActivityDetail.Companion
    @Environment(Session.self) private var session
    @State private var data: Together?
    @State private var error: AppError?
    /// The second that a finger on a chart showed last: on the two charts and on the map.
    @State private var point = ChartPoint()

    var body: some View {
        Loaded(value: data, error: error, retry: load) { t in
            ScrollView {
                VStack(spacing: 16) {
                    Card(title: nil) {
                        VStack(alignment: .leading, spacing: 4) {
                            Text("Together for \(Self.duration(t.sharedS))").font(.headline)
                            Text(when(t)).font(.caption).foregroundStyle(.secondary)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    Card(title: nil) { table(t) }
                    TogetherMap(data: t, point: point)
                        .frame(height: 260)
                        .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                    CardColumns {
                        Card(title: rateTitle(t)) {
                            TogetherChart(data: t, values: { p in p.speed.map { rate($0, t.style) } }, pace: t.style != "speed", point: point, decimals: 1, hint: true)
                        }
                        Card(title: "Heart rate · bpm") {
                            if t.people.contains(where: { $0.hr != nil }) {
                                TogetherChart(data: t, values: { p in p.hr ?? [] }, pace: false, point: point)
                            } else {
                                Text("No heart rate data in the two recordings.").font(.subheadline).foregroundStyle(.secondary)
                            }
                        }
                    }
                }
                .padding(16)
            }
            .background(Color(.systemGroupedBackground))
            .accessibilityIdentifier("together-screen")
        }
        .navigationTitle("Together with \(other.rider ?? "a friend")")
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
    }

    private func load() async {
        do throws(AppError) {
            data = try await session.load(ActivityPath.of(activityId) + "/together/" + other.activityId, as: Together.self)
            error = nil
        } catch {
            self.error = error
        }
    }

    private func when(_ t: Together) -> String {
        let spans = t.stretches.map { "\(t.clock($0.fromS))–\(t.clock($0.toS))" }
        let one = t.stretches.first.map { "From \(t.clock($0.fromS)) to \(t.clock($0.toS))." } ?? ""
        return (spans.count == 1 ? one : "\(spans.count) stretches: \(spans.joined(separator: ", ")). The shaded parts of the charts show the time apart.")
            + " The numbers are only for the time together."
    }

    private func table(_ t: Together) -> some View {
        let units = session.units
        return Grid(alignment: .leading, horizontalSpacing: 12, verticalSpacing: 8) {
            GridRow {
                Text("")
                ForEach(t.people) { p in
                    HStack(spacing: 6) {
                        Circle().fill(PersonColour.color(p.colour)).frame(width: 10, height: 10)
                        Text(p.rider ?? "?").font(.subheadline.weight(.semibold)).lineLimit(1)
                    }
                }
            }
            Divider()
            row("Distance", t.people.map { $0.distM.map { units.distance(metres: $0) } })
            row(t.style == "speed" ? "Avg speed" : "Avg pace", t.people.map { $0.avgMps.flatMap { units.rate(metresPerSecond: $0, style: t.style) } })
            row("Avg heart rate", t.people.map { $0.avgHr.map { "\(Int($0)) bpm" } })
            row("Max heart rate", t.people.map { $0.maxHr.map { "\(Int($0)) bpm" } })
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func row(_ label: String, _ values: [String?]) -> some View {
        GridRow {
            Text(label).font(.caption).foregroundStyle(.secondary)
            ForEach(Array(values.enumerated()), id: \.offset) { _, v in
                Text(v ?? "–").font(.subheadline.monospacedDigit())
            }
        }
    }

    private func rateTitle(_ t: Together) -> String {
        let m = session.units.metric
        switch t.style {
        case "pace": return "Pace · \(m ? "/km" : "/mi")"
        case "swim": return "Pace · \(m ? "/100m" : "/100yd")"
        default: return "Speed · \(m ? "km/h" : "mph")"
        }
    }

    /// Speed in the athlete's units, or seconds per km / mile (100 m swimming); nil standing about, as the web's chart leaves it out.
    private func rate(_ mps: Double?, _ style: String?) -> Double? {
        guard let mps else { return nil }
        let m = session.units.metric
        switch style {
        case "pace": return mps >= 0.5 ? (m ? 1000 : 1609.344) / mps : nil
        case "swim": return mps >= 0.2 ? (m ? 100 : 91.44) / mps : nil
        default: return mps * (m ? 3.6 : 2.236936)
        }
    }

    static func duration(_ s: Double) -> String {
        let m = Int((s / 60).rounded()), h = m / 60
        return h > 0 ? String(format: "%d h %02d", h, m % 60) : "\(m) min"
    }
}

/// Both tracks, each faint all the way and bold where they were together; the second as beads over the first, which shows through.
/// A dot shows where each was at the second that the charts show.
private struct TogetherMap: View {
    var data: Together
    var point: ChartPoint

    private var dots: [(at: CLLocationCoordinate2D, colour: Color)] {
        guard let s = point.at else { return [] }
        return data.people.compactMap { p in
            Self.coordinates([data.spot(p, at: s) ?? []]).first.map { ($0, PersonColour.color(p.colour)) }
        }
    }

    var body: some View {
        let dots = dots
        Map(initialPosition: .automatic, interactionModes: [.pan, .zoom]) {
            ForEach(Array(data.people.enumerated()), id: \.offset) { i, p in
                let colour = PersonColour.color(p.colour)
                MapPolyline(coordinates: Self.coordinates(p.track))
                    .stroke(colour.opacity(0.35), style: StrokeStyle(lineWidth: 3, lineCap: .round, lineJoin: .round))
                ForEach(Array(runs(p).enumerated()), id: \.offset) { _, run in
                    MapPolyline(coordinates: run)
                        .stroke(colour, style: i == 0 ? StrokeStyle(lineWidth: 4, lineCap: .round, lineJoin: .round)
                                                    : StrokeStyle(lineWidth: 5, lineCap: .round, lineJoin: .round, dash: [1, 9]))
                }
            }
            ForEach(Array(dots.enumerated()), id: \.offset) { _, dot in
                Annotation("", coordinate: dot.at, anchor: .center) { PointDot(colour: dot.colour) }.annotationTitles(.hidden)
            }
        }
        .mapStyle(.standard(elevation: .flat, pointsOfInterest: .excludingAll))
    }

    static func coordinates(_ track: [[Double]]) -> [CLLocationCoordinate2D] {
        track.compactMap { $0.count >= 2 ? CLLocationCoordinate2D(latitude: $0[0], longitude: $0[1]) : nil }
    }

    /// The parts of a track inside the stretches together.
    private func runs(_ p: Together.Person) -> [[CLLocationCoordinate2D]] {
        var out: [[CLLocationCoordinate2D]] = [], cur: [CLLocationCoordinate2D] = []
        for (k, pt) in p.track.enumerated() where pt.count >= 2 {
            if k < p.trackS.count, data.together(p.trackS[k]) {
                cur.append(CLLocationCoordinate2D(latitude: pt[0], longitude: pt[1]))
            } else if !cur.isEmpty {
                out.append(cur)
                cur = []
            }
        }
        if cur.count > 1 { out.append(cur) }
        return out.filter { $0.count > 1 }
    }
}

/// One value of both along the way against the time of day, a line each in their colour, broken where they weren't recording; the times
/// apart shaded. Pace reads faster at the top, and stops a little past the slowest 5 %, as on the web. A finger on it sets the point, and the
/// two charts show the values of both then.
private struct TogetherChart: View {
    var data: Together
    var values: (Together.Person) -> [Double?]
    var pace: Bool
    var point: ChartPoint
    /// Of the values at the point.
    var decimals = 0
    /// Say what a finger does, before the first touch.
    var hint = false
    /// The second under the finger; nil after it leaves. The point stays, so that you can scroll to the other chart and the map.
    @State private var finger: Double?

    private struct Point: Identifiable {
        var id: String { "\(run)-\(s)" }
        var run: String
        var s: Double
        var v: Double
        var colour: Color
    }

    private var points: [Point] {
        var out: [Point] = []
        for (i, p) in data.people.enumerated() {
            var run = 0
            for (k, v) in values(p).enumerated() where k < data.grid.count {
                if let v { out.append(Point(run: "\(i)-\(run)", s: data.grid[k], v: v, colour: PersonColour.color(p.colour))) } else { run += 1 }
            }
        }
        return out
    }

    private var cap: Double? {
        guard pace else { return nil }
        let vs = points.map(\.v).sorted()
        return vs.isEmpty ? nil : vs[min(vs.count - 1, Int(Double(vs.count) * 0.95))] * 1.15
    }

    var body: some View {
        let pts = points, top = cap, place = point.at.flatMap { ChartPlace.nearest(data.grid, to: $0) }
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 12) {
                ForEach(data.people) { p in
                    HStack(spacing: 4) {
                        Circle().fill(PersonColour.color(p.colour)).frame(width: 8, height: 8)
                        Text(p.rider ?? "?").foregroundStyle(.secondary).lineLimit(1)
                        if let place { Text(value(p, place)).monospacedDigit() }
                    }
                }
            }
            .font(.caption2)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("chart-reading")
            Text(place.map { "at \(data.clock(data.grid[$0]))" + (data.together(data.grid[$0]) ? "" : " (apart)") } ?? (hint ? "Drag along a chart to read a point." : " "))
                .font(.caption2)
                .foregroundStyle(.secondary)
            Chart {
                ForEach(Array(data.apart.enumerated()), id: \.offset) { _, r in
                    RectangleMark(xStart: .value("From", r.0), xEnd: .value("To", r.1))
                        .foregroundStyle(Color.secondary.opacity(0.12))
                }
                ForEach(pts) { p in
                    LineMark(x: .value("Time", p.s), y: .value("Value", top.map { min(p.v, $0) } ?? p.v), series: .value("Run", p.run))
                        .foregroundStyle(p.colour)
                        .lineStyle(StrokeStyle(lineWidth: 1.5))
                }
                if let place {
                    RuleMark(x: .value("Time", data.grid[place])).foregroundStyle(Color.secondary.opacity(0.6))
                    ForEach(data.people) { p in
                        if let v = at(p, place) {
                            PointMark(x: .value("Time", data.grid[place]), y: .value("Value", top.map { min(v, $0) } ?? v)).foregroundStyle(PersonColour.color(p.colour))
                        }
                    }
                }
            }
            .chartXSelection(value: $finger)
            .chartXScale(domain: (data.grid.first ?? 0)...(data.grid.last ?? 1))
            .chartYScale(domain: .automatic(includesZero: !pace, reversed: pace))
            .chartXAxis {
                AxisMarks(values: .automatic(desiredCount: 4)) { v in
                    AxisGridLine()
                    AxisValueLabel { if let s = v.as(Double.self) { Text(data.clock(s)) } }
                }
            }
            .chartYAxis {
                AxisMarks { v in
                    AxisGridLine()
                    AxisValueLabel {
                        if let y = v.as(Double.self) { Text(pace ? String(format: "%d:%02d", Int(y) / 60, Int(y) % 60) : "\(Int(y))") }
                    }
                }
            }
            .frame(height: 160)
            .accessibilityIdentifier("together-chart")
        }
        .onChange(of: finger) {
            if let finger, let k = ChartPlace.nearest(data.grid, to: finger) { point.at = data.grid[k] }
        }
    }

    private func at(_ p: Together.Person, _ place: Int) -> Double? {
        let all = values(p)
        return place < all.count ? all[place] : nil
    }

    private func value(_ p: Together.Person, _ place: Int) -> String {
        guard let v = at(p, place) else { return "–" }
        return pace ? Units.clock(seconds: v) : v.formatted(.number.precision(.fractionLength(0...decimals)))
    }
}
