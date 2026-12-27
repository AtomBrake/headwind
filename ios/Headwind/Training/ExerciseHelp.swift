import SwiftUI

/// How to do an exercise: a figure that moves, if the server has one, and the text.
struct ExerciseHelp: View {
    var exercise: PlannedWorkout.Exercise
    @Environment(ExercisePictures.self) private var pictures

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            if let picture = pictures.kept[exercise.id] {
                ExerciseFigure(picture: picture, name: exercise.name).frame(maxWidth: min(240, 150 * picture.aspect)).frame(maxWidth: .infinity)
            }
            Text(exercise.name).font(.subheadline.weight(.semibold))
            Text(exercise.muscles).font(.footnote).foregroundStyle(.secondary)
            Text(exercise.how).font(.callout).fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("exercise-help")
    }
}
