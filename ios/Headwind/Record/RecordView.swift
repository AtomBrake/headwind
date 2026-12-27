import CoreLocation
import MapKit
import SwiftUI

/// The Record tab: its own NavigationStack, routed through the tab's Router.
struct RecordView: View {
    @Environment(Router.self) private var router

    var body: some View {
        @Bindable var router = router
        NavigationStack(path: $router.path) {
            RecordScreen()
                .navigationDestination(for: Route.self) { route in
                    switch route {
                    case .recordings: RecordingsView()
                    case .sensors: SensorsView()
                    }
                }
        }
    }
}

private struct RecordScreen: View {
    @Environment(Session.self) private var session
    @Environment(PhoneRideRecorder.self) private var recorder
    @Environment(RideStore.self) private var store
    @Environment(WatchBridge.self) private var watch
    @Environment(LiveShareController.self) private var live
    @Environment(RouteGuide.self) private var guide
    @Environment(WorkoutGuide.self) private var workouts
    @Environment(Router.self) private var router
    @Environment(RecordingStarter.self) private var starter
    @Environment(\.horizontalSizeClass) private var sizeClass
    @Environment(\.openURL) private var openURL
    @State private var confirmFinish = false
    @State private var justSaved: SavedRide.ID?
    @State private var error: AppError?

    var body: some View {
        // Narrow (a phone upright, the iPhone Duo's outer screen): the controls over the map. Wide (on its side, the Duo open): beside it.
        // The recording lives in PhoneRideRecorder, not here, so switching between the two mid-ride loses nothing.
        Group {
            if sizeClass == .regular {
                HStack(spacing: 0) {
                    backdrop
                    ScrollView { (follows ? AnyView(followPanel) : AnyView(panel)).padding(16) }
                        .frame(width: 380)
                        .background(Color(.systemGroupedBackground))
                }
            } else {
                ZStack(alignment: .bottom) {
                    backdrop
                    if follows {
                        VStack(spacing: 12) {
                            ScrollView { followPanel }.scrollBounceBehavior(.basedOnSize)
                            controls
                        }
                        .padding(16)
                    } else {
                        panel.padding(16)
                    }
                }
            }
        }
        .navigationTitle(title)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                Button { router.show(.sensors) } label: {
                    Label("Sensors", systemImage: "sensor")
                }
                .accessibilityIdentifier("sensors")
            }
            ToolbarItem(placement: .topBarTrailing) {
                Button { router.show(.recordings) } label: {
                    Label("Recordings", systemImage: "list.bullet")
                }
                .badge(store.pendingCount)
                .accessibilityIdentifier("recordings")
            }
        }
        .confirmationDialog("Finish this \(recorder.sport.title.lowercased())?", isPresented: $confirmFinish, titleVisibility: .visible) {
            Button("Save \(recorder.sport.title.lowercased())") { save(recovered: false) }
            Button("Discard \(recorder.sport.title.lowercased())", role: .destructive) { recorder.discard() }
            Button("Keep going", role: .cancel) {}
        }
        .alert("Headwind could not save the ride", isPresented: Binding(get: { error != nil }, set: { if !$0 { error = nil } }),
               presenting: error) { _ in
            Button("OK", role: .cancel) {}
        } message: { error in
            Text(error.localizedDescription)
        }
        .sheet(item: savedRideBinding) { ride in
            RideSavedSheet(rideID: ride.id)
                .presentationDetents([.medium, .large])
        }
        .alert("Live link", isPresented: Binding(get: { live.problem != nil }, set: { if !$0 { live.problem = nil } }),
               presenting: live.problem) { problem in
            if let settings = problem.settings {
                Button("Open Settings on the server") { openURL(settings) }
            }
            Button("OK", role: .cancel) {}
        } message: { problem in
            Text(problem.message + (recorder.isRecording ? "\n\nThe recording continues without the link." : ""))
        }
        // From the Action button, Siri or Shortcuts (StartRecordingIntent)
        .alert("The recording did not start", isPresented: Binding(get: { starter.problem != nil }, set: { if !$0 { starter.problem = nil } }),
               presenting: starter.problem) { _ in
            Button("OK", role: .cancel) {}
        } message: { problem in
            Text(problem.localizedDescription)
        }
        .onAppear { recorder.warmUp() }
        .onDisappear { recorder.coolDown() }
        // The phone lies on the floor during an exercise, and nobody touches it
        .onChange(of: follows && recorder.state == .recording, initial: true) { _, on in UIApplication.shared.isIdleTimerDisabled = on }
        .onAppear { UIApplication.shared.isIdleTimerDisabled = follows && recorder.state == .recording }
        .onDisappear { UIApplication.shared.isIdleTimerDisabled = false }
    }

    @ViewBuilder private var backdrop: some View {
        if recorder.sport.usesGPS {
            RideMap(recorder: recorder)
        } else {
            TimerBackdrop(sport: recorder.sport)
        }
    }

    /// A timed recording that follows a workout: the steps then fill the screen.
    private var follows: Bool { recorder.isRecording && !recorder.sport.usesGPS && workouts.run?.isFinished == false }

    private var controls: some View {
        RecordControls(recorder: recorder, bikes: session.bikes, kit: session.kit, onStart: startRide) { confirmFinish = true }
    }

    private var followPanel: some View {
        VStack(spacing: 12) {
            WorkoutCard(units: session.units, large: true)
            if sizeClass == .regular { controls }
            if recorder.hasSensors { RideStatsPanel(recorder: recorder, units: session.units, showsClock: false) }
            liveShare
        }
    }

    private var panel: some View {
        VStack(spacing: 12) {
            if let recovered = recorder.recovered, !recorder.isRecording {
                RecoveredBanner(start: recovered.start, sport: recovered.sport, save: { save(recovered: true) },
                                discard: recorder.discardRecovered)
            }
            if let watchError = watch.lastError {
                Label("Headwind could not save a ride from your Watch: \(watchError.localizedDescription)", systemImage: "applewatch.slash")
                    .font(.caption)
                    .padding(10)
                    .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12))
            }
            if session.pairing == nil {
                Label("Not paired with a server. This ride stays on the phone until you pair again.", systemImage: "link.badge.plus")
                    .font(.caption)
                    .padding(10)
                    .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12))
            }
            if recorder.isRecording {
                WorkoutCard(units: session.units)
                RideStatsPanel(recorder: recorder, units: session.units)
                if guide.follower != nil {
                    RouteProgressView(units: session.units)
                        .padding(12)
                        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                }
            } else {
                ChosenWorkoutRow(sport: recorder.sport)
                RoutePickerRow(recorder: recorder)
            }
            liveShare
            controls
        }
    }

    /// The running link (or one for a finished recording, until it expires), else the switch to start one. No switch with Live tracking
    /// switched off on the server; a link already running when it was switched off still shows, and ends by itself.
    private var liveShare: some View {
        TimelineView(.everyMinute) { context in
            VStack(spacing: 12) {
                if let link = live.current(at: context.date), !recorder.isRecording || link.recording == recorder.recordingID?.uuidString {
                    LiveLinkCard(link: link, recorder: recorder)
                }
                if session.isOn(.live), !live.isSharing(recorder.recordingID), recorder.recovered == nil || recorder.isRecording {
                    LiveShareSwitch(recorder: recorder)
                }
            }
        }
    }

    private var title: String {
        switch recorder.state {
        case .idle: "Record"
        case .recording: "Recording"
        case .paused: "Paused"
        }
    }

    private var savedRideBinding: Binding<SavedRide?> {
        Binding(get: { justSaved.flatMap { id in store.rides.first { $0.id == id } } },
                set: { justSaved = $0?.id })
    }

    private func startRide() {
        do throws(AppError) { try starter.start() } catch { self.error = error }
    }

    /// Store the finished (or recovered) ride, then upload it. The recorder lets go of the ride only once it's
    /// on disk, so a failure is shown and nothing is thrown away.
    private func save(recovered: Bool) {
        do throws(AppError) {
            let ride = recovered ? try recorder.saveRecovered(into: store.keepFromPhone) : try recorder.finish(into: store.keepFromPhone)
            justSaved = ride.id
            Task { await store.uploadPending(using: session) }
        } catch {
            self.error = error
        }
    }
}

/// The map: your position, plus the ride's track while recording (thinned on long rides so the map stays smooth).
private struct RideMap: View {
    var recorder: PhoneRideRecorder
    @Environment(RouteGuide.self) private var guide
    @Environment(RouteStore.self) private var routes
    @State private var camera: MapCameraPosition = .userLocation(fallback: .automatic)

    var body: some View {
        Map(position: $camera) {
            // The route being followed (or chosen for the next recording), under the track.
            if let followed = recorder.isRecording ? guide.route : routes.chosen {
                MapPolyline(coordinates: followed.coordinates.map(\.location))
                    .stroke(Color.purple.opacity(0.65), style: StrokeStyle(lineWidth: 7, lineCap: .round, lineJoin: .round))
            }
            UserAnnotation()
            if routeCoordinates.count > 1 {
                MapPolyline(coordinates: routeCoordinates)
                    .stroke(Color.accentColor, style: StrokeStyle(lineWidth: 5, lineCap: .round, lineJoin: .round))
            }
        }
        .mapControls {
            MapUserLocationButton()
            MapCompass()
        }
        // A route chosen before Start: the map shows all of it, and where you are.
        .onChange(of: routes.chosen?.id) { _, id in
            guard !recorder.isRecording else { return }
            withAnimation { camera = id == nil ? .userLocation(fallback: .automatic) : .automatic }
        }
    }

    private var routeCoordinates: [CLLocationCoordinate2D] {
        guard recorder.isRecording else { return [] }
        let points = recorder.tracker.points
        let step = max(1, points.count / 2000)
        return stride(from: 0, to: points.count, by: step).map { points[$0].coordinate }
    }
}

/// Behind a timed session's clock, where the map would be: the sport's figure, large and faint.
private struct TimerBackdrop: View {
    var sport: Sport

    var body: some View {
        ZStack {
            Color(.systemGroupedBackground)
            Image(systemName: sport.systemImage)
                .resizable()
                .scaledToFit()
                .frame(maxWidth: 220, maxHeight: 220)
                .foregroundStyle(Color.accentColor.opacity(0.12))
                .accessibilityHidden(true)
        }
        .ignoresSafeArea(edges: .bottom)
    }
}
