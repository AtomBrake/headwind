import SwiftUI

/// A food's card: how much of it, for which meal, and what that comes to. Adds it, changes an entry already in the diary, or hands it on as an
/// ingredient of a meal being built. Its own figures and photo can be put right here too, for every time it's logged from then on.
struct FoodCardView: View {
    enum Use: Equatable {
        case add(source: String)
        case edit(EntryRef)
        case ingredient(source: String)
    }

    var use: Use
    /// The day it's logged on.
    var day: String
    /// What's added, given to whoever opened the card; a change to an entry goes to the diary from here.
    var add: (FoodLogBody) -> Void
    var done: () -> Void
    @Environment(FoodDiary.self) private var diary
    @Environment(Session.self) private var session
    @State private var serving: Serving
    @State private var meal: String
    @State private var grams: String
    @State private var quantity: String
    @State private var abv: String
    @State private var goTo = GoToState.no
    @State private var deleting = false
    /// Edit nutrition: what's typed in each box, by its label, or nil when they're figures.
    @State private var typed: [String: String]?
    /// The weight the typed figures are for mustn't change under them.
    @State private var holdsAmount = false
    @State private var correcting = Correcting.no
    @State private var choosingPhoto = false
    @FocusState private var editing: Field?

    private enum Field { case grams, quantity, abv }
    private enum GoToState: Equatable { case no, saving, saved, failed(String) }
    private enum Correcting: Equatable { case no, saving, saved, failed(String) }

    init(food: Food, meal: String, use: Use, day: String, add: @escaping (FoodLogBody) -> Void = { _ in }, done: @escaping () -> Void) {
        let s = Serving(of: food)
        self.use = use
        self.day = day
        self.add = add
        self.done = done
        _serving = State(initialValue: s)
        _meal = State(initialValue: meal)
        _grams = State(initialValue: s.grams.map { FoodNumber.text($0) } ?? "")
        _quantity = State(initialValue: FoodNumber.text(s.quantity, places: 2))
        _abv = State(initialValue: s.abv.map { FoodNumber.text($0) } ?? "")
    }

    private var food: Food { serving.food }
    private var isEdit: Bool { if case .edit = use { true } else { false } }
    private var isIngredient: Bool { if case .ingredient = use { true } else { false } }
    /// Go-Tos has it already when it was opened from there.
    private var offersGoTo: Bool { !isIngredient && use != .add(source: AddFoodTab.goTos.source) }

    var body: some View {
        Form {
            Section { FoodHeader(food: food) }
            Section {
                NumberRow(label: "Serving (g)", text: $grams, prompt: "grams", id: "serving-grams").focused($editing, equals: .grams)
                NumberRow(label: "Quantity", text: $quantity, prompt: "1", unit: "servings", id: "serving-quantity").focused($editing, equals: .quantity)
                if food.isDrink {
                    NumberRow(label: "Strength (% ABV)", text: $abv, prompt: "e.g. 40",
                              unit: serving.total.nutrients.alcoholUnits.map { "= \(FoodNumber.text($0)) units" }, id: "serving-abv")
                        .focused($editing, equals: .abv)
                }
                if !isIngredient { MealPicker(meal: $meal) }
            } header: {
                Text(isEdit ? "Edit Your Food" : isIngredient ? "Add Ingredient" : "Add Your Food")
            } footer: {
                VStack(alignment: .leading, spacing: 6) {
                    Text(serving.needsBase
                         ? "This entry has no weight. Enter the weight of this portion one time. After that, if you change the weight, the macros change with it."
                         : "If you change the weight, the calories and macros change with it.")
                    if food.isDrink && food.abv == nil && food.nutrients.alcoholUnits == nil {
                        Text("This is probably a drink. Enter the strength from the bottle, and Headwind counts the units. Headwind keeps the strength for the next time.")
                    }
                }
            }
            .disabled(holdsAmount)
            nutrition
            if offersGoTo || isEdit {
                Section {
                    if offersGoTo {
                        Button(goToLabel) { Task { await addToGoTos() } }
                            .disabled(goTo == .saving || goTo == .saved)
                        if case .failed(let why) = goTo { Text(why).font(.footnote).foregroundStyle(.red) }
                    }
                    if isEdit {
                        Button("Delete entry", role: .destructive) { deleting = true }
                    }
                }
            }
        }
        .navigationTitle(food.name)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                // While the figures are being put right it saves those, as the web's does, so that they aren't left behind
                Button(isEdit ? "Update" : isIngredient ? "Add to meal" : "Add") { if typed != nil { Task { await saveNutrition() } } else { save() } }
                    .disabled(correcting == .saving)
                    .accessibilityIdentifier("save-food")
            }
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button("Done") { editing = nil }
            }
        }
        .confirmationDialog("Delete this entry?", isPresented: $deleting, titleVisibility: .visible) {
            Button("Delete", role: .destructive) {
                if case .edit(let ref) = use { diary.delete(ref, name: food.name, on: day) }
                done()
            }
        }
        .onChange(of: grams) { serving.grams = FoodNumber.parse(grams) }
        .onChange(of: quantity) { serving.quantity = FoodNumber.parse(quantity).flatMap { $0 > 0 ? $0 : nil } ?? 1 }
        .onChange(of: abv) { serving.abv = FoodNumber.parse(abv) }
        .onChange(of: editing) { old, _ in if old == .grams { settleBase() } }
        .sheet(isPresented: $choosingPhoto) {
            FoodPhotoSheet(food: food) { url in
                serving.food.imageUrl = url
                choosingPhoto = false
                Task { await diary.refresh() }                              // the server has put it on the entries of this food
            }
        }
    }

    // MARK: - Its own figures and photo

    private var nutrition: some View {
        Section {
            if typed != nil {
                ForEach(NutrientBox.all) { box in
                    NumberRow(label: box.label, text: Binding(get: { typed?[box.label] ?? "" }, set: { typed?[box.label] = $0 }), prompt: "not known",
                              unit: box.unit, id: box.id)
                }
            } else {
                NutrientGrid(nutrients: serving.total.nutrients)
            }
            if session.info?.hasWholeDiary == true {
                Button(typed != nil ? "Save nutrition" : correcting == .saved ? "✓ Saved to your database" : "Edit nutrition",
                       systemImage: typed != nil ? "square.and.arrow.down" : "pencil") {
                    if typed != nil { Task { await saveNutrition() } } else { beginCorrecting() }
                }
                .disabled(correcting == .saving)
                .accessibilityIdentifier("edit-nutrition")
                if typed != nil { Button("Cancel", role: .cancel) { endCorrecting(.no) }.accessibilityIdentifier("cancel-nutrition") }
                if case .failed(let why) = correcting { Text(why).font(.footnote).foregroundStyle(.red).accessibilityIdentifier("nutrition-error") }
                Button("Update photo", systemImage: "camera") { choosingPhoto = true }.accessibilityIdentifier("update-photo")
            }
        }
    }

    private func beginCorrecting() {
        editing = nil
        settleBase()
        let total = serving.total
        typed = Dictionary(uniqueKeysWithValues: NutrientBox.all.map { box in
            (box.label, total.nutrients[keyPath: box.key].map { FoodNumber.text(MealReview.round($0, box.places), places: box.places) } ?? "")
        })
        holdsAmount = total.grams != nil
        correcting = .no
    }

    private func endCorrecting(_ state: Correcting) {
        typed = nil
        holdsAmount = false
        correcting = state
    }

    private func saveNutrition() async {
        guard let typed else { return }
        var figures = Nutrients()
        for box in NutrientBox.all { figures[keyPath: box.key] = FoodNumber.parse(typed[box.label] ?? "") }
        guard figures.calories != nil else { correcting = .failed("Enter the calories."); return }
        settleBase()
        guard let correction = serving.correction(to: figures) else {
            correcting = .failed("First enter a serving size in grams. Headwind saves the values per 100g.")
            return
        }
        correcting = .saving
        do throws(AppError) {
            try await diary.save(correction)
        } catch {
            correcting = .failed("Headwind could not save it. Try again. \(error.localizedDescription)")
            return
        }
        serving.correct(to: figures)
        endCorrecting(.saved)
        if case .edit(let ref) = use { diary.change(ref, to: body(source: "manual")) }      // the entry itself is put right too
        try? await Task.sleep(for: .seconds(2.5))
        if correcting == .saved { correcting = .no }
    }

    private func body(source: String) -> FoodLogBody { FoodLogBody(serving, date: day, meal: meal, source: source) }

    /// The first weight given to an entry that had none is what its figures weigh. Taken when the box is left, not at each key: 2, 25 and 250
    /// mustn't each scale them.
    private func settleBase() {
        if serving.needsBase, let g = serving.grams, g > 0 { serving.baseGrams = g }
    }

    private func save() {
        settleBase()
        switch use {
        case .add(let source), .ingredient(let source): add(body(source: source))
        case .edit(let ref): diary.change(ref, to: body(source: "manual"))
        }
        done()
    }

    private var goToLabel: String { goTo == .saved ? "Added to Go-Tos ✓" : "Add to Go-Tos" }

    private func addToGoTos() async {
        settleBase()
        goTo = .saving
        do throws(AppError) {
            try await diary.addToGoTos(serving)
            goTo = .saved
        } catch {
            goTo = .failed(error.localizedDescription)
        }
    }
}

/// An entry's card in a sheet of its own.
struct EditFoodView: View {
    var row: DiaryRow
    var day: String
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            FoodCardView(food: Food(entry: row.entry), meal: row.entry.mealType ?? "uncategorised", use: .edit(row.ref ?? .server(row.entry.id)),
                         day: day) { dismiss() }
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                }
        }
    }
}

private struct FoodHeader: View {
    var food: Food

    private var badges: [String] {
        [food.verified ? "✓ Verified" : nil, food.sharedFrom.map { "From \($0)" }, food.nutriScoreLabel].compactMap { $0 } + food.tags.map(\.label)
    }

    var body: some View {
        HStack(spacing: 14) {
            FoodThumb(url: food.imageUrl, size: 72)
            VStack(alignment: .leading, spacing: 2) {
                if let brand = food.brand { Text(brand).font(.caption).foregroundStyle(.secondary) }
                Text(food.name).font(.headline)
                if !badges.isEmpty { Text(badges.joined(separator: " · ")).font(.caption).foregroundStyle(.secondary) }
            }
        }
        .accessibilityElement(children: .combine)
    }
}

/// The figures, with the Nutrition page's names for them.
private struct NutrientGrid: View {
    var nutrients: Nutrients

    private var tiles: [(String, String)] {
        func g(_ v: Double?, _ places: Int = 0) -> String { v.map { FoodNumber.text($0, places: places) + "g" } ?? "–" }
        let n = nutrients
        return [("Calories", Units.whole(n.calories)), ("Protein", g(n.protein)), ("Carbs", g(n.carbs)), ("Fats", g(n.fat)), ("Fibre", g(n.fibre, 1)),
                ("Total sugar", g(n.sugar, 1)), ("Saturates", g(n.satFat, 1)), ("Salt", g(n.salt, 2))]
    }

    var body: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 72), spacing: 12, alignment: .topLeading)], alignment: .leading, spacing: 12) {
            ForEach(tiles, id: \.0) { Stat(value: $0.1, caption: $0.0).accessibilityElement(children: .combine) }
        }
    }
}

/// The boxes of Edit nutrition, in the figures' order and to their places.
private struct NutrientBox: Identifiable {
    var label: String
    var key: WritableKeyPath<Nutrients, Double?>
    var unit = "g"
    var places = 1
    var id: String { "nutrition-" + label.lowercased().replacingOccurrences(of: " ", with: "-") }

    @MainActor static let all = [
        NutrientBox(label: "Calories", key: \.calories, unit: "kcal"), NutrientBox(label: "Protein", key: \.protein), NutrientBox(label: "Carbs", key: \.carbs),
        NutrientBox(label: "Fats", key: \.fat), NutrientBox(label: "Fibre", key: \.fibre), NutrientBox(label: "Total sugar", key: \.sugar),
        NutrientBox(label: "Saturates", key: \.satFat), NutrientBox(label: "Salt", key: \.salt, places: 2),
    ]
}

/// A labelled box for a number, as text so that an empty box means unknown. A tap selects what's there: the cursor can land in front of it, and a 2
/// typed over a quantity of 1 mustn't make 21.
struct NumberRow: View {
    var label: String
    @Binding var text: String
    var prompt = ""
    var unit: String?
    var id: String
    @FocusState private var focused: Bool

    var body: some View {
        HStack {
            Text(label)
            Spacer()
            TextField(prompt, text: $text)
                .keyboardType(.decimalPad)
                .multilineTextAlignment(.trailing)
                .monospacedDigit()
                .frame(maxWidth: 110)
                .focused($focused)
                .accessibilityLabel(label)
                .accessibilityIdentifier(id)
            if let unit { Text(unit).foregroundStyle(.secondary) }
        }
        .onChange(of: focused) {
            guard focused, !text.isEmpty else { return }
            Self.selectAll()
        }
    }

    static func selectAll() {
        DispatchQueue.main.async {                                        // once the tap has placed its cursor
            UIApplication.shared.sendAction(#selector(UIResponder.selectAll(_:)), to: nil, from: nil, for: nil)
        }
    }
}

/// A food typed in, for one no list or barcode has.
struct ManualFoodView: View {
    var day: String
    /// Typed in as an ingredient of a meal being built, which has no meal of the day.
    var isIngredient: Bool
    var add: (FoodLogBody) -> Void
    var done: () -> Void
    @State private var name: String
    @State private var meal: String
    @State private var kcal = ""
    @State private var grams = ""
    @State private var protein = ""
    @State private var carbs = ""
    @State private var fat = ""

    init(name: String, meal: String, day: String, isIngredient: Bool = false, add: @escaping (FoodLogBody) -> Void, done: @escaping () -> Void) {
        self.day = day
        self.isIngredient = isIngredient
        self.add = add
        self.done = done
        _name = State(initialValue: name)
        _meal = State(initialValue: meal)
    }

    private var title: String { name.trimmingCharacters(in: .whitespaces) }

    var body: some View {
        Form {
            Section {
                TextField("e.g. Banana, Chicken breast", text: $name).accessibilityLabel("Name").accessibilityIdentifier("manual-name")
                NumberRow(label: "Calories (kcal)", text: $kcal, prompt: "e.g. 90", id: "manual-kcal")
                NumberRow(label: "Serving (g)", text: $grams, prompt: "optional", id: "manual-grams")
                NumberRow(label: "Protein (g)", text: $protein, prompt: "optional", id: "manual-protein")
                NumberRow(label: "Carbs (g)", text: $carbs, prompt: "optional", id: "manual-carbs")
                NumberRow(label: "Fat (g)", text: $fat, prompt: "optional", id: "manual-fat")
                if !isIngredient { MealPicker(meal: $meal) }
            } footer: {
                Text("Enter a name and the calories.")
            }
        }
        .navigationTitle("Manual entry")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                Button(isIngredient ? "Add to meal" : "Log it", action: save)
                    .disabled(title.isEmpty || FoodNumber.parse(kcal) == nil)
                    .accessibilityIdentifier("save-food")
            }
        }
    }

    private func save() {
        let n = Nutrients(calories: FoodNumber.parse(kcal), protein: FoodNumber.parse(protein), carbs: FoodNumber.parse(carbs), fat: FoodNumber.parse(fat))
        add(FoodLogBody(date: day, name: title, nutrients: n, grams: FoodNumber.parse(grams).flatMap { $0 > 0 ? $0 : nil }, meal: meal, source: "manual"))
        done()
    }
}
