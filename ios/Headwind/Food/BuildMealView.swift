import SwiftUI

/// Build a meal: a name and its ingredients, each found as a food is for the diary, kept as a saved meal under Recipes. Nothing is logged.
struct BuildMealView: View {
    /// The meal and the day the add screen is open for: the ingredients' Recent list is that meal's.
    var meal: Today.Meal
    var day: String
    var saved: () -> Void
    @Environment(FoodDiary.self) private var diary
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var ingredients: [Ingredient] = []
    @State private var adding = false
    @State private var saving = false
    @State private var error: String?

    private struct Ingredient: Identifiable {
        let id = UUID()
        var food: FoodLogBody
    }

    private var title: String { name.trimmingCharacters(in: .whitespaces) }
    private var kcal: Double { ingredients.reduce(0) { $0 + ($1.food.calories ?? 0) } }

    var body: some View {
        NavigationStack {
            Form {
                Section("Meal name") {
                    TextField("e.g. Post-ride recovery", text: $name).accessibilityLabel("Meal name").accessibilityIdentifier("build-name")
                }
                Section {
                    if ingredients.isEmpty { Text("No ingredients yet").foregroundStyle(.secondary) }
                    ForEach(ingredients) { ingredient in
                        HStack {
                            VStack(alignment: .leading, spacing: 1) {
                                Text(ingredient.food.name)
                                if let grams = ingredient.food.serving_g {
                                    Text("\(FoodNumber.text(grams / ingredient.food.quantity))g × \(FoodNumber.text(ingredient.food.quantity, places: 2))")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                            }
                            Spacer()
                            Text("\(Units.whole(ingredient.food.calories ?? 0)) kcal").monospacedDigit().foregroundStyle(.secondary)
                            Button { ingredients.removeAll { $0.id == ingredient.id } } label: { Image(systemName: "xmark").padding(6).contentShape(Rectangle()) }
                                .buttonStyle(.borderless)
                                .accessibilityLabel("Remove \(ingredient.food.name)")
                        }
                        .accessibilityElement(children: .contain)
                        .accessibilityIdentifier("ingredient")
                    }
                    Button("Add ingredient", systemImage: "plus") { adding = true }.accessibilityIdentifier("add-ingredient")
                } header: {
                    Text("Ingredients")
                } footer: {
                    Text("\(Units.whole(kcal)) kcal").font(.headline).monospacedDigit().accessibilityIdentifier("build-total")
                }
                if let error { Section { Text(error).foregroundStyle(.red).accessibilityIdentifier("build-error") } }
            }
            .navigationTitle("Build a meal")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save meal") { Task { await save() } }
                        .disabled(title.isEmpty || ingredients.isEmpty || saving)
                        .accessibilityIdentifier("save-meal")
                }
            }
            .sheet(isPresented: $adding) {
                AddFoodView(meal: meal, day: day) { ingredients.append(Ingredient(food: $0)) }
            }
            .interactiveDismissDisabled(!ingredients.isEmpty || saving)
        }
    }

    private func save() async {
        saving = true
        defer { saving = false }
        do throws(AppError) {
            try await diary.saveMeal(name: title, foods: ingredients.map(\.food))
            saved()
            dismiss()
        } catch {
            self.error = "Headwind could not save the meal. \(error.localizedDescription)"
        }
    }
}
