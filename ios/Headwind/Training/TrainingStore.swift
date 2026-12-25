import Foundation
import Observation

/// The server's Training page on the phone: the last copy is kept, thus a workout can start without a signal.
@MainActor
@Observable
final class TrainingStore {
    private(set) var page: TrainingPage?
    private(set) var error: AppError?
    /// Why the last skip, suggestion or undo did not work.
    var problem: AppError?
    /// The workouts changed: for the Watch.
    @ObservationIgnored var onChange: (([PlannedWorkout]) -> Void)?
    @ObservationIgnored private let file: URL

    static var standardFile: URL {
        let dir = (try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))
            ?? FileManager.default.temporaryDirectory
        return dir.appending(path: "training.json")
    }

    init(file: URL = TrainingStore.standardFile) {
        self.file = file
        page = (try? Data(contentsOf: file)).flatMap { try? JSONDecoder().decode(TrainingPage.self, from: $0) }
    }

    func load(using session: Session) async {
        guard session.info?.hasTraining == true else {
            if page != nil, session.info != nil { forget() }        // set to off on the server
            return
        }
        let server = session.pairing
        do throws(AppError) {
            let got: TrainingPage = try await session.load("training")
            guard session.pairing == server else { return }
            take(got)
            error = nil
        } catch {
            self.error = error
        }
    }

    func skip(_ workout: PlannedWorkout, _ skip: Bool, using session: Session) async {
        await change("training/workouts/\(workout.id)/\(skip ? "skip" : "unskip")", json: [String: String](), using: session)
    }

    func undo(_ workout: PlannedWorkout, using session: Session) async {
        await change("training/workouts/\(workout.id)/undo", json: [String: String](), using: session)
    }

    private struct Accept: Encodable, Sendable { var id: Int; var action: String }

    func accept(_ s: TrainingPage.Suggestion, using session: Session) async {
        await change("training/suggestion", json: Accept(id: s.id, action: s.action), using: session)
    }

    private func change(_ path: String, json: some Encodable & Sendable, using session: Session) async {
        do throws(AppError) {
            take(try await session.call { client async throws(AppError) in try await client.post(path, json: json, as: TrainingPage.self) })
        } catch {
            problem = error
            await load(using: session)          // a suggestion that is no longer there goes
        }
    }

    func take(_ new: TrainingPage) {
        page = new
        try? JSONEncoder().encode(new).write(to: file, options: .atomic)
        onChange?(new.workouts)
    }

    func forget() {
        page = nil
        error = nil
        try? FileManager.default.removeItem(at: file)
        onChange?([])
    }
}
