import SwiftUI

/// Where the athlete is against the target of a step: the middle third is the target.
struct TargetGauge: View {
    var target: PlannedWorkout.Target
    var value: Double
    var side: TargetCheck.Side?

    var body: some View {
        if let position = TargetCheck.position(of: value, in: target) {
            GeometryReader { space in
                ZStack(alignment: .leading) {
                    Capsule().fill(.secondary.opacity(0.3))
                    Rectangle().fill(.green.opacity(0.6)).frame(width: space.size.width / 3).offset(x: space.size.width / 3)
                    Circle().fill(side == .inside ? Color.green : Color.orange).overlay(Circle().stroke(.background, lineWidth: 2))
                        .frame(width: 16, height: 16)
                        .offset(x: position * (space.size.width - 16))
                }
            }
            .frame(height: 10)
            .padding(.vertical, 3)
            .accessibilityElement()
            .accessibilityLabel(side == .low ? "Below the target" : side == .high ? "Above the target" : "In the target")
            .accessibilityIdentifier("target-gauge")
        }
    }
}
