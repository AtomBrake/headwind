import SwiftUI
import WidgetKit

// The Home and Lock Screen widgets: today's calories and water, and the week's totals. WidgetLoader (Shared/WidgetFigures.swift) works out
// what they show.

private extension Color {
    /// The app's orange, from the extension's own asset catalogue. `Color.accentColor` is the system's blue in a widget.
    static let headwind = Color("AccentColor")
}

struct FiguresEntry<Figures: Equatable & Sendable>: TimelineEntry {
    var date: Date
    var content: WidgetContent<Figures>
}

struct FiguresProvider<Figures: Equatable & Sendable>: TimelineProvider {
    var sample: Figures
    var load: @Sendable () async -> WidgetContent<Figures>

    /// The gallery's preview, and what iOS blurs while the first figures load.
    func placeholder(in context: Context) -> FiguresEntry<Figures> {
        FiguresEntry(date: .now, content: .figures(sample, at: .now, old: false, units: Locale.current.measurementSystem == .metric ? "metric" : "imperial"))
    }

    func getSnapshot(in context: Context, completion: @escaping @Sendable (FiguresEntry<Figures>) -> Void) {
        if context.isPreview { return completion(placeholder(in: context)) }
        Task { completion(FiguresEntry(date: .now, content: await load())) }
    }

    func getTimeline(in context: Context, completion: @escaping @Sendable (Timeline<FiguresEntry<Figures>>) -> Void) {
        Task {
            let content = await load()
            let now = Date.now
            var entries = [FiguresEntry(date: now, content: content)]
            // iOS may not ask again for a while: from midnight, figures from the day before say when they're from.
            if let midnight = WidgetLoader.midnight(after: now) { entries.append(FiguresEntry(date: midnight, content: content.aged)) }
            completion(Timeline(entries: entries, policy: .after(WidgetLoader.next(after: now, current: content.isCurrent))))
        }
    }
}

struct FoodWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: WidgetKind.food, provider: FiguresProvider(
            sample: FoodFigures(eaten: 1380, goal: 2200, left: 820, waterMl: 1250, waterGoalMl: 2000), load: { await WidgetLoader().food() })) { entry in
                FiguresView(entry: entry, name: "Calories", symbol: "fork.knife") { FoodView(figures: $0, old: $1) }
                    .widgetURL(AppLink.today)
            }
            .configurationDisplayName("Calories and water")
            .description("What you've eaten and drunk today, against your goals.")
            .supportedFamilies([.systemSmall, .systemMedium, .accessoryCircular, .accessoryRectangular, .accessoryInline])
    }
}

struct WeekWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: WidgetKind.week, provider: FiguresProvider(
            sample: WeekFigures(title: "This week", groups: [
                .init(key: "ride", label: "Cycling", hasDistance: true, count: 3, distanceM: 112_000, movingS: 16_200),
                .init(key: "foot", label: "On foot", hasDistance: true, count: 2, distanceM: 14_500, movingS: 5_400),
            ]), load: { await WidgetLoader().week() })) { entry in
                FiguresView(entry: entry, name: "Week", symbol: "chart.bar") { figures, old, units in
                    WeekView(figures: figures, old: old, units: Units(system: units))
                }
                .widgetURL(AppLink.overview)
            }
            .configurationDisplayName("Week's totals")
            .description("Your time, activities and distance by sport this week.")
            .supportedFamilies([.systemSmall, .systemMedium, .accessoryRectangular, .accessoryInline])
    }
}

/// The figures, or the message in their place.
private struct FiguresView<Figures: Equatable & Sendable, Content: View>: View {
    var entry: FiguresEntry<Figures>
    var name: String
    var symbol: String
    @ViewBuilder var content: (Figures, String?, String?) -> Content
    @Environment(\.widgetFamily) private var family

    var body: some View {
        Group {
            switch entry.content {
            case .figures(let figures, let at, let old, let units):
                content(figures, old ? WidgetLoader.time(of: at, now: entry.date) : nil, units)
            case .message(let message):
                MessageView(message: message, name: name)
            }
        }
        .containerBackground(for: .widget) { family.isAccessory ? Color.clear : Color(.systemBackground) }
    }
}

extension FiguresView {
    init(entry: FiguresEntry<Figures>, name: String, symbol: String, @ViewBuilder content: @escaping (Figures, String?) -> Content) {
        self.init(entry: entry, name: name, symbol: symbol) { figures, old, _ in content(figures, old) }
    }
}

private extension WidgetFamily {
    var isAccessory: Bool { [.accessoryCircular, .accessoryRectangular, .accessoryInline].contains(self) }
}

private struct MessageView: View {
    var message: WidgetMessage
    var name: String
    @Environment(\.widgetFamily) private var family

    var body: some View {
        switch family {
        case .accessoryInline:
            Label(message.title, systemImage: message.symbol)
        case .accessoryCircular:
            ZStack {
                AccessoryWidgetBackground()
                Image(systemName: message.symbol).font(.title3)
            }
            .accessibilityElement()
            .accessibilityLabel("\(name): \(message.title). \(message.detail)")
        case .accessoryRectangular:
            VStack(alignment: .leading, spacing: 1) {
                Label(message.title, systemImage: message.symbol).font(.headline)
                Text(message.detail).font(.caption).foregroundStyle(.secondary)
            }
            .minimumScaleFactor(0.8)
            .frame(maxWidth: .infinity, alignment: .leading)
        default:
            VStack(alignment: .leading, spacing: 6) {
                Image(systemName: message.symbol).font(.title2).foregroundStyle(Color.headwind)
                Spacer(minLength: 0)
                Text(message.title).font(.headline)
                Text(message.detail).font(.caption).foregroundStyle(.secondary)
            }
            .minimumScaleFactor(0.8)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        }
    }
}

/// "as of 21:40", for figures the server hasn't confirmed since.
private struct OldLabel: View {
    var time: String

    var body: some View {
        Label("as of \(time)", systemImage: "wifi.slash")
            .font(.caption2)
            .foregroundStyle(.secondary)
            .lineLimit(1)
            .minimumScaleFactor(0.8)
    }
}

private struct FoodView: View {
    var figures: FoodFigures
    var old: String?
    @Environment(\.widgetFamily) private var family

    private var tint: Color { figures.isOver ? .orange : .headwind }

    var body: some View {
        switch family {
        case .accessoryInline:
            Label([figures.caloriesLine, old].compactMap { $0 }.joined(separator: " · "), systemImage: "fork.knife")
        case .accessoryCircular:
            Gauge(value: figures.caloriesShare) {
                old.map { Text($0) } ?? Text(figures.left == nil ? "kcal" : figures.isOver ? "over" : "left")
            } currentValueLabel: {
                Text(Units.whole(abs(figures.left ?? figures.eaten)))
            }
            .gaugeStyle(.accessoryCircular)
            .accessibilityElement()
            .accessibilityLabel(figures.caloriesLine + (old.map { ", as of \($0)" } ?? ""))
        case .accessoryRectangular:
            VStack(alignment: .leading, spacing: 2) {
                Label(figures.caloriesLine, systemImage: "fork.knife").font(.headline).widgetAccentable()
                Label(figures.waterLine, systemImage: "drop.fill")
                if let old { OldLabel(time: old) } else { ProgressView(value: figures.caloriesShare) }
            }
            .lineLimit(1)
            .minimumScaleFactor(0.7)
            .frame(maxWidth: .infinity, alignment: .leading)
        case .systemMedium:
            HStack(spacing: 20) {
                ring.frame(width: 110)
                VStack(alignment: .leading, spacing: 8) {
                    row("Eaten", "\(Units.whole(figures.eaten)) kcal")
                    if let goal = figures.goal { row("Goal", "\(Units.whole(goal)) kcal") }
                    water
                    if let old { OldLabel(time: old) }
                }
            }
        default:
            VStack(alignment: .leading, spacing: 8) {
                ring.frame(maxWidth: .infinity)
                water
                if let old { OldLabel(time: old) }
            }
        }
    }

    private var ring: some View {
        ZStack {
            Circle().stroke(tint.opacity(0.15), lineWidth: 9)
            Circle()
                .trim(from: 0, to: figures.caloriesShare)
                .stroke(tint, style: StrokeStyle(lineWidth: 9, lineCap: .round))
                .rotationEffect(.degrees(-90))
                .widgetAccentable()
            VStack(spacing: 0) {
                Text(Units.whole(abs(figures.left ?? figures.eaten))).font(.headline).monospacedDigit()
                Text(figures.left == nil ? "kcal" : figures.isOver ? "kcal over" : "kcal left").font(.caption2).foregroundStyle(.secondary)
            }
            .minimumScaleFactor(0.6)
            .padding(12)
        }
        .padding(4)
        .accessibilityElement()
        .accessibilityLabel("Calories: \(figures.caloriesLine)")
    }

    private var water: some View {
        VStack(alignment: .leading, spacing: 3) {
            Label(figures.waterLine, systemImage: "drop.fill")
                .font(.caption)
                .monospacedDigit()
                .lineLimit(1)
                .minimumScaleFactor(0.7)
            ProgressView(value: figures.waterShare).tint(.cyan)
        }
        .accessibilityElement()
        .accessibilityLabel("Water: \(figures.waterLine)")
    }

    private func row(_ caption: String, _ value: String) -> some View {
        HStack {
            Text(caption).foregroundStyle(.secondary)
            Spacer()
            Text(value).monospacedDigit()
        }
        .font(.subheadline)
        .lineLimit(1)
        .minimumScaleFactor(0.8)
    }
}

private struct WeekView: View {
    var figures: WeekFigures
    var old: String?
    var units: Units
    @Environment(\.widgetFamily) private var family

    private var time: String { Units.duration(seconds: figures.movingS) }

    var body: some View {
        switch family {
        case .accessoryInline:
            Label(figures.count == 0 ? "No activities this week" : [time, figures.countLine, old].compactMap { $0 }.joined(separator: " · "),
                  systemImage: "chart.bar.fill")
        case .accessoryRectangular:
            VStack(alignment: .leading, spacing: 1) {
                Text(old.map { "\(figures.title) · as of \($0)" } ?? figures.title).font(.caption2).foregroundStyle(.secondary)
                if figures.count == 0 {
                    Text("No activities yet").font(.headline)
                } else {
                    Text("\(time) · \(figures.countLine)").font(.headline).widgetAccentable()
                    if let first = figures.groups.first {
                        Label("\(first.label) \(first.amount(units))", systemImage: ActivitySport.groupImage(first.key))
                    }
                }
            }
            .lineLimit(1)
            .minimumScaleFactor(0.7)
            .frame(maxWidth: .infinity, alignment: .leading)
        default:
            VStack(alignment: .leading, spacing: 6) {
                Text(figures.title).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                if figures.count == 0 {
                    Spacer(minLength: 0)
                    Text("No activities yet").font(.headline)
                    Spacer(minLength: 0)
                } else {
                    summary
                    Spacer(minLength: 0)
                    ForEach(figures.groups.prefix(family == .systemSmall ? 2 : 3)) { group in
                        row(group)
                    }
                }
                if let old { OldLabel(time: old) }
            }
            .lineLimit(1)
            .minimumScaleFactor(0.7)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
    }

    @ViewBuilder private var summary: some View {
        if family == .systemSmall {
            VStack(alignment: .leading, spacing: 0) {
                Text(time).font(.title2.bold()).monospacedDigit()
                Text(figures.countLine).font(.caption).foregroundStyle(.secondary)
            }
        } else {
            HStack(alignment: .firstTextBaseline) {
                Text(time).font(.title2.bold()).monospacedDigit()
                Text(figures.countLine).font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    private func row(_ group: WeekFigures.Group) -> some View {
        HStack(spacing: 6) {
            Image(systemName: ActivitySport.groupImage(group.key)).foregroundStyle(Color.headwind).frame(width: 18)
            if family != .systemSmall {
                Text(group.label)
                Spacer()
                if group.hasDistance { Text(Units.duration(seconds: group.movingS)).foregroundStyle(.secondary) }
            }
            Text(group.amount(units)).monospacedDigit()
        }
        .font(.subheadline)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(group.label): \(group.amount(units))")
    }
}
