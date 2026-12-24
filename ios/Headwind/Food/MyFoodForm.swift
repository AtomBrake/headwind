import SwiftUI

/// Create food or Edit food: one of the athlete's own, per 100 g.
struct MyFoodForm: View {
    /// The one being changed, or nil for a new one.
    var food: Food?
    var saved: () -> Void
    @Environment(FoodDiary.self) private var diary
    @Environment(\.dismiss) private var dismiss
    @State private var name: String
    @State private var brand: String
    @State private var kcal: String
    @State private var serving: String
    @State private var protein: String
    @State private var carbs: String
    @State private var fat: String
    @State private var photo: String?
    @State private var saving = false
    @State private var error: String?
    @FocusState private var naming: Bool

    init(food: Food?, saved: @escaping () -> Void) {
        func box(_ v: Double?) -> State<String> { State(initialValue: v.map { FoodNumber.text($0, places: 2) } ?? "") }
        self.food = food
        self.saved = saved
        _name = State(initialValue: food?.name ?? "")
        _brand = State(initialValue: food?.brand ?? "")
        _kcal = box(food?.nutrients.calories)
        _serving = box(food?.servingG)
        _protein = box(food?.nutrients.protein)
        _carbs = box(food?.nutrients.carbs)
        _fat = box(food?.nutrients.fat)
        _photo = State(initialValue: food?.imageUrl)
    }

    private var entered: MyFood? {
        let title = name.trimmingCharacters(in: .whitespaces), maker = brand.trimmingCharacters(in: .whitespaces)
        guard !title.isEmpty, let calories = FoodNumber.parse(kcal) else { return nil }
        return MyFood(name: title, brand: maker.isEmpty ? nil : maker, kcal_per_100g: calories, protein_per_100g: FoodNumber.parse(protein),
                      carbs_per_100g: FoodNumber.parse(carbs), fat_per_100g: FoodNumber.parse(fat),
                      serving_g: FoodNumber.parse(serving).flatMap { $0 > 0 ? $0 : nil }, image_url: photo)
    }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    if let photo { FoodThumb(url: photo, size: 72).frame(maxWidth: .infinity) }
                    TextField("e.g. Mum's flapjack", text: $name)
                        .focused($naming)
                        .accessibilityLabel("Name")
                        .accessibilityIdentifier("my-food-name")
                    TextField("Brand (optional)", text: $brand).accessibilityLabel("Brand").accessibilityIdentifier("my-food-brand")
                }
                Section {
                    NumberRow(label: "Calories (kcal)", text: $kcal, id: "my-food-kcal")
                    NumberRow(label: "Protein (g)", text: $protein, prompt: "optional", id: "my-food-protein")
                    NumberRow(label: "Carbs (g)", text: $carbs, prompt: "optional", id: "my-food-carbs")
                    NumberRow(label: "Fat (g)", text: $fat, prompt: "optional", id: "my-food-fat")
                } header: {
                    Text("Values per 100g").textCase(nil)
                } footer: {
                    Text("Enter a name and the calories (per 100g).")
                }
                Section { NumberRow(label: "Default serving (g)", text: $serving, prompt: "optional", id: "my-food-serving") }
                if let error { Section { Text(error).foregroundStyle(.red).accessibilityIdentifier("my-food-error") } }
            }
            .navigationTitle(food == nil ? "Create food" : "Edit food")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") { Task { await save() } }.disabled(entered == nil || saving).accessibilityIdentifier("save-my-food")
                }
            }
            .onChange(of: naming) {
                let title = name.trimmingCharacters(in: .whitespaces)
                guard !naming, photo == nil, !title.isEmpty else { return }
                Task {
                    let found = await diary.stockPhoto(for: title)
                    if photo == nil, title == name.trimmingCharacters(in: .whitespaces) { photo = found }
                }
            }
        }
    }

    private func save() async {
        guard let entered else { return }
        saving = true
        defer { saving = false }
        do throws(AppError) {
            try await diary.saveMyFood(entered, id: food?.id)
            saved()
            dismiss()
        } catch {
            self.error = "Headwind could not save it. \(error.localizedDescription)"
        }
    }
}
