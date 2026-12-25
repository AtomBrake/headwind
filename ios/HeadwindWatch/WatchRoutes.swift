import SwiftUI

/// The start screen's route picker: the routes kept on the Watch (the ones the phone sent, and any followed before) work with no signal;
/// with the Watch's own token and a connection, the rest of the rider's routes for the sport too, fetched when picked.
struct WatchRoutePicker: View {
    @Environment(WorkoutManager.self) private var workout
    @Environment(PhoneLink.self) private var phone
    @Environment(\.dismiss) private var dismiss
    @State private var kept: [FollowRoute] = []
    @State private var loading = false
    @State private var opening: Int?
    @State private var problem: String?

    private var store: RouteStore { workout.routes.store }

    var body: some View {
        List {
            Button {
                workout.choose(route: nil)
                dismiss()
            } label: {
                row("No route", detail: nil, chosen: store.chosen == nil)
            }
            if !kept.isEmpty {
                Section("On this Watch") {
                    ForEach(kept) { route in
                        Button {
                            workout.choose(route: route)
                            dismiss()
                        } label: {
                            row(route.name, detail: phone.units.distance(metres: route.distanceM), chosen: store.chosen?.id == route.id)
                        }
                    }
                }
            }
            if !others.isEmpty {
                Section("On your server") {
                    ForEach(others) { route in
                        Button { Task { await open(route) } } label: {
                            row(route.name, detail: phone.units.distance(metres: route.distanceM), chosen: false, opening: opening == route.id)
                        }
                        .disabled(opening != nil)
                    }
                }
            }
            if loading {
                ProgressView()
            } else if let problem {
                Text(problem).font(.footnote).foregroundStyle(.orange)
            } else if kept.isEmpty && others.isEmpty {
                Text("No routes for a \(workout.sport.title.lowercased()). Select one on the Record screen of your iPhone. It then also shows here.")
                    .font(.footnote).foregroundStyle(.secondary)
            }
        }
        .navigationTitle("Route")
        .task { await load() }
    }

    /// The server's routes not already kept here.
    private var others: [RouteSummary] {
        let have = Set(kept.map(\.id))
        return (store.lists[workout.sport.rawValue] ?? []).filter { !have.contains($0.id) }
    }

    private func row(_ name: String, detail: String?, chosen: Bool, opening: Bool = false) -> some View {
        HStack {
            VStack(alignment: .leading) {
                Text(name).lineLimit(2)
                if let detail { Text(detail).font(.footnote).foregroundStyle(.secondary) }
            }
            Spacer(minLength: 0)
            if opening {
                ProgressView().frame(width: 20)
            } else if chosen {
                Image(systemName: "checkmark").foregroundStyle(.tint)
            }
        }
    }

    private func load() async {
        kept = store.storedRoutes()
        guard let pairing = phone.pairing else { return }
        loading = true
        defer { loading = false }
        let sport = workout.sport
        do throws(AppError) {
            store.remember(list: try await APIClient(pairing: pairing).routes(for: sport), for: sport)
            problem = nil
        } catch {
            problem = kept.isEmpty ? "No signal for your routes. Select one on your iPhone." : nil
        }
    }

    private func open(_ summary: RouteSummary) async {
        guard let pairing = phone.pairing else { return }
        opening = summary.id
        defer { opening = nil }
        do throws(AppError) {
            let route = try await APIClient(pairing: pairing).route(summary.id, for: workout.sport)
            workout.choose(route: route)
            dismiss()
        } catch {
            problem = "Could not load it: \(error.localizedDescription)"
        }
    }
}

/// Over the map while following a route: off it, in red; before reaching it, how far away it is; else the distance to go and the finish.
struct WatchRouteStatus: View {
    @Environment(WorkoutManager.self) private var workout
    @Environment(PhoneLink.self) private var phone

    var body: some View {
        let guide = workout.routes
        if let f = guide.follower {
            Group {
                if guide.isOff {
                    Label("Off route", systemImage: "exclamationmark.triangle.fill")
                        .foregroundStyle(.white)
                        .padding(.horizontal, 10).padding(.vertical, 3)
                        .background(.red, in: Capsule())
                        .accessibilityIdentifier("watch-off-route")
                } else if let join = guide.toJoin {
                    Text(join.isFinite ? "Route \(phone.units.distance(metres: join)) away" : "Route")
                        .padding(.horizontal, 10).padding(.vertical, 3)
                        .background(.black.opacity(0.6), in: Capsule())
                } else if let left = f.left {
                    VStack(spacing: 3) {
                        if let next = guide.nextTurn {
                            Label(phone.units.nearby(metres: next.metres), systemImage: next.turn.symbol)
                                .padding(.horizontal, 10).padding(.vertical, 3)
                                .background(.black.opacity(0.6), in: Capsule())
                                .accessibilityElement(children: .ignore)
                                .accessibilityLabel("\(next.turn.text) in \(phone.units.nearby(metres: next.metres))")
                                .accessibilityIdentifier("watch-next-turn")
                        }
                        HStack(spacing: 6) {
                            Text("\(phone.units.distance(metres: left)) to go")
                            if let finish = guide.finishAt { Text(finish.formatted(date: .omitted, time: .shortened)).foregroundStyle(.purple) }
                        }
                        .padding(.horizontal, 10).padding(.vertical, 3)
                        .background(.black.opacity(0.6), in: Capsule())
                        .accessibilityIdentifier("watch-route-left")
                    }
                }
            }
            .font(.system(.footnote, design: .rounded).weight(.semibold).monospacedDigit())
            .lineLimit(1)
            .minimumScaleFactor(0.7)
        }
    }
}
