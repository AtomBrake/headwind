import SwiftUI

struct TodayView: View {
    @Environment(Session.self) private var session
    @Environment(FoodDiary.self) private var diary
    @State private var sheet: FoodSheet?
    /// What was just done, along the bottom for a moment.
    @State private var said: Said?
    /// Save as meal, while its name is asked for, and Copy yd, while it's asked whether to.
    @State private var saving: (meal: Today.Meal, foods: [FoodLogBody])?
    @State private var mealName = ""
    @State private var copying: Copy?

    /// Each with the day it was opened for, which what's done there goes on.
    private enum FoodSheet: Identifiable {
        case add(Today.Meal, day: String)
        case edit(DiaryRow, day: String)

        var id: String {
            switch self {
            case .add(let meal, _): "add-\(meal.key)"
            case .edit(let row, _): "edit-\(row.id)"
            }
        }
    }

    private enum Said: Equatable {
        /// An entry just deleted, while Undo is offered.
        case deleted(DiaryRow, day: String)
        case saved(String)
    }

    private struct Copy { var meal: Today.Meal?, day: String }

    /// Food can be logged: the server knows how, and Nutrition is on.
    private var canLog: Bool { session.info?.canLogFood == true }
    /// Other days than today, Save as meal and Copy yd.
    private var wholeDiary: Bool { session.info?.hasWholeDiary == true }
    @Environment(NoticeStore.self) private var notices
    @Environment(\.scenePhase) private var scenePhase
    @State private var showNotices = false
    /// The card to scroll to, for a piece of news about it.
    @State private var position: String?

    var body: some View {
        NavigationStack {
            Loaded(value: diary.shown, error: diary.error, retry: load) { today in
                ScrollView {
                    // Each card goes with its switch in the server's Settings → Features, as on the web. The server leaves out what's off
                    // too (steps, goals and challenges come as null), but sends empty food totals with Nutrition off, so that one is asked.
                    let food = session.isOn(.nutrition)
                    let steps = today.steps.flatMap { session.isOn(.steps) ? $0 : nil }
                    if food, wholeDiary {
                        DiaryDayBar(meals: today.meals ?? [], canLog: canLog) { copying = Copy(meal: $0, day: today.date) }
                            .padding([.horizontal, .top], 16)
                    }
                    CardColumns {
                        DiaryNotice()
                        if diary.isToday, let list = notices.list {
                            NoticesCard(list: list) { showNotices = true }
                        }
                        if food {
                            // A day that hasn't been loaded isn't one with nothing eaten
                            CaloriesCard(today: today).redacted(reason: diary.isLoaded ? [] : .placeholder)
                            MacrosCard(today: today).redacted(reason: diary.isLoaded ? [] : .placeholder)
                        }
                        if food {
                            WaterCard(today: today, canLog: canLog)
                        }
                        if let steps {
                            Card(title: "Steps") {
                                GoalBar(label: "", value: steps.today, goal: steps.goal, tint: .green)
                            }
                        }
                        if let goals = today.activityGoals, !goals.isEmpty {
                            GoalsCard(goals: goals).id("goals")
                        }
                        if let challenges = today.challenges, !challenges.isEmpty {
                            ChallengesCard(challenges: challenges)
                        }
                        if let weight = today.weight, weight.raw != nil || weight.trend != nil {
                            if session.info?.hasWeightTrend == true {
                                NavigationLink { WeightView() } label: { WeightCard(weight: weight, isToday: diary.isToday, linked: true) }
                                    .buttonStyle(.plain)
                                    .accessibilityIdentifier("weight-card")
                            } else {
                                WeightCard(weight: weight, isToday: diary.isToday)
                            }
                        }
                        if let workouts = today.workouts, !workouts.isEmpty {
                            ActivitiesCard(workouts: workouts, units: session.units)
                        }
                        if food {
                            DiaryCard(meals: today.meals ?? [], rows: diary.rows, canLog: canLog, add: { sheet = .add($0, day: today.date) },
                                      edit: { sheet = .edit($0, day: today.date) }, delete: { delete($0, on: today.date) },
                                      save: wholeDiary ? { save($0, $1, on: today.date) } : nil,
                                      copy: wholeDiary ? { copying = Copy(meal: $0, day: today.date) } : nil)
                        }
                    }
                    .padding(16)
                    if !food && steps == nil && Self.isEmpty(today) {
                        ContentUnavailableView("Nothing today yet", systemImage: "sun.max",
                                               description: Text("This page shows your new activities, goals and weight."))
                    }
                }
                .scrollPosition(id: $position, anchor: .top)
                .background(Color(.systemGroupedBackground))
                .refreshable {
                    await session.refreshInfo()
                    await load()
                }
            }
            .navigationTitle(title)
            .toolbar {
                if notices.list != nil {
                    Button("Notices", systemImage: notices.count > 0 ? "bell.badge" : "bell") { showNotices = true }
                        .accessibilityIdentifier("notices")
                }
                if canLog, let day = diary.shown?.date, let meals = diary.shown?.meals, let meal = meals.first(where: { $0.key == MealGuess.key() }) ?? meals.first {
                    Button("Add Food", systemImage: "plus") { sheet = .add(meal, day: day) }.accessibilityIdentifier("add-food")
                }
            }
            .safeAreaInset(edge: .bottom) { saidBar }
            .navigationDestination(isPresented: $showNotices) {
                NoticesView(showGoals: (diary.today?.activityGoals ?? []).isEmpty ? nil : {
                    showNotices = false
                    diary.go(to: nil)
                    withAnimation { position = "goals" }
                })
            }
        }
        .task { await load() }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { Task { await notices.load(using: session) } }        // the diary's own refresh is in HeadwindApp
        }
        .sheet(item: $sheet) { sheet in
            switch sheet {
            case .add(let meal, let day): AddFoodView(meal: meal, day: day)
            case .edit(let row, let day): EditFoodView(row: row, day: day)
            }
        }
        .alert("Save as meal", isPresented: Binding(get: { saving != nil }, set: { if !$0 { saving = nil } })) {
            TextField("Meal name…", text: $mealName)
            Button("Save") { if let saving { Task { await keep(saving.foods, as: mealName.trimmingCharacters(in: .whitespaces)) } } }
                .disabled(mealName.trimmingCharacters(in: .whitespaces).isEmpty)
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("\(saving?.meal.label ?? ""): you find it in Recipes when you add food.")
        }
        .alert(copyQuestion, isPresented: Binding(get: { copying != nil }, set: { if !$0 { copying = nil } })) {
            Button("Copy") { if let copying { diary.copy(copying.meal, to: copying.day) } }
            Button("Cancel", role: .cancel) {}
        }
        .alert("Food diary", isPresented: Binding(get: { diary.problem != nil && sheet == nil }, set: { if !$0 { diary.problem = nil } })) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(diary.problem ?? "")
        }
    }

    private func load() async {
        Task { await notices.load(using: session) }
        await diary.refresh()
    }

    /// Deleted straight away with an Undo, as on the web: a mis-tap shouldn't cost an entry.
    private func delete(_ row: DiaryRow, on day: String) {
        guard let ref = row.ref else { return }
        diary.delete(ref, name: row.entry.foodName, on: day)
        said = .deleted(row, day: day)
    }

    private var copyQuestion: String {
        guard let copying else { return "" }
        return "Copy \(copying.meal?.label ?? "whole day") from \(diary.label(DiaryDay.move(copying.day, by: -1)))?"
    }

    private func save(_ meal: Today.Meal, _ rows: [DiaryRow], on day: String) {
        mealName = ""
        saving = (meal, rows.map { FoodLogBody(again: $0.entry, date: day) })
    }

    private func keep(_ foods: [FoodLogBody], as name: String) async {
        do throws(AppError) {
            try await diary.saveMeal(name: name, foods: foods)
            said = .saved(name)
        } catch {
            diary.problem = "Headwind could not save “\(name)” as a meal: \(error.localizedDescription)"
        }
    }

    @ViewBuilder private var saidBar: some View {
        if let said {
            HStack {
                switch said {
                case .deleted(let row, let day):
                    Text("Deleted \(row.entry.foodName)").lineLimit(1)
                    Spacer()
                    Button("Undo") {
                        diary.log(FoodLogBody(again: row.entry, date: day))
                        self.said = nil
                    }
                    .bold()
                    .accessibilityIdentifier("undo-delete")
                case .saved(let name):
                    Text("Saved “\(name)” in Recipes").lineLimit(1).accessibilityIdentifier("meal-saved")
                    Spacer()
                }
            }
            .font(.subheadline)
            .padding(14)
            .background(.regularMaterial, in: .rect(cornerRadius: 14))
            .padding(.horizontal, 16)
            .padding(.bottom, 8)
            .task(id: said) {
                try? await Task.sleep(for: .seconds(6))
                if !Task.isCancelled { self.said = nil }
            }
        }
    }

    private var title: String { diary.shown.map { Self.title(for: $0.date) } ?? "Today" }

    /// Nothing for the cards that don't hang on Nutrition or Steps: with those off the screen would be blank, so it says so instead.
    nonisolated static func isEmpty(_ today: Today) -> Bool {
        (today.activityGoals ?? []).isEmpty && (today.challenges ?? []).isEmpty && (today.workouts ?? []).isEmpty
            && today.weight.map { $0.raw == nil && $0.trend == nil } ?? true
    }

    /// "Today", or the day the server's date is ("Friday 16 October"). The server sends a local calendar date, so it's read as
    /// midnight here, not in UTC: read as UTC, west of Greenwich it fell on the evening before.
    nonisolated static func title(for day: String, now: Date = .now, calendar: Calendar = .current) -> String {
        guard let date = DiaryDay.date(String(day.prefix(10)), calendar: calendar) else { return "Today" }
        if calendar.isDate(date, inSameDayAs: now) { return "Today" }
        var style = Date.FormatStyle.dateTime.weekday(.wide).day().month()
        style.timeZone = calendar.timeZone
        return date.formatted(style)
    }
}

private struct CaloriesCard: View {
    var today: Today

    private var eaten: Double { today.eaten?.calories ?? 0 }
    private var goal: Double? { today.goals?.cal }

    var body: some View {
        Card(title: "Calories") {
            HStack(spacing: 20) {
                ZStack {
                    Circle().stroke(Color.accentColor.opacity(0.15), lineWidth: 12)
                    Circle()
                        .trim(from: 0, to: min(eaten / max(goal ?? eaten, 1), 1))
                        .stroke(eaten > (goal ?? .infinity) ? Color.orange : Color.accentColor,
                                style: StrokeStyle(lineWidth: 12, lineCap: .round))
                        .rotationEffect(.degrees(-90))
                    VStack(spacing: 0) {
                        Text(Units.whole(today.remaining?.calories ?? goal.map { $0 - eaten }))
                            .font(.title2.bold())
                            .monospacedDigit()
                        Text((today.remaining?.calories ?? 0) < 0 ? "over" : "left")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
                .frame(width: 110, height: 110)

                VStack(alignment: .leading, spacing: 10) {
                    Stat(value: Units.whole(eaten), caption: "Eaten")
                    Stat(value: Units.whole(goal), caption: "Goal")
                    Stat(value: Units.whole(today.burned), caption: today.burnSource.map { "Burned · \($0)" } ?? "Burned")
                }
            }
        }
    }
}

private struct MacrosCard: View {
    var today: Today

    var body: some View {
        Card(title: "Macros") {
            GoalBar(label: "Protein", value: today.eaten?.protein, goal: today.goals?.protein, unit: " g", tint: .pink)
            GoalBar(label: "Carbs", value: today.eaten?.carbs, goal: today.goals?.carbs, unit: " g", tint: .yellow)
            GoalBar(label: "Fat", value: today.eaten?.fat, goal: today.goals?.fat, unit: " g", tint: .purple)
            GoalBar(label: "Fibre", value: today.eaten?.fibre, goal: today.goals?.fibre, unit: " g", tint: .green)
            if today.goals?.salt != nil {                       // a server that knows saturated fat and salt
                GoalBar(label: "Saturated fat", value: today.eaten?.satFat, goal: today.goals?.satFat, unit: " g", tint: .brown)
                GoalBar(label: "Salt", value: today.eaten?.salt, goal: today.goals?.salt, unit: " g", tint: .teal, places: 1)
            }
        }
    }
}

/// The day's weight and trend. `linked` when it opens WeightView: a chevron says so.
private struct WeightCard: View {
    var weight: Today.WeightSnapshot
    var isToday = true
    var linked = false

    var body: some View {
        Card(title: "Weight") {
            HStack {
                Stat(value: weight.trend.map { Units.weight(kg: $0, unit: weight.unit) } ?? "–", caption: "Trend")
                Stat(value: weight.raw.map { Units.weight(kg: $0, unit: weight.unit) } ?? "Not logged", caption: isToday ? "Today" : "That day")
                if let fat = weight.bodyFat {
                    Stat(value: fat.formatted(.number.precision(.fractionLength(1))) + "%", caption: "Body fat")
                }
                if linked {
                    Image(systemName: "chevron.right")
                        .font(.footnote.weight(.semibold))
                        .foregroundStyle(.tertiary)
                }
            }
        }
        .contentShape(Rectangle())
    }
}

/// The rider's goals (the Goals page's): each one's bar, green once reached, orange when behind an even pace, with what's left.
private struct GoalsCard: View {
    var goals: [ActivityGoal]

    var body: some View {
        Card(title: "Goals") {
            ForEach(goals) { g in
                VStack(alignment: .leading, spacing: 4) {
                    HStack(alignment: .firstTextBaseline) {
                        if let icon = g.icon, !icon.isEmpty {
                            Text(icon).accessibilityHidden(true)
                        }
                        Text(g.title).lineLimit(2)
                        Spacer()
                        Text(g.doneText ?? "").monospacedDigit().foregroundStyle(.secondary)
                    }
                    .font(.subheadline)
                    ProgressView(value: min(g.pct ?? 0, 100), total: 100)
                        .tint(g.reached ? .green : g.status == "behind" ? .orange : .accentColor)
                    Text(caption(g)).font(.caption).foregroundStyle(.secondary)
                }
                .accessibilityElement(children: .combine)
            }
        }
    }

    /// "Reached · 3 weeks in a row", or "12.4 mi to go · 3 days left".
    private func caption(_ g: ActivityGoal) -> String {
        if g.reached {
            let row = (g.streak ?? 0) + 1
            return row > 1 ? "Reached · \(row) \(g.period ?? "period")s in a row" : "Reached"
        }
        let left = g.daysLeft.map { $0 == 1 ? "last day" : "\($0) days left" }
        return [g.toGoText.map { "\($0) to go" }, left].compactMap { $0 }.joined(separator: " · ")
    }
}

/// The challenges under way that the rider is in, and invitations: their place, their total and who leads.
private struct ChallengesCard: View {
    var challenges: [ChallengeStanding]

    var body: some View {
        Card(title: "Challenges") {
            ForEach(challenges) { c in
                HStack(alignment: .top) {
                    Text(c.icon ?? "🏅").frame(width: 24).accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(c.name).font(.subheadline.weight(.medium))
                        if let standing = c.standing {
                            Text(standing).font(.caption).monospacedDigit()
                        }
                        if let leader = c.leaderLine {
                            Text(leader).font(.caption).foregroundStyle(.secondary)
                        }
                    }
                    Spacer()
                    if let days = c.daysLeft, c.invitation != true {
                        Text(days == 1 ? "Last day" : "\(days) days left").font(.caption).foregroundStyle(.secondary)
                    }
                }
                .accessibilityElement(children: .combine)
            }
        }
    }
}

/// Today's activities that aren't rides (the server's /today `workouts`): a walk, a swim, a strength session, each with its own icon and label.
private struct ActivitiesCard: View {
    var workouts: [Workout]
    var units: Units

    var body: some View {
        Card(title: "Activities") {
            ForEach(workouts) { w in
                HStack {
                    Image(systemName: ActivitySport.systemImage(w.sport))
                        .foregroundStyle(Color.accentColor)
                        .frame(width: 24)
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(w.name ?? w.label ?? w.sport ?? "Activity")
                        if w.name != nil, let label = w.label ?? w.sport {
                            Text(label).font(.caption).foregroundStyle(.secondary)
                        }
                    }
                    Spacer()
                    Text(details(w).joined(separator: " · "))
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                }
                .font(.callout)
            }
        }
    }

    /// Distance where the sport has one (a swim's in metres), then time.
    private func details(_ w: Workout) -> [String] {
        let sport = Sport(rawValue: w.sport ?? "")
        let distance = w.distance.flatMap { $0 > 0 ? $0 : nil }.map { d in sport.map { units.distance(metres: d, sport: $0) } ?? units.distance(metres: d) }
        return [distance, w.movingTime.map { Units.duration(seconds: $0) }].compactMap { $0 }
    }
}
