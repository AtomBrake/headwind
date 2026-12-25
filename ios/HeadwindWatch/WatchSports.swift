import SwiftUI

/// The sports to choose from, as the web's menus have them: the families, and under the one that's open, its sports (PhoneLink.sports). It
/// opens on the sport chosen now.
struct WatchSportPicker: View {
    @Environment(WorkoutManager.self) private var workout
    @Environment(PhoneLink.self) private var phone
    @Environment(\.dismiss) private var dismiss
    @State private var open: String?

    var body: some View {
        ScrollViewReader { list in
            List {
                ForEach(phone.sports) { family in
                    familyRow(family)
                    if open == family.key {
                        ForEach(family.sports, id: \.sport) { item in
                            if let sport = item.recordAs { sportRow(item, sport) }
                        }
                    }
                }
            }
            .onAppear {
                open = phone.sports.first { $0.sports.contains { $0.recordAs == workout.sport } }?.key
                if let open { list.scrollTo(open, anchor: .top) }
            }
        }
        .navigationTitle("Sport")
    }

    private func familyRow(_ family: SportFamily) -> some View {
        Button {
            withAnimation { open = open == family.key ? nil : family.key }
        } label: {
            HStack {
                Text(family.icon).accessibilityHidden(true)
                Text(family.label).font(.headline)
                Spacer()
                Image(systemName: open == family.key ? "chevron.down" : "chevron.right")
                    .font(.footnote).foregroundStyle(.secondary).accessibilityHidden(true)
            }
        }
        .accessibilityValue(open == family.key ? "Open" : "Closed")
        .accessibilityIdentifier("watch-family-\(family.key)")
        .id(family.key)
    }

    private func sportRow(_ item: SportFamily.Item, _ sport: Sport) -> some View {
        Button {
            workout.choose(sport: sport)
            dismiss()
        } label: {
            HStack {
                Label(item.label, systemImage: sport.systemImage)
                Spacer()
                if sport == workout.sport { Image(systemName: "checkmark").foregroundStyle(.tint) }
            }
        }
        .accessibilityAddTraits(sport == workout.sport ? .isSelected : [])
        .accessibilityIdentifier("watch-sport-\(item.sport)")
    }
}
