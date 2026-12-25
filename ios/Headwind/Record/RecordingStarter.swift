import Foundation
import Observation

/// Starts a recording, for the Record screen's Start button and for the Action button, Siri and Shortcuts (StartRecordingIntent) alike.
@MainActor
@Observable
final class RecordingStarter {
    enum Outcome: Equatable {
        case started(Sport)
        /// Nothing was changed: this one goes on.
        case alreadyRecording(Sport)
    }

    /// Why the last start from outside the app didn't happen, for the Record screen to say.
    var problem: AppError?

    private let recorder: PhoneRideRecorder
    private let store: RideStore
    private let live: LiveShareController
    private let session: Session
    /// Set by the app: brings the Record screen to the front.
    @ObservationIgnored var showRecord: () -> Void = {}
    private let workouts: WorkoutGuide?

    init(recorder: PhoneRideRecorder, store: RideStore, live: LiveShareController, session: Session, workouts: WorkoutGuide? = nil) {
        self.recorder = recorder
        self.store = store
        self.live = live
        self.session = session
        self.workouts = workouts
    }

    /// Start the chosen sport, on the bike or in the kit its pickers show. An unsaved recovered recording is saved first, since starting one
    /// replaces the journal it lives in; if it can't be saved, this throws and nothing starts.
    func start() throws(AppError) {
        guard !recorder.isRecording else { return }
        if recorder.recovered != nil {
            _ = try recorder.saveRecovered(into: store.keepFromPhone)
            Task { await store.uploadPending(using: session) }
        }
        recorder.start(bike: Bike.pick(recorder.chosenBike, from: session.bikes, for: recorder.sport),
                       kit: Kit.pick(recorder.chosenKit, from: session.kit, for: recorder.sport),
                       workout: workouts?.workout(for: recorder.sport)?.id)
        if let id = recorder.recordingID { workouts?.begin(recording: id, sport: recorder.sport) }
        if live.wanted, session.isOn(.live), recorder.isRecording, recorder.sport.usesGPS {
            Task { await live.start(recorder: recorder, pairing: session.pairing) }
        }
    }

    /// Start a sport from outside the app, which is on screen by now, and show it on the Record screen. A recording under way is shown as it is:
    /// it's never stopped, replaced or changed to another sport. Stopping one is left to the app, which asks whether to save or discard it.
    func start(_ sport: Sport) throws(AppError) -> Outcome {
        problem = nil
        // Unpaired, the app is on its pairing screen, which says what to do; with a recording under way it's on that instead.
        guard recorder.isRecording || session.pairing != nil else { throw .notPaired }
        showRecord()
        guard !recorder.isRecording else { return .alreadyRecording(recorder.sport) }
        do throws(AppError) {
            guard sport.phoneCanRecord else { throw .validationError(message: "Record a \(sport.title.lowercased()) on your Apple Watch.") }
            if sport.usesGPS, [.denied, .restricted].contains(recorder.authorization) {
                throw .validationError(message: "Location access is off, thus Headwind cannot record a \(sport.title.lowercased()). Allow it in Settings.")
            }
            recorder.choose(sport: sport)
            do throws(AppError) {
                try start()
            } catch {
                // A recovered recording too short to keep is gone now, with nothing left to lose; the press still means "start".
                guard recorder.recovered == nil else { throw error }
                try start()
            }
        } catch {
            problem = error
            throw error
        }
        return .started(sport)
    }
}

extension RideStore {
    /// A recording made on this phone, with a track or (nil) timed only.
    func keepFromPhone(gpx: Data?, summary: RideSummary, id: UUID) throws(AppError) -> SavedRide {
        if let gpx { return try add(gpx: gpx, summary: summary, source: .phone, id: id) }
        return try addSession(summary: summary, source: .phone, id: id)
    }
}
