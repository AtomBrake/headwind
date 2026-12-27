import SwiftUI

/// The tab with Training and the Overview. Without Training on the server, it is only the Overview.
struct TrainingTab: View {
    @Environment(Session.self) private var session
    @Environment(TabChoice.self) private var tabs

    var body: some View {
        if session.info?.hasTraining == true, tabs.section == .training {
            TrainingView()
        } else {
            OverviewView()
        }
    }
}

private struct TrainingSwitch: ViewModifier {
    @Environment(Session.self) private var session
    @Environment(TabChoice.self) private var tabs

    func body(content: Content) -> some View {
        @Bindable var tabs = tabs
        if session.info?.hasTraining == true {
            content
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .principal) {
                        Picker("Show", selection: $tabs.section) {
                            ForEach(TrainingSection.allCases) { Text($0.rawValue).tag($0) }
                        }
                        .pickerStyle(.segmented)
                        .frame(maxWidth: 260)
                        .accessibilityIdentifier("training-switch")
                    }
                }
        } else {
            content
        }
    }
}

extension View {
    /// The switch between Training and Overview at the top, if the server has Training.
    func trainingSwitch() -> some View { modifier(TrainingSwitch()) }
}

/// This week and the next: the form, the suggestions and the planned workouts.
private struct TrainingView: View {
    @Environment(Session.self) private var session
    @Environment(TrainingStore.self) private var training

    var body: some View {
        NavigationStack {
            Loaded(value: training.page, error: training.error, retry: { await training.load(using: session) }) { page in
                ScrollView {
                    VStack(spacing: 16) {
                        if training.error != nil {
                            Label("No connection. This is the last copy.", systemImage: "wifi.slash")
                                .font(.footnote).foregroundStyle(.secondary)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                        ForEach(page.suggestions) { SuggestionCard(suggestion: $0) }
                        if let start = page.start { Card(title: "Plan") { TrainingStartView(start: start) } }
                        FormCard(page: page)
                        ForEach(page.weeks) { WeekCard(week: $0, today: page.today) }
                        if page.workouts.isEmpty, page.start == nil {
                            ContentUnavailableView("No planned workouts", systemImage: "calendar",
                                                   description: Text("Make a workout or a plan on the Training page of the web. It then shows here and on your Apple Watch."))
                        }
                    }
                    .padding(16)
                }
                .background(Color(.systemGroupedBackground))
                .refreshable { await training.load(using: session) }
            }
            .navigationTitle("Training")
            .trainingSwitch()
            .navigationDestination(for: Int.self) { WorkoutPage(id: $0) }
        }
        .task { await training.load(using: session) }
        .trainingProblem(training)
    }
}

private extension View {
    func trainingProblem(_ training: TrainingStore) -> some View {
        alert("Headwind could not change it", isPresented: Binding(get: { training.problem != nil }, set: { if !$0 { training.problem = nil } }),
              presenting: training.problem) { _ in
            Button("OK", role: .cancel) {}
        } message: { Text($0.localizedDescription) }
    }
}

private struct SuggestionCard: View {
    var suggestion: TrainingPage.Suggestion
    @Environment(Session.self) private var session
    @Environment(TrainingStore.self) private var training
    @State private var busy = false

    var body: some View {
        Card(title: "Suggestion") {
            Text(suggestion.title).font(.headline)
            Text(suggestion.reason).font(.callout)
            Text(suggestion.text + (suggestion.to.map { " \(TrainingDay.name($0))." } ?? "")).font(.callout).foregroundStyle(.secondary)
            Button("Accept") {
                busy = true
                Task {
                    await training.accept(suggestion, using: session)
                    busy = false
                }
            }
            .buttonStyle(.borderedProminent)
            .disabled(busy)
            .accessibilityIdentifier("suggestion-accept")
        }
    }
}

private struct FormCard: View {
    var page: TrainingPage

    var body: some View {
        if let form = page.form {
            Card(title: "Form") {
                Text(form.words).font(.callout.weight(.semibold))
                HStack {
                    Stat(value: Units.whole(form.fitness), caption: "Fitness")
                    Stat(value: Units.whole(form.fatigue), caption: "Fatigue")
                    Stat(value: form.form.formatted(.number.precision(.fractionLength(0)).sign(strategy: .always(includingZero: false))), caption: "Form")
                }
                if let plan = page.plan {
                    Divider()
                    Text(plan.name).font(.callout.weight(.semibold))
                    Text("\(plan.done) of \(plan.due) workouts done" + (plan.daysLeft >= 0 ? " · \(plan.daysLeft) days left" : ""))
                        .font(.footnote).foregroundStyle(.secondary)
                    ForEach(Array((plan.goals ?? []).enumerated()), id: \.offset) { _, goal in GoalLines(goal: goal) }
                }
            }
            .accessibilityIdentifier("training-form")
        } else if page.pending {
            Card(title: "Form") {
                Text("Headwind calculates the load of your past activities. This occurs one time only.").font(.callout).foregroundStyle(.secondary)
            }
        }
    }
}

/// A goal of the plan, with its predicted time or its thresholds.
private struct GoalLines: View {
    var goal: TrainingPage.Goal

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(goal.title).font(.callout)
            ForEach(Array(goal.lines.enumerated()), id: \.offset) { _, line in
                Text("\(Text(line.label + ":").fontWeight(.semibold)) \(line.text)").font(.footnote)
                if let pct = line.pct {
                    ProgressView(value: min(max(pct, 0), 100), total: 100).tint(Color.good)
                        .accessibilityLabel("\(Units.whole(pct))% of the way to the target")
                }
                if let hint = line.hint { Text(hint).font(.caption).foregroundStyle(.secondary) }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

private struct WeekCard: View {
    var week: TrainingPage.Week
    var today: String

    var body: some View {
        if !week.workouts.isEmpty {
            Card {
                HStack {
                    Text(week.title).font(.subheadline.weight(.semibold))
                    Spacer()
                    Text("Load \(week.doneLoad.map { "\(Units.whole($0)) of " } ?? "")\(Units.whole(week.plannedLoad))").font(.footnote)
                }
                .foregroundStyle(.secondary)
                if let other = week.other { Text(other).font(.footnote).foregroundStyle(.secondary) }
                ForEach(week.workouts) { workout in
                    NavigationLink(value: workout.id) { WorkoutRow(workout: workout, isToday: workout.day == today) }
                        .buttonStyle(.plain)
                        .accessibilityIdentifier("workout-\(workout.id)")
                    if workout.id != week.workouts.last?.id { Divider() }
                }
            }
        }
    }
}

private struct WorkoutRow: View {
    var workout: PlannedWorkout
    var isToday: Bool

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: ActivitySport.systemImage(workout.sport)).foregroundStyle(Color.accentColor).frame(width: 28)
            VStack(alignment: .leading, spacing: 2) {
                Text(workout.title).font(.callout.weight(.semibold)).strikethrough(workout.skipped)
                Text("\(isToday ? "Today" : TrainingDay.name(workout.day)) · \(Units.duration(seconds: workout.secs)) · load \(Units.whole(workout.load))")
                    .font(.footnote).foregroundStyle(.secondary)
            }
            Spacer()
            if workout.status != "planned", workout.status != "today" {
                Text(workout.statusText).font(.footnote.weight(.semibold)).foregroundStyle(workout.statusColor)
            } else if workout.important {
                Image(systemName: "star.fill").font(.footnote).foregroundStyle(Color.caution).accessibilityLabel("Important")
            }
            Image(systemName: "chevron.right").font(.footnote).foregroundStyle(.tertiary)
        }
        .contentShape(Rectangle())
    }
}

extension PlannedWorkout {
    var statusColor: Color {
        switch status {
        case "done": .good
        case "partly", "missed": .caution
        default: .secondary
        }
    }
}

enum TrainingDay {
    /// "Tue 29 Dec" for 2026-12-29.
    static func name(_ day: String) -> String {
        guard let date = try? Date(day, strategy: .iso8601.year().month().day().dateSeparator(.dash)) else { return day }
        var style = Date.FormatStyle.dateTime.weekday(.abbreviated).day().month(.abbreviated)
        style.timeZone = .gmt           // the day itself, wherever the phone is
        return date.formatted(style)
    }
}

/// One workout: what it is for, its steps, and Start.
struct WorkoutPage: View {
    var id: Int
    @Environment(Session.self) private var session
    @Environment(TrainingStore.self) private var training
    @Environment(WorkoutGuide.self) private var workouts
    @Environment(PhoneRideRecorder.self) private var recorder
    @Environment(TabChoice.self) private var tabs

    var body: some View {
        if let workout = training.page?.workout(id) {
            ScrollView {
                VStack(spacing: 16) {
                    Card {
                        Label("\(workout.sportLabel) · \(TrainingDay.name(workout.day))", systemImage: ActivitySport.systemImage(workout.sport))
                            .font(.subheadline.weight(.semibold)).foregroundStyle(.secondary)
                        HStack {
                            Stat(value: Units.duration(seconds: workout.secs), caption: "Time")
                            if let metres = workout.metres { Stat(value: session.units.distance(metres: metres), caption: "Distance") }
                            Stat(value: Units.whole(workout.load), caption: "Load")
                            Stat(value: workout.statusText, caption: "Status")
                        }
                        if let why = workout.why, !why.isEmpty { Text(why).font(.callout) }
                        if let changed = workout.changed { Text("Changed: \(changed)").font(.footnote).foregroundStyle(.secondary) }
                        if let done = workout.activity {
                            Text("You did this: \(done.name ?? "activity"), \(Units.duration(seconds: done.secs)).").font(.footnote).foregroundStyle(.secondary)
                        }
                    }
                    Card(title: "Steps") {
                        ForEach(Array(workout.outline.enumerated()), id: \.offset) { _, line in
                            HStack(alignment: .firstTextBaseline) {
                                Text(line.label).font(.callout.weight(line.kind == "work" || line.kind == "repeat" ? .semibold : .regular))
                                Spacer()
                                Text(line.text).font(.callout).foregroundStyle(.secondary).multilineTextAlignment(.trailing)
                            }
                            .padding(.leading, line.inside ? 16 : 0)
                        }
                    }
                    buttons(workout)
                }
                .padding(16)
            }
            .background(Color(.systemGroupedBackground))
            .navigationTitle(workout.title)
            .navigationBarTitleDisplayMode(.inline)
        } else {
            ContentUnavailableView("This workout is not in your plan now", systemImage: "calendar")
        }
    }

    @ViewBuilder private func buttons(_ workout: PlannedWorkout) -> some View {
        if workout.isOpen {
            if let sport = workout.recordAs?.onPhone {
                Button {
                    recorder.choose(sport: sport)
                    workouts.choose(workout)
                    WorkoutAlerts.askPermission()
                    tabs.tab = .record
                } label: {
                    Label("Start", systemImage: "record.circle").font(.title3.bold()).frame(maxWidth: .infinity, minHeight: 44)
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.large)
                .disabled(recorder.isRecording)
                .accessibilityIdentifier("workout-start")
                if recorder.isRecording {
                    Text("Finish the recording in progress first.").font(.footnote).foregroundStyle(.secondary)
                }
            } else {
                Text(workout.recordAs == nil ? "The apps cannot record this sport. Headwind finds the activity when it arrives."
                                             : "Start this workout on your Apple Watch.")
                    .font(.footnote).foregroundStyle(.secondary)
            }
        }
        if workout.canUndo {
            Button("Undo the change") { Task { await training.undo(workout, using: session) } }
                .buttonStyle(.bordered).accessibilityIdentifier("workout-undo")
        }
        if workout.activity == nil {
            Button(workout.skipped ? "Do not skip" : "Skip this workout") { Task { await training.skip(workout, !workout.skipped, using: session) } }
                .buttonStyle(.bordered).accessibilityIdentifier("workout-skip")
        }
    }
}
