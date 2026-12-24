import PhotosUI
import SwiftUI

/// A meal or a drink from photos, a description, or both: the AI's estimate, checked before it's logged (the Nutrition page's Photo and Describe).
struct MealPhotoView: View {
    /// The day it's logged on.
    var day: String
    var done: () -> Void
    @Environment(FoodDiary.self) private var diary
    @Environment(Session.self) private var session
    @AppStorage("mealCountWater") private var countWater = true
    @State private var meal: String
    @State private var step = Step.pick
    @State private var review: MealReview?
    @State private var error: String?
    @State private var asking: Task<Void, Never>?
    @State private var picked: [PhotosPickerItem] = []
    /// Photos picked and not ready yet.
    @State private var preparing = 0
    @State private var camera = false
    @State private var nameless = false
    @FocusState private var writing: Bool

    private enum Step { case pick, busy, review }

    init(meal: String, day: String, done: @escaping () -> Void) {
        self.day = day
        self.done = done
        _meal = State(initialValue: meal)
    }

    private var draft: MealDraft { diary.mealDraft }
    private var room: Int { draft.room - preparing }

    var body: some View {
        Group {
            switch step {
            case .pick: pick
            case .busy: busy
            case .review:
                if let shown = review {
                    MealReviewForm(review: Binding(get: { review ?? shown }, set: { review = $0 }), meal: $meal, photo: draft.photos.first?.jpeg,
                                   again: { step = .pick; writing = true })
                }
            }
        }
        .navigationTitle(step == .review ? "Check the estimate" : "What did you have?")
        .navigationBarTitleDisplayMode(.inline)
        .navigationBarBackButtonHidden(step != .pick)
        .toolbar {
            if step == .review {
                ToolbarItem(placement: .topBarLeading) { Button("Back") { step = .pick } }
            }
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button("Done") { UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil) }
            }
        }
        .safeAreaInset(edge: .bottom) { foot }
        .task { if session.info?.ai == false { await session.refreshInfo() } }          // it may have been set up since
        .onDisappear { asking?.cancel() }
        .onChange(of: picked) {
            guard !picked.isEmpty else { return }
            let items = picked
            picked = []
            Task { await add(items) }
        }
        .onChange(of: review?.countWater) { if let on = review?.countWater { countWater = on } }
        .fullScreenCover(isPresented: $camera) {
            CameraPicker { image in
                camera = false
                if let image { add(PhotoPrep.jpeg(from: image)) }
            }
            .ignoresSafeArea()
        }
        .alert("Enter a name and the calories.", isPresented: $nameless) {}
    }

    // MARK: - The photos and the note

    private var pick: some View {
        Form {
            if session.info?.ai == false {
                Section {
                    Label("Your Headwind has no AI provider, thus it cannot estimate a meal. Set one up on the web, in Settings → AI. The app keeps what you add here until then.",
                          systemImage: "exclamationmark.triangle")
                        .accessibilityIdentifier("no-ai")
                }
            }
            if let error {
                Section { Text(error).foregroundStyle(.red).accessibilityIdentifier("meal-error") }
            }
            Section {
                if !draft.photos.isEmpty || preparing > 0 { thumbnails }
                if room > 0 {
                    if CameraPicker.isAvailable {
                        Button(draft.photos.isEmpty ? "Take a photo" : "Another photo", systemImage: "camera") { camera = true }
                    }
                    PhotosPicker(selection: $picked, maxSelectionCount: room, selectionBehavior: .ordered, matching: .images) {
                        Label("Choose from library", systemImage: "photo.on.rectangle")
                    }
                    .accessibilityIdentifier("meal-library")
                }
            } header: {
                if let from = draft.keptFrom {
                    HStack {
                        Text("Kept from \(from.formatted(date: .abbreviated, time: .shortened))")
                        Spacer()
                        Button("Clear") { draft.clear(); error = nil }.accessibilityIdentifier("clear-draft")
                    }
                    .textCase(nil)
                }
            } footer: {
                Text("Take it from above, in good light, with the full plate in view. You can also add the packet, the menu or the receipt. The maximum is \(MealDraft.maxPhotos) photos.")
            }
            Section {
                TextField(draft.photos.isEmpty ? "e.g. a pint of Guinness and a bag of salt and vinegar crisps" : "e.g. large portion, half the chips left, no sauce",
                          text: Binding(get: { draft.note }, set: { draft.setNote($0) }), axis: .vertical)
                    .lineLimit(3...8)
                    .focused($writing)
                    .accessibilityLabel(noteLabel)
                    .accessibilityIdentifier("meal-note")
            } header: {
                Text(noteLabel).textCase(nil)
            } footer: {
                Text("The AI estimates the calories, macros and any alcohol. You can correct all of it before Headwind logs it.")
            }
        }
        .scrollDismissesKeyboard(.interactively)
    }

    private var noteLabel: String { draft.photos.isEmpty ? "Or describe it" : "More information for the AI (optional)" }

    private var thumbnails: some View {
        HStack(spacing: 10) {
            ForEach(Array(draft.photos.enumerated()), id: \.element.id) { n, photo in
                JPEGThumb(jpeg: photo.jpeg, size: 68)
                    .accessibilityElement()
                    .accessibilityLabel("Photo \(n + 1)")
                    .accessibilityAddTraits(.isImage)
                    .accessibilityIdentifier("meal-photo")
                    .overlay(alignment: .topTrailing) {
                        Button { draft.remove(photo.id) } label: {
                            Image(systemName: "xmark.circle.fill")
                                .font(.title3)
                                .symbolRenderingMode(.palette)
                                .foregroundStyle(.white, .black.opacity(0.6))
                                .padding(8)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.borderless)
                        .offset(x: 12, y: -12)
                        .accessibilityLabel("Remove photo \(n + 1)")
                    }
            }
            ForEach(0..<preparing, id: \.self) { _ in ProgressView().frame(width: 68, height: 68) }
        }
        .padding(.vertical, 6)
    }

    private func add(_ items: [PhotosPickerItem]) async {
        error = nil
        preparing += items.count
        for item in items {
            let raw = try? await item.loadTransferable(type: Data.self)
            preparing -= 1
            add(raw.flatMap { PhotoPrep.jpeg(from: $0) })
        }
    }

    private func add(_ jpeg: Data?) {
        if let jpeg { draft.add(jpeg) } else { error = "Headwind could not read that picture." }
    }

    // MARK: - Asking

    private var busy: some View {
        VStack(spacing: 12) {
            ProgressView().controlSize(.large)
            Text(draft.photos.isEmpty ? "Estimating…" : "Looking at your meal…").font(.headline)
            Text("Usually 5–15 seconds").font(.footnote).foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func estimate() {
        writing = false
        error = nil
        step = .busy
        let photos = draft.photos.map(\.jpeg)
        asking = Task {
            do throws(AppError) {
                let found = try await diary.estimate(photos: photos, note: draft.trimmedNote)
                if Task.isCancelled { return }
                review = MealReview(found, fromPhotos: !photos.isEmpty, countWater: countWater)
                step = .review
            } catch {
                if Task.isCancelled { return }
                if !error.isNetworkError { await session.refreshInfo() }                // the AI provider may be what's missing
                if Task.isCancelled { return }
                self.error = session.info?.ai == false ? nil : Self.why(error)
                step = .pick
            }
        }
    }

    nonisolated static func why(_ error: AppError) -> String {
        let what = if case .networkError(let e) = error {
            (e as? URLError)?.code == .timedOut ? "The estimate took too long." : "An estimate needs a connection to your Headwind, and there is no connection now."
        } else {
            error.localizedDescription
        }
        return what + " The app keeps your photos and note here, thus you can try again."
    }

    // MARK: - The button at the foot

    @ViewBuilder
    private var foot: some View {
        Group {
            switch step {
            case .pick:
                Button { estimate() } label: { Text("Estimate").frame(maxWidth: .infinity) }
                    .buttonStyle(.borderedProminent)
                    .disabled(draft.isEmpty || preparing > 0)
                    .accessibilityIdentifier("estimate-meal")
            case .busy:
                Button { asking?.cancel(); step = .pick } label: { Text("Cancel").frame(maxWidth: .infinity) }
                    .buttonStyle(.bordered)
                    .accessibilityIdentifier("cancel-estimate")
            case .review:
                Button(action: log) { Text(review?.logLabel ?? "Log").monospacedDigit().frame(maxWidth: .infinity) }
                    .buttonStyle(.borderedProminent)
                    .accessibilityIdentifier("log-meal")
            }
        }
        .controlSize(.large)
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
        .background(.regularMaterial)
    }

    private func log() {
        guard let review else { return }
        if review.needsName { nameless = true; return }
        diary.log(review, for: meal, on: day)
        draft.clear()
        done()
    }
}

/// The estimate, for the athlete to correct: MealReview has the sums, this the boxes.
private struct MealReviewForm: View {
    @Binding var review: MealReview
    @Binding var meal: String
    var photo: Data?
    var again: () -> Void

    private static let boxes: [(label: String, key: WritableKeyPath<Nutrients, Double?>, places: Int, id: String)] = [
        ("kcal", \.calories, 0, "total-kcal"), ("Protein g", \.protein, 1, "total-protein"), ("Carbs g", \.carbs, 1, "total-carbs"),
        ("Fat g", \.fat, 1, "total-fat"), ("Fibre g", \.fibre, 1, "total-fibre"), ("Sugar g (total)", \.sugar, 1, "total-sugar"),
        ("Saturates g", \.satFat, 1, "total-saturates"), ("Salt g", \.salt, 2, "total-salt"),
    ]

    var body: some View {
        Form {
            Section {
                HStack(spacing: 14) {
                    if let photo { JPEGThumb(jpeg: photo, size: 72).accessibilityHidden(true) }
                    VStack(alignment: .leading, spacing: 4) {
                        if review.isNamed {
                            TextField("Name", text: $review.name, axis: .vertical)
                                .font(.headline)
                                .accessibilityLabel("Name of the entry")
                                .accessibilityIdentifier("meal-name")
                        } else {
                            Text(review.count).font(.headline)
                        }
                        Text("AI estimate · \(review.confidence) confidence").font(.caption).foregroundStyle(.secondary)
                    }
                }
                if !review.assumptions.isEmpty { Text(review.assumptions).font(.footnote).foregroundStyle(.secondary) }
            }
            Section {
                Picker("Portion size", selection: $review.scale) {
                    ForEach(MealReview.scales, id: \.self) { Text("\(FoodNumber.text($0, places: 2))×").tag($0) }
                }
                .pickerStyle(.segmented)
            } header: {
                Text("Portion size (scales everything)").textCase(nil)
            }
            Section {
                ForEach($review.items) { $item in
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            TextField("Item", text: $item.name).accessibilityLabel("Item name").accessibilityIdentifier("item-name")
                            FigureBox(label: "kcal for \(item.name)", value: item.kcal * review.scale, places: 0, id: "item-kcal") {
                                review.setKcal($0, of: item.id)
                            }
                            .frame(width: 64)
                            Text("kcal").foregroundStyle(.secondary)
                            if review.items.count > 1 {
                                Button { review.remove(item.id) } label: { Image(systemName: "xmark").padding(6).contentShape(Rectangle()) }
                                    .buttonStyle(.borderless)
                                    .accessibilityLabel("Remove \(item.name)")
                            }
                        }
                        Text(review.meta(item)).font(.caption).foregroundStyle(.secondary).monospacedDigit()
                    }
                }
                if review.items.count > 1 {
                    Picker("Log as", selection: Binding(get: { review.split }, set: { review.setSplit($0) })) {
                        Text("One entry").tag(false)
                        Text("Each item separately (\(review.items.count))").tag(true)
                    }
                    .pickerStyle(.segmented)
                }
            } header: {
                Text("What the AI found. You can rename or remove an item, or change its kcal. Its macros then change with it").textCase(nil)
            }
            Section {
                ForEach(Self.boxes, id: \.id) { box in
                    HStack {
                        Text(box.label)
                        Spacer()
                        FigureBox(label: box.label, value: review.totals[keyPath: box.key].map { $0 * review.scale }, places: box.places, prompt: "not given",
                                  id: box.id) { review.setTotal(box.key, to: $0) }
                            .frame(maxWidth: 110)
                            .disabled(review.split)                     // each item's own figures are logged: the totals only add them up
                            .foregroundStyle(review.split ? .secondary : .primary)
                    }
                }
                if review.units > 0 { Text("🍺 \(FoodNumber.text(review.units)) units of alcohol, which count in the week's units").font(.callout) }
                if review.drinkMl > 0 {
                    Toggle("Count \(Units.whole(review.drinkMl)) ml towards today's water",
                           isOn: Binding(get: { review.countWater }, set: { review.setCountWater($0) }))
                        .font(.callout)
                        .accessibilityIdentifier("count-water")
                }
            } footer: {
                Text(review.range)
            }
            Section {
                MealPicker(meal: $meal)
                Picker("Save it for the next time", selection: $review.save) {
                    ForEach(review.saveChoices, id: \.self) { Text(Self.name(of: $0)).tag($0) }
                }
                .pickerStyle(.menu)
                .accessibilityIdentifier("save-for-next-time")
            } footer: {
                Text(review.saveNote)
            }
            Section { Button("Add a note & re-estimate", action: again) }
        }
        .scrollDismissesKeyboard(.interactively)
    }

    private static func name(of save: MealReview.Save) -> String {
        switch save {
        case .no: "Don't save"
        case .goTo: "As a Go-To"
        case .food: "In My Foods (per 100 g)"
        case .meal: "As a saved meal (these items)"
        }
    }
}

/// A box for a figure that also changes by itself (a new portion, another item's kcal): it shows the figure, or while it's being typed in,
/// what's typed.
private struct FigureBox: View {
    var label: String
    var value: Double?
    var places: Int
    var prompt = ""
    var id: String
    /// Only for what a person types, nil for an empty box or one that isn't a number.
    var typed: (Double?) -> Void
    @State private var text = ""
    @FocusState private var focused: Bool

    private var shown: String { value.map { FoodNumber.text(MealReview.round($0, places), places: places) } ?? "" }

    var body: some View {
        TextField(prompt, text: Binding(get: { focused ? text : shown }, set: { new in
            guard new != (focused ? text : shown) else { return }
            text = new
            typed(FoodNumber.parse(new))
        }))
        .keyboardType(.decimalPad)
        .multilineTextAlignment(.trailing)
        .monospacedDigit()
        .focused($focused)
        .accessibilityLabel(label)
        .accessibilityIdentifier(id)
        .onChange(of: focused) {
            guard focused else { return }
            text = shown
            NumberRow.selectAll()
        }
    }
}

/// A photo still on the phone, decoded small.
private struct JPEGThumb: View {
    var jpeg: Data
    var size: CGFloat
    @State private var image: UIImage?

    var body: some View {
        Group {
            if let image { Image(uiImage: image).resizable().aspectRatio(contentMode: .fill) } else { Color(.tertiarySystemFill) }
        }
        .frame(width: size, height: size)
        .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
        .task(id: jpeg) { image = await UIImage(data: jpeg)?.byPreparingThumbnail(ofSize: CGSize(width: size * 4, height: size * 4)) }
    }
}
