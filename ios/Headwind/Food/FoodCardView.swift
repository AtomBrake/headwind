import SwiftUI

/// A food's card: how much of it, for which meal, and what that comes to. Adds it, or changes an entry already in the diary.
struct FoodCardView: View {
    enum Use: Equatable {
        case add(source: String)
        case edit(EntryRef)
    }

    var use: Use
    var done: () -> Void
    @Environment(FoodDiary.self) private var diary
    @State private var serving: Serving
    @State private var meal: String
    @State private var grams: String
    @State private var quantity: String
    @State private var abv: String
    @State private var goTo = GoToState.no
    @State private var deleting = false
    @FocusState private var editing: Field?

    private enum Field { case grams, quantity, abv }
    private enum GoToState: Equatable { case no, saving, saved, failed(String) }

    init(food: Food, meal: String, use: Use, done: @escaping () -> Void) {
        let s = Serving(of: food)
        self.use = use
        self.done = done
        _serving = State(initialValue: s)
        _meal = State(initialValue: meal)
        _grams = State(initialValue: s.grams.map { FoodNumber.text($0) } ?? "")
        _quantity = State(initialValue: FoodNumber.text(s.quantity, places: 2))
        _abv = State(initialValue: s.abv.map { FoodNumber.text($0) } ?? "")
    }

    private var food: Food { serving.food }
    private var isEdit: Bool { if case .edit = use { true } else { false } }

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
                MealPicker(meal: $meal)
            } header: {
                Text(isEdit ? "Edit Your Food" : "Add Your Food")
            } footer: {
                VStack(alignment: .leading, spacing: 6) {
                    Text(serving.needsBase
                         ? "No weight recorded for this entry. Enter the weight of this portion once, then change it any time and the macros scale."
                         : "Change the weight and the calories and macros scale to match.")
                    if food.isDrink && food.abv == nil && food.nutrients.alcoholUnits == nil {
                        Text("This looks like a drink. Check the strength on the bottle and Headwind counts the units (and remembers it for next time).")
                    }
                }
            }
            Section { NutrientGrid(nutrients: serving.total.nutrients) }
            Section {
                Button(goToLabel) { Task { await addToGoTos() } }
                    .disabled(goTo == .saving || goTo == .saved)
                if case .failed(let why) = goTo { Text(why).font(.footnote).foregroundStyle(.red) }
                if isEdit {
                    Button("Delete entry", role: .destructive) { deleting = true }
                }
            }
        }
        .navigationTitle(food.name)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                Button(isEdit ? "Update" : "Add", action: save).accessibilityIdentifier("save-food")
            }
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button("Done") { editing = nil }
            }
        }
        .confirmationDialog("Delete this entry?", isPresented: $deleting, titleVisibility: .visible) {
            Button("Delete", role: .destructive) {
                if case .edit(let ref) = use { diary.delete(ref, name: food.name) }
                done()
            }
        }
        .onChange(of: grams) { serving.grams = FoodNumber.parse(grams) }
        .onChange(of: quantity) { serving.quantity = FoodNumber.parse(quantity).flatMap { $0 > 0 ? $0 : nil } ?? 1 }
        .onChange(of: abv) { serving.abv = FoodNumber.parse(abv) }
        .onChange(of: editing) { old, _ in if old == .grams { settleBase() } }
    }

    /// The first weight given to an entry that had none is what its figures weigh. Taken when the box is left, not at each key: 2, 25 and 250
    /// mustn't each scale them.
    private func settleBase() {
        if serving.needsBase, let g = serving.grams, g > 0 { serving.baseGrams = g }
    }

    private func save() {
        settleBase()
        switch use {
        case .add(let source): diary.log(FoodLogBody(serving, date: diary.day, meal: meal, source: source))
        case .edit(let ref): diary.change(ref, to: FoodLogBody(serving, date: diary.day, meal: meal, source: "manual"))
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
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            FoodCardView(food: Food(entry: row.entry), meal: row.entry.mealType ?? "uncategorised", use: .edit(row.ref ?? .server(row.entry.id))) { dismiss() }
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
    var done: () -> Void
    @Environment(FoodDiary.self) private var diary
    @State private var name: String
    @State private var meal: String
    @State private var kcal = ""
    @State private var grams = ""
    @State private var protein = ""
    @State private var carbs = ""
    @State private var fat = ""

    init(name: String, meal: String, done: @escaping () -> Void) {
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
                MealPicker(meal: $meal)
            } footer: {
                Text("Name and calories are required.")
            }
        }
        .navigationTitle("Manual entry")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                Button("Log it", action: save)
                    .disabled(title.isEmpty || FoodNumber.parse(kcal) == nil)
                    .accessibilityIdentifier("save-food")
            }
        }
    }

    private func save() {
        let n = Nutrients(calories: FoodNumber.parse(kcal), protein: FoodNumber.parse(protein), carbs: FoodNumber.parse(carbs), fat: FoodNumber.parse(fat))
        diary.log(FoodLogBody(date: diary.day, name: title, nutrients: n, grams: FoodNumber.parse(grams).flatMap { $0 > 0 ? $0 : nil }, meal: meal,
                              source: "manual"))
        done()
    }
}
