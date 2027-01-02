import Charts
import MapKit
import SwiftUI

/// One effort on a segment beside another (GET /api/v1/segments/<id>/efforts/<effort>, api 40), as its web page: who finished ahead and where the
/// most was gained and lost, the figures of both, the stops, the line of the segment with the stops on it, and the gap, speed (or pace), heart
/// rate and power along it. A finger on a chart marks the same place on each one, and the map shows where each athlete was at that moment.
struct SegmentEffortView: View {
    var segmentId: Int
    var effortId: Int
    /// After its activity was deleted here.
    var onDelete: () -> Void = {}
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var page: SegmentEffortPage?
    @State private var error: AppError?
    /// The effort to compare with; nil for the one that the server selects.
    @State private var with: Int?
    /// Metres along the segment, under the finger.
    @State private var at: Double?

    static let colours: [Color] = [.accentColor, .blue]

    var body: some View {
        Loaded(value: page, error: error, retry: load) { p in
            ScrollView {
                VStack(spacing: 16) {
                    Card(title: nil) { summary(p) }
                    Card(title: nil) { table(p) }
                    ForEach(Array(p.efforts.enumerated()), id: \.element.id) { _, e in
                        if !e.stops.isEmpty { Card(title: p.efforts.count == 1 ? "Stops" : "Stops · \(e.label)") { stops(e) } }
                    }
                    if p.line != nil || p.efforts.contains(where: { !$0.stops.isEmpty }) {
                        EffortMap(page: p, place: at.flatMap { p.place(at: $0) })
                            .frame(height: 260)
                            .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                    }
                    CardColumns { charts(p) }
                }
                .padding(16)
            }
            .background(Color(.systemGroupedBackground))
            .refreshable { await load() }
            .accessibilityIdentifier("effort-screen")
        }
        .navigationTitle(page?.segment.name ?? "Segment effort")
        .navigationBarTitleDisplayMode(.inline)
        .task(id: with) { await load() }
    }

    private func load() async {
        do throws(AppError) {
            page = try await session.load("segments/\(segmentId)/efforts/\(effortId)", query: with.map { [URLQueryItem(name: "with", value: "\($0)")] } ?? [],
                                          as: SegmentEffortPage.self)
            error = nil
        } catch {
            self.error = error
        }
    }

    @ViewBuilder private func summary(_ p: SegmentEffortPage) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            if let text = p.summary { Text(text).font(.headline) }
            let who = p.efforts.first.map { $0.own == true ? "You" : $0.rider ?? "The athlete" } ?? "You"
            if let s = p.gained { Text("\(who) gained the most \(stretch(s)).").font(.subheadline) }
            if let s = p.lost { Text("\(who) lost the most \(stretch(s)).").font(.subheadline) }
            ForEach(p.notes ?? [], id: \.self) { Text($0).font(.caption).foregroundStyle(.secondary) }
            if let choices = p.choices, !choices.isEmpty {
                Picker("Compare with", selection: Binding(get: { p.efforts.count > 1 ? p.efforts[1].id : 0 }, set: { with = $0; at = nil })) {
                    ForEach(p.groups, id: \.self) { g in
                        Section(g) { ForEach(choices.filter { $0.group == g }) { Text($0.label).tag($0.id) } }
                    }
                }
                .pickerStyle(.navigationLink)
                .font(.subheadline)
                .accessibilityIdentifier("compare-with")
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func distance(_ m: Double) -> String { SegmentStats.distance(metres: m, units: session.units) }
    private func stretch(_ s: SegmentEffortPage.Section) -> String {
        "from \(distance(s.fromM)) to \(distance(s.toM)): \(s.text ?? Units.clock(seconds: s.secs))"
    }

    private func table(_ p: SegmentEffortPage) -> some View {
        let units = session.units, rate = p.segment.rate
        return VStack(alignment: .leading, spacing: 10) {
            Grid(alignment: .leading, horizontalSpacing: 12, verticalSpacing: 8) {
                GridRow {
                    Text("")
                    ForEach(Array(p.efforts.enumerated()), id: \.element.id) { i, e in
                        HStack(spacing: 6) {
                            Circle().fill(Self.colours[i % 2]).frame(width: 10, height: 10)
                            Text(e.label).font(.subheadline.weight(.semibold)).lineLimit(1)
                        }
                    }
                }
                Divider()
                row("Time", p.efforts.map { ($0.approx == true ? "≈ " : "") + Units.clock(seconds: $0.elapsedS) + ($0.pr == true ? " PR" : "") })
                row("Stopped", p.efforts.map { $0.stoppedS.map { $0 > 0 ? Units.clock(seconds: $0) : "No stops" } })
                if p.efforts.contains(where: { ($0.stoppedS ?? 0) > 0 }) {
                    row("Without the stops", p.efforts.map { $0.withoutStopsS.map { Units.clock(seconds: $0) } })
                }
                row(rate == "speed" ? "Avg speed" : "Avg pace", p.efforts.map { $0.avgSpeedMps.flatMap { units.rate(metresPerSecond: $0, style: rate) } })
                if p.efforts.contains(where: { $0.avgHr != nil }) { row("Avg heart rate", p.efforts.map { $0.avgHr.map { "\(Int($0)) bpm" } }) }
                if p.efforts.contains(where: { $0.avgPowerW != nil }) { row("Avg power", p.efforts.map { $0.avgPowerW.map { "\(Int($0)) W" } }) }
            }
            ForEach(p.efforts) { e in
                Divider()
                NavigationLink {
                    PushedActivity(item: ActivityItem(id: e.activityId, name: e.activityName, sport: e.sport, date: e.date ?? "", rider: e.rider, own: e.own)) {
                        dismiss()
                        onDelete()
                    }
                } label: {
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(e.activityName ?? "Activity").font(.subheadline).lineLimit(1)
                            Text("Activity · \(e.label)").font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Image(systemName: "chevron.right").font(.caption2).foregroundStyle(.tertiary)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("effort-activity")
            }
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

    private func stops(_ e: SegmentEffortPage.Effort) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(Array(e.stops.enumerated()), id: \.offset) { _, s in
                HStack {
                    Text([s.atM.map { "At \(distance($0))" }, "after \(Units.clock(seconds: s.fromS))"].compactMap { $0 }.joined(separator: ", "))
                    Spacer()
                    Text(Units.clock(seconds: s.secs)).fontWeight(.semibold)
                }
                .font(.subheadline.monospacedDigit())
            }
        }
    }

    @ViewBuilder private func charts(_ p: SegmentEffortPage) -> some View {
        let m = session.units.metric, style = p.segment.rate
        if let ahead = p.aheadS {
            Card(title: "Ahead or behind · seconds") {
                EffortChart(page: p, lines: [ahead], at: $at, gap: true) { v in
                    v == 0 ? "0" : (v > 0 ? "+" : "−") + abs(v).formatted(.number.precision(.fractionLength(0...1)))
                }
                Text("Above 0, \(p.efforts.first?.own == true ? "you were" : (p.efforts.first?.rider ?? "the athlete") + " was") ahead.")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        if p.efforts.contains(where: { $0.speed != nil }) {
            let pace = style == "pace" || style == "swim"
            Card(title: style == "pace" ? "Pace · \(m ? "/km" : "/mi")" : style == "swim" ? "Pace · \(m ? "/100m" : "/100yd")" : "Speed · \(m ? "km/h" : "mph")") {
                EffortChart(page: p, lines: p.efforts.map { ($0.speed ?? []).map { rate($0, style) } }, at: $at, pace: pace) { v in
                    pace ? Units.clock(seconds: v) : v.formatted(.number.precision(.fractionLength(0...1)))
                }
            }
        }
        if p.efforts.contains(where: { $0.hr != nil }) {
            Card(title: "Heart rate · bpm") { EffortChart(page: p, lines: p.efforts.map { $0.hr ?? [] }, at: $at) { "\(Int($0))" } }
        }
        if p.efforts.contains(where: { $0.power != nil }) {
            Card(title: "Power · W") { EffortChart(page: p, lines: p.efforts.map { $0.power ?? [] }, at: $at) { "\(Int($0))" } }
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
}

/// The line of the segment, never a friend's own track, with the stops and, while a finger is on a chart, where each athlete was.
private struct EffortMap: View {
    var page: SegmentEffortPage
    var place: Int?

    private static func coordinate(_ p: [Double]?) -> CLLocationCoordinate2D? {
        guard let p, p.count >= 2 else { return nil }
        return CLLocationCoordinate2D(latitude: p[0], longitude: p[1])
    }

    private struct Mark: Identifiable {
        var id: String
        var at: CLLocationCoordinate2D
        var colour: Color
        var text: String
    }

    private var stops: [Mark] {
        page.efforts.enumerated().flatMap { i, e in
            e.stops.enumerated().compactMap { k, s in
                Self.coordinate(s.point).map { Mark(id: "\(i)-\(k)", at: $0, colour: SegmentEffortView.colours[i % 2], text: Units.clock(seconds: s.secs)) }
            }
        }
    }

    private var dots: [Mark] {
        guard let place, let line = page.line, let first = page.efforts.first, let secs = first.secs, place < secs.count, let t = secs[place] else { return [] }
        return page.efforts.enumerated().compactMap { i, e in
            guard let k = i == 0 ? place : e.place(after: t), k < line.count, let at = Self.coordinate(line[k]) else { return nil }
            return Mark(id: "dot-\(i)", at: at, colour: SegmentEffortView.colours[i % 2], text: e.label)
        }
    }

    var body: some View {
        let line = (page.line ?? []).compactMap { Self.coordinate($0) }
        Map(initialPosition: .automatic, interactionModes: [.pan, .zoom]) {
            if line.count > 1 {
                MapPolyline(coordinates: line).stroke(Color.gray, style: StrokeStyle(lineWidth: 5, lineCap: .round, lineJoin: .round))
                Annotation("Start", coordinate: line[0]) {
                    Circle().fill(.green).frame(width: 14, height: 14).overlay(Circle().stroke(.white, lineWidth: 2))
                }
                Annotation("Finish", coordinate: line[line.count - 1]) {
                    Image(systemName: "flag.checkered").font(.caption.weight(.bold)).padding(5).background(.white, in: Circle()).foregroundStyle(.black)
                }
            }
            ForEach(stops) { s in
                Annotation("", coordinate: s.at) {
                    Text(s.text).font(.caption.weight(.semibold)).monospacedDigit()
                        .padding(.horizontal, 7).padding(.vertical, 2)
                        .background(Color(.systemBackground), in: Capsule())
                        .overlay(Capsule().stroke(s.colour, lineWidth: 2))
                        .accessibilityLabel("Stopped for \(s.text)")
                }
            }
            ForEach(dots) { d in
                Annotation("", coordinate: d.at) {
                    Circle().fill(d.colour).frame(width: 16, height: 16).overlay(Circle().stroke(.white, lineWidth: 2)).accessibilityLabel(d.text)
                }
            }
        }
        .mapStyle(.standard(elevation: .flat, pointsOfInterest: .excludingAll))
    }
}

/// One value along the segment, a line for each effort, broken where a recording has nothing. Pace reads faster at the top, and stops a little
/// past the slowest 5 %, as on the web. gap: one line, green above 0 and red below.
private struct EffortChart: View {
    var page: SegmentEffortPage
    var lines: [[Double?]]
    @Binding var at: Double?
    var pace = false
    var gap = false
    var text: (Double) -> String
    @Environment(Session.self) private var session

    private struct Point: Identifiable {
        var id: String { "\(run)-\(m)" }
        var run: String
        var m: Double
        var v: Double
        var colour: Color
    }

    private var points: [Point] {
        var out: [Point] = []
        for (i, values) in lines.enumerated() {
            var run = 0
            for (k, v) in values.enumerated() where k < page.gridM.count {
                if let v {
                    out.append(Point(run: "\(i)-\(run)", m: page.gridM[k], v: v, colour: gap ? .secondary : SegmentEffortView.colours[i % 2]))
                } else {
                    run += 1
                }
            }
        }
        return out
    }

    private var cap: Double? {
        guard pace else { return nil }
        let vs = points.map(\.v).sorted()
        return vs.isEmpty ? nil : vs[min(vs.count - 1, Int(Double(vs.count) * 0.95))] * 1.15
    }

    private func value(_ i: Int) -> String {
        guard let at, let k = page.place(at: at), k < lines[i].count, let v = lines[i][k] else { return "–" }
        return text(v)
    }

    var body: some View {
        let pts = points, top = cap
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 12) {
                ForEach(Array(lines.indices), id: \.self) { i in
                    HStack(spacing: 4) {
                        if !gap {
                            Circle().fill(SegmentEffortView.colours[i % 2]).frame(width: 8, height: 8)
                            Text(page.efforts[i].label)
                        }
                        if at != nil { Text(value(i)).monospacedDigit().foregroundStyle(.primary) }
                    }
                }
                if let at { Text("at \(SegmentStats.distance(metres: at, units: session.units))") }
            }
            .font(.caption2)
            .foregroundStyle(.secondary)
            .frame(minHeight: 14)
            Chart {
                if gap {
                    ForEach(pts) { p in
                        AreaMark(x: .value("Distance", p.m), yStart: .value("Level", 0), yEnd: .value("Ahead", max(0, p.v)), series: .value("Run", "ahead-" + p.run))
                            .foregroundStyle(Color.green.opacity(0.3))
                        AreaMark(x: .value("Distance", p.m), yStart: .value("Level", 0), yEnd: .value("Behind", min(0, p.v)), series: .value("Run", "behind-" + p.run))
                            .foregroundStyle(Color.red.opacity(0.3))
                    }
                }
                ForEach(pts) { p in
                    LineMark(x: .value("Distance", p.m), y: .value("Value", top.map { min(p.v, $0) } ?? p.v), series: .value("Run", p.run))
                        .foregroundStyle(p.colour)
                        .lineStyle(StrokeStyle(lineWidth: 1.5))
                }
                if let at { RuleMark(x: .value("Distance", at)).foregroundStyle(Color.secondary.opacity(0.6)) }
            }
            .chartXSelection(value: $at)
            .chartXScale(domain: 0...(page.gridM.last ?? 1))
            .chartYScale(domain: .automatic(includesZero: gap, reversed: pace))
            .chartXAxis {
                AxisMarks(values: .automatic(desiredCount: 4)) { v in
                    AxisGridLine()
                    AxisValueLabel { if let m = v.as(Double.self) { Text(SegmentStats.distance(metres: m, units: session.units)) } }
                }
            }
            .chartYAxis {
                AxisMarks { v in
                    AxisGridLine()
                    AxisValueLabel { if let y = v.as(Double.self) { Text(text(y)) } }
                }
            }
            .frame(height: 160)
        }
    }
}
