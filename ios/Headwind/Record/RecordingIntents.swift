import AppIntents
import UIKit

// Starting a recording from outside the app: the iPhone's Action button (Settings > Action Button > Shortcut), Siri, Shortcuts and Spotlight.
// There is no intent to stop one: that's done in the app, which asks whether to save or discard it.

/// The sports the iPhone records. The display strings are literals because the build reads them into the app's intent metadata; the names
/// match Sport.title (RecordingIntentTests).
enum RecordingSport: String, AppEnum, CaseIterable {
    case ride, ebike, run, walk, hike, indoorRide, treadmill, strength, hiit, yoga

    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Sport"

    static let caseDisplayRepresentations: [RecordingSport: DisplayRepresentation] = [
        .ride: DisplayRepresentation(title: "Ride", image: .init(systemName: "bicycle")),
        .ebike: DisplayRepresentation(title: "E-bike ride", image: .init(systemName: "bolt.fill")),
        .run: DisplayRepresentation(title: "Run", image: .init(systemName: "figure.run")),
        .walk: DisplayRepresentation(title: "Walk", image: .init(systemName: "figure.walk")),
        .hike: DisplayRepresentation(title: "Hike", image: .init(systemName: "figure.hiking")),
        .indoorRide: DisplayRepresentation(title: "Indoor ride", image: .init(systemName: "figure.indoor.cycle")),
        .treadmill: DisplayRepresentation(title: "Treadmill run", image: .init(systemName: "figure.run.circle")),
        .strength: DisplayRepresentation(title: "Strength", image: .init(systemName: "figure.strengthtraining.traditional")),
        .hiit: DisplayRepresentation(title: "HIIT", image: .init(systemName: "figure.highintensity.intervaltraining")),
        .yoga: DisplayRepresentation(title: "Yoga", image: .init(systemName: "figure.yoga")),
    ]

    var sport: Sport {
        switch self {
        case .ride: .ride
        case .ebike: .ebike
        case .run: .run
        case .walk: .walk
        case .hike: .hike
        case .indoorRide: .indoorRide
        case .treadmill: .treadmill
        case .strength: .strength
        case .hiit: .hiit
        case .yoga: .yoga
        }
    }
}

struct StartRecordingIntent: AppIntent {
    static let title: LocalizedStringResource = "Start Recording"
    static let description = IntentDescription("Opens Headwind and starts a recording of the sport that you select. If there is already a recording, it continues.")
    /// Recording needs the app on screen: iOS gives it the location only then, and it goes on with the screen locked.
    static let openAppWhenRun = true

    @Parameter(title: "Sport", requestValueDialog: "Which sport?")
    var sport: RecordingSport

    @Dependency private var starter: RecordingStarter

    static var parameterSummary: some ParameterSummary { Summary("Start recording: \(\.$sport)") }

    init() {}

    init(sport: RecordingSport) {
        self.sport = sport
    }

    @MainActor
    func perform() async throws -> some IntentResult & ProvidesDialog {
        // The app may still be on its way to the front, and a recording started before it's there gets no location.
        for _ in 0..<50 where UIApplication.shared.applicationState == .background {
            try await Task.sleep(for: .milliseconds(100))
        }
        guard UIApplication.shared.applicationState != .background else {
            throw AppError.validationError(message: "Open Headwind to start a recording.")
        }
        switch try starter.start(sport.sport) {
        case .started(let sport): return .result(dialog: "Recording: \(sport.title).")
        case .alreadyRecording(let sport): return .result(dialog: "Already recording: \(sport.title). First finish it in Headwind.")
        }
    }
}

/// What Siri and Shortcuts say when nothing started: without this they'd give a stock message in place of the reason.
extension AppError: CustomLocalizedStringResourceConvertible {
    var localizedStringResource: LocalizedStringResource { "\(localizedDescription)" }
}

/// Offered for the Action button, Siri, Shortcuts and Spotlight without setting anything up.
struct HeadwindShortcuts: AppShortcutsProvider {
    static let shortcutTileColor: ShortcutTileColor = .orange

    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: StartRecordingIntent(),
                    phrases: ["Start recording in \(.applicationName)",
                              "Start a recording in \(.applicationName)",
                              "Start \(\.$sport) in \(.applicationName)",
                              "Start a \(\.$sport) in \(.applicationName)",
                              "Record a \(\.$sport) with \(.applicationName)"],
                    shortTitle: "Start Recording", systemImageName: "record.circle")
    }
}
