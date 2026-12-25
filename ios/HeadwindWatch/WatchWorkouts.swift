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
        .task { await phone.workouts.refresh(with: phone.pairing) }
    }
}

private struct WatchWorkoutPicker: View {
    @Environment(WorkoutManager.self) private var workout
    @Environment(PhoneLink.self) private var phone
    @Environment(\.dismiss) private var dismiss

    var body: some View {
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
        }
        .navigationTitle("Workout")
    }

    private func pick(_ w: PlannedWorkout?) {
        workout.choose(workout: w)
        dismiss()
    }
}

/// During a recording: the step, what is left of it, and where the athlete is against the target.
struct WorkoutStepPage: View {
    @Environment(WorkoutManager.self) private var workout
    @Environment(PhoneLink.self) private var phone

    var body: some View {
        let guide = workout.workouts
        ScrollView {
            if let run = guide.run, let step = run.step {
                VStack(alignment: .leading, spacing: 4) {
                    HStack {
                        Text(step.label).font(.headline).foregroundStyle(Color.accentColor).lineLimit(1).accessibilityIdentifier("watch-step")
                        Spacer()
                        Text("\(run.index + 1)/\(run.workout.steps.count)").font(.footnote).foregroundStyle(.secondary)
                    }
                    Text(run.leftText(phone.units))
                        .font(.system(size: 36, weight: .semibold, design: .rounded)).monospacedDigit().minimumScaleFactor(0.5).lineLimit(2)
                        .foregroundStyle(workout.state == .paused ? .yellow : .primary)
                        .accessibilityIdentifier("watch-step-left")
                    if let target = step.target {
                        Text(target.text).font(.footnote.weight(.semibold))
                        if let value = guide.reading?.value(for: target.metric) {
                            TargetGauge(target: target, value: value, side: guide.check.side)
                            Text(now(value, target)).font(.system(.title3, design: .rounded)).monospacedDigit()
                                .foregroundStyle(guide.check.side == .inside ? .green : guide.check.side == nil ? .primary : .orange)
                        }
                    }
                    if let next = run.next { Text("Next: \(next.label), \(next.text)").font(.footnote).foregroundStyle(.secondary) }
                    HStack {
                        if step.secs != nil { Button("+1 min") { guide.extend() }.accessibilityIdentifier("watch-step-extend") }
                        Button(run.next == nil ? "End" : "Next") { guide.skip() }.accessibilityIdentifier("watch-step-skip")
                    }
                    .font(.footnote)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            } else {
                Label("The workout is done", systemImage: "checkmark.circle.fill").foregroundStyle(.green).accessibilityIdentifier("watch-workout-done")
                Text("The recording continues until you end it.").font(.footnote).foregroundStyle(.secondary)
            }
        }
        .scenePadding(.horizontal)
    }

    private func now(_ value: Double, _ target: PlannedWorkout.Target) -> String {
        switch target.metric {
        case "power": "\(Int(value)) W"
        case "hr": "\(Int(value)) bpm"
        default: phone.units.rate(metresPerSecond: value, sport: workout.sport)
        }
    }
}
