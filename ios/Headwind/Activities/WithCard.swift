import SwiftUI

/// Who an activity was done with (GET /api/v1/activities/<id>'s `with`, api 10), as the web activity page says it under the title:
/// "With Sam", and "Together for 1 h 10 of 2 h 05" when only part of it was. The server finds them from the tracks (services/together.py);
/// a row opens the other athlete's activity. Shown only when there's someone.
struct WithCard: View {
    var people: [ActivityDetail.Companion]
    /// The activity's sport and date, for the screen a row opens until it has loaded.
    var sport: String?
    var date: String

    var body: some View {
        Card(title: nil) {
            VStack(alignment: .leading, spacing: 0) {
                ForEach(Array(people.enumerated()), id: \.element.id) { i, w in
                    if i > 0 { Divider().padding(.vertical, 8) }
                    NavigationLink {
                        ActivityDetailView(item: ActivityItem(id: w.activityId, sport: sport, date: date, rider: w.rider, own: w.own)) { _ in }
                    } label: {
                        row(w)
                    }
                    .buttonStyle(.plain)
                }
            }
        }
        .accessibilityIdentifier("with-card")
    }

    private func row(_ w: ActivityDetail.Companion) -> some View {
        HStack(spacing: 12) {
            Text(String((w.rider ?? "?").prefix(1)).uppercased())
                .font(.subheadline.weight(.semibold))
                .frame(width: 32, height: 32)
                .background(Circle().fill(Color.accentColor.opacity(0.18)))
                .foregroundStyle(Color.accentColor)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text("With \(w.rider ?? "a friend")").font(.subheadline.weight(.semibold))
                if let text = w.text {
                    Text(text).font(.caption).foregroundStyle(.secondary)
                }
            }
            Spacer(minLength: 8)
            Image(systemName: "chevron.right").font(.caption).foregroundStyle(.tertiary)
        }
        .contentShape(Rectangle())
    }
}
