import SwiftUI

/// Before Start: the workout that the recording will do, with a button to leave it out.
struct ChosenWorkoutRow: View {
    var sport: Sport
    @Environment(WorkoutGuide.self) private var workouts

    var body: some View {
        @Bindable var workouts = workouts
        if let workout = workouts.chosen {
            VStack(spacing: 10) {
                row(workout)
                if workout.canTimeRepetitions {
                    Toggle(isOn: $workouts.handsFree) {
                        Text("Timer for repetitions").font(.callout)
                        Text("The next step starts after the usual time of a set. If this is off, select Done after each set.")
                            .font(.footnote).foregroundStyle(.secondary)
                    }
                    .accessibilityIdentifier("workout-hands-free")
                }
            }
            .padding(12)
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12))
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("workout-chosen")
        }
    }

    private func row(_ workout: PlannedWorkout) -> some View {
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
    }
}

/// During a recording: the step, what is left of it and of the workout, its target and the next step. large: to read from the floor.
struct WorkoutCard: View {
    var units: Units
    var large = false
    @Environment(WorkoutGuide.self) private var workouts

    var body: some View {
        if let run = workouts.run {
            VStack(alignment: .leading, spacing: 8) {
                if let step = run.step {
                    whole(run)
                    HStack(alignment: .firstTextBaseline) {
                        Text(step.label).font(large ? .title2.weight(.semibold) : .headline).accessibilityIdentifier("workout-step")
                        Spacer()
                        if let round = step.round {
                            Text(round).font(.subheadline.weight(.semibold)).foregroundStyle(.secondary).accessibilityIdentifier("workout-round")
                        }
                    }
                    if large { largeLeft(run, step) } else { smallLeft(run, step) }
                    if let usual = run.usualLeft {
                        Text(usual > 0 ? "Usual time: \(Units.clock(seconds: usual.rounded(.up))) left" : "Select Done when you finish the set.")
                            .font(.footnote).monospacedDigit().foregroundStyle(.secondary).accessibilityIdentifier("workout-usual")
                    }
                    if let target = step.target, let value = workouts.reading?.value(for: target.metric) {
                        TargetGauge(target: target, value: value, side: workouts.check.side)
                    }
                    VStack(alignment: .leading, spacing: 2) {
                        if let next = run.next { Text("Next: \(next.words)").accessibilityIdentifier("workout-next") }
                        if let then = run.afterRest { Text("Then: \(then.words)").accessibilityIdentifier("workout-then") }
                    }
                    .font(large ? .headline : .footnote).foregroundStyle(.secondary)
                    buttons(run, step)
                    if large, let exercise = run.exercise {
                        Divider()
                        ExerciseHelp(exercise: exercise)
                    }
                } else {
                    Label("The workout is done", systemImage: "checkmark.circle.fill").font(.headline).foregroundStyle(Color.good)
                        .accessibilityIdentifier("workout-done")
                    Text("The recording continues until you finish it.").font(.footnote).foregroundStyle(.secondary)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(large ? 16 : 12)
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        }
    }

    /// The time of all the workout, what is left of it, and how many steps are done.
    private func whole(_ run: WorkoutRun) -> some View {
        VStack(spacing: 6) {
            HStack {
                Text(Units.clock(seconds: run.elapsed)).frame(maxWidth: .infinity, alignment: .leading).accessibilityIdentifier("workout-elapsed")
                Text("Step \(run.index + 1) of \(run.workout.steps.count)")
                Text(run.totalLeftText ?? "").frame(maxWidth: .infinity, alignment: .trailing).accessibilityIdentifier("workout-total-left")
            }
            .font(.subheadline).monospacedDigit().foregroundStyle(.secondary).lineLimit(1).minimumScaleFactor(0.7)
            if let progress = run.progress { ProgressView(value: min(1, max(0, progress))).accessibilityLabel("Progress of the workout") }
        }
    }

    private func smallLeft(_ run: WorkoutRun, _ step: PlannedWorkout.Step) -> some View {
        HStack(alignment: .firstTextBaseline) {
            Text(run.leftText(units)).font(.system(.largeTitle, design: .rounded).weight(.semibold)).monospacedDigit()
                .accessibilityIdentifier("workout-left")
            Spacer()
            target(step)
        }
    }

    private func largeLeft(_ run: WorkoutRun, _ step: PlannedWorkout.Step) -> some View {
        VStack(spacing: 4) {
            Text(run.leftText(units)).font(.system(size: run.isTimed ? 92 : 44, weight: .semibold, design: .rounded)).monospacedDigit()
                .lineLimit(run.isTimed ? 1 : 2).minimumScaleFactor(0.5).multilineTextAlignment(.center)
                .accessibilityIdentifier("workout-left")
            if run.isTimed, step.reps != nil { Text(step.amount ?? "").font(.title3) }
            target(step)
        }
        .frame(maxWidth: .infinity)
    }

    @ViewBuilder private func target(_ step: PlannedWorkout.Step) -> some View {
        if let target = step.target {
            Text(target.text).font(.callout.weight(.semibold)).foregroundStyle(workouts.check.side.color).accessibilityIdentifier("workout-target")
        }
    }

    private func buttons(_ run: WorkoutRun, _ step: PlannedWorkout.Step) -> some View {
        HStack {
            Button { workouts.back() } label: { Image(systemName: "backward.end.fill").frame(minHeight: large ? 32 : nil) }
                .accessibilityLabel("Start this step again, or go back").accessibilityIdentifier("workout-back-step")
            if run.isTimed {
                Button { workouts.extend() } label: { Text("+1 min").frame(minHeight: large ? 32 : nil) }.accessibilityIdentifier("workout-extend")
            }
            let skip = Button { workouts.skip() } label: { Text(run.skipWords).frame(maxWidth: .infinity, minHeight: large ? 32 : nil) }
                .accessibilityIdentifier("workout-skip-step")
            if run.isTimed { skip } else { skip.buttonStyle(.borderedProminent) }
        }
        .buttonStyle(.bordered)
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
