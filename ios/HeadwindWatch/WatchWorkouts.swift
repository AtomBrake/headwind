import Observation
import SwiftUI

/// The planned workouts that the Watch can start. The phone sends those of today and tomorrow, and with a token of its own the Watch also asks the
/// server. They are kept, thus a workout starts without the phone and without a signal.
@MainActor
@Observable
final class WatchWorkouts {
    private(set) var all: [PlannedWorkout] = []
    @ObservationIgnored private var asked = Date.distantPast
    @ObservationIgnored private let defaults: UserDefaults
    private static let key = "planned-workouts"

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        all = defaults.data(forKey: Self.key).flatMap { try? JSONDecoder().decode([PlannedWorkout].self, from: $0) } ?? []
    }

    /// Those of today that are still to do.
    var today: [PlannedWorkout] { TrainingPage.open(all) }

    func take(data: Data) {
        guard let got = try? JSONDecoder().decode([PlannedWorkout].self, from: data) else { return }
        keep(got)
    }

    private func keep(_ workouts: [PlannedWorkout]) {
        all = workouts
        defaults.set(try? JSONEncoder().encode(workouts), forKey: Self.key)
    }

    func forget() { keep([]) }

    /// Ask the server, at most each 15 minutes. An older server, or one with Training off, refuses: then the phone's stay.
    func refresh(with pairing: Pairing?, at now: Date = .now) async {
        guard let pairing, now.timeIntervalSince(asked) > 15 * 60 else { return }
        asked = now
        if let page = try? await APIClient(pairing: pairing).get("training", as: TrainingPage.self) { keep(page.workouts) }
    }
}

/// On the start screen: today's workouts, or the one chosen.
struct WatchWorkoutLink: View {
    @Environment(WorkoutManager.self) private var workout
    @Environment(PhoneLink.self) private var phone

    var body: some View {
        Group {
            if let chosen = workout.workouts.chosen {
                NavigationLink { WatchWorkoutPicker() } label: {
                    LabeledContent("Workout", value: workout.workouts.workout(for: workout.sport) == nil ? "Not for this sport" : chosen.title)
                }
            } else if !phone.workouts.today.isEmpty {
                NavigationLink { WatchWorkoutPicker() } label: { LabeledContent("Workout", value: "None") }
            }
        }
        .disabled(workout.state == .starting)
        .accessibilityIdentifier("watch-workout-picker")
        .task {
            await phone.workouts.refresh(with: phone.pairing)
            await phone.pictures.load(for: phone.workouts.today, with: phone.pairing)
        }
    }
}

private struct WatchWorkoutPicker: View {
    @Environment(WorkoutManager.self) private var workout
    @Environment(PhoneLink.self) private var phone
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        @Bindable var guide = workout.workouts
        List {
            Button("None") { pick(nil) }
            ForEach(phone.workouts.today) { w in
                Button { pick(w) } label: {
                    VStack(alignment: .leading) {
                        Label(w.title, systemImage: ActivitySport.systemImage(w.sport)).font(.headline)
                        Text("\(w.sportLabel) · \(Units.duration(seconds: w.secs))").font(.footnote).foregroundStyle(.secondary)
                        if w.recordAs == nil { Text("The Watch cannot record this sport").font(.footnote).foregroundStyle(.orange) }
                    }
                }
                .disabled(w.recordAs == nil)
                .accessibilityIdentifier("watch-workout-\(w.id)")
            }
            if phone.workouts.today.contains(where: \.canTimeRepetitions) {
                Toggle("Timer for repetitions", isOn: $guide.handsFree).accessibilityIdentifier("watch-hands-free")
            }
        }
        .navigationTitle("Workout")
    }

    private func pick(_ w: PlannedWorkout?) {
        workout.choose(workout: w)
        dismiss()
    }
}

/// During a recording: the step, what is left of it and of the workout, and where the athlete is against the target.
struct WorkoutStepPage: View {
    @Environment(WorkoutManager.self) private var workout
    @Environment(PhoneLink.self) private var phone

    var body: some View {
        let guide = workout.workouts
        ScrollView {
            if let run = guide.run, let step = run.step {
                VStack(alignment: .leading, spacing: 4) {
                    HStack {
                        Text(Units.clock(seconds: run.elapsed)).accessibilityIdentifier("watch-workout-elapsed")
                        Spacer()
                        Text(run.totalLeftText ?? "\(run.index + 1)/\(run.workout.steps.count)").accessibilityIdentifier("watch-workout-total-left")
                    }
                    .font(.footnote).monospacedDigit().foregroundStyle(.secondary).lineLimit(1).minimumScaleFactor(0.7)
                    if let progress = run.progress { ProgressView(value: min(1, max(0, progress))).accessibilityLabel("Progress of the workout") }
                    Text(step.label).font(.headline).foregroundStyle(Color.accentColor).lineLimit(2).minimumScaleFactor(0.8).accessibilityIdentifier("watch-step")
                    HStack {
                        Text(run.leftText(phone.units))
                            .font(.system(size: run.isTimed ? 44 : 24, weight: .semibold, design: .rounded)).monospacedDigit()
                            .lineLimit(run.isTimed ? 1 : 2).minimumScaleFactor(0.5).fixedSize(horizontal: false, vertical: true)
                            .foregroundStyle(workout.state == .paused ? .yellow : .primary)
                            .accessibilityIdentifier("watch-step-left")
                        Spacer(minLength: 4)
                        skipButton(run, guide)
                    }
                    if let next = run.next { Text("Next: \(next.words)").font(.footnote).foregroundStyle(.secondary).accessibilityIdentifier("watch-step-next") }
                    if let small = small(run, step) { Text(small).font(.footnote).monospacedDigit().foregroundStyle(.secondary) }
                    if let target = step.target {
                        Text(target.text).font(.footnote.weight(.semibold))
                        if let value = guide.reading?.value(for: target.metric) {
                            TargetGauge(target: target, value: value, side: guide.check.side)
                            Text(now(value, target)).font(.system(.title3, design: .rounded)).monospacedDigit()
                                .foregroundStyle(guide.check.side == .inside ? .green : guide.check.side == nil ? .primary : .orange)
                        }
                    }
                    if let then = run.afterRest { Text("Then: \(then.words)").font(.footnote).foregroundStyle(.secondary) }
                    buttons(run, guide)
                    if let exercise = run.exercise { help(exercise) }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            } else {
                Label("The workout is done", systemImage: "checkmark.circle.fill").foregroundStyle(.green).accessibilityIdentifier("watch-workout-done")
                Text("The recording continues until you end it.").font(.footnote).foregroundStyle(.secondary)
            }
        }
        .scenePadding(.horizontal)
        // Black behind the dots of the pages: they would cover the lowest line. Padding instead cuts off the next step on a 40 mm Watch.
        .overlay {
            LinearGradient(colors: [.clear, .black, .black], startPoint: .top, endPoint: .bottom).frame(height: 16)
                .frame(maxHeight: .infinity, alignment: .bottom).ignoresSafeArea(edges: .bottom).allowsHitTesting(false)
        }
    }

    /// "Set 2 of 3 · usual time 0:24".
    private func small(_ run: WorkoutRun, _ step: PlannedWorkout.Step) -> String? {
        let usual = run.usualLeft.map { $0 > 0 ? "usual time \(Units.clock(seconds: $0.rounded(.up)))" : "select ✓" }
        let parts = [step.round, run.isTimed && step.reps != nil ? step.amount : nil, usual].compactMap(\.self)
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    private func buttons(_ run: WorkoutRun, _ guide: WorkoutGuide) -> some View {
        HStack {
            Button { guide.back() } label: { Image(systemName: "backward.end.fill") }
                .accessibilityLabel("Start this step again, or go back").accessibilityIdentifier("watch-step-back")
            if run.isTimed { Button("+1 min") { guide.extend() }.accessibilityIdentifier("watch-step-extend") }
        }
        .font(.footnote)
    }

    /// Beside the countdown: it is the button to select after each set, so it is on the first screen of the smallest Watch too.
    /// With watchOS 11, a double tap of two fingers does it too, without the other hand.
    @ViewBuilder private func skipButton(_ run: WorkoutRun, _ guide: WorkoutGuide) -> some View {
        let button = Button { guide.skip() } label: {
            Image(systemName: run.isTimed ? "forward.end.fill" : "checkmark").font(.title3.weight(.semibold))
                .frame(width: 46, height: 46)
                .background(run.isTimed ? Color.gray.opacity(0.35) : Color.accentColor, in: Circle())
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(run.skipWords)
        .accessibilityIdentifier("watch-step-skip")
        if #available(watchOS 11, *) { button.handGestureShortcut(.primaryAction, isEnabled: !run.isTimed) } else { button }
    }

    private func help(_ exercise: PlannedWorkout.Exercise) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Divider()
            if let picture = phone.pictures.kept[exercise.id] { ExerciseFigure(picture: picture, name: exercise.name) }
            Text(exercise.name).font(.footnote.weight(.semibold))
            Text(exercise.how).font(.footnote)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("watch-exercise-help")
    }

    private func now(_ value: Double, _ target: PlannedWorkout.Target) -> String {
        switch target.metric {
        case "power": "\(Int(value)) W"
        case "hr": "\(Int(value)) bpm"
        default: phone.units.rate(metresPerSecond: value, sport: workout.sport)
        }
    }
}
