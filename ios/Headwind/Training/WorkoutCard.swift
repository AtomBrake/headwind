import SwiftUI

/// Before Start: the workout that the recording will do, with a button to leave it out.
struct ChosenWorkoutRow: View {
    var sport: Sport
    @Environment(WorkoutGuide.self) private var workouts

    var body: some View {
        if let workout = workouts.chosen {
            HStack {
                Image(systemName: "calendar").foregroundStyle(Color.accentColor)
                VStack(alignment: .leading) {
                    Text(workout.title).font(.callout.weight(.semibold))
                    Text(workouts.workout(for: sport) == nil ? "Not for this sport" : workout.steps.first.map { "First: \($0.label), \($0.text)" } ?? "")
                        .font(.footnote).foregroundStyle(.secondary)
                }
                Spacer()
                Button { workouts.choose(nil) } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(.secondary) }
                    .accessibilityLabel("Record without the workout")
                    .accessibilityIdentifier("workout-clear")
            }
            .padding(12)
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12))
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("workout-chosen")
        }
    }
}

/// During a recording: the step, what is left of it, its target and the next step.
struct WorkoutCard: View {
    var units: Units
    @Environment(WorkoutGuide.self) private var workouts

    var body: some View {
        if let run = workouts.run {
            VStack(alignment: .leading, spacing: 8) {
                if let step = run.step {
                    HStack(alignment: .firstTextBaseline) {
                        Text(step.label).font(.headline).accessibilityIdentifier("workout-step")
                        Spacer()
                        Text("\(run.index + 1) of \(run.workout.steps.count)").font(.footnote).foregroundStyle(.secondary)
                    }
                    HStack(alignment: .firstTextBaseline) {
                        Text(run.leftText(units)).font(.system(.largeTitle, design: .rounded).weight(.semibold)).monospacedDigit()
                            .accessibilityIdentifier("workout-left")
                        Spacer()
                        if let target = step.target {
                            Text(target.text).font(.callout.weight(.semibold)).foregroundStyle(workouts.check.side.color)
                                .accessibilityIdentifier("workout-target")
                        }
                    }
                    if let target = step.target, let value = workouts.reading?.value(for: target.metric) {
                        TargetGauge(target: target, value: value, side: workouts.check.side)
                    }
                    if let next = run.next {
                        Text("Next: \(next.label), \(next.text)").font(.footnote).foregroundStyle(.secondary).accessibilityIdentifier("workout-next")
                    }
                    HStack {
                        if step.secs != nil {
                            Button("+1 min") { workouts.extend() }.accessibilityIdentifier("workout-extend")
                        }
                        Button(run.next == nil ? "End the workout" : "Next step") { workouts.skip() }.accessibilityIdentifier("workout-skip-step")
                    }
                    .buttonStyle(.bordered)
                } else {
                    Label("The workout is done", systemImage: "checkmark.circle.fill").font(.headline).foregroundStyle(Color.good)
                        .accessibilityIdentifier("workout-done")
                    Text("The recording continues until you finish it.").font(.footnote).foregroundStyle(.secondary)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(12)
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        }
    }
}

extension TargetCheck.Side? {
    var color: Color {
        switch self {
        case .inside: .good
        case .low, .high: .caution
        case nil: .primary
        }
    }
}
