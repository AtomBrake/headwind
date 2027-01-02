import AppIntents
import SwiftUI

@main
struct HeadwindApp: App {
    @State private var session: Session
    @State private var store: RideStore
    /// The videos on their way to activities. Made at launch: iOS may start the app in the background for a finished upload.
    @State private var videos: VideoUploads
    /// The Today screen's data and the food diary's queue. Made at launch, to send what was logged offline.
    @State private var food: FoodDiary
    @State private var recorder: PhoneRideRecorder
    /// Made at launch so it can reconnect paired sensors, and take back the connections if iOS relaunches the app for them mid-ride.
    @State private var sensors: SensorManager
    /// Made at launch, not lazily: iOS may start the app in the background just to deliver a Watch ride.
    @State private var watch: WatchBridge
    /// Made at launch too: HealthKit's background delivery only keeps waking the app if its observer queries are set up every launch.
    @State private var health: HealthSync
    /// The recording's live tracking link, if it's shared.
    @State private var liveShare: LiveShareController
    @State private var lockScreen: RecordingActivityController
    /// The routes kept on the phone, and following the chosen one through a recording.
    @State private var routes: RouteStore
    @State private var guide: RouteGuide
    /// The Training page's workouts, and the one that the next recording does.
    @State private var training: TrainingStore
    @State private var pictures: ExercisePictures
    @State private var workouts: WorkoutGuide
    @State private var recordRouter: Router
    @State private var tabs: TabChoice
    /// Starts recordings, for the Record screen and for StartRecordingIntent. Made at launch: iOS may launch the app to run the intent.
    @State private var starter: RecordingStarter
    @State private var notices = NoticeStore()
    @State private var suggestions = PhotoSuggestions()
    @Environment(\.scenePhase) private var scenePhase

    init() {
        let session = Session()
        let store = RideStore()
        let videos = VideoUploads(session: session)
        store.takeVideo = { file, activity, id throws(AppError) in try videos.add(file, to: activity, id: id) }
        let sensors = SensorManager()
        let recorder = PhoneRideRecorder(sensors: sensors)
        let watch = WatchBridge(store: store)
        let health = HealthSync()
        let liveShare = LiveShareController()
        let notifier = LiveLinkNotifier()
        liveShare.notifier = notifier
        notifier.onOpen = { liveShare.offer(recording: $0) }
        watch.onLiveLink = { liveShare.adopt(fromWatch: $0) }
        health.observe(using: session)
        watch.onRideReceived = { Task { await store.uploadPending(using: session) } }
        store.serverForNewRides = { session.pairing?.server ?? session.lastServer }
        recorder.postLive = { update in
            // Best effort: Home Assistant missing one position doesn't matter; the ride itself is journalled.
            // Not through session.call, so a 401 here doesn't unpair the phone mid-ride.
            guard let pairing = session.pairing else { return }
            do throws(AppError) {
                _ = try await APIClient(pairing: pairing).post("live", json: update, as: Ignored.self)
                LivePostLog.shared.note(update, error: nil)
            } catch {
                LivePostLog.shared.note(update, error: error)
            }
        }
        let routes = RouteStore()
        let guide = RouteGuide(store: routes)
        recorder.onFix = { point, id, sport in guide.fix(lat: point.lat, lon: point.lon, at: point.time, recording: id, sport: sport) }
        guide.onTurn = { event in RouteAlerts.turn(event, units: session.units) }
        guide.onAlarm = { event, route in RouteAlerts.alert(event, route: route, units: session.units, offBy: guide.follower?.offBy) }
        liveShare.followedRoute = { recorder.isRecording ? guide.route?.id ?? routes.chosen?.id : routes.chosen?.id }
        let training = TrainingStore(), workouts = WorkoutGuide(), pictures = ExercisePictures()
        workouts.read = { recorder.workoutReading }
        workouts.onEvent = { WorkoutAlerts.changed($0, gps: recorder.sport.usesGPS) }
        workouts.onCue = { WorkoutAlerts.cue($0, gps: recorder.sport.usesGPS) }
        workouts.onWarning = { side, target in WorkoutAlerts.warn(side, target: target) }
        workouts.onPlan = { WorkoutAlerts.plan(recorder.sport.usesGPS ? nil : $0) }
        training.onChange = { planned in
            watch.sendWorkouts(planned)
            Task { await pictures.load(for: planned, with: session.pairing) }
        }
        recorder.onRecordingEnded = { id in
            liveShare.recordingEnded(id)
            guide.end(recording: id)
            workouts.end(recording: id)
        }
        let lockScreen = RecordingActivityController()
        lockScreen.read = { (recorder, session.units, liveShare.isSharing(recorder.recordingID)) }
        let recordRouter = Router(), tabs = TabChoice()
        let starter = RecordingStarter(recorder: recorder, store: store, live: liveShare, session: session, workouts: workouts)
        starter.showRecord = {
            tabs.tab = .record
            recordRouter.path = []
        }
        AppDependencyManager.shared.add(dependency: starter)
        store.onUploaded = {
            WidgetFeed.reloadWeek()
            Task { await training.load(using: session) }        // the workout that it was is done now
        }
        _recordRouter = State(initialValue: recordRouter)
        _tabs = State(initialValue: tabs)
        _starter = State(initialValue: starter)
        _session = State(initialValue: session)
        _store = State(initialValue: store)
        _videos = State(initialValue: videos)
        _food = State(initialValue: FoodDiary(session: session))
        _recorder = State(initialValue: recorder)
        _sensors = State(initialValue: sensors)
        _watch = State(initialValue: watch)
        _health = State(initialValue: health)
        _liveShare = State(initialValue: liveShare)
        _routes = State(initialValue: routes)
        _guide = State(initialValue: guide)
        _training = State(initialValue: training)
        _pictures = State(initialValue: pictures)
        _workouts = State(initialValue: workouts)
        _lockScreen = State(initialValue: lockScreen)
    }

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(session)
                .environment(store)
                .environment(videos)
                .environment(suggestions)
                .environment(food)
                .environment(recorder)
                .environment(sensors)
                .environment(watch)
                .environment(health)
                .environment(liveShare)
                .environment(routes)
                .environment(guide)
                .environment(training)
                .environment(pictures)
                .environment(workouts)
                .environment(recordRouter)
                .environment(notices)
                .environment(tabs)
                .environment(starter)
                .followsAppearance()
                .onOpenURL { url in
                    if let tab = AppTab(link: url) {
                        tabs.tab = tab
                        if tab == .overview { tabs.section = .overview }
                    } else { session.handle(url: url) }
                }
                .onChange(of: session.info, initial: true) { syncWatch() }
                .onChange(of: session.pairing) {
                    if session.pairing == nil { tabs.tab = .today }     // where the app opens once it's paired again
                    syncWatch()
                    notices.forget()
                    training.forget()
                    workouts.choose(nil)
                    if session.pairing != nil {
                        Task { await notices.load(using: session) }
                        Task { await videos.resume() }              // those that waited for this server, or for a new token
                    }
                }
                .onChange(of: session.pairing?.server) { food.use(session.pairing?.server) }
                // The Home and Lock Screen widgets (WidgetFeed)
                .onChange(of: session.pairing, initial: true) { WidgetFeed().use(session.pairing?.server, info: session.info) }
                .onChange(of: session.info) { WidgetFeed().use(session.pairing?.server, info: session.info) }
                .onChange(of: FoodState(figures: food.today?.figures, at: food.todayAt), initial: true) {
                    WidgetFeed().food(food.today, at: food.todayAt, waiting: food.waitingCount > 0, server: session.pairing?.server)
                }
                .onChange(of: liveShare.shareByDefault) { syncWatch() }
                // The route chosen here goes to the Watch with the sport, to follow from there (WatchBridge.sendRoute)
                .onChange(of: routes.chosen, initial: true) { sendRoute() }
                .onChange(of: recorder.sport) { sendRoute() }
                .onChange(of: routeAlerts) { sendRoute() }
                // The recording on the Lock Screen and in the Dynamic Island (RecordingActivityController)
                .onChange(of: recorder.state, initial: true) { lockScreen.follow() }
                .onChange(of: liveShare.isSharing(recorder.recordingID)) { lockScreen.follow() }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase != .inactive { AppLog.sync.info("The app is \(fixed: phase == .active ? "in front" : "in the background")") }
            // Retry anything that failed to upload while offline, and send what Apple Health has new.
            if phase == .active {
                suggestions.refreshAccess()                 // the athlete can change it in the iPhone's Settings
                Task {
                    await session.refreshInfo()             // what's switched on in the server's Settings → Features may have changed
                    await food.refresh()
                    await training.load(using: session)
                }
                Task { await store.uploadPending(using: session) }
                Task { await videos.resume() }
                Task { await health.syncAskingFirst(using: session) }
            }
        }
        // iOS wakes the app here when a video has gone up. Its reply comes to VideoUploads.
        .backgroundTask(.urlSession(VideoUploads.sessionID)) { await videos.eventsWereHandled() }
    }

    private struct FoodState: Equatable {
        var figures: FoodFigures?
        var at: Date?
    }

    private struct RouteAlertSettings: Equatable {
        var off: Bool
        var offMetres: Double
        var turns: Bool
    }

    private var routeAlerts: RouteAlertSettings {
        RouteAlertSettings(off: routes.alerts, offMetres: routes.offMetres, turns: routes.turnAlerts)
    }

    private func sendRoute() {
        watch.sendRoute(routes.chosen, sport: recorder.sport, alerts: routes.alerts, offMetres: routes.offMetres,
                        turnAlerts: routes.turnAlerts)
    }

    private func syncWatch() {
        // With Live tracking switched off on the server, the Watch hides its switch and starts no link (WatchBridge.updateWatch).
        watch.updateWatch(units: session.info?.units, paired: session.pairing != nil, bikes: session.bikes,
                          shareLive: liveShare.shareByDefault, liveOn: session.isOn(.live), kit: session.kit, server: session.pairing?.server,
                          sports: session.info?.sports)
        Task { await watch.provisionWatch(using: session) }
    }
}

struct RootView: View {
    @Environment(Session.self) private var session
    @Environment(PhoneRideRecorder.self) private var recorder
    @Environment(RideStore.self) private var store
    @Environment(VideoUploads.self) private var videos
    @Environment(FoodDiary.self) private var food
    @Environment(LiveShareController.self) private var live
    /// Set while a new server is being checked before it replaces the current pairing.
    @State private var switching = false
    @State private var switchError: AppError?
    @State private var moveError: AppError?
    /// A new address that didn't answer this time: not offered again until the app next starts.
    @State private var moveFailed: URL?

    var body: some View {
        Group {
            if session.pairing != nil {
                MainTabs()
            } else if recorder.isRecording {
                // Unpaired mid-ride (token revoked, or a new pairing link accepted): keep Pause and Finish
                // reachable. The ride is stored on the phone and uploads once paired again.
                RecordView()
            } else {
                PairingView()
            }
        }
        .alert("Pair with a different server?", isPresented: switchPrompt) {
            Button("Pair", role: .destructive) {
                guard let link = session.pendingLink else { return }
                session.pendingLink = nil
                Task { await switchServer(to: link) }
            }
            Button("Cancel", role: .cancel) { session.pendingLink = nil }
        } message: {
            Text(switchMessage)
        }
        .alert("Your Headwind has a new address", isPresented: movePrompt) {
            Button("Move") {
                guard let new = session.movedServer else { return }
                Task { await moveServer(to: new) }
            }
            Button("Not now", role: .cancel) { session.declineMove() }
        } message: {
            Text("Your Headwind now uses the address \(session.movedServer?.host() ?? "that it sent"), but this phone uses "
                 + "\(session.pairing?.server.host() ?? "the old one"). If you move, this phone keeps its pairing and its recordings.")
        }
        .alert("Could not connect to the new address", isPresented: Binding(get: { moveError != nil }, set: { if !$0 { moveError = nil } }),
               presenting: moveError) { _ in
            Button("OK", role: .cancel) {}
        } message: { error in
            Text("\(error.localizedDescription)\n\nThis phone still uses \(session.pairing?.server.host() ?? "the old address"). "
                 + "It asks you again when you next open the app.")
        }
        .alert("Could not pair with the new server", isPresented: Binding(get: { switchError != nil }, set: { if !$0 { switchError = nil } }),
               presenting: switchError) { _ in
            Button("OK", role: .cancel) {}
        } message: { error in
            Text("\(error.localizedDescription)\n\nThis phone is still paired with \(session.pairing?.server.host() ?? "its server").")
        }
        // Here rather than on the Record screen, so a link from the Watch (its notification tapped) opens on any tab.
        .sheet(item: Binding(get: { live.outgoing }, set: { live.outgoing = $0 })) { outgoing in
            LiveLinkShareSheet(outgoing: outgoing)
                .presentationDetents([.medium, .large])
        }
        .overlay {
            if switching && session.pairingNumber == nil {
                ProgressView("Checking the new server…")
                    .padding(20)
                    .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 16))
            }
        }
        .overlay { WaitingToBeAllowed() }
    }

    /// Names both servers, and what's still to go up to the current one: those recordings stay with it (RideStore uploads a recording only to
    /// the server it was made under) until they're sent to the new one from Recordings.
    private var switchMessage: String {
        let current = session.pairing?.server.host() ?? "a server"
        let waiting = session.pairing.map { store.waitingCount(for: $0.server) } ?? 0
        let foods = session.pairing.map { food.waitingCount(for: $0.server) } ?? 0
        let stay = (waiting == 0 ? "" : " \(waiting) recording\(waiting == 1 ? "" : "s") not yet uploaded will wait for \(current).")
            + (foods == 0 ? "" : " \(foods) food diary change\(foods == 1 ? "" : "s") not yet sent will wait for \(current).")
        guard let link = session.pendingLink, let new = (try? PairLink.offer(link))?.server.host() else {
            return "This phone is paired with \(current). If you open this code, it replaces that pairing.\(stay)"
        }
        return "This phone is paired with \(current). If you open this code, the phone changes to \(new).\(stay)"
    }

    /// The new server is checked first (Session.pair stores a pairing only once its server accepts the token), so a stale or
    /// mistyped link leaves the working pairing alone.
    private func switchServer(to link: String) async {
        switching = true
        defer { switching = false }
        do throws(AppError) {
            try await session.pair(link: link)
        } catch {
            switchError = error
        }
    }

    /// The pairing moves only once the new address answers with this phone's token (Session.move); the recordings follow it there.
    private func moveServer(to new: URL) async {
        guard let old = session.pairing?.server else { return }
        switching = true
        defer { switching = false }
        do throws(AppError) {
            try await session.move(to: new)
            store.serverMoved(from: old, to: new)
            videos.serverMoved(from: old, to: new)
            food.serverMoved(from: old, to: new)
        } catch {
            moveError = error
            moveFailed = new
        }
    }

    /// Offered once the server's /ping gives another address, and not while a pairing link or a check is waiting. Both buttons settle it.
    private var movePrompt: Binding<Bool> {
        Binding(get: { session.movedServer.map { $0 != moveFailed } == true && session.pendingLink == nil && !switching && moveError == nil },
                set: { _ in })
    }

    /// Only prompt when already paired; unpaired, PairingView consumes the link itself. Both buttons settle
    /// pendingLink themselves, so the setter does nothing (SwiftUI may call it before a button's action runs).
    private var switchPrompt: Binding<Bool> {
        Binding(get: { session.pairing != nil && session.pendingLink != nil }, set: { _ in })
    }
}

/// The tabs. On iOS 18 they're the adaptable kind, which becomes a sidebar where there's room for one; on a phone, the iPhone Duo's inner
/// screen included, it stays a tab bar the system can move to the side. Each tab keeps its own state across a fold or rotation, since the
/// TabView itself never changes.
struct MainTabs: View {
    @Environment(Session.self) private var session
    @Environment(NoticeStore.self) private var notices
    @Environment(TabChoice.self) private var tabs

    /// Paired with another server, each tab starts afresh (`.id(session.pairing)`): nothing the old one sent stays, nor a filter or an
    /// activity opened from it. Not Record, where a ride may be under way.
    var body: some View {
        @Bindable var tabs = tabs
        Group {
            if #available(iOS 18.0, *) {
                TabView(selection: $tabs.tab) {
                    Tab("Today", systemImage: todayIcon, value: AppTab.today) { TodayView().id(session.pairing) }
                        .badge(notices.count)
                    Tab("Record", systemImage: "record.circle", value: AppTab.record) { RecordView() }
                    Tab("Activities", systemImage: "list.bullet.rectangle", value: AppTab.activities) { ActivitiesView().id(session.pairing) }
                    Tab(trainingTitle, systemImage: trainingIcon, value: AppTab.overview) { TrainingTab().id(session.pairing) }
                    Tab("Settings", systemImage: "gearshape", value: AppTab.settings) { SettingsView().id(session.pairing) }
                }
                .tabViewStyle(.sidebarAdaptable)
            } else {
                TabView(selection: $tabs.tab) {
                    TodayView().id(session.pairing)
                        .tabItem { Label("Today", systemImage: todayIcon) }
                        .badge(notices.count)
                        .tag(AppTab.today)
                    RecordView()
                        .tabItem { Label("Record", systemImage: "record.circle") }
                        .tag(AppTab.record)
                    ActivitiesView().id(session.pairing)
                        .tabItem { Label("Activities", systemImage: "list.bullet.rectangle") }
                        .tag(AppTab.activities)
                    TrainingTab().id(session.pairing)
                        .tabItem { Label(trainingTitle, systemImage: trainingIcon) }
                        .tag(AppTab.overview)
                    SettingsView().id(session.pairing)
                        .tabItem { Label("Settings", systemImage: "gearshape") }
                        .tag(AppTab.settings)
                }
            }
        }
        .safeAreaInset(edge: .top) {
            if session.serverTooOld {
                // A server from before every activity was at /api/v1/activities/<id>: lists, uploads and the Overview can't work with it.
                Label(AppError.serverTooOld.localizedDescription, systemImage: "exclamationmark.triangle.fill")
                    .font(.footnote)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(12)
                    .background(.yellow.opacity(0.25), in: .rect(cornerRadius: 10))
                    .padding(.horizontal, 16)
                    .accessibilityIdentifier("server-too-old")
            }
        }
        .task { await session.refreshInfo() }
        // A friend's code opened with Friends switched off on the server: nothing to add them to, so it's dropped.
        .sheet(item: Binding(get: { session.isOn(.friends) ? session.pendingFriendCode.map(FriendCode.init) : nil },
                             set: { session.pendingFriendCode = $0?.id })) {
            AddFriendView(initialCode: $0.id)
        }
    }

    /// The Today screen is mostly the food diary; with Nutrition switched off on the server it's the day's activities, goals and weight.
    private var todayIcon: String { session.isOn(.nutrition) ? "fork.knife" : "sun.max" }

    /// The Overview is in the Training tab; without Training, the tab is only the Overview, as before.
    private var trainingTitle: String { session.info?.hasTraining == true ? "Training" : "Overview" }
    private var trainingIcon: String { session.info?.hasTraining == true ? "calendar" : "chart.bar" }
}

/// A friend's code waiting to be added, as a sheet's item.
private struct FriendCode: Identifiable {
    let id: String
}
