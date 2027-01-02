import Charts
import SwiftUI

/// The web activity page's "Same route" card (templates/_matched.html): the other times this way, the same start, finish and roads, by moving
/// time. ActivityDetailView loads it after the activity, as the web page does, since it can take a moment (`load`), and shows it only when
/// someone has been this way before. A row opens that time's activity.
struct SameRouteCard: View {
    var route: SameRoute
    /// The friend whose activity this is, nil for your own.
    var friend: String?
    /// An activity opened from here was deleted: the times change.
    var onChange: () -> Void

    /// GET /api/v1/activities/<id>/matched (api 8): nil when it has no route, nobody else has been that way, the server is older, or it fails.
    static func load(_ activityID: String, using session: Session) async -> SameRoute? {
        guard session.info?.hasSameRoute == true else { return nil }
        return try? await session.load(ActivityPath.of(activityID) + "/matched", as: SameRouteReply.self).matched
    }

    var body: some View {
        let m = route
        Card(title: "Same route") {
            VStack(alignment: .leading, spacing: 12) {
                Text("\(m.total) times since \(SameRouteDates.short(m.first)), by moving time")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                HStack(alignment: .top, spacing: 16) {
                    Stat(value: Self.ordinal(m.rank), caption: "quickest of \(m.total)")
                    if let delta = m.deltaS, let median = m.medianS {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(Self.gap(delta))
                                .font(.title3.weight(.semibold))
                                .monospacedDigit()
                                .foregroundStyle(delta < 0 ? .good : delta > 0 ? .red : .primary)
                            Text("vs \(Self.lastTimes(m.recentCount, of: friend)) (\(m.recentCount == 1 ? "" : "typical ")\(Units.clock(seconds: median)))")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        Stat(value: "\(m.wins) of \(m.recentCount)", caption: "beaten")
                    } else {
                        Stat(value: "First", caption: "time this way")
                    }
                }
                TimesChart(points: m.series)
                Text("\(m.rank == 1 ? "Next quickest" : "Quickest"): \(Units.clock(seconds: m.best.movingS)) on \(SameRouteDates.short(m.best.date))")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                if !m.recent.isEmpty {
                    DisclosureGroup(Self.listTitle(m, of: friend)) {
                        VStack(alignment: .leading, spacing: 0) {
                            ForEach(Array(m.recent.enumerated()), id: \.element.id) { i, other in
                                if i > 0 { Divider().padding(.vertical, 8) }
                                NavigationLink {
                                    ActivityDetailView(item: ActivityItem(id: other.id, name: other.name, sport: other.sport, date: other.date)) { _ in
                                        onChange()
                                    }
                                } label: {
                                    row(other, this: m.series.first { $0.current }?.movingS)
                                }
                                .buttonStyle(.plain)
                            }
                        }
                        .padding(.top, 8)
                    }
                    .font(.subheadline)
                }
            }
        }
        .accessibilityIdentifier("same-route-card")
    }

    private func row(_ other: SameRoute.Other, this: Double?) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            VStack(alignment: .leading, spacing: 2) {
                Text(other.name ?? "Activity").font(.subheadline).lineLimit(1)
                Text([SameRouteDates.short(other.date), other.wind].compactMap { $0 }.joined(separator: " · "))
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: 8)
            VStack(alignment: .trailing, spacing: 2) {
                Text(Units.clock(seconds: other.movingS)).font(.subheadline.weight(.semibold)).monospacedDigit()
                if let this {
                    Text(Self.gap(other.movingS - this) + " vs this").font(.caption).monospacedDigit().foregroundStyle(.secondary)
                }
            }
            Image(systemName: "chevron.right").font(.caption2).foregroundStyle(.tertiary)
        }
        .contentShape(Rectangle())
    }

    /// "your last 5" or "your last time", or "Sam's last 5" on a friend's activity, as the web card says it.
    static func lastTimes(_ n: Int, of friend: String?) -> String {
        "\(friend.map { "\($0)'s" } ?? "your") \(n == 1 ? "last time" : "last \(n)")"
    }

    /// Above the list: "Your last 5 here, newest first", or "Since then, newest first" for the first time this way.
    static func listTitle(_ m: SameRoute, of friend: String?) -> String {
        let order = m.recent.count > 1 ? ", newest first" : ""
        guard m.recentCount > 0 else { return "Since then\(order)" }
        let times = lastTimes(m.recentCount, of: friend)
        return "\(friend == nil ? "Y\(times.dropFirst())" : times) here\(order)"
    }

    /// 1st, 2nd, 3rd, 4th ... 11th, 12th, 13th, 21st.
    static func ordinal(_ n: Int) -> String {
        let suffix = (11...13).contains(n % 100) ? "th" : [1: "st", 2: "nd", 3: "rd"][n % 10] ?? "th"
        return "\(n)\(suffix)"
    }

    /// "−1:10" quicker, "+0:45" slower, "±0:00" the same, as the web card writes it.
    static func gap(_ seconds: Double) -> String {
        (seconds > 0 ? "+" : seconds < 0 ? "−" : "±") + Units.clock(seconds: abs(seconds))
    }
}

/// Each time's moving time by date, this one picked out, as the web card's chart.
private struct TimesChart: View {
    var points: [SameRoute.Point]

    var body: some View {
        Chart(points) { p in
            if let day = SameRouteDates.day(p.date) {
                PointMark(x: .value("Date", day), y: .value("Moving time", p.movingS / 60))
                    .foregroundStyle(p.current ? Color.accentColor : Color.secondary.opacity(0.6))
                    .symbolSize(p.current ? 90 : 30)
            }
        }
        .dateAxis(points.compactMap { SameRouteDates.day($0.date) })
        .chartYAxisLabel("min")
        .frame(height: 140)
    }
}

private enum SameRouteDates {
    static func day(_ text: String) -> Date? {
        let parts = text.prefix(10).split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3 else { return nil }
        return Calendar.current.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2]))
    }

    static func short(_ text: String) -> String {
        day(text)?.formatted(.dateTime.day().month(.abbreviated).year(.twoDigits)) ?? String(text.prefix(10))
    }
}
