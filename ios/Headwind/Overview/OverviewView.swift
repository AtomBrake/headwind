import Charts
import SwiftUI

struct OverviewView: View {
    @Environment(Session.self) private var session
    @State private var overview: Overview?
    @State private var error: AppError?
    @State private var period: Overview.Period = .week

    var body: some View {
        NavigationStack {
            Loaded(value: overview, error: error, retry: load) { overview in
                ScrollView {
                    VStack(spacing: 16) {
                        Picker("Period", selection: $period) {
                            ForEach(Overview.Period.allCases) { Text(overview.title(for: $0)).tag($0) }
                        }
                        .pickerStyle(.segmented)
                        if let caption = overview.caption(for: period) {
                            Text(caption)
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }

                        if overview.groups.isEmpty {
                            ContentUnavailableView("No activities yet", systemImage: "chart.bar",
                                                   description: Text("Record an activity, or import your history on the web. The totals then show here."))
                        }
                        CardColumns {
                            ForEach(overview.groups) { group in
                                GroupCard(group: group, totals: group.totals[period.rawValue], units: session.units)
                            }
                            if let recovery = overview.recovery {
                                RecoveryCard(recovery: recovery)
                            }
                        }
                        if !overview.groups.isEmpty {
                            SportsChart(weeks: overview.weeklyAll, groups: overview.groups, units: session.units)
                        }
                    }
                    .padding(16)
                }
                .background(Color(.systemGroupedBackground))
                .refreshable { await load() }
            }
            .navigationTitle("Overview")
            .trainingSwitch()
        }
        .task { await load() }
    }

    private func load() async {
        do throws(AppError) {
            overview = try await session.load("overview")
            error = nil
            WidgetFeed.reloadWeek()
        } catch {
            self.error = error
        }
    }
}

/// One sport group's totals for the period: distance and its average speed or pace only where the group has a distance.
private struct GroupCard: View {
    var group: Overview.SportGroup
    var totals: Overview.GroupTotals?
    var units: Units

    var body: some View {
        let t = totals ?? Overview.GroupTotals(count: 0, distanceM: 0, movingS: 0, elevM: 0, calories: 0)
        let hasDistance = group.hasDistance ?? true
        let swim = group.key == "swim"
        Card {
            Label(group.label, systemImage: ActivitySport.groupImage(group.key))
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(.secondary)
            Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 14) {
                GridRow {
                    if hasDistance {
                        Stat(value: swim ? units.distance(metres: t.distanceM, sport: .poolSwim) : units.distance(metres: t.distanceM),
                             caption: "Distance")
                    }
                    Stat(value: "\(t.count)", caption: t.count == 1 ? "Activity" : "Activities")
                }
                GridRow {
                    Stat(value: Units.duration(seconds: t.movingS), caption: "Time")
                    if hasDistance, t.movingS > 0, let rate = units.rate(metresPerSecond: t.distanceM / t.movingS, style: group.style) {
                        Stat(value: rate, caption: group.style == "speed" ? "Avg speed" : "Avg pace")
                    } else {
                        Stat(value: Units.whole(t.calories), caption: "Calories")
                    }
                }
                if group.key == "ride" || group.key == "foot" {
                    GridRow {
                        Stat(value: units.elevation(metres: t.elevM), caption: "Climbing")
                        Stat(value: Units.whole(t.calories), caption: "Calories")
                    }
                }
            }
        }
    }
}

/// The last 12 weeks: one sport group by distance (or time, for one without), or every sport stacked by time, since a swim's metres and a
/// ride's miles don't add up.
private struct SportsChart: View {
    var weeks: [Overview.WeekAll]
    var groups: [Overview.SportGroup]
    var units: Units
    @State private var choice = "all"

    private static let palette: [Color] = [.accentColor, .purple, .cyan, .green, .orange, .pink, .yellow, .gray]

    private var chosen: Overview.SportGroup? { groups.first { $0.key == choice } }
    private var byDistance: Bool { chosen.map { $0.hasDistance ?? true } ?? false }

    private var unitLabel: String {
        if !byDistance { return "hours" }
        if chosen?.key == "swim" { return units.metric ? "m" : "yd" }
        return units.metric ? "km" : "mi"
    }

    private func value(_ w: Overview.GroupWeek, key: String) -> Double {
        guard byDistance else { return w.movingS / 3600 }
        if key == "swim" { return units.metric ? w.distanceM : w.distanceM / 0.9144 }
        return units.metric ? w.distanceM / 1000 : w.distanceM / 1609.344
    }

    private struct Bar: Identifiable {
        var week: String
        var current: Bool
        var label: String
        var value: Double
        var id: String { "\(week)|\(label)" }
    }

    /// The groups with a bar in the chart: the key lists these and no others.
    private var shown: [Overview.SportGroup] {
        (chosen.map { [$0] } ?? groups).filter { group in
            weeks.contains { week in week.by[group.key].map { value($0, key: group.key) > 0 } ?? false }
        }
    }

    /// Colours go in turn to the groups with something in these weeks, so they do not repeat because of a sport from years ago.
    private func colour(_ group: Overview.SportGroup) -> Color {
        let recent = groups.filter { g in weeks.contains { week in week.by[g.key].map { $0.movingS > 0 || $0.distanceM > 0 } ?? false } }
        return Self.palette[(recent.firstIndex { $0.key == group.key } ?? 0) % Self.palette.count]
    }

    private var bars: [Bar] {
        let keys = shown.map(\.key)
        return weeks.flatMap { week in
            keys.compactMap { key in
                guard let w = week.by[key] else { return nil }
                return Bar(week: week.label, current: week.current, label: groups.first { $0.key == key }?.label ?? key, value: value(w, key: key))
            }
        }
    }

    private var labelled: Set<String> {
        Set(weeks.reversed().enumerated().filter { $0.offset % 3 == 0 }.map(\.element.label))
    }

    var body: some View {
        Card {
            HStack {
                Text("Last 12 weeks · \(unitLabel)")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(.secondary)
                Spacer()
                Picker("Sport", selection: $choice) {
                    Text("Every sport").tag("all")
                    ForEach(groups) { Text($0.label).tag($0.key) }
                }
                .pickerStyle(.menu)
            }
            Group {
                // Without a bar there is no scale of hours or distance, and then the last date had no room at the right edge
                if shown.isEmpty { chart.chartYScale(domain: 0...1) } else { chart }
            }
            .frame(height: 200)
        }
    }

    private var chart: some View {
        Chart(bars) { bar in
            BarMark(x: .value("Week", bar.week), y: .value(byDistance ? "Distance" : "Time", bar.value))
                .foregroundStyle(by: .value("Sport", bar.label))
                .opacity(bar.current ? 1 : 0.6)
                .cornerRadius(3)
        }
        .chartForegroundStyleScale(domain: shown.map(\.label), range: shown.map(colour))
        .chartLegend(chosen == nil && groups.count > 1 && !shown.isEmpty ? .visible : .hidden)
        .chartXScale(domain: weeks.map(\.label))       // a week without activities keeps its place
        .chartXAxis {
            // Every third week, counted back from this one: twelve "27 Jul"s don't fit across a phone.
            AxisMarks { value in
                if let label = value.as(String.self), labelled.contains(label) {
                    AxisValueLabel(collisionResolution: .disabled)
                }
            }
        }
    }
}

private struct RecoveryCard: View {
    var recovery: Overview.Recovery

    var body: some View {
        Card(title: recoveryTitle) {
            if let readiness = recovery.shownReadiness {
                ReadinessView(score: readiness, word: recovery.readinessWord, reasons: recovery.readinessReasons ?? [])
            }
            Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 14) {
                ForEach(Array(stride(from: 0, to: stats.count, by: 3)), id: \.self) { start in
                    GridRow {
                        ForEach(stats[start..<min(start + 3, stats.count)], id: \.caption) { stat in
                            Stat(value: stat.value, caption: stat.caption)
                        }
                    }
                }
            }
            if let vitals = recovery.vitals, !vitals.isEmpty {
                Divider()
                VitalsView(vitals: vitals)
            }
            if let source = sourceLine {
                Text(source).font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    /// Only the figures the day has, three to a row: Apple Health has no sleep score or body battery, so a rider on it alone sees no dashes.
    private var stats: [(value: String, caption: String)] {
        var out: [(value: String, caption: String)] = []
        if let v = recovery.restingHR { out.append(("\(Units.whole(v)) bpm", "Resting HR")) }
        // Apple's HRV is SDNN through the day, Garmin's RMSSD overnight: the numbers aren't comparable, so say whose it is.
        if let v = recovery.hrv { out.append(("\(Units.whole(v)) ms", recovery.hrvKind == "sdnn" ? "HRV (SDNN)" : "HRV")) }
        if let v = recovery.sleepHours { out.append((Units.duration(seconds: v * 3600), "Sleep")) }
        if recovery.sleepScore != nil { out.append((Units.whole(recovery.sleepScore), "Sleep score")) }
        if recovery.bodyBattery != nil { out.append((Units.whole(recovery.bodyBattery), "Body battery")) }
        if recovery.steps != nil { out.append((Units.whole(recovery.steps), "Steps")) }
        return out
    }

    private var sourceLine: String? {
        switch recovery.source {
        case "apple_health": "From Apple Health"
        case "apple_health+garmin": "From Garmin and Apple Health"
        default: nil
        }
    }

    /// The server's date is a local calendar day, so it's read as midnight here (as TodayView.title does), not in UTC.
    private var recoveryTitle: String {
        guard let s = recovery.date else { return "Recovery" }
        let title = TodayView.title(for: s)
        return title == "Today" ? "Recovery · today" : "Recovery · \(title)"
    }
}

/// Headwind's own readiness figure: a ring with the colours of the web dashboard, and what moved it. The name tells whose figure it is, because
/// it is not Garmin's Body Battery.
private struct ReadinessView: View {
    var score: Double
    var word: String?
    var reasons: [String]

    private var tint: Color { score < 40 ? .red : score < 60 ? .orange : .green }

    var body: some View {
        HStack(alignment: .top, spacing: 14) {
            Gauge(value: min(max(score, 0), 100), in: 0...100) { EmptyView() } currentValueLabel: {
                Text(Units.whole(score)).monospacedDigit()
            }
            .gaugeStyle(.accessoryCircularCapacity)
            .tint(tint)
            VStack(alignment: .leading, spacing: 4) {
                Text(word.map { "Readiness: \($0)" } ?? "Readiness").font(.subheadline.weight(.semibold))
                ForEach(reasons, id: \.self) { Text($0).font(.caption) }
                Text("From Headwind. A usual day is 70. This is not a medical measurement.").font(.caption2).foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel((["Readiness \(Units.whole(score)) of 100", word].compactMap { $0 } + reasons + ["From Headwind"]).joined(separator: ". "))
        .accessibilityIdentifier("readiness")
    }
}

/// The vitals of the night, each with a note when it is out of the athlete's usual range.
private struct VitalsView: View {
    var vitals: [Overview.Recovery.Vital]

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Vitals in the night").font(.caption.weight(.semibold)).foregroundStyle(.secondary)
            ForEach(vitals) { v in
                HStack(alignment: .firstTextBaseline) {
                    Text(v.label)
                    Spacer()
                    VStack(alignment: .trailing, spacing: 1) {
                        Text(v.text).monospacedDigit()
                        if let unusual = v.unusual {
                            Text(unusual == "high" ? "Above your usual range" : "Below your usual range").font(.caption).foregroundStyle(.caution)
                        }
                    }
                }
                .font(.subheadline)
                .accessibilityElement(children: .combine)
            }
            if vitals.contains(where: { $0.unusual != nil }) {
                Text("One unusual night has many possible causes. These figures are not a diagnosis.").font(.caption2).foregroundStyle(.secondary)
            }
        }
    }
}
