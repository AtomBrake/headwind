import Charts
import SwiftUI

/// The weight trend, from the Today screen's Weight card: the web Weight page's graph (GET /api/v1/weight) for a week up to all time, with the
/// change over the period and the weigh-ins behind it.
struct WeightView: View {
    @Environment(Session.self) private var session
    @AppStorage("weightPeriod") private var period: WeightHistory.Period = .month
    @State private var history: WeightHistory?
    @State private var error: AppError?

    var body: some View {
        Loaded(value: history, error: error, retry: load) { history in
            ScrollView {
                VStack(spacing: 16) {
                    Picker("Period", selection: $period) {
                        ForEach(WeightHistory.Period.allCases) { Text($0.label).tag($0) }
                    }
                    .pickerStyle(.segmented)

                    if history.trend.isEmpty {
                        ContentUnavailableView("No weigh-ins yet", systemImage: "scalemass",
                                               description: Text("Log a weigh-in on the web, or set Weight to on in Settings → Apple Health. Your trend then shows here."))
                    } else {
                        CardColumns {
                            Card {
                                WeightStats(history: history)
                                WeightChart(history: history)
                                if history.raw.isEmpty {
                                    Text("No weigh-ins in this period. The trend continues from the last one.")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                            }
                            if let verdict = history.verdict {
                                VerdictCard(verdict: verdict)
                            }
                            if !history.raw.isEmpty {
                                WeighInsCard(history: history)
                            }
                        }
                    }
                }
                .padding(16)
            }
            .background(Color(.systemGroupedBackground))
            .refreshable { await load() }
        }
        .navigationTitle("Weight")
        .task(id: period) { await load() }
    }

    private func load() async {
        do throws(AppError) {
            history = try await session.load("weight", query: [URLQueryItem(name: "period", value: period.rawValue)])
            error = nil
        } catch {
            self.error = error
        }
    }
}

extension WeightHistory {
    /// A "YYYY-MM-DD" from the server as midnight here (as TodayView.title reads one), not in UTC.
    static func day(_ text: String, calendar: Calendar = .current) -> Date? {
        let parts = text.prefix(10).split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3 else { return nil }
        return calendar.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2]))
    }

    /// The trend on the period's last day: today's, unless the rider has gone back to an earlier period.
    var latestTrendKg: Double? { trend.last?.kg }
}

private struct WeightStats: View {
    var history: WeightHistory

    private var unit: String? { history.unit }

    var body: some View {
        Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 14) {
            GridRow {
                Stat(value: history.latestTrendKg.map { Units.weight(kg: $0, unit: unit) } ?? "–", caption: "Trend")
                Stat(value: history.summary.map { Units.weightChange(kg: $0.changeKg, unit: unit) } ?? "–", caption: "This period")
                Stat(value: history.summary.map { Units.weightChange(kg: $0.weeklyRateKg, unit: unit) } ?? "–", caption: "A week")
            }
            if sinceStart != nil || toGo != nil {
                GridRow {
                    if let toGo {
                        Stat(value: toGo, caption: "To goal")
                    }
                    if let sinceStart {
                        Stat(value: sinceStart.value, caption: sinceStart.caption)
                    }
                    if let rate = history.summary?.dietWeeklyRateKg, sinceStart != nil {
                        Stat(value: Units.weightChange(kg: rate, unit: unit), caption: "A week since then")
                    }
                }
            }
        }
    }

    /// How far the trend is above the goal weight; "Reached" once it's at or under it.
    private var toGo: String? {
        guard let goal = history.goalWeightKg, let trend = history.latestTrendKg else { return nil }
        guard trend > goal else { return "Reached" }
        let away = Units.weightChange(kg: trend - goal, unit: unit)
        return away.hasPrefix("+") ? String(away.dropFirst()) : away
    }

    private var sinceStart: (value: String, caption: String)? {
        guard let change = history.summary?.changeSinceDietStartKg, let start = history.dietStartDate.flatMap({ WeightHistory.day($0) }) else {
            return nil
        }
        return (Units.weightChange(kg: change, unit: unit), "Since " + start.formatted(.dateTime.day().month(.abbreviated).year()))
    }
}

/// The trend as a line and each weigh-in as a dot joined to it: green under the trend, orange over it. The goal and the milestone lines show
/// when they fall inside the weights drawn. Touch and drag to read a day.
private struct WeightChart: View {
    var history: WeightHistory
    @State private var selected: Date?

    private struct Point: Identifiable {
        var day: Date
        var value: Double
        var id: Date { day }
    }

    private struct WeighIn: Identifiable {
        var day: Date
        var value: Double
        var trend: Double?
        var id: Date { day }
    }

    private var unit: String? { history.unit }

    /// Apple Health's colour for body measurements, and clear of the green and orange weigh-ins.
    static let trendColour = Color.purple

    private func value(_ kg: Double) -> Double { Units.weightValue(kg: kg, unit: unit) }

    /// Every day of the trend, or for a long span every few days and the last: years of daily points are thousands of marks, and slow to draw.
    private var trend: [Point] {
        let days = history.trend
        let step = max(1, days.count / Self.maxTrendPoints)
        return days.indices.filter { $0 % step == 0 || $0 == days.count - 1 }
            .compactMap { i in WeightHistory.day(days[i].date).map { Point(day: $0, value: value(days[i].kg)) } }
    }

    private static let maxTrendPoints = 400

    /// The line from each weigh-in to the trend, which a few hundred dots crowd out.
    private var showsTicks: Bool { weighIns.count <= 200 }

    private var weighIns: [WeighIn] {
        history.raw.compactMap { p in
            WeightHistory.day(p.date).map { WeighIn(day: $0, value: value(p.kg), trend: p.trendKg.map(value)) }
        }
    }

    /// The weights drawn, with a little room above and below so no dot sits on the edge, and never less than 2 kg (or 4 lb) tall: a
    /// flat week drawn on 0.1 kg gridlines would make nothing look like a lot.
    private var domain: ClosedRange<Double> {
        let values = trend.map(\.value) + weighIns.map(\.value)
        guard let lo = values.min(), let hi = values.max() else { return 0...1 }
        let pad = (hi - lo) * 0.12
        let extra = max((unit == "kg" ? 2.0 : 4.0) - (hi - lo) - 2 * pad, 0) / 2
        return (lo - pad - extra)...(hi + pad + extra)
    }

    private var lines: [(value: Double, label: String, goal: Bool)] {
        var out = (history.milestones ?? []).map { (value: value($0.kg), label: $0.label, goal: false) }
        if let goal = history.goalWeightKg {
            out.append((value: value(goal), label: "Goal", goal: true))
        }
        return out.filter { domain.contains($0.value) }
    }

    private var xDomain: ClosedRange<Date> {
        let first = history.periodStart.flatMap { WeightHistory.day($0) } ?? trend.first?.day ?? .now
        let last = history.periodEnd.flatMap { WeightHistory.day($0) } ?? trend.last?.day ?? .now
        return first...max(first, last)
    }

    /// The trend point nearest the finger, and the weigh-in that day if there was one.
    private var reading: (point: Point, weighIn: WeighIn?)? {
        guard let selected, let point = trend.min(by: { abs($0.day.timeIntervalSince(selected)) < abs($1.day.timeIntervalSince(selected)) })
        else { return nil }
        return (point, weighIns.first { Calendar.current.isDate($0.day, inSameDayAs: point.day) })
    }

    var body: some View {
        Chart {
            ForEach(weighIns) { w in
                if showsTicks, let t = w.trend {
                    RuleMark(x: .value("Day", w.day), yStart: .value("Weigh-in", w.value), yEnd: .value("Trend", t))
                        .foregroundStyle(.secondary.opacity(0.35))
                        .lineStyle(StrokeStyle(lineWidth: 1))
                }
                PointMark(x: .value("Day", w.day), y: .value("Weigh-in", w.value))
                    .symbolSize(showsTicks ? 24 : 6)
                    .foregroundStyle(w.value > (w.trend ?? w.value) ? Color.orange : Color.green)
            }
            ForEach(trend) { p in
                LineMark(x: .value("Day", p.day), y: .value("Trend", p.value))
                    .interpolationMethod(.monotone)
                    .lineStyle(StrokeStyle(lineWidth: 2.5, lineCap: .round))
                    .foregroundStyle(Self.trendColour)
            }
            ForEach(lines, id: \.label) { line in
                RuleMark(y: .value("Weight", line.value))
                    .foregroundStyle(line.goal ? Color.green.opacity(0.7) : Color.secondary.opacity(0.4))
                    .lineStyle(StrokeStyle(lineWidth: 1, dash: [4, 4]))
                    .annotation(position: .top, alignment: .leading, spacing: 2) {
                        Text(line.label)
                            .font(.caption2.weight(line.goal ? .semibold : .regular))
                            .foregroundStyle(line.goal ? .green : .secondary)
                            .padding(.horizontal, 3)
                            .background(Color(.secondarySystemGroupedBackground).opacity(0.85), in: Capsule())
                    }
            }
            if let reading {
                RuleMark(x: .value("Day", reading.point.day))
                    .foregroundStyle(.secondary.opacity(0.5))
                    .annotation(position: .top, spacing: 4, overflowResolution: .init(x: .fit(to: .chart), y: .disabled)) {
                        ReadingLabel(day: reading.point.day, trend: reading.point.value, weighIn: reading.weighIn?.value, unit: unit)
                    }
            }
        }
        .chartYScale(domain: domain)
        .chartXScale(domain: xDomain)
        .chartYAxis {
            AxisMarks(position: .leading, values: .automatic(desiredCount: 5)) { value in
                AxisGridLine()
                AxisValueLabel {
                    if let v = value.as(Double.self) {
                        Text(Units.weightAxis(v, unit: unit))
                    }
                }
            }
        }
        .chartXSelection(value: $selected)
        .frame(height: 260)
        .padding(.top, 28)          // room for a reading's label above the plot
    }
}

private struct ReadingLabel: View {
    var day: Date
    var trend: Double
    var weighIn: Double?
    var unit: String?

    var body: some View {
        VStack(spacing: 1) {
            Text(day.formatted(.dateTime.weekday(.abbreviated).day().month(.abbreviated)))
                .font(.caption2)
                .foregroundStyle(.secondary)
            Text("Trend " + Units.weight(kg: kg(trend), unit: unit))
                .font(.caption.weight(.semibold))
            if let weighIn {
                Text("Weighed " + Units.weight(kg: kg(weighIn), unit: unit))
                    .font(.caption2)
            }
        }
        .monospacedDigit()
        .padding(.horizontal, 8)
        .padding(.vertical, 4)
        .background(Color(.tertiarySystemBackground), in: RoundedRectangle(cornerRadius: 6, style: .continuous))
    }

    /// Back from the chart's unit to kilograms, for Units.weight.
    private func kg(_ value: Double) -> Double { unit == "kg" ? value : value / 2.20462 }
}

/// What the last weigh-in means, in the words of the server, as the web Weight page shows it.
private struct VerdictCard: View {
    var verdict: WeightHistory.Verdict

    var body: some View {
        Card(title: "Last weigh-in" + (WeightHistory.day(verdict.date).map { " · " + $0.formatted(.dateTime.day().month(.abbreviated).year()) } ?? "")) {
            Text(verdict.headline).font(.subheadline.weight(.medium))
                .accessibilityIdentifier("weigh-in-verdict")
            ForEach(verdict.reasons ?? [], id: \.self) { reason in
                Label { Text(reason) } icon: { Image(systemName: "circle.fill").font(.system(size: 5)).foregroundStyle(.secondary) }
                    .font(.subheadline)
            }
            if let trend = verdict.trend {
                Text(trend).font(.caption).foregroundStyle(.secondary)
            }
        }
    }
}

/// The period's weigh-ins, newest first, each with the change since the one before and where it came from.
private struct WeighInsCard: View {
    var history: WeightHistory

    /// A year of daily weigh-ins is 365 rows: the newest are what matter here, and the web Weight page lists every one.
    private static let shown = 60

    private static let sources = ["manual": "Entered by hand", "settings": "Entered in Settings", "backfill": "Backfill",
                                  "homeassistant": "Scale (Home Assistant)", "garmin": "Scale (Garmin)", "apple_health": "Apple Health"]

    private var newest: [WeightHistory.WeighIn] { Array(history.raw.reversed().prefix(Self.shown)) }

    var body: some View {
        Card(title: "Weigh-ins") {
            ForEach(newest) { w in
                HStack(alignment: .firstTextBaseline) {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(WeightHistory.day(w.date).map(Self.dayText) ?? w.date)
                            .font(.subheadline)
                        Text(source(w))
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    Spacer()
                    VStack(alignment: .trailing, spacing: 1) {
                        Text(Units.weight(kg: w.kg, unit: history.unit))
                            .font(.subheadline.weight(.medium))
                        if let change = w.changeKg {
                            Text(Units.weightChange(kg: change, unit: history.unit))
                                .font(.caption)
                                .foregroundStyle(change > 0 ? .orange : change < 0 ? .green : .secondary)
                        }
                    }
                    .monospacedDigit()
                }
            }
            if history.raw.count > Self.shown {
                Text("This is the newest \(Self.shown) of \(history.raw.count). The Weight page on the web shows all of them.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
    }

    private func source(_ w: WeightHistory.WeighIn) -> String {
        let src = w.source ?? "manual"
        if src == "garmin" && w.scale != true { return "Entered in Garmin" }
        return Self.sources[src] ?? src
    }

    /// "Mon 3 Nov", with the year when it isn't this one (as the web page has it).
    private static func dayText(_ day: Date) -> String {
        let thisYear = Calendar.current.isDate(day, equalTo: .now, toGranularity: .year)
        return thisYear ? day.formatted(.dateTime.weekday(.abbreviated).day().month(.abbreviated))
                        : day.formatted(.dateTime.weekday(.abbreviated).day().month(.abbreviated).year())
    }
}
