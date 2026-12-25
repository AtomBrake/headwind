import SwiftUI
import WidgetKit

/// The complications of the Watch: one opens the app to start a recording, and two show the calories of today and the time of the week. They ask
/// the server themselves with the token of the Watch, thus they work without the phone (WidgetLoader, Shared/WidgetFigures.swift).
@main
struct HeadwindWatchWidgets: WidgetBundle {
    var body: some Widget {
        StartComplication()
        CaloriesComplication()
        WeekComplication()
    }
}

private extension Color {
    static let headwind = Color("AccentColor")
}

private extension WidgetLoader {
    static let watch = WidgetLoader(pairing: { KeychainPairingStore.watch.read() })
}

// MARK: - Start

private struct StillEntry: TimelineEntry { var date: Date }

/// Nothing in it changes.
private struct StillProvider: TimelineProvider {
    func placeholder(in context: Context) -> StillEntry { StillEntry(date: .now) }
    func getSnapshot(in context: Context, completion: @escaping @Sendable (StillEntry) -> Void) { completion(StillEntry(date: .now)) }
    func getTimeline(in context: Context, completion: @escaping @Sendable (Timeline<StillEntry>) -> Void) {
        completion(Timeline(entries: [StillEntry(date: .now)], policy: .never))
    }
}

struct StartComplication: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: WidgetKind.start, provider: StillProvider()) { _ in
            StartFace().containerBackground(.clear, for: .widget)
        }
        .configurationDisplayName("Record")
        .description("Opens Headwind to start a recording.")
        .supportedFamilies([.accessoryCircular, .accessoryCorner, .accessoryRectangular, .accessoryInline])
    }
}

private struct StartFace: View {
    @Environment(\.widgetFamily) private var family

    var body: some View {
        switch family {
        case .accessoryInline:
            Label("Record in Headwind", systemImage: "record.circle")
        case .accessoryRectangular:
            Label("Record in Headwind", systemImage: "record.circle").font(.headline).widgetAccentable()
                .frame(maxWidth: .infinity, alignment: .leading)
        case .accessoryCorner:
            Image(systemName: "record.circle").font(.title).foregroundStyle(Color.headwind).widgetAccentable()
                .widgetLabel("Record")
        default:
            ZStack {
                AccessoryWidgetBackground()
                Image(systemName: "record.circle").font(.title).foregroundStyle(Color.headwind).widgetAccentable()
            }
            .accessibilityElement()
            .accessibilityLabel("Record in Headwind")
        }
    }
}

// MARK: - Figures

private struct FiguresEntry<Figures: Equatable & Sendable>: TimelineEntry {
    var date: Date
    var content: WidgetContent<Figures>
}

private struct FiguresProvider<Figures: Equatable & Sendable>: TimelineProvider {
    var sample: Figures
    var load: @Sendable () async -> WidgetContent<Figures>

    func placeholder(in context: Context) -> FiguresEntry<Figures> {
        FiguresEntry(date: .now, content: .figures(sample, at: .now, old: false, units: nil))
    }

    func getSnapshot(in context: Context, completion: @escaping @Sendable (FiguresEntry<Figures>) -> Void) {
        if context.isPreview { return completion(placeholder(in: context)) }
        Task { completion(FiguresEntry(date: .now, content: await load())) }
    }

    /// As on the iPhone: from midnight, the figures of the day before show their time.
    func getTimeline(in context: Context, completion: @escaping @Sendable (Timeline<FiguresEntry<Figures>>) -> Void) {
        Task {
            let content = await load(), now = Date.now
            var entries = [FiguresEntry(date: now, content: content)]
            if let midnight = WidgetLoader.midnight(after: now) { entries.append(FiguresEntry(date: midnight, content: content.aged)) }
            completion(Timeline(entries: entries, policy: .after(WidgetLoader.next(after: now, current: content.isCurrent))))
        }
    }
}

struct CaloriesComplication: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: WidgetKind.food, provider: FiguresProvider(
            sample: FoodFigures(eaten: 1380, goal: 2200, left: 820, waterMl: 1250, waterGoalMl: 2000), load: { await WidgetLoader.watch.food() })) { entry in
                Face(entry: entry, name: "Calories") { figures, old in
                    FaceText(symbol: "fork.knife", value: Units.whole(abs(figures.left ?? figures.eaten)),
                             unit: figures.left == nil ? "kcal" : figures.isOver ? "over" : "left", line: figures.caloriesLine,
                             second: figures.waterLine, share: figures.caloriesShare, old: old)
                }
            }
            .configurationDisplayName("Calories")
            .description("Your calories today, compared with your goal.")
            .supportedFamilies([.accessoryCircular, .accessoryCorner, .accessoryRectangular, .accessoryInline])
    }
}

struct WeekComplication: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: WidgetKind.week, provider: FiguresProvider(
            sample: WeekFigures(title: "This week", groups: [.init(key: "ride", label: "Cycling", hasDistance: true, count: 3, distanceM: 112_000, movingS: 16_200)]),
            load: { await WidgetLoader.watch.week() })) { entry in
                Face(entry: entry, name: "Week") { figures, old in
                    FaceText(symbol: "chart.bar.fill", value: figures.hours, unit: "week", line: Units.duration(seconds: figures.movingS),
                             second: figures.count == 0 ? "No activities yet" : figures.countLine, share: nil, old: old)
                }
            }
            .configurationDisplayName("Week's time")
            .description("Your time and activities this week.")
            .supportedFamilies([.accessoryCircular, .accessoryCorner, .accessoryRectangular, .accessoryInline])
    }
}

/// The figures, or the message in their place.
private struct Face<Figures: Equatable & Sendable>: View {
    var entry: FiguresEntry<Figures>
    var name: String
    var text: (Figures, String?) -> FaceText
    @Environment(\.widgetFamily) private var family

    var body: some View {
        Group {
            switch entry.content {
            case .figures(let figures, let at, let old, _):
                text(figures, old ? WidgetLoader.time(of: at, now: entry.date) : nil)
            case .message(let message):
                switch family {
                case .accessoryInline:
                    Label(message.title, systemImage: message.symbol)
                case .accessoryRectangular:
                    VStack(alignment: .leading, spacing: 1) {
                        Label(message.title, systemImage: message.symbol).font(.headline)
                        Text(message.detail).font(.caption)
                    }
                    .minimumScaleFactor(0.7)
                    .frame(maxWidth: .infinity, alignment: .leading)
                case .accessoryCorner:
                    Image(systemName: message.symbol).font(.title3).widgetLabel(message.title)
                default:
                    ZStack {
                        AccessoryWidgetBackground()
                        Image(systemName: message.symbol).font(.title3)
                    }
                    .accessibilityElement()
                    .accessibilityLabel("\(name): \(message.title). \(message.detail)")
                }
            }
        }
        .containerBackground(.clear, for: .widget)
    }
}

/// One figure in each shape of a complication. `old`: the time of figures that the server did not confirm since.
private struct FaceText: View {
    var symbol: String
    var value: String
    var unit: String
    var line: String
    var second: String
    /// How full the ring is; none without a goal.
    var share: Double?
    var old: String?
    @Environment(\.widgetFamily) private var family

    private var spoken: String { "\(line), \(second)" + (old.map { ", as of \($0)" } ?? "") }

    var body: some View {
        switch family {
        case .accessoryInline:
            Label([line, old].compactMap { $0 }.joined(separator: " · "), systemImage: symbol)
        case .accessoryRectangular:
            VStack(alignment: .leading, spacing: 1) {
                Label(line, systemImage: symbol).font(.headline).widgetAccentable()
                Text(second)
                if let old { Label("as of \(old)", systemImage: "wifi.slash").font(.caption2).foregroundStyle(.secondary) }
                else if let share { ProgressView(value: share).tint(.headwind) }
            }
            .lineLimit(1)
            .minimumScaleFactor(0.7)
            .frame(maxWidth: .infinity, alignment: .leading)
        case .accessoryCorner:
            Text(value).font(.title3.weight(.semibold)).minimumScaleFactor(0.6).foregroundStyle(Color.headwind).widgetAccentable()
                .widgetLabel {
                    if let share, old == nil { ProgressView(value: share).tint(.headwind) } else { Text(old.map { "as of \($0)" } ?? second) }
                }
                .accessibilityLabel(spoken)
        default:
            if let share {
                Gauge(value: share) { Text(old ?? unit) } currentValueLabel: { Text(value) }
                    .gaugeStyle(.accessoryCircular)
                    .tint(.headwind)
                    .accessibilityElement()
                    .accessibilityLabel(spoken)
            } else {
                ZStack {
                    AccessoryWidgetBackground()
                    VStack(spacing: 0) {
                        Text(value).font(.headline).monospacedDigit().widgetAccentable()
                        Text(old ?? unit).font(.caption2)
                    }
                    .minimumScaleFactor(0.5)
                    .lineLimit(1)
                    .padding(5)
                }
                .accessibilityElement()
                .accessibilityLabel(spoken)
            }
        }
    }
}
