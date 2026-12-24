import SwiftUI

/// The day's food by meal. With `canLog` every meal has an Add button, and an entry opens to change it or is deleted from its menu. A meal with
/// something in it can be kept as a saved meal, or have the day before's added to it.
struct DiaryCard: View {
    var meals: [Today.Meal]
    var rows: [DiaryRow]
    var canLog: Bool
    var add: (Today.Meal) -> Void
    var edit: (DiaryRow) -> Void
    var delete: (DiaryRow) -> Void
    /// Save as meal and Copy yd, nil from a server that can't.
    var save: ((Today.Meal, [DiaryRow]) -> Void)?
    var copy: ((Today.Meal) -> Void)?

    private struct Section: Identifiable {
        var meal: Today.Meal
        var rows: [DiaryRow]
        var id: String { meal.key }
    }

    /// The server's meals in its order (every one when they can be added to), then any other an entry has, Uncategorised last.
    private var sections: [Section] {
        let grouped = Dictionary(grouping: rows) { $0.entry.mealType ?? "uncategorised" }
        let known = meals.map { Section(meal: $0, rows: grouped[$0.key] ?? []) }.filter { canLog || !$0.rows.isEmpty }
        let others = grouped.keys.filter { key in !meals.contains { $0.key == key } }
            .sorted { ($0 == "uncategorised" ? 1 : 0, $0) < ($1 == "uncategorised" ? 1 : 0, $1) }
        return known + others.map { Section(meal: Today.Meal(key: $0, label: $0.replacingOccurrences(of: "_", with: " ").capitalized), rows: grouped[$0] ?? []) }
    }

    var body: some View {
        Card(title: "Food diary") {
            let sections = sections
            if sections.isEmpty {
                Text("Nothing logged yet.").foregroundStyle(.secondary)
            }
            ForEach(sections) { section in
                VStack(alignment: .leading, spacing: 8) {
                    header(section)
                    ForEach(section.rows) { row in
                        if canLog, row.ref != nil {
                            Button { edit(row) } label: { DiaryRowView(row: row) }
                                .buttonStyle(.plain)
                                .contextMenu {
                                    Button("Edit", systemImage: "pencil") { edit(row) }
                                    Button("Delete", systemImage: "trash", role: .destructive) { delete(row) }
                                }
                                .accessibilityIdentifier("diary-entry")
                        } else {
                            DiaryRowView(row: row)
                        }
                    }
                    if canLog, !section.rows.isEmpty, save != nil || copy != nil {
                        HStack(spacing: 8) {
                            if let save {
                                Button("Save as meal") { save(section.meal, section.rows) }
                                    .accessibilityLabel("Save \(section.meal.label) as a meal")
                                    .accessibilityIdentifier("save-as-meal-\(section.meal.key)")
                            }
                            if let copy {
                                Button("Copy yd") { copy(section.meal) }
                                    .accessibilityLabel("Copy \(section.meal.label) from the day before")
                                    .accessibilityIdentifier("copy-yd-\(section.meal.key)")
                            }
                        }
                        .font(.caption)
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                        .tint(.secondary)
                    }
                }
                if section.id != sections.last?.id { Divider() }
            }
        }
    }

    private func header(_ section: Section) -> some View {
        HStack {
            Text(section.meal.label)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(section.rows.isEmpty ? .secondary : .primary)
            Spacer()
            if !section.rows.isEmpty {
                Text("\(Units.whole(section.rows.reduce(0) { $0 + ($1.entry.calories ?? 0) })) kcal")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
            }
            if canLog, meals.contains(section.meal) {
                Button("Add", systemImage: "plus") { add(section.meal) }
                    .font(.subheadline)
                    .buttonStyle(.bordered)
                    .buttonBorderShape(.capsule)
                    .controlSize(.small)
                    .accessibilityLabel("Add to \(section.meal.label)")
                    .accessibilityIdentifier("add-to-\(section.meal.key)")
            }
        }
    }
}

private struct DiaryRowView: View {
    var row: DiaryRow

    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 1) {
                Text(row.entry.foodName)
                if let brand = row.entry.brand, !brand.isEmpty {
                    Text(brand).font(.caption).foregroundStyle(.secondary)
                }
                if !row.entry.meta.isEmpty {
                    Text(row.entry.meta).font(.caption).foregroundStyle(.secondary).monospacedDigit()
                }
            }
            Spacer()
            if row.waiting {
                Image(systemName: "clock").font(.caption).foregroundStyle(.secondary).accessibilityLabel("Not sent yet")
            }
            Text(Units.whole(row.entry.calories)).monospacedDigit().foregroundStyle(.secondary)
        }
        .font(.callout)
        .contentShape(Rectangle())
    }
}

/// The day on screen, with the days either side of it, and Copy yd for the whole day or one meal (the Nutrition page's top line).
struct DiaryDayBar: View {
    var meals: [Today.Meal]
    var canLog: Bool
    /// A meal, or nil for the whole day.
    var copy: (Today.Meal?) -> Void
    @Environment(FoodDiary.self) private var diary

    var body: some View {
        HStack(spacing: 6) {
            Button { diary.step(-1) } label: { Image(systemName: "chevron.left").frame(minWidth: 20, minHeight: 24) }
                .accessibilityLabel("Previous day")
                .accessibilityIdentifier("previous-day")
            Button { diary.go(to: nil) } label: {
                Text(diary.label(diary.day)).font(.subheadline.weight(.semibold)).monospacedDigit().frame(minWidth: 84, minHeight: 24)
            }
            .buttonStyle(.plain)
            .disabled(diary.isToday)
            .foregroundStyle(diary.isToday ? Color.primary : Color.accentColor)
            .accessibilityHint(diary.isToday ? "" : "Goes to today")
            .accessibilityIdentifier("diary-day")
            Button { diary.step(1) } label: { Image(systemName: "chevron.right").frame(minWidth: 20, minHeight: 24) }
                .disabled(!diary.hasNextDay)
                .accessibilityLabel("Next day")
                .accessibilityIdentifier("next-day")
            Spacer()
            if canLog {
                Menu("Copy yd") {
                    Section("Copy from \(diary.label(DiaryDay.move(diary.day, by: -1)))") {
                        Button("Copy whole day") { copy(nil) }
                        ForEach(meals) { meal in Button("Copy \(meal.label)") { copy(meal) } }
                    }
                }
                .accessibilityLabel("Copy from the day before")
                .accessibilityIdentifier("copy-yd")
            }
        }
        .buttonStyle(.bordered)
        .controlSize(.small)
    }
}

/// Today's water, and with `canLog` the Nutrition page's amounts to add, and Undo for the last.
struct WaterCard: View {
    var today: Today
    var canLog: Bool
    @Environment(FoodDiary.self) private var diary

    static let amounts = [150.0, 250, 500]

    var body: some View {
        Card(title: "Water") {
            GoalBar(label: "", value: today.waterMl, goal: today.waterGoalMl ?? today.goals?.water, unit: " ml", tint: .cyan)
            if canLog {
                HStack(spacing: 8) {
                    ForEach(Self.amounts, id: \.self) { ml in
                        Button("+\(Units.whole(ml))ml") { diary.addWater(ml: ml) }
                            .accessibilityLabel("Add \(Units.whole(ml)) millilitres")
                            .accessibilityIdentifier("water-\(Int(ml))")
                    }
                    Spacer(minLength: 0)
                    Button("Undo") { diary.undoWater() }
                        .disabled(diary.lastWater == nil)
                        .accessibilityLabel("Undo the last water")
                        .accessibilityIdentifier("water-undo")
                }
                .font(.subheadline)
                .buttonStyle(.bordered)
                .controlSize(.small)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
            }
        }
    }
}

/// What a Today screen that isn't up to date says at its top: that it's loading, when it's from, and what's waiting to be sent.
struct DiaryNotice: View {
    @Environment(FoodDiary.self) private var diary

    private var text: String? {
        let n = diary.waitingCount
        let waiting = n == 0 ? nil : "\(n) food diary change\(n == 1 ? "" : "s") not sent yet."
        if !diary.isLoaded, let error = diary.error ?? (diary.offline ? .networkError(underlying: URLError(.notConnectedToInternet)) : nil) {
            let why = error.isNetworkError ? "Could not connect to Headwind, and this day is not on the phone." : "Headwind could not load this day: \(error.localizedDescription)"
            return [why, "The app keeps what you add here.", waiting].compactMap { $0 }.joined(separator: " ")
        }
        if diary.offline, let at = diary.shownAt {
            let when = Calendar.current.isDateInToday(at) ? at.formatted(date: .omitted, time: .shortened) : at.formatted(date: .abbreviated, time: .shortened)
            return ["Could not connect to Headwind. The last update was at \(when).", waiting].compactMap { $0 }.joined(separator: " ")
        }
        return diary.error == nil ? nil : waiting
    }

    var body: some View {
        if let text {
            Label(text, systemImage: "wifi.slash")
                .font(.footnote)
                .foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityIdentifier("diary-notice")
        } else if !diary.isLoaded {
            HStack(spacing: 8) { ProgressView(); Text("Loading \(diary.label(diary.day))…").font(.footnote).foregroundStyle(.secondary) }
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}
