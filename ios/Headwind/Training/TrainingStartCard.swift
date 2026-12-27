import SwiftUI

/// The way to a plan when there is none: the words of the server, and buttons that open its pages. Plans are made on the web only.
struct TrainingStartView: View {
    var start: TrainingPage.Start
    @Environment(Session.self) private var session

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(start.title).font(.headline)
            Text(start.text).font(.callout).foregroundStyle(.secondary)
            if let server = session.pairing?.server {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 12) { links(server) }
                    VStack(alignment: .leading, spacing: 8) { links(server) }
                }
                .padding(.top, 4)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("training-start")
    }

    @ViewBuilder private func links(_ server: URL) -> some View {
        ForEach(Array(start.actions.enumerated()), id: \.offset) { i, action in
            if let url = NoticeDestination.page(action.url, external: false, server: server) {
                if i == 0 {
                    Link(action.label, destination: url).buttonStyle(.borderedProminent)
                } else {
                    Link(action.label, destination: url).buttonStyle(.bordered)
                }
            }
        }
    }
}

/// Training on Today, as the card of the web's dashboard: the next workouts, and the plan or the way to one.
struct TrainingTodayCard: View {
    @Environment(Session.self) private var session
    @Environment(TrainingStore.self) private var training
    @Environment(TabChoice.self) private var tabs

    var body: some View {
        if session.info?.hasTraining == true, let page = training.page, !page.coming.isEmpty || page.plan != nil || page.start != nil {
            Card(title: "Training") {
                if !page.coming.isEmpty || page.plan != nil {
                    Button {
                        tabs.section = .training
                        tabs.tab = .overview
                    } label: {
                        HStack {
                            VStack(alignment: .leading, spacing: 8) {
                                ForEach(page.coming) { workout in
                                    VStack(alignment: .leading, spacing: 2) {
                                        Label(workout.title, systemImage: ActivitySport.systemImage(workout.sport)).font(.callout.weight(.semibold))
                                        Text("\(workout.day == page.today ? "Today" : TrainingDay.name(workout.day)) · \(Units.duration(seconds: workout.secs))")
                                            .font(.footnote).foregroundStyle(.secondary)
                                    }
                                }
                                if let plan = page.plan {
                                    Text("\(plan.name): \(plan.done) of \(plan.due) workouts done").font(.footnote).foregroundStyle(.secondary)
                                }
                            }
                            Spacer()
                            Image(systemName: "chevron.right").font(.footnote).foregroundStyle(.tertiary)
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("training-today")
                }
                if let start = page.start { TrainingStartView(start: start) }
            }
        }
    }
}
