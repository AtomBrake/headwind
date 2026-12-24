import Foundation
import Observation

/// The photos and the note for an estimate. They're kept on the phone until the meal is logged or they're cleared, so an estimate that failed (no
/// connection, no AI provider) can be tried again later, after the app has been closed too.
@MainActor
@Observable
final class MealDraft {
    struct Photo: Identifiable, Equatable {
        let id: UUID
        let jpeg: Data
    }

    /// As the server's: food_vision.MAX_MEAL_PHOTOS, and what it reads of a note.
    static let maxPhotos = 4
    static let maxNote = 600

    private(set) var photos: [Photo] = []
    private(set) var note = ""
    /// When what's here was last changed, if that was before the app was last opened.
    private(set) var keptFrom: Date?

    private struct Saved: Codable { var note: String; var photos: [UUID]; var at: Date }
    private let folder: URL
    private var file: URL { folder.appending(path: "draft.json") }
    private func photoFile(_ id: UUID) -> URL { folder.appending(path: "\(id.uuidString).jpg") }

    init(folder: URL) {
        self.folder = folder
        guard let data = try? Data(contentsOf: file), let saved = try? JSONDecoder().decode(Saved.self, from: data) else { return }
        note = saved.note
        photos = saved.photos.compactMap { id in (try? Data(contentsOf: photoFile(id))).map { Photo(id: id, jpeg: $0) } }
        if !isEmpty { keptFrom = saved.at }
    }

    var trimmedNote: String { note.trimmingCharacters(in: .whitespacesAndNewlines) }
    var isEmpty: Bool { photos.isEmpty && trimmedNote.isEmpty }
    var room: Int { Self.maxPhotos - photos.count }

    func add(_ jpeg: Data) {
        guard room > 0 else { return }
        let photo = Photo(id: UUID(), jpeg: jpeg)
        photos.append(photo)
        save(photo)
    }

    func remove(_ id: UUID) {
        photos.removeAll { $0.id == id }
        try? FileManager.default.removeItem(at: photoFile(id))
        save()
    }

    func setNote(_ text: String) {
        let text = String(text.prefix(Self.maxNote))
        guard text != note else { return }
        note = text
        save()
    }

    func clear() {
        (photos, note, keptFrom) = ([], "", nil)
        try? FileManager.default.removeItem(at: folder)
    }

    /// A phone too full to keep it still has it for as long as the app is open.
    private func save(_ new: Photo? = nil) {
        if isEmpty { return clear() }
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        if let new { try? new.jpeg.write(to: photoFile(new.id), options: .atomic) }
        try? JSONEncoder().encode(Saved(note: note, photos: photos.map(\.id), at: .now)).write(to: file, options: .atomic)
    }
}
