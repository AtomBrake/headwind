import CoreLocation
import SwiftUI
import UIKit
import UserNotifications

extension Session {
    /// Whether the route picker shows: Routes switched on in the server's Settings → Features, and a server with GET /api/v1/routes (api 7).
    var canFollowRoutes: Bool { isOn(.routes) && (info?.api ?? 0) >= 7 }
    /// Whether a route in the picker has Share (ShareTrackSheet).
    var canShareRoutes: Bool { isOn(.routes) && info?.hasShareLinks == true }
}

/// Before Start: the route the recording will follow, opening the picker. Only for a sport with GPS.
struct RoutePickerRow: View {
    var recorder: PhoneRideRecorder
    @Environment(RouteStore.self) private var routes
    @Environment(Session.self) private var session
    @State private var picking = false

    var body: some View {
        if recorder.sport.usesGPS, session.canFollowRoutes || routes.chosen != nil {
            HStack(spacing: 10) {
                Button { picking = true } label: {
                    HStack(spacing: 10) {
                        if let route = routes.chosen {
                            RouteOutline(points: route.summary.outline)
                                .stroke(Color.purple, style: StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
                                .frame(width: 28, height: 28)
                            VStack(alignment: .leading, spacing: 1) {
                                Text(route.name).font(.callout.weight(.semibold)).lineLimit(1)
                                Text(RouteFigures.line(route.summary, units: session.units, predicted: route.predictedS))
                                    .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                            }
                        } else {
                            Label("Follow a route", systemImage: "point.topleft.down.to.point.bottomright.curvepath")
                                .font(.callout)
                        }
                        Spacer(minLength: 0)
                        Image(systemName: "chevron.right").font(.caption).foregroundStyle(.tertiary)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("route-picker")
                if routes.chosen != nil {
                    Button { routes.choose(nil) } label: {
                        Image(systemName: "xmark.circle.fill").foregroundStyle(.secondary)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Do not follow a route")
                    .accessibilityIdentifier("route-clear")
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
            .sheet(isPresented: $picking) {
                RoutePickerSheet(sport: recorder.sport, here: recorder.lastLocation)
            }
            // A sport changed with a route chosen: the athlete's pace for the new sport, for the finish time. Kept as it was with no signal.
            .task(id: recorder.sport) {
                guard let id = routes.chosen?.id, session.canFollowRoutes, routes.chosen?.fetchedAt.map({ -$0.timeIntervalSinceNow > 5 }) ?? true
                else { return }
                let sport = recorder.sport
                if let fresh = try? await session.call({ client async throws(AppError) in try await client.route(id, for: sport) }),
                   routes.chosen?.id == id {
                    routes.choose(fresh)
                }
            }
        }
    }
}

/// The rider's routes for the sport, nearest first when the phone knows where it is, else newest first; the last list shows while a new one
/// loads, or with no signal.
struct RoutePickerSheet: View {
    var sport: Sport
    var here: CLLocation?
    @Environment(RouteStore.self) private var routes
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var loading = false
    @State private var problem: String?
    @State private var opening: Int?
    @State private var search = ""
    @State private var sharing: ShareTarget?

    var body: some View {
        NavigationStack {
            List {
                if let problem {
                    Label(problem, systemImage: "wifi.exclamationmark").font(.caption).foregroundStyle(.caution)
                }
                Button {
                    routes.choose(nil)
                    dismiss()
                } label: {
                    HStack {
                        Text("No route")
                        Spacer()
                        if routes.chosen == nil { Image(systemName: "checkmark").foregroundStyle(.tint) }
                    }
                }
                ForEach(shown) { route in
                    HStack(spacing: 12) {                       // two buttons in a row need a style each, or a tap presses both
                        Button { Task { await open(route) } } label: { row(route).contentShape(Rectangle()) }
                            .buttonStyle(.plain)
                            .disabled(opening != nil)
                            .accessibilityIdentifier("route-\(route.id)")
                        if session.canShareRoutes {
                            Button { sharing = .route(route.id) } label: { Image(systemName: "square.and.arrow.up") }
                                .buttonStyle(.borderless)
                                .accessibilityLabel("Share \(route.name)")
                                .accessibilityIdentifier("share-route-\(route.id)")
                        }
                    }
                }
                if shown.isEmpty, !loading {
                    Text(search.isEmpty
                         ? "No routes for a \(sport.title.lowercased()). To save one, use the Routes page on the web. A route can come from a GPX file, an activity, Strava or Garmin."
                         : "No route has “\(search)” in its name.")
                        .font(.callout).foregroundStyle(.secondary)
                }
            }
            .searchable(text: $search, prompt: "Routes")
            .overlay { if loading && list.isEmpty { ProgressView() } }
            .navigationTitle("Follow a route")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
            .sheet(item: $sharing) { ShareTrackSheet(target: $0) }
            .task { await load() }
            .refreshable { await load() }
        }
    }

    private var list: [RouteSummary] { routes.lists[sport.rawValue] ?? [] }

    private var shown: [RouteSummary] {
        let found = search.isEmpty ? list : list.filter { $0.name.localizedCaseInsensitiveContains(search) }
        guard let here else { return found }
        return found.sorted { (away($0, from: here) ?? .infinity) < (away($1, from: here) ?? .infinity) }
    }

    private func away(_ route: RouteSummary, from here: CLLocation) -> Double? {
        route.start.map { here.distance(from: CLLocation(latitude: $0.lat, longitude: $0.lon)) }
    }

    private func row(_ route: RouteSummary) -> some View {
        HStack(spacing: 12) {
            RouteOutline(points: route.outline)
                .stroke(Color.purple, style: StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
                .frame(width: 44, height: 44)
                .padding(4)
                .background(Color(.secondarySystemBackground), in: RoundedRectangle(cornerRadius: 8))
            VStack(alignment: .leading, spacing: 2) {
                Text(route.name).foregroundStyle(.primary).lineLimit(2)
                Text(RouteFigures.line(route, units: session.units)).font(.caption).foregroundStyle(.secondary)
                if let here, let d = away(route, from: here) {
                    Text(d < 100 ? "Starts here" : "Starts \(session.units.distance(metres: d)) away")
                        .font(.caption2).foregroundStyle(.secondary)
                }
            }
            Spacer(minLength: 0)
            if opening == route.id {
                ProgressView()
            } else if routes.chosen?.id == route.id {
                Image(systemName: "checkmark").foregroundStyle(.tint)
            }
        }
    }

    private func load() async {
        loading = true
        defer { loading = false }
        let sport = sport
        do throws(AppError) {
            let got = try await session.call { client async throws(AppError) in try await client.routes(for: sport) }
            routes.remember(list: got, for: sport)
            problem = nil
        } catch {
            problem = list.isEmpty ? "Headwind could not load your routes: \(error.localizedDescription)"
                                   : "No signal. These are the last routes that the app loaded."
        }
    }

    /// Fetch the route to follow and keep it on the phone; with no signal, the copy already kept, if there is one.
    private func open(_ summary: RouteSummary) async {
        opening = summary.id
        defer { opening = nil }
        let sport = sport
        do throws(AppError) {
            let route = try await session.call { client async throws(AppError) in try await client.route(summary.id, for: sport) }
            choose(route)
        } catch {
            if let kept = routes.stored(summary.id) {
                choose(kept)
            } else {
                problem = "Headwind could not load \(summary.name): \(error.localizedDescription)"
            }
        }
    }

    private func choose(_ route: FollowRoute) {
        routes.choose(route)
        RouteAlerts.askPermission()                 // a notification when off the route with the phone in a pocket
        dismiss()
    }
}

/// While recording a route: how far is done and to go, and when the athlete should finish; before the route is joined, how far away it is;
/// off it, by how far.
struct RouteProgressView: View {
    var units: Units
    @Environment(RouteGuide.self) private var guide

    var body: some View {
        if let f = guide.follower {
            VStack(alignment: .leading, spacing: 4) {
                Label(f.route.name, systemImage: "point.topleft.down.to.point.bottomright.curvepath")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.purple)
                    .lineLimit(1)
                if guide.isOff {
                    Label("Off route\(f.offBy.map { ": \(units.distance(metres: $0)) away" } ?? "")", systemImage: "exclamationmark.triangle.fill")
                        .font(.callout.weight(.semibold))
                        .foregroundStyle(.red)
                        .accessibilityIdentifier("route-off")
                }
                if let join = guide.toJoin {
                    Text(join.isFinite ? "The route is \(units.distance(metres: join)) away" : "Waiting for GPS…")
                        .font(.callout).foregroundStyle(.secondary)
                } else if let done = f.done, let left = f.left {
                    if let next = guide.nextTurn {
                        Label("\(next.turn.text) in \(units.nearby(metres: next.metres))", systemImage: next.turn.symbol)
                            .font(.callout.weight(.semibold))
                            .accessibilityIdentifier("route-turn")
                    }
                    HStack {
                        Stat(value: units.distance(metres: left), caption: "To go")
                        Stat(value: units.distance(metres: done), caption: "Done")
                        Stat(value: guide.finishAt.map { $0.formatted(date: .omitted, time: .shortened) } ?? "–", caption: "Finish")
                    }
                    .accessibilityIdentifier("route-progress")
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// "Show my route" for the live link: off by default, so a link shows only where the athlete is and has been, not where they're going.
struct ShowRouteToggle: View {
    var recorder: PhoneRideRecorder
    @Environment(LiveShareController.self) private var live
    @Environment(RouteGuide.self) private var guide
    @Environment(RouteStore.self) private var routes
    @Environment(Session.self) private var session

    var body: some View {
        if (recorder.isRecording ? guide.route : routes.chosen) != nil {
            Toggle(isOn: Binding(get: { live.showRoute }, set: { on in
                Task { await live.setShowRoute(on, recorder: recorder, pairing: session.pairing) }
            })) {
                Label("Show my route", systemImage: "point.topleft.down.to.point.bottomright.curvepath")
                    .font(.callout)
            }
            .disabled(live.busy)
            .accessibilityIdentifier("show-route")
        }
    }
}

/// A route's distance, climb and, given it, its predicted time: "42.1 km · 610 m up · about 2h 05m".
enum RouteFigures {
    static func line(_ route: RouteSummary, units: Units, predicted: Double? = nil) -> String {
        var parts = [units.distance(metres: route.distanceM)]
        if let climb = route.climbM, climb >= 1 { parts.append("\(units.elevation(metres: climb)) up") }
        if let predicted { parts.append("about \(Units.duration(seconds: predicted))") }
        return parts.joined(separator: " · ")
    }
}

/// A route's outline in a square, north up, for a list's thumbnail.
struct RouteOutline: Shape {
    var points: [[Double]]

    func path(in rect: CGRect) -> Path {
        var path = Path()
        let pts = points.filter { $0.count >= 2 }
        guard pts.count >= 2 else { return path }
        let lats = pts.map { $0[0] }, lons = pts.map { $0[1] }
        let k = cos((lats.min()! + lats.max()!) / 2 * .pi / 180)
        let w = max((lons.max()! - lons.min()!) * k, 1e-9), h = max(lats.max()! - lats.min()!, 1e-9)
        let scale = min(rect.width / w, rect.height / h)
        let dx = (rect.width - w * scale) / 2, dy = (rect.height - h * scale) / 2
        for (i, p) in pts.enumerated() {
            let pt = CGPoint(x: rect.minX + dx + (p[1] - lons.min()!) * k * scale, y: rect.minY + dy + (lats.max()! - p[0]) * scale)
            if i == 0 { path.move(to: pt) } else { path.addLine(to: pt) }
        }
        return path
    }
}

/// Off the route, back on it, and before a turn, on the phone: a haptic with the app open, else a notification (the phone in a pocket), which the next one
/// replaces.
@MainActor
enum RouteAlerts {
    static func askPermission() {
        Task { _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) }
    }

    /// A turn is near: it replaces the notification of the turn before.
    static func turn(_ event: TurnAlarm.Event, units: Units) {
        if UIApplication.shared.applicationState == .active {
            UINotificationFeedbackGenerator().notificationOccurred(.warning)
            return
        }
        let content = UNMutableNotificationContent()
        content.title = event.words
        content.body = "In \(units.nearby(metres: event.metres))."
        content.sound = .default
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "route-turn", content: content, trigger: nil))
    }

    static func alert(_ event: OffRouteAlarm.Event, route: FollowRoute, units: Units, offBy: Double?) {
        if UIApplication.shared.applicationState == .active {
            UINotificationFeedbackGenerator().notificationOccurred(event == .off ? .warning : .success)
            return
        }
        let content = UNMutableNotificationContent()
        switch event {
        case .off:
            content.title = "Off route"
            content.body = "You are \(offBy.map { units.distance(metres: $0) + " " } ?? "")off \(route.name)."
        case .back:
            content.title = "Back on route"
            content.body = "You are back on \(route.name)."
        }
        content.sound = .default
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "off-route", content: content, trigger: nil))
    }
}
