import Foundation

/// POST /nutrition/api/estimate-meal's reply (services/food_vision.estimate_meal): what the AI made of the photos and the note.
struct MealEstimate: Decodable, Equatable, Sendable {
    struct Item: Decodable, Equatable, Sendable {
        var name: String
        /// "food", "alcohol", "water" or "drink".
        var kind: String?
        var portion: String?
        var calories: Double?
        var protein: Double?
        var carbs: Double?
        var fat: Double?
        var fibre: Double?
        var sugar: Double?
        var satFat: Double?
        var salt: Double?
        var ml: Double?
        var abv: Double?
        var grams: Double?
        var alcoholUnits: Double?
    }

    var name: String
    var items: [Item]
    var confidence: String?
    var assumptions: String?
    var caloriesLow: Double?
    var caloriesHigh: Double?
    /// The first photo, as the server keeps it for the entry.
    var imageUrl: String?
}

/// The review of an estimate before it's logged: the Nutrition page's (static/js/nutrition.js, pmRenderReview to pmEntries), with the same sums.
/// The items are the AI's at 1×, renamed, removed or re-weighed here; `scale` multiplies everything at the end.
struct MealReview: Equatable, Sendable {
    struct Item: Identifiable, Equatable, Sendable {
        let id = UUID()
        var name: String
        var kind: String
        var portion: String
        var ml: Double?
        var abv: Double?
        var grams: Double?
        var units: Double?
        var nutrients: Nutrients
        /// The AI's own figures, which a new kcal scales: a 0 on the way to another number mustn't lose the macros.
        let given: Nutrients

        init(_ i: MealEstimate.Item) {
            name = i.name
            kind = i.kind ?? "food"
            portion = i.portion ?? ""
            (ml, abv, grams, units) = (i.ml, i.abv, i.grams, i.alcoholUnits)
            nutrients = Nutrients(calories: i.calories ?? 0, protein: i.protein ?? 0, carbs: i.carbs ?? 0, fat: i.fat ?? 0, fibre: i.fibre ?? 0,
                                  sugar: i.sugar, satFat: i.satFat, salt: i.salt)
            given = nutrients
        }

        var kcal: Double { nutrients.calories ?? 0 }
        /// A drink that can count towards the day's water.
        var isFluid: Bool { kind == "water" || kind == "drink" }
        /// Plain water counted as water isn't logged as food too.
        var isJustWater: Bool { kind == "water" && kcal <= 0 }
    }

    /// How it's kept for next time: what can be is what's logged.
    enum Save: Hashable, Sendable { case no, goTo, food, meal }

    static let scales = [0.5, 0.75, 1, 1.25, 1.5]

    var name: String
    var countWater: Bool
    var save = Save.no
    var items: [Item]
    var scale = 1.0
    private(set) var split = false
    /// Totals typed over, for one entry only; changing the items drops them.
    private(set) var override: Nutrients?

    let aiName: String
    let confidence: String
    let assumptions: String
    let low: Double
    let high: Double
    let imageUrl: String?
    /// "photo_ai" or "text_ai", as the web sends it.
    let source: String

    init(_ e: MealEstimate, fromPhotos: Bool, countWater: Bool) {
        name = e.name
        aiName = e.name
        items = e.items.map(Item.init)
        confidence = e.confidence ?? "medium"
        assumptions = e.assumptions ?? ""
        low = e.caloriesLow ?? 0
        high = e.caloriesHigh ?? 0
        imageUrl = e.imageUrl
        source = fromPhotos ? "photo_ai" : "text_ai"
        self.countWater = countWater
    }

    // MARK: - Changes

    /// A new kcal for an item, at the portion shown: its macros follow in proportion. Its volume and units don't: a pint is still a pint.
    mutating func setKcal(_ shown: Double?, of id: Item.ID) {
        guard let shown, let i = items.firstIndex(where: { $0.id == id }) else { return }
        let kcal = shown / scale, given = items[i].given
        if let was = given.calories, was > 0 { items[i].nutrients = given.scaled(by: kcal / was) }
        items[i].nutrients.calories = kcal
        override = nil
    }

    mutating func remove(_ id: Item.ID) {
        guard items.count > 1 else { return }
        items.removeAll { $0.id == id }
        override = nil
        if items.count < 2 { split = false }
        settleSave()
    }

    mutating func setSplit(_ on: Bool) {
        split = on && items.count > 1
        override = nil
        settleSave()
    }

    /// A total typed over, at the portion shown, so the portion buttons scale the typed figure. An empty box is unknown for the figures the AI
    /// may not give, and none for the rest.
    mutating func setTotal(_ key: WritableKeyPath<Nutrients, Double?>, to shown: Double?) {
        guard !split else { return }
        var t = totals
        t[keyPath: key] = shown.map { $0 / scale } ?? (Self.mayBeUnknown.contains(key) ? nil : 0)
        override = t
    }

    mutating func setCountWater(_ on: Bool) {
        countWater = on
        settleSave()
    }

    private mutating func settleSave() { if !saveChoices.contains(save) { save = .no } }

    // MARK: - Sums

    private static var mayBeUnknown: [WritableKeyPath<Nutrients, Double?>] { [\.sugar, \.satFat, \.salt] }

    static func sum(_ items: [Item]) -> Nutrients {
        func all(_ key: KeyPath<Nutrients, Double?>) -> Double { items.reduce(0) { $0 + ($1.nutrients[keyPath: key] ?? 0) } }
        func known(_ key: KeyPath<Nutrients, Double?>) -> Double? { items.contains { $0.nutrients[keyPath: key] != nil } ? all(key) : nil }
        return Nutrients(calories: all(\.calories), protein: all(\.protein), carbs: all(\.carbs), fat: all(\.fat), fibre: all(\.fibre),
                         sugar: known(\.sugar), satFat: known(\.satFat), salt: known(\.salt))
    }

    /// At 1×.
    var totals: Nutrients { override ?? Self.sum(items) }
    var units: Double { Self.round(items.reduce(0) { $0 + ($1.units ?? 0) } * scale, 1) }
    /// The drinks without alcohol, whether or not they're counted.
    var drinkMl: Double { Self.round(items.reduce(0) { $0 + ($1.isFluid ? $1.ml ?? 0 : 0) } * scale, 0) }
    var waterMl: Double { countWater ? drinkMl : 0 }
    var foodItems: [Item] { waterMl > 0 ? items.filter { !$0.isJustWater } : items }

    /// Known only when everything's weight is.
    private func grams(_ items: [Item]) -> Double? {
        let known = items.compactMap(\.grams).filter { $0 > 0 }
        return items.isEmpty || known.count < items.count ? nil : known.reduce(0, +)
    }

    static func round(_ v: Double, _ places: Int) -> Double {
        let p = pow(10, Double(places))
        return (v * p).rounded() / p
    }

    // MARK: - What it says

    /// "~150 g · P 5 · C 48 · F 1.2 g", under an item.
    func meta(_ i: Item) -> String {
        func f(_ v: Double?) -> String { FoodNumber.text(Self.round((v ?? 0) * scale, 1)) }
        let fluid = i.isFluid ? i.ml.flatMap { $0 > 0 ? $0 : nil } : nil
        let saysMl = i.portion.range(of: #"\bml\b"#, options: [.regularExpression, .caseInsensitive]) != nil
        return [i.portion.isEmpty || (fluid != nil && saysMl) ? nil : i.portion,                  // a drink's ml shows once, below
                i.kcal > 0 ? "P \(f(i.nutrients.protein)) · C \(f(i.nutrients.carbs)) · F \(f(i.nutrients.fat)) g" : nil,
                i.units.flatMap { u in u > 0 ? "🍺 \(f(u)) units (\(FoodNumber.text(i.abv ?? 0))%)" : nil },
                fluid.map { "💧 \(Units.whole(Self.round($0 * scale, 0))) ml" }].compactMap { $0 }.joined(separator: " · ")
    }

    var count: String { foodItems.count == 1 ? "1 entry" : "\(foodItems.count) entries" }
    var range: String {
        "The probable range is \(Units.whole(Self.round(low * scale, 0)))–\(Units.whole(Self.round(high * scale, 0))) kcal. This is only an estimate, because restaurant portions and hidden oil are difficult to judge."
    }

    var logLabel: String {
        let food = foodItems, water = Units.whole(waterMl)
        if food.isEmpty { return "Add \(water) ml water" }
        let all = override ?? Self.sum(food)
        return "Log\(split && food.count > 1 ? " \(food.count) items" : "") · \(Units.whole(Self.round((all.calories ?? 0) * scale, 0))) kcal"
            + (waterMl > 0 ? " + \(water) ml water" : "")
    }

    /// The name on top names the one entry, or the saved meal.
    var isNamed: Bool { !split || save == .meal }

    var saveChoices: [Save] { split ? [.no, .meal] : [.no, .goTo] + (grams(foodItems) == nil ? [] : [.food]) }

    var saveNote: String {
        switch save {
        case .goTo: "Goes in Go-Tos, with these figures. You do not need the AI for it again."
        case .food: "Goes in My Foods, per 100 g. You can then log a different quantity of it."
        case .meal: "Goes in Recipes, with the name above. One tap logs these items again."
        case .no: split || grams(foodItems) != nil ? "" : "My Foods needs a weight, but the AI did not give one for each item here."
        }
    }

    // MARK: - What's logged

    /// One entry for the whole meal or one for each item, at the portion chosen. None when it's only water, counted as water.
    func entries(date: String, meal: String) -> [FoodLogBody] {
        let food = foodItems
        func row(_ name: String, _ n: Nutrients, units: Double, grams: Double?) -> FoodLogBody {
            func r(_ v: Double?, _ places: Int = 1) -> Double? { v.map { Self.round($0 * scale, places) } }
            let total = Nutrients(calories: r(n.calories, 0), protein: r(n.protein), carbs: r(n.carbs), fat: r(n.fat), fibre: r(n.fibre), sugar: r(n.sugar),
                                  satFat: r(n.satFat), salt: r(n.salt, 2), alcoholUnits: units > 0 ? r(units, 2) : nil)
            var body = FoodLogBody(date: date, name: name, nutrients: total, grams: grams.flatMap { $0 > 0 ? r($0, 0) : nil }, meal: meal, source: source)
            body.image_url = imageUrl
            return body
        }
        if food.isEmpty { return [] }
        if split {
            return food.map { i in
                let name = i.name.trimmingCharacters(in: .whitespacesAndNewlines)
                return row(name.isEmpty ? "Item" : name, i.nutrients, units: i.units ?? 0, grams: i.grams)
            }
        }
        return [row(name.trimmingCharacters(in: .whitespacesAndNewlines), override ?? Self.sum(food),
                    units: food.reduce(0) { $0 + ($1.units ?? 0) }, grams: grams(food))]
    }

    /// The one entry has no name: everything else has one, or is given it.
    var needsName: Bool { !split && !foodItems.isEmpty && name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

    /// The request that keeps what was logged as chosen (pmSaveForNextTime), or nil. Go-Tos and saved meals keep no units: the server finds them
    /// again from this entry's name.
    func saveCall(_ entries: [FoodLogBody]) -> FoodCall? {
        guard let e = entries.first else { return nil }
        func post(_ path: String, _ body: some Encodable) -> FoodCall? {
            (try? JSONEncoder().encode(body)).map { FoodCall(method: "POST", path: "/nutrition/api/\(path)", body: $0) }
        }
        switch save {
        case .no: return nil
        case .goTo:
            return post("favourites", GoToBody(foodName: e.name, calories: e.calories, protein: e.protein, carbs: e.carbs, fat: e.fat, satFat: e.sat_fat,
                                               salt: e.salt, servingG: e.serving_g, imageUrl: e.image_url))
        case .food:
            guard let g = e.serving_g, g > 0 else { return nil }
            func per(_ v: Double?, _ places: Int = 1) -> Double? { v.map { Self.round($0 * 100 / g, places) } }
            return post("my-foods", MyFoodBody(name: e.name, kcal_per_100g: per(e.calories), protein_per_100g: per(e.protein), carbs_per_100g: per(e.carbs),
                                               fat_per_100g: per(e.fat), fibre_per_100g: per(e.fibre), sat_fat_per_100g: per(e.sat_fat),
                                               salt_per_100g: per(e.salt, 2), serving_g: g, image_url: e.image_url))
        case .meal:
            let title = name.trimmingCharacters(in: .whitespacesAndNewlines)
            return post("saved-meals", MealBody(name: title.isEmpty ? aiName : title, items: entries.map {
                MealBody.Item(foodName: $0.name, calories: $0.calories, protein: $0.protein, carbs: $0.carbs, fat: $0.fat, fibre: $0.fibre, sugar: $0.sugar,
                              satFat: $0.sat_fat, salt: $0.salt, servingG: $0.serving_g)
            }))
        }
    }

    private struct GoToBody: Encodable {
        var foodName: String, calories: Double?, protein: Double?, carbs: Double?, fat: Double?, satFat: Double?, salt: Double?, servingG: Double?,
            imageUrl: String?
    }
    private struct MyFoodBody: Encodable {
        var name: String, kcal_per_100g: Double?, protein_per_100g: Double?, carbs_per_100g: Double?, fat_per_100g: Double?, fibre_per_100g: Double?,
            sat_fat_per_100g: Double?, salt_per_100g: Double?, serving_g: Double, image_url: String?
    }
    private struct MealBody: Encodable {
        struct Item: Encodable {
            var foodName: String, calories: Double?, protein: Double?, carbs: Double?, fat: Double?, fibre: Double?, sugar: Double?, satFat: Double?,
                salt: Double?, servingG: Double?
        }
        var name: String, items: [Item]
    }
}
