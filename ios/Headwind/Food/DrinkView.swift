import SwiftUI

/// Drink: a preset or a size and a strength, for its alcohol units (the Nutrition page's Log a drink). DrinkEntry has the sums.
struct DrinkView: View {
    var presets: [Today.Drink]
    var day: String
    var done: () -> Void
    @Environment(FoodDiary.self) private var diary
    @State private var drink: DrinkEntry
    @State private var meal: String
    @State private var count = "1"
    @State private var ml = ""
    @State private var abv = ""
    @State private var kcal = ""

    init(presets: [Today.Drink], kcalPerUnit: Double?, meal: String, day: String, done: @escaping () -> Void) {
        self.presets = presets
        self.day = day
        self.done = done
        var drink = DrinkEntry()
        if let kcalPerUnit { drink.kcalPerUnit = kcalPerUnit }
        _drink = State(initialValue: drink)
        _meal = State(initialValue: meal)
    }

    var body: some View {
        Form {
            Section {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 140), spacing: 8)], spacing: 8) {
                    ForEach(presets) { preset in
                        Button { pick(preset) } label: {
                            VStack(spacing: 2) {
                                Text(preset.name).font(.subheadline)
                                Text("\(Units.whole(preset.ml)) ml · \(FoodNumber.text(preset.abv))% · \(FoodNumber.text(preset.ml * preset.abv / 1000, places: 2)) u")
                                    .font(.caption2)
                                    .foregroundStyle(.secondary)
                            }
                            .lineLimit(1)
                            .minimumScaleFactor(0.7)
                            .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(.bordered)
                        .accessibilityIdentifier("drink-preset")
                    }
                }
                .listRowInsets(EdgeInsets())
                .listRowBackground(Color.clear)
            }
            Section {
                TextField("e.g. Pint of lager", text: $drink.name).accessibilityLabel("Drink").accessibilityIdentifier("drink-name")
                NumberRow(label: "How many", text: $count, prompt: "1", id: "drink-count")
                NumberRow(label: "Each (ml)", text: $ml, id: "drink-ml")
                NumberRow(label: "Strength (% ABV)", text: $abv, id: "drink-abv")
                NumberRow(label: "Calories (kcal, each)", text: $kcal, id: "drink-kcal")
                if let summary = drink.summary { Text(summary).font(.headline).accessibilityIdentifier("drink-summary") }
                MealPicker(meal: $meal)
            } footer: {
                VStack(alignment: .leading, spacing: 6) {
                    Text("Headwind calculates this from the alcohol only (approximately 55 kcal a unit). Beer, cider and mixers also have sugars. If you know the figure on the label, enter it.")
                    Text("One UK unit is 10 ml of pure alcohol, thus units = ml × strength ÷ 1000. The quantity in a glass is not always the same, thus the total is an estimate.")
                }
            }
        }
        .navigationTitle("Log a drink")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                Button("Log drink", action: log).disabled(!drink.canLog).accessibilityIdentifier("save-food")
            }
        }
        .onChange(of: count) { change { $0.count = FoodNumber.parse(count) } }
        .onChange(of: ml) { change { $0.ml = FoodNumber.parse(ml) } }
        .onChange(of: abv) { change { $0.abv = FoodNumber.parse(abv) } }
        .onChange(of: kcal) { drink.kcal = FoodNumber.parse(kcal) }
    }

    private func pick(_ preset: Today.Drink) {
        drink.pick(preset)
        (count, ml, abv) = ("1", FoodNumber.text(preset.ml), FoodNumber.text(preset.abv))
        kcal = drink.kcal.map { FoodNumber.text($0) } ?? ""
    }

    /// A new size, strength or count fills the calories in again.
    private func change(_ apply: (inout DrinkEntry) -> Void) {
        let was = drink
        apply(&drink)
        guard drink != was else { return }                              // a preset has set the boxes and the calories already
        drink.kcal = drink.kcalFromAlcohol
        kcal = drink.kcal.map { FoodNumber.text($0) } ?? ""
    }

    private func log() {
        guard let body = drink.body(date: day, meal: meal) else { return }
        diary.log(body)
        done()
    }
}
