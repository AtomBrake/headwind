import PhotosUI
import SwiftUI

/// Choose a photo for a food: one the server finds, or the athlete's own. The server puts it on every entry of the food.
struct FoodPhotoSheet: View {
    var food: Food
    /// The photo's address, once the server has it.
    var chosen: (String) -> Void
    @Environment(FoodDiary.self) private var diary
    @Environment(\.dismiss) private var dismiss
    @State private var terms: String
    @State private var found: [FoodPhoto] = []
    @State private var status = "Searching…"
    @State private var saving = false
    @State private var search: Task<Void, Never>?
    @State private var picked: PhotosPickerItem?
    @State private var camera = false

    init(food: Food, chosen: @escaping (String) -> Void) {
        self.food = food
        self.chosen = chosen
        _terms = State(initialValue: Self.terms(for: food))
    }

    /// What the search box starts on: the name without its sizes and brackets, after the brand unless the name has it (nutrition.js, openPhotoPicker).
    nonisolated static func terms(for food: Food) -> String {
        let name = food.name.replacing(/\(.*?\)/, with: "").replacing(/\b\d+(\.\d+)?\s*(x\s*\d+\s*)?(kg|g|ml|l)\b/.ignoresCase(), with: "")
            .split(whereSeparator: \.isWhitespace).joined(separator: " ")
        guard let brand = food.brand, !brand.isEmpty, !name.localizedCaseInsensitiveContains(brand) else { return name }
        return "\(brand) \(name)"
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    HStack {
                        TextField("Search terms", text: $terms)
                            .textFieldStyle(.roundedBorder)
                            .textInputAutocapitalization(.never)
                            .submitLabel(.search)
                            .onSubmit { look(for: terms) }
                            .accessibilityIdentifier("photo-terms")
                        Button("Search") { look(for: terms) }.buttonStyle(.borderedProminent)
                    }
                    HStack {
                        if CameraPicker.isAvailable { Button("Take a photo", systemImage: "camera") { camera = true } }
                        PhotosPicker(selection: $picked, matching: .images) { Label("Choose from library", systemImage: "photo.on.rectangle") }
                            .accessibilityIdentifier("photo-library")
                    }
                    .buttonStyle(.bordered)
                    Text(status).font(.footnote).foregroundStyle(.secondary).accessibilityIdentifier("photo-status")
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 100), spacing: 10)], spacing: 10) {
                        ForEach(found) { photo in
                            Button { save { () async throws(AppError) in try await diary.setPhoto(photo.url, of: food) } } label: {
                                VStack(spacing: 4) {
                                    Color(.tertiarySystemFill)
                                        .aspectRatio(1, contentMode: .fit)
                                        .overlay {
                                            AuthedImage(path: "/nutrition/api/image", query: [URLQueryItem(name: "url", value: photo.url)], maxPixels: 400) { loaded in
                                                if !loaded { found.removeAll { $0.id == photo.id } }                   // one that won't load isn't offered
                                            }
                                        }
                                        .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                                    Text(photo.source ?? "").font(.caption2).foregroundStyle(.secondary).lineLimit(1)
                                }
                            }
                            .buttonStyle(.plain)
                            .accessibilityLabel(photo.title ?? "Photo")
                            .accessibilityIdentifier("photo-choice")
                        }
                    }
                }
                .padding(16)
            }
            .disabled(saving)
            .navigationTitle("Choose a photo")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
            .task { look(for: nil) }
            .onDisappear { search?.cancel() }
            .onChange(of: picked) {
                guard let item = picked else { return }
                picked = nil
                Task { upload((try? await item.loadTransferable(type: Data.self)).flatMap { PhotoPrep.jpeg(from: $0) }) }
            }
            .fullScreenCover(isPresented: $camera) {
                CameraPicker { image in
                    camera = false
                    if let image { upload(PhotoPrep.jpeg(from: image)) }
                }
                .ignoresSafeArea()
            }
        }
    }

    /// The first search is by every term the server works out; an edited box is searched for as it is.
    private func look(for terms: String?) {
        let terms = terms?.trimmingCharacters(in: .whitespaces)
        search?.cancel()
        found = []
        status = "Searching…"
        search = Task {
            do throws(AppError) {
                let photos = try await diary.photos(of: food, terms: terms)
                if Task.isCancelled { return }
                found = photos
                status = photos.isEmpty ? "No photos found. Try different words, or take a photo." : "Tap the correct one"
            } catch {
                if !Task.isCancelled { status = "Search failed. \(error.localizedDescription)" }
            }
        }
    }

    private func upload(_ jpeg: Data?) {
        guard let jpeg else { status = "Headwind could not read that picture."; return }
        save { () async throws(AppError) in try await diary.upload(photo: jpeg, of: food) }
    }

    private func save(_ send: @escaping @MainActor () async throws(AppError) -> String) {
        guard !saving else { return }
        saving = true
        status = "Saving…"
        Task {
            defer { saving = false }
            do throws(AppError) {
                chosen(try await send())
            } catch {
                status = "Headwind could not save it. \(error.localizedDescription)"
            }
        }
    }
}
