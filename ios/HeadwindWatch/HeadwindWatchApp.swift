import SwiftUI
import WatchKit

@main
struct HeadwindWatchApp: App {
    /// The shared one, so the Action button's intents and these screens drive the same workout.
    @State private var workout = WorkoutManager.shared

    var body: some Scene {
        WindowGroup {
            WatchRootView()
                .environment(workout)
                .environment(workout.phone)
        }
        // A ride the Watch uploaded itself while suspended: hear the server's reply.
        .backgroundTask(.urlSession(PhoneLink.uploadSessionID)) {
            await WorkoutManager.shared.phone.uploadEventsHandled()
        }
    }
}

struct WatchRootView: View {
    @Environment(WorkoutManager.self) private var workout

    var body: some View {
        switch workout.state {
        case .idle, .starting:
            NavigationStack { StartView() }   // for the sport and bike pickers
        case .recording, .paused:
            RecordingView()
        case .saving:
            ProgressView("Saving \(workout.sport.title.lowercased())…")
        case .finished:
            SummaryView()
        }
    }
}

struct StartView: View {
    @Environment(WorkoutManager.self) private var workout
    @Environment(PhoneLink.self) private var phone

    var body: some View {
        ScrollView {
            VStack(spacing: 10) {
                if let recovered = workout.recovered {
                    VStack(spacing: 6) {
                        Text("Unfinished \(recovered.sport.title.lowercased()) from \(recovered.start.formatted(date: .omitted, time: .shortened))")
                            .font(.footnote)
                            .multilineTextAlignment(.center)
                        HStack {
                            Button("Save") { workout.saveRecovered() }
                            Button("Discard", role: .destructive) { workout.discardRecovered() }
                        }
                    }
                    .padding(.bottom, 4)
                }

                Button {
                    Task { await workout.start(bike: workout.bikeToRide, kit: workout.kitToWear) }
                } label: {
                    VStack(spacing: 4) {
                        Image(systemName: workout.sport.systemImage)
                            .font(.system(size: 36, weight: .semibold))
                        Text("Start \(workout.sport.title.lowercased())").font(.headline)
                    }
                    .frame(maxWidth: .infinity, minHeight: 100)
                }
                .tint(.accentColor)
                .disabled(workout.state == .starting)
                .accessibilityIdentifier("watch-start-ride")

                NavigationLink {
                    WatchSportPicker()
                } label: {
                    LabeledContent("Sport", value: workout.sport.title)
                }
                .disabled(workout.state == .starting)
                .accessibilityIdentifier("watch-sport-picker")

                if workout.sport == .poolSwim {
                    Picker("Pool", selection: Binding(get: { workout.poolLength }, set: { workout.choose(poolLength: $0) })) {
                        ForEach([25.0, 33.33, 50.0, 22.86], id: \.self) { length in
                            Text(length == 22.86 ? "25 yd" : "\(length.formatted(.number.precision(.fractionLength(0)))) m").tag(length)
                        }
                    }
                    .pickerStyle(.navigationLink)
                    .disabled(workout.state == .starting)
                }

                if workout.sport.isRide, !phone.bikes.isEmpty {
                    Picker("Bike", selection: Binding(get: { workout.bikeToRide }, set: { workout.choose(bike: $0) })) {
                        if workout.bikeToRide == nil {
                            Text("No bike").tag(Int?.none)
                        }
                        ForEach(phone.bikes) { bike in
                            Text(bike.name).tag(Int?.some(bike.id))
                        }
                    }
                    .pickerStyle(.navigationLink)
                    .disabled(workout.state == .starting)
                } else if Kit.picker(for: workout.sport, kit: phone.kit) {
                    Picker("Kit", selection: Binding(get: { workout.kitToWear }, set: { workout.choose(kit: $0) })) {
                        if workout.kitToWear == nil {
                            Text("No kit").tag(Int?.none)
                        }
                        ForEach(phone.kit) { item in
                            Text(item.name).tag(Int?.some(item.id))
                        }
                    }
                    .pickerStyle(.navigationLink)
                    .disabled(workout.state == .starting)
                    .accessibilityIdentifier("watch-kit-picker")
                }

                WatchWorkoutLink()

                if workout.sport.usesGPS {
                    NavigationLink {
                        WatchRoutePicker()
                    } label: {
                        LabeledContent("Route", value: workout.routes.store.chosen?.name ?? "None")
                    }
                    .disabled(workout.state == .starting)
                    .accessibilityIdentifier("watch-route-picker")
                }

                if workout.sport.usesGPS, phone.liveOn {
                    Toggle("Share live location", isOn: Binding(get: { workout.sharesLive && phone.pairing != nil },
                                                                set: { workout.shareLive = $0 }))
                        .disabled(workout.state == .starting || phone.pairing == nil)
                        .accessibilityIdentifier("watch-share-live")
                    if workout.sharesLive, phone.pairing != nil {
                        if workout.routes.store.chosen != nil {
                            Toggle("Show my route", isOn: Binding(get: { workout.showRoute }, set: { workout.showRoute = $0 }))
                                .disabled(workout.state == .starting)
                                .accessibilityIdentifier("watch-show-route")
                        }
                        Text("Your iPhone gets a link to send. Each person with the link can see where you are\(workout.showRoute && workout.routes.store.chosen != nil ? ", and your route" : "").")
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                            .multilineTextAlignment(.center)
                    }
                }

                if !phone.phonePaired {
                    Text("To upload rides, pair the Headwind iPhone app with your server.")
                        .font(.footnote)
                        .foregroundStyle(.orange)
                        .multilineTextAlignment(.center)
                }
                if let error = workout.error {
                    Text(error.localizedDescription).font(.footnote).foregroundStyle(.red).multilineTextAlignment(.center)
                }

                Text("Version \(AppVersion.display)")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .padding(.top, 6)
                    .accessibilityIdentifier("watch-app-version")
                WatchLogButton()
            }
        }
        .navigationTitle("Headwind")
    }
}

struct RecordingView: View {
    @Environment(WorkoutManager.self) private var workout
    @State private var page = 1
    /// Headwind's own lock is on: touches do nothing, and the Digital Crown changes the page (LockCover).
    @State private var locked = false

    /// The pages to read, in their order on the screen. Not the controls: a locked screen takes no touch.
    private var readable: [Int] {
        [1] + (workout.workouts.run != nil ? [3] : []) + (workout.sport.usesGPS ? [2] : [])
    }

    var body: some View {
        TabView(selection: $page) {
            ControlsPage(onLock: lock).tag(0)
            MetricsPage().tag(1)
            if workout.workouts.run != nil { WorkoutStepPage().scrollDisabled(locked).tag(3) }
            // The sport is fixed once recording, so the page count doesn't change mid-recording.
            if workout.sport.usesGPS {
                MapPage(showing: page == 2, locked: locked).tag(2)
            }
        }
        .tabViewStyle(.page)
        .overlay { if locked { LockCover(page: $page, pages: readable, unlock: unlock) } }
        .onAppear { if workout.workouts.run != nil { page = 3 } }
    }

    /// Go to the page to read, and stop touches. Water Lock of watchOS keeps the Digital Crown from the app too (tried on a real Watch), so
    /// only the swims use it: under water the screen would take water for touches outside the app as well.
    private func lock() {
        page = workout.workouts.run != nil ? 3 : 1
        if workout.sport.isSwim {
            workout.lockScreen()
        } else {
            locked = true
            WKInterfaceDevice.current().play(.click)
        }
    }

    private func unlock() {
        locked = false
        WKInterfaceDevice.current().play(.success)
    }
}

/// Over the pages while they are locked: it takes each touch, so rain, a sleeve or a stray tap does nothing to the recording. A tap shows the
/// lock for a few seconds, and holding that unlocks: two different touches, so that a drop of water doesn't do it.
private struct LockCover: View {
    @Binding var page: Int
    let pages: [Int]
    var unlock: () -> Void
    @State private var asking = false
    @State private var holding = false
    /// Counts the touches: each one starts the time again until the lock goes away.
    @State private var touches = 0

    var body: some View {
        ZStack {
            if pages.count > 1 { CrownPages(page: $page, pages: pages, touches: touches) }
            Color.black.opacity(asking ? 0.7 : 0.001)
                .contentShape(Rectangle())
                .onTapGesture {
                    asking = true
                    touches += 1
                }
                .accessibilityElement()
                .accessibilityLabel("Screen locked")
                .accessibilityAction(named: "Unlock", unlock)
                .accessibilityIdentifier("watch-locked")
            if asking {
                VStack(spacing: 8) {
                    Image(systemName: "lock.fill")
                        .font(.title2)
                        .frame(width: 72, height: 72)
                        .background(Color.gray.opacity(0.4), in: Circle())
                        .overlay {
                            Circle().trim(from: 0, to: holding ? 1 : 0)
                                .stroke(Color.accentColor, style: StrokeStyle(lineWidth: 5, lineCap: .round))
                                .rotationEffect(.degrees(-90))
                                .animation(holding ? .linear(duration: 1) : nil, value: holding)
                        }
                        .contentShape(Circle())
                        .onLongPressGesture(minimumDuration: 1, maximumDistance: 30, perform: unlock) { pressing in
                            holding = pressing
                            touches += 1
                        }
                        .accessibilityLabel("Unlock")
                        .accessibilityIdentifier("watch-unlock")
                    Text("Hold to unlock").font(.footnote)
                }
            }
        }
        .ignoresSafeArea()
        .task(id: touches) {
            guard asking, !holding else { return }
            try? await Task.sleep(for: .seconds(4))
            if !Task.isCancelled { asking = false }
        }
    }
}

/// Takes the Digital Crown while the screen is locked: one click of it, one page on or back, stopping at the first and the last.
private struct CrownPages: View {
    @Binding var page: Int
    let pages: [Int]
    /// A touch can take the focus, and the crown with it: take it back after each one.
    let touches: Int
    @State private var turned: Double
    @FocusState private var focused: Bool

    init(page: Binding<Int>, pages: [Int], touches: Int) {
        _page = page
        self.pages = pages
        self.touches = touches
        _turned = State(initialValue: Double(pages.firstIndex(of: page.wrappedValue) ?? 0))
    }

    var body: some View {
        Color.clear
            .focusable()
            .focused($focused)
            .focusEffectDisabled()
            .digitalCrownRotation($turned, from: 0, through: Double(pages.count - 1), by: 1, sensitivity: .low,
                                  isContinuous: false, isHapticFeedbackEnabled: true)
            .onChange(of: turned) { _, now in
                let next = pages[min(pages.count - 1, max(0, Int(now.rounded())))]
                if next != page { withAnimation { page = next } }
            }
            .onAppear { focused = true }
            .onChange(of: touches) { focused = true }
            .accessibilityHidden(true)
    }
}

private struct MetricsPage: View {
    @Environment(WorkoutManager.self) private var workout
    @Environment(PhoneLink.self) private var phone

    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            let sport = workout.sport
            let elapsed = workout.clock.elapsed(at: context.date)
            VStack(alignment: .leading, spacing: 2) {
                Text(Units.clock(seconds: elapsed))
                    .font(.system(size: 34, weight: .semibold, design: .rounded))
                    .foregroundStyle(workout.state == .paused ? .yellow : .accentColor)
                    .monospacedDigit()
                if sport.usesGPS {
                    metric(phone.units.distance(metres: workout.tracker.distance, sport: sport))
                    metric(phone.units.rate(metresPerSecond: workout.tracker.currentSpeed, sport: sport))
                } else if sport.hasDistance, workout.healthDistance > 0 {
                    // Lengths swum, a treadmill's steps, a speed sensor: HealthKit's distance, and the average rate over the session.
                    metric(phone.units.distance(metres: workout.healthDistance, sport: sport))
                    metric(phone.units.rate(metresPerSecond: elapsed > 0 ? workout.healthDistance / elapsed : 0, sport: sport))
                }
                HStack(spacing: 4) {
                    metric(workout.heartRate.map { "\($0)" } ?? "--")
                    Image(systemName: "heart.fill").foregroundStyle(.red).font(.footnote)
                }
                if let power = workout.livePower(at: context.date) {
                    metric("\(power) W" + (workout.cadence.map { " · \($0) rpm" } ?? ""))
                } else if let cadence = workout.cadence {
                    metric("\(cadence) rpm")
                }
                if sport.usesGPS && !sport.isSwim {
                    metric(phone.units.elevation(metres: workout.tracker.elevationGain) + " ↑")
                } else {
                    metric("\(Units.whole(workout.activeEnergy)) kcal")
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .scenePadding()
    }

    private func metric(_ text: String) -> some View {
        Text(text)
            .font(.system(.title3, design: .rounded).monospacedDigit())
            .lineLimit(1)
            .minimumScaleFactor(0.7)
    }
}

private struct ControlsPage: View {
    @Environment(WorkoutManager.self) private var workout
    @State private var confirmStop = false
    /// The screen is about to lock: show the page to read while it is.
    var onLock: () -> Void

    var body: some View {
        ScrollView {
            VStack(spacing: 8) {
                buttons
                Button {
                    onLock()
                } label: {
                    Label("Lock", systemImage: "lock.fill")
                }
                .accessibilityIdentifier("watch-lock")
                Text(lockHelp)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                if workout.postingLive {
                    liveLink
                        .font(.footnote)
                        .multilineTextAlignment(.center)
                        .accessibilityIdentifier("watch-live-link")
                    if workout.liveLink == .sent || workout.liveLink == .stopping {
                        Button(role: .destructive) { confirmStop = true } label: {
                            Label(workout.liveLink == .stopping ? "Stopping…" : "Stop sharing", systemImage: "location.slash")
                        }
                        .disabled(workout.liveLink == .stopping)
                        .accessibilityIdentifier("watch-stop-sharing")
                        if let problem = workout.liveStopProblem {
                            Text(problem).font(.footnote).foregroundStyle(.orange).multilineTextAlignment(.center)
                        }
                    }
                }
            }
        }
        .confirmationDialog("Stop the live link?", isPresented: $confirmStop) {
            Button("Stop sharing", role: .destructive) { workout.stopLink() }
            Button("Keep sharing", role: .cancel) {}
        } message: {
            Text("A person who has the link will see that it has ended. The recording continues.")
        }
    }

    private var lockHelp: String {
        if workout.sport.isSwim { return "To unlock, hold the Digital Crown" }
        let unlock = "To unlock, tap the screen, then hold the lock."
        return workout.sport.usesGPS || workout.workouts.run != nil ? "When locked, turn the Digital Crown to change the page. " + unlock : unlock
    }

    /// Where the live tracking link has got to: the server emails it to the contacts chosen beforehand, and it goes to the iPhone to send to
    /// anyone else, as the Watch has no share sheet.
    @ViewBuilder private var liveLink: some View {
        switch workout.liveLink {
        case .none, .starting:
            Text("Making the live link…").foregroundStyle(.secondary)
        case .sent:
            if workout.liveRouteMissing {
                Text("The link does not show your route, because the route is not on your server now").foregroundStyle(.orange)
            }
            if let said = LiveRecipients.summary(workout.liveRecipients) {
                Text(said)
                    .foregroundStyle(workout.liveRecipients.allSatisfy(\.isFailed) ? Color.orange
                                     : workout.liveRecipients.contains(where: \.isSent) ? Color.green : Color.secondary)
                Text("Also on your iPhone to share").foregroundStyle(.secondary)
            } else {
                Text("Live link sent to your iPhone to share").foregroundStyle(.green)
            }
        case .refused:
            Text("No live link: Headwind needs an https outside address").foregroundStyle(.orange)
        case .failed:
            Text("No signal for the live link yet. Trying again").foregroundStyle(.secondary)
        case .stopping:
            Text("Stopping the live link…").foregroundStyle(.secondary)
        case .stopped:
            Text("Live link stopped").foregroundStyle(.secondary)
        }
    }

    private var buttons: some View {
        HStack(spacing: 12) {
            VStack {
                Button { workout.end() } label: {
                    Image(systemName: "xmark")
                }
                .tint(.red)
                .font(.title2)
                .accessibilityIdentifier("watch-end-ride")
                Text("End")
            }
            VStack {
                Button {
                    workout.state == .paused ? workout.resume() : workout.pause()
                } label: {
                    Image(systemName: workout.state == .paused ? "play" : "pause")
                }
                .tint(.yellow)
                .font(.title2)
                Text(workout.state == .paused ? "Resume" : "Pause")
            }
        }
    }
}

struct SummaryView: View {
    @Environment(WorkoutManager.self) private var workout
    @Environment(PhoneLink.self) private var phone

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 8) {
                if let s = workout.lastSummary {
                    Text(GPXWriter.rideName(s)).font(.headline)
                    if s.sport.hasDistance, s.distance > 0 {
                        LabeledContent("Distance", value: phone.units.distance(metres: s.distance, sport: s.sport))
                    }
                    LabeledContent(s.sport.usesGPS ? "Moving" : "Time", value: Units.duration(seconds: s.movingTime))
                    if s.sport.usesGPS && !s.sport.isSwim {
                        LabeledContent("Climbing", value: phone.units.elevation(metres: s.elevationGain))
                    }
                    if let hr = s.averageHeartRate {
                        LabeledContent("Avg HR", value: "\(hr) bpm")
                    }
                    if let power = s.averagePower {
                        LabeledContent("Avg power", value: "\(power) W")
                    }
                    if let kcal = s.calories {
                        LabeledContent("Active", value: "\(Units.whole(kcal)) kcal")
                    }
                }
                // Nothing to report when nothing was sent: too short to keep, or the Watch couldn't store it (the error says which).
                if !workout.lastSent {
                    EmptyView()
                } else if phone.waitingToSend == 0, let direct = phone.lastDirect, -direct.timeIntervalSinceNow < 3600 {
                    Label("Uploaded to Headwind", systemImage: "checkmark.icloud")
                        .font(.footnote)
                        .foregroundStyle(.green)
                } else if phone.waitingToSend > 0, let problem = phone.sendProblem {
                    Label("Not sent to iPhone: \(problem)", systemImage: "exclamationmark.circle")
                        .font(.footnote)
                        .foregroundStyle(.orange)
                } else {
                    Label(phone.waitingToSend > 0 ? "Sending to iPhone…" : "Sent to iPhone",
                          systemImage: phone.waitingToSend > 0 ? "arrow.up.circle" : "checkmark.circle")
                        .font(.footnote)
                        .foregroundStyle(phone.waitingToSend > 0 ? Color.secondary : Color.green)
                }
                if let error = workout.error {
                    Text(error.localizedDescription).font(.footnote).foregroundStyle(.orange)
                }
                Button("Done") { workout.dismissSummary() }
                    .padding(.top, 4)
            }
        }
    }
}
