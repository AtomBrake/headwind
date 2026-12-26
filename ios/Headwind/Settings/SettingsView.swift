import SwiftUI

struct SettingsView: View {
    @Environment(Session.self) private var session
    @Environment(HealthSync.self) private var health
    @Environment(SensorManager.self) private var sensors
    @Environment(LiveShareController.self) private var live
    @Environment(RouteStore.self) private var routes
    @Environment(NoticeStore.self) private var notices
    @State private var confirmUnpair = false
    @State private var confirmRemoveHealth = false
    @State private var healthError: AppError?
    @State private var addingFriend = false
    @AppStorage(Appearance.key) private var appearance: Appearance = .auto

    var body: some View {
        NavigationStack {
            Form {
                Section("Server") {
                    LabeledContent("Address", value: session.pairing?.server.absoluteString ?? "–")
                    LabeledContent("Athlete", value: session.info?.rider ?? "–")
                    LabeledContent("Units", value: session.units.metric ? "Metric" : "Imperial")
                    if let server = session.pairing?.server {
                        Link("Open Headwind in Safari", destination: server)
                    }
                    if let update = notices.list?.update { UpdateRow(notice: update) }
                }

                Section {
                    Picker("Appearance", selection: $appearance) {
                        ForEach(Appearance.allCases) { Text($0.label).tag($0) }
                    }
                    .pickerStyle(.segmented)
                    .accessibilityIdentifier("settings-appearance")
                } header: {
                    Text("Appearance")
                } footer: {
                    Text("Auto uses the light or dark setting of your iPhone.")
                }

                Section {
                    NavigationLink {
                        SensorsView()
                    } label: {
                        LabeledContent("Bluetooth sensors", value: sensorsSummary)
                    }
                    .accessibilityIdentifier("settings-sensors")
                } header: {
                    Text("Sensors")
                } footer: {
                    Text("Heart rate straps, power meters, speed and cadence sensors and smart trainers, for recordings on the phone without the Watch.")
                }

                // Live tracking and Friends go with their switches in the server's Settings → Features, as on the web.
                if session.isOn(.live) {
                    Section {
                        Toggle("Share live location", isOn: Binding(get: { live.shareByDefault }, set: { live.shareByDefault = $0 }))
                            .accessibilityIdentifier("settings-share-live")
                        NavigationLink {
                            ContactsView()
                        } label: {
                            Label("Contacts to email it to", systemImage: "envelope")
                        }
                        .accessibilityIdentifier("settings-live-contacts")
                    } header: {
                        Text("Live tracking link")
                    } footer: {
                        Text("Each recording with GPS starts with a link. Your server emails it to the contacts that you select here. You can also send it to other people by Messages, WhatsApp or mail. It opens in any browser, with no account. It shows where you are, your track and your figures, but not the first 300 m. Each person with the link can see where you are, until one hour after you finish. You can set it to on or off for one recording on the Record screen. Your server needs an https outside address (Settings → Address and login on the web).")
                    }
                }

                if session.canFollowRoutes {
                    Section {
                        Toggle("Turn alerts", isOn: Binding(get: { routes.turnAlerts }, set: { routes.turnAlerts = $0 }))
                            .accessibilityIdentifier("settings-turn-alerts")
                        Toggle("Off-route alerts", isOn: Binding(get: { routes.alerts }, set: { routes.alerts = $0 }))
                            .accessibilityIdentifier("settings-route-alerts")
                        Picker("Off route at", selection: Binding(get: { routes.offMetres }, set: { routes.offMetres = $0 })) {
                            ForEach(OffRouteAlarm.choices, id: \.self) { m in
                                Text(session.units.elevation(metres: m)).tag(m)
                            }
                        }
                        .disabled(!routes.alerts)
                        .accessibilityIdentifier("settings-route-off")
                    } header: {
                        Text("Following a route")
                    } footer: {
                        Text("On the Record screen, select one of the routes saved on your server. The map then shows the route, the next turn, the distance to go and the estimated finish time. You get an alert before each turn. Headwind finds the turns from the bends of the route, thus it does not know the names of the roads. If you are farther than this distance from the route for some seconds, you get an alert. The Watch taps and makes a sound, and the phone sends a notification (or vibrates if the app is open). You get a second alert when you are back on the route. Your Apple Watch uses the same settings.")
                    }
                }

                if session.info?.canSuggestPhotos == true { PhotoSuggestionsSection() }

                if session.isOn(.friends) {
                    Section {
                        NavigationLink {
                            ShareWithFriendView()
                        } label: {
                            Label("Share with a friend", systemImage: "qrcode")
                        }
                        Button {
                            addingFriend = true
                        } label: {
                            Label("Add a friend", systemImage: "person.badge.plus")
                        }
                    } header: {
                        Text("Friends")
                    } footer: {
                        Text("Friends who have their own Headwind can see the activities of each other. Make a code for each friend and select what they see. To follow a friend, scan their code.")
                    }
                }

                if HealthSync.isAvailable {
                    healthSection
                }

                Section {
                    Button("Unpair this phone", role: .destructive) { confirmUnpair = true }
                } footer: {
                    Text("If you unpair, the phone and your Apple Watch delete their tokens. To make sure that no person can use the tokens, also revoke them on your server, in Settings → Phones.")
                }

                Section {
                    LabeledContent("App version", value: AppVersion.display)
                    LabeledContent("Server API", value: session.info?.api.map(String.init) ?? "–")
                }

                LogsSection()
            }
            .navigationTitle("Settings")
            .sheet(isPresented: $addingFriend) { AddFriendView() }
            .confirmationDialog("Unpair this phone?", isPresented: $confirmUnpair, titleVisibility: .visible) {
                Button("Unpair", role: .destructive) { session.unpair() }
            }
            .confirmationDialog("Remove Apple Health data from Headwind?", isPresented: $confirmRemoveHealth, titleVisibility: .visible) {
                Button("Remove and stop sending", role: .destructive) {
                    Task {
                        do throws(AppError) { try await health.removeAll(using: session) } catch { healthError = error }
                    }
                }
            } message: {
                Text("This deletes the steps, sleep, heart rate, weigh-ins and calories from Apple Health on the server. Workouts that are already uploaded stay. You can delete them in Activities. Nothing changes in Apple Health.")
            }
            .alert("Apple Health", isPresented: Binding(get: { healthError != nil }, set: { if !$0 { healthError = nil } }),
                   presenting: healthError) { _ in
                Button("OK", role: .cancel) {}
            } message: { e in
                Text(e.localizedDescription)
            }
        }
    }

    private var sensorsSummary: String {
        switch sensors.paired.count {
        case 0: "None"
        case 1: sensors.paired[0].name
        case let n: "\(n) paired"
        }
    }

    /// The figures whose switch in the server's Settings → Features is on, and workouts. One already turned on keeps being sent while it's
    /// hidden, so its page is up to date when the switch comes back on.
    private var healthMetrics: [HealthMetric] {
        HealthMetric.allCases.filter { $0.features.isEmpty || $0.features.contains(where: session.isOn) }
    }

    private var healthSection: some View {
        Section {
            Toggle(isOn: Binding(get: { Set(healthMetrics).isSubset(of: health.enabled) },
                                 set: { on in Task { await health.set(Set(healthMetrics), on: on, using: session) } })) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Allow all").bold()
                    Text("This asks for permission for all the items below at one time.").font(.caption).foregroundStyle(.secondary)
                }
            }
            ForEach(healthMetrics) { metric in
                Toggle(isOn: Binding(get: { health.enabled.contains(metric) },
                                     set: { on in Task { await health.set([metric], on: on, using: session) } })) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(metric.title)
                        Text(metric.detail).font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            Picker("Send history from", selection: Binding(get: { health.backfillDays }, set: { health.backfillDays = $0 })) {
                ForEach(HealthSync.backfillChoices, id: \.self) { days in
                    Text(days >= 365 ? "The last \(days / 365) year\(days >= 730 ? "s" : "")" : "The last \(days) days").tag(days)
                }
            }
            if !health.enabled.isEmpty {
                Button {
                    Task { await health.syncAskingFirst(using: session) }
                } label: {
                    HStack {
                        Text("Send now")
                        Spacer()
                        if health.syncing { ProgressView() }
                    }
                }
                .disabled(health.syncing)
                if let last = health.lastSync {
                    LabeledContent("Last sent", value: last.formatted(.relative(presentation: .named)))
                }
                if health.enabled.contains(.workouts) {
                    if health.workoutsSent > 0 { LabeledContent("Workouts sent", value: "\(health.workoutsSent)") }
                    if let check = health.workoutCheck {
                        LabeledContent("Last workouts found", value: check.summary)
                        if let warning = check.warning(backfillDays: health.backfillDays) {
                            Label(warning, systemImage: "exclamationmark.triangle").font(.caption).foregroundStyle(.caution)
                        }
                    }
                }
                if let error = health.lastError {
                    Label(error, systemImage: "exclamationmark.triangle").font(.caption).foregroundStyle(.caution)
                }
            }
            Button("Remove Apple Health data from Headwind", role: .destructive) { confirmRemoveHealth = true }
        } header: {
            Text("Apple Health")
        } footer: {
            Text("Headwind reads only the items that are on, and sends them to your own server. If a day also has a figure from Garmin, Headwind uses the figure from Garmin. To change what Headwind can read, use the Health app: Sharing → Apps.")
        }
    }
}
