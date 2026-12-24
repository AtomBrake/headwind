import SwiftUI

struct TodayView: View {
    @Environment(Session.self) private var session
    @Environment(NoticeStore.self) private var notices
    @Environment(\.scenePhase) private var scenePhase
    @State private var today: Today?
    @State private var error: AppError?
    @State private var showNotices = false
    /// The card to scroll to, for a piece of news about it.
    @State private var position: String?

    var body: some View {
        NavigationStack {
            Loaded(value: today, error: error, retry: load) { today in
                ScrollView {
                    // Each card goes with its switch in the server's Settings → Features, as on the web. The server leaves out what's off
                    // too (steps, goals and challenges come as null), but sends empty food totals with Nutrition off, so that one is asked.
                    let food = session.isOn(.nutrition)
                    let steps = today.steps.flatMap { session.isOn(.steps) ? $0 : nil }
                    CardColumns {
                        if let list = notices.list {
                            NoticesCard(list: list) { showNotices = true }
                        }
                        if food {
                            CaloriesCard(today: today)
                            MacrosCard(today: today)
                        }
                        if food || steps != nil {
                            HStack(alignment: .top, spacing: 16) {
                                if food {
                                    Card(title: "Water") {
                                        GoalBar(label: "", value: today.waterMl, goal: today.waterGoalMl ?? today.goals?.water,
                                                unit: " ml", tint: .cyan)
                                    }
                                }
                                if let steps {
                                    Card(title: "Steps") {
                                        GoalBar(label: "", value: steps.today, goal: steps.goal, tint: .green)
                                    }
                                }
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
                                NavigationLink { WeightView() } label: { WeightCard(weight: weight, linked: true) }
                                    .buttonStyle(.plain)
                                    .accessibilityIdentifier("weight-card")
                            } else {
                                WeightCard(weight: weight)
                            }
                        }
                        if let workouts = today.workouts, !workouts.isEmpty {
                            ActivitiesCard(workouts: workouts, units: session.units)
                        }
                        if food {
                            DiaryCard(entries: today.entries ?? [])
                        }
                    }
                    .padding(16)
                    if !food && steps == nil && Self.isEmpty(today) {
                        ContentUnavailableView("Nothing today yet", systemImage: "sun.max",
                                               description: Text("Your activities, goals and weight show here as they come in."))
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
            }
            .navigationDestination(isPresented: $showNotices) {
                NoticesView(showGoals: (today?.activityGoals ?? []).isEmpty ? nil : {
                    showNotices = false
                    withAnimation { position = "goals" }
                })
            }
        }
        .task { await load() }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { Task { await load() } }
        }
    }

    private var title: String { today.map { Self.title(for: $0.date) } ?? "Today" }

    /// Nothing for the cards that don't hang on Nutrition or Steps: with those off the screen would be blank, so it says so instead.
    nonisolated static func isEmpty(_ today: Today) -> Bool {
        (today.activityGoals ?? []).isEmpty && (today.challenges ?? []).isEmpty && (today.workouts ?? []).isEmpty
            && today.weight.map { $0.raw == nil && $0.trend == nil } ?? true
    }

    /// "Today", or the day the server's date is ("Friday 16 October"). The server sends a local calendar date, so it's read as
    /// midnight here, not in UTC: read as UTC, west of Greenwich it fell on the evening before.
    nonisolated static func title(for day: String, now: Date = .now, calendar: Calendar = .current) -> String {
        let parts = day.prefix(10).split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3, let date = calendar.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2])) else {
            return "Today"
        }
        if calendar.isDate(date, inSameDayAs: now) { return "Today" }
        var style = Date.FormatStyle.dateTime.weekday(.wide).day().month()
        style.timeZone = calendar.timeZone
        return date.formatted(style)
    }

    private func load() async {
        Task { await notices.load(using: session) }
        do throws(AppError) {
            today = try await session.load("today")
            error = nil
        } catch {
            self.error = error
        }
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

/// Today's weight and trend. `linked` when it opens WeightView: a chevron says so.
private struct WeightCard: View {
    var weight: Today.WeightSnapshot
    var linked = false

    var body: some View {
        Card(title: "Weight") {
            HStack {
                Stat(value: weight.trend.map { Units.weight(kg: $0, unit: weight.unit) } ?? "–", caption: "Trend")
                Stat(value: weight.raw.map { Units.weight(kg: $0, unit: weight.unit) } ?? "Not logged", caption: "Today")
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

private struct DiaryCard: View {
    var entries: [FoodEntry]

    /// The server's meal names, in the order the web diary shows them; anything else goes last.
    private static let order = ["breakfast", "lunch", "dinner", "snacks", "uncategorised"]

    private var meals: [(name: String, items: [FoodEntry])] {
        let grouped = Dictionary(grouping: entries) { $0.mealType ?? "uncategorised" }
        return grouped.keys
            .sorted { (Self.order.firstIndex(of: $0) ?? 99, $0) < (Self.order.firstIndex(of: $1) ?? 99, $1) }
            .map { ($0, grouped[$0]!) }
    }

    var body: some View {
        Card(title: "Food diary") {
            if entries.isEmpty {
                Text("Nothing logged yet today.")
                    .foregroundStyle(.secondary)
            }
            ForEach(meals, id: \.name) { meal in
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Text(meal.name == "uncategorised" ? "Other" : meal.name.capitalized)
                            .font(.subheadline.weight(.semibold))
                        Spacer()
                        Text("\(Units.whole(meal.items.reduce(0) { $0 + ($1.calories ?? 0) })) kcal")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                            .monospacedDigit()
                    }
                    ForEach(meal.items) { item in
                        HStack(alignment: .firstTextBaseline) {
                            VStack(alignment: .leading, spacing: 1) {
                                Text(item.foodName)
                                if let brand = item.brand, !brand.isEmpty {
                                    Text(brand).font(.caption).foregroundStyle(.secondary)
                                }
                            }
                            Spacer()
                            Text(Units.whole(item.calories))
                                .monospacedDigit()
                                .foregroundStyle(.secondary)
                        }
                        .font(.callout)
                    }
                }
                if meal.name != meals.last?.name { Divider() }
            }
        }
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
