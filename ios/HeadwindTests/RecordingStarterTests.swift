import AppIntents
import Foundation
import Testing
@testable import Headwind

@MainActor
struct RecordingStarterTests {
    private let folder = FileManager.default.temporaryDirectory.appending(path: "starter-\(UUID().uuidString)", directoryHint: .isDirectory)

    private struct Parts {
        var starter: RecordingStarter
        var recorder: PhoneRideRecorder
        var store: RideStore
    }

    /// Timed sports only: a test has no location permission to rely on.
    private func make(paired: Bool = true) throws -> Parts {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let name = "starter-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: name)!
        defaults.removePersistentDomain(forName: name)
        let recorder = PhoneRideRecorder(journal: RideJournal(url: folder.appending(path: "journal.jsonl")), choices: RecordChoices(defaults: defaults))
        let store = RideStore(directory: folder.appending(path: "rides", directoryHint: .isDirectory))
        let pairing = Pairing(server: URL(string: "http://localhost:9")!, token: "hw_TestOnlyNotARealToken0123456789abcdefghij")
        let session = Session(store: MemoryPairingStore(paired ? pairing : nil), defaults: defaults)
        return Parts(starter: RecordingStarter(recorder: recorder, store: store, live: LiveShareController(defaults: defaults), session: session),
                     recorder: recorder, store: store)
    }

    @Test func startsTheChosenSportAndShowsIt() throws {
        let p = try make()
        var shown = 0
        p.starter.showRecord = { shown += 1 }
        #expect(try p.starter.start(.yoga) == .started(.yoga))
        #expect(p.recorder.state == .recording && p.recorder.sport == .yoga && shown == 1)
        p.recorder.discard()
    }

    @Test func aRecordingUnderWayGoesOnUntouched() throws {
        let p = try make()
        _ = try p.starter.start(.strength)
        let id = p.recorder.recordingID, began = p.recorder.clock.startedAt
        #expect(try p.starter.start(.yoga) == .alreadyRecording(.strength))
        p.recorder.pause()
        #expect(try p.starter.start(.strength) == .alreadyRecording(.strength))
        #expect(p.recorder.state == .paused)                // not resumed either
        #expect(p.recorder.recordingID == id && p.recorder.clock.startedAt == began && p.recorder.sport == .strength)
        #expect(p.store.rides.isEmpty)
        p.recorder.discard()
    }

    @Test func aRecoveredRecordingIsSavedFirst() throws {
        let journal = RideJournal(url: folder.appending(path: "journal.jsonl"))
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let start = Date(timeIntervalSinceNow: -900), old = UUID()
        journal.begin(start: start, sport: .hiit, bikeId: nil, kitId: nil, id: old)
        journal.note(.init(at: start.addingTimeInterval(600), active: 600, distance: nil, heartRate: nil))
        let p = try make()
        #expect(p.recorder.recovered != nil)
        #expect(try p.starter.start(.yoga) == .started(.yoga))
        #expect(p.store.rides.map(\.id) == [old])
        #expect(p.recorder.recordingID != old && p.recorder.sport == .yoga)
        p.recorder.discard()
        journal.clear()
    }

    @Test func anUnpairedPhoneAndASwimAreRefusedWithAReason() throws {
        let unpaired = try make(paired: false)
        #expect(throws: AppError.self) { try unpaired.starter.start(.yoga) }
        #expect(!unpaired.recorder.isRecording)
        #expect(unpaired.starter.problem == nil)            // nothing left to pop up once it's paired
        let p = try make()
        #expect(throws: AppError.self) { try p.starter.start(.poolSwim) }
        #expect(p.starter.problem != nil && !p.recorder.isRecording)
        _ = try p.starter.start(.yoga)
        #expect(p.starter.problem == nil)
        p.recorder.discard()
    }

    @Test func everySportThePhoneRecordsIsOffered() {
        #expect(RecordingSport.allCases.map(\.sport) == Sport.phoneSports)
        for choice in RecordingSport.allCases {
            let title = RecordingSport.caseDisplayRepresentations[choice].map { String(localized: $0.title) }
            #expect(title == choice.sport.title)
        }
    }
}
