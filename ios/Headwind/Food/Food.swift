import Foundation

/// The figures of an amount of food, as the server names them (alcohol in UK units). nil is unknown, not none.
struct Nutrients: Codable, Hashable, Sendable {
    var calories: Double?
    var protein: Double?
    var carbs: Double?
    var fat: Double?
    var fibre: Double?
    var sugar: Double?
    var satFat: Double?
    var salt: Double?
    var alcoholUnits: Double?

    func scaled(by f: Double) -> Nutrients {
        Nutrients(calories: calories.map { $0 * f }, protein: protein.map { $0 * f }, carbs: carbs.map { $0 * f }, fat: fat.map { $0 * f },
                  fibre: fibre.map { $0 * f }, sugar: sugar.map { $0 * f }, satFat: satFat.map { $0 * f }, salt: salt.map { $0 * f },
                  alcoholUnits: alcoholUnits.map { $0 * f })
    }
}

/// One row of the food diary (FoodLog, as /today sends it). Its figures and weight are the whole entry's, quantity included.
struct FoodEntry: Decodable, Hashable, Identifiable, Sendable {
    var id: Int
    var foodName: String
    var brand: String?
    var calories: Double?
    var protein: Double?
    var carbs: Double?
    var fat: Double?
    var fibre: Double?
    var sugar: Double?
    var satFat: Double?
    var salt: Double?
    var alcoholUnits: Double?
    var servingG: Double?
    var quantity: Double?
    var barcode: String?
    var mealType: String?
    var source: String?
    var imageUrl: String?
    var nutriScoreGrade: String?
    var nutriScoreLabel: String?
    var verified: Bool?
    var tags: [Food.Tag]?

    var nutrients: Nutrients {
        Nutrients(calories: calories, protein: protein, carbs: carbs, fat: fat, fibre: fibre, sugar: sugar, satFat: satFat, salt: salt,
                  alcoholUnits: alcoholUnits)
    }

    /// The line under its name, as the Nutrition page has it: "60g · ×2 · P7g · C40g · F4g".
    var meta: String {
        func g(_ letter: String, _ v: Double?) -> String? { v.flatMap { $0 > 0 ? "\(letter)\(Units.whole($0))g" : nil } }
        let many = quantity.flatMap { $0 != 1 && $0 > 0 ? "×\(FoodNumber.text($0))" : nil }
        let units = alcoholUnits.flatMap { $0 > 0 ? "\(FoodNumber.text($0)) units" : nil }
        let guess = source == "photo_ai" || source == "text_ai" ? "≈ AI estimate" : nil
        return [g("", servingG), many, g("P", protein), g("C", carbs), g("F", fat), g("S", sugar), units, guess].compactMap { $0 }
            .joined(separator: " · ")
    }
}

/// A food to log, whichever list it came from. A product (a search, a barcode, My Foods) has its figures per 100 g; one logged before, a
/// Go-To or a diary entry has them per serving.
struct Food: Hashable, Sendable {
    enum Basis: Hashable, Sendable { case per100g, serving }

    struct Tag: Decodable, Hashable, Sendable {
        var label: String
        var color: String?
    }

    /// Its row among the Go-Tos or My Foods, for changing or deleting it there.
    var id: Int?
    var name: String
    var brand: String?
    var barcode: String?
    var basis: Basis
    /// Per 100 g, or for one serving.
    var nutrients: Nutrients
    /// The weight of one serving, if it's known.
    var servingG: Double?
    var quantity: Double = 1
    var mealType: String?
    var imageUrl: String?
    var nutriScoreGrade: String?
    var nutriScoreLabel: String?
    var verified = false
    var tags: [Tag] = []
    /// The friend whose Headwind it came from.
    var sharedFrom: String?
    /// A drink's strength, or a typical one to check when only its name says it's a drink.
    var abv: Double?
    var abvGuess: Double?
    var alcoholic = false

    /// A diary entry holds totals, so its figures are divided by its quantity here: opened and saved again unchanged, it stays the same.
    init(entry e: FoodEntry) {
        let quantity = e.quantity.flatMap { $0 > 0 ? $0 : nil } ?? 1
        name = e.foodName
        brand = e.brand
        barcode = e.barcode
        basis = .serving
        nutrients = e.nutrients.scaled(by: 1 / quantity)
        servingG = e.servingG.flatMap { $0 > 0 ? $0 / quantity : nil }
        self.quantity = quantity
        mealType = e.mealType
        imageUrl = e.imageUrl
        nutriScoreGrade = e.nutriScoreGrade
        nutriScoreLabel = e.nutriScoreLabel
        verified = e.verified ?? false
        tags = e.tags ?? []
        alcoholic = (e.alcoholUnits ?? 0) > 0
    }

    /// Whether the card asks for a strength.
    var isDrink: Bool { alcoholic || abv != nil || (nutrients.alcoholUnits ?? 0) > 0 }

    /// What the strength field starts on: the known strength, the one the logged units imply, else the typical one.
    var startingABV: Double? {
        if let abv { return abv }
        if basis == .serving, let units = nutrients.alcoholUnits, let servingG { return (units * 10_000 / servingG).rounded() / 10 }
        return abvGuess
    }

    /// The line in the add lists, for what + logs: "40g · 147 kcal". A product with no serving is taken as 100 g.
    var meta: String {
        let total = Serving(of: self).total
        return [total.grams.map { "\(Units.whole($0))g" }, total.nutrients.calories.map { "\(Units.whole($0)) kcal" }].compactMap { $0 }
            .joined(separator: " · ")
    }
}

extension Food: Decodable {
    private enum CodingKeys: String, CodingKey {
        // .convertFromSnakeCase (JSONDecoder.headwind) makes kcal_per_100g kcalPer100G
        case id, name, foodName, brand, barcode, kcalPer100G, proteinPer100G, carbsPer100G, fatPer100G, fibrePer100G, sugarsPer100G, satFatPer100G,
             saltPer100G, calories, protein, carbs, fat, fibre, sugar, satFat, salt, alcoholUnits, servingG, quantity, mealType, imageUrl,
             nutriScoreGrade, nutriScoreLabel, verified, tags, sharedFrom, abv, abvGuess, alcoholic
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        // Open Food Facts' figures pass through the server as they are, and a few are text.
        func number(_ key: CodingKeys) -> Double? {
            let v = (try? c.decodeIfPresent(Double.self, forKey: key)) ?? (try? c.decodeIfPresent(String.self, forKey: key)).flatMap { $0 }.flatMap(Double.init)
            return v.flatMap { $0.isFinite && $0 >= 0 ? $0 : nil }
        }
        func text(_ key: CodingKeys) -> String? { (try? c.decodeIfPresent(String.self, forKey: key)).flatMap { $0 }.flatMap { $0.isEmpty ? nil : $0 } }

        let title = text(.name) ?? text(.foodName)
        guard let title else { throw DecodingError.dataCorruptedError(forKey: .name, in: c, debugDescription: "a food with no name") }
        id = (try? c.decodeIfPresent(Int.self, forKey: .id)).flatMap { $0 }
        name = title
        brand = text(.brand)
        barcode = text(.barcode)
        mealType = text(.mealType)
        imageUrl = text(.imageUrl)
        nutriScoreGrade = text(.nutriScoreGrade)
        nutriScoreLabel = text(.nutriScoreLabel)
        sharedFrom = text(.sharedFrom)
        verified = (try? c.decodeIfPresent(Bool.self, forKey: .verified)) ?? false
        tags = (try? c.decodeIfPresent([Tag].self, forKey: .tags)) ?? []
        alcoholic = (try? c.decodeIfPresent(Bool.self, forKey: .alcoholic)) ?? false
        abv = number(.abv)
        abvGuess = number(.abvGuess)
        let grams = number(.servingG).flatMap { $0 > 0 ? $0 : nil }
        if c.contains(.kcalPer100G) {
            basis = .per100g
            nutrients = Nutrients(calories: number(.kcalPer100G), protein: number(.proteinPer100G), carbs: number(.carbsPer100G), fat: number(.fatPer100G),
                                  fibre: number(.fibrePer100G), sugar: number(.sugarsPer100G), satFat: number(.satFatPer100G), salt: number(.saltPer100G))
            servingG = grams
        } else {
            let count = number(.quantity).flatMap { $0 > 0 ? $0 : nil } ?? 1
            basis = .serving
            nutrients = Nutrients(calories: number(.calories), protein: number(.protein), carbs: number(.carbs), fat: number(.fat), fibre: number(.fibre),
                                  sugar: number(.sugar), satFat: number(.satFat), salt: number(.salt), alcoholUnits: number(.alcoholUnits)).scaled(by: 1 / count)
            servingG = grams.map { $0 / count }
            quantity = count
        }
    }
}

/// How much of a food: what the card's boxes hold, and the figures they come to (nutrition.js, fdComputeTotals).
struct Serving: Equatable, Sendable {
    var food: Food
    var grams: Double?
    var quantity: Double
    /// The strength shown for a drink; units are worked out from it.
    var abv: Double?
    /// The weight the food's figures describe, for one that had none: the first weight given to it. After that a new weight scales them.
    var baseGrams: Double?

    init(of food: Food) {
        self.food = food
        grams = food.servingG ?? (food.basis == .per100g ? 100 : nil)
        quantity = food.quantity
        abv = food.isDrink ? food.startingABV : nil
    }

    /// What + logs, with no card to check: a strength that's only a guess is left out, and the server fills in what it knows of the drink.
    static func quick(_ food: Food) -> Serving {
        var s = Serving(of: food)
        s.abv = food.abv
        return s
    }

    /// No weight on record, so typing one says what this portion weighed rather than changing it.
    var needsBase: Bool { food.basis == .serving && food.servingG == nil && baseGrams == nil }

    /// The whole amount: its figures, and its weight when that's known.
    var total: (nutrients: Nutrients, grams: Double?) {
        let given = grams.flatMap { $0 > 0 ? $0 : nil }
        var out = Nutrients()
        var weight: Double?
        switch food.basis {
        case .per100g:
            if let given {
                out = food.nutrients.scaled(by: given / 100 * quantity)
                weight = given * quantity
            }
        case .serving:
            let base = food.servingG ?? baseGrams
            let ratio = given.flatMap { g in base.map { g / $0 } } ?? 1
            out = food.nutrients.scaled(by: ratio * quantity)
            weight = (given ?? food.servingG).map { $0 * quantity }
        }
        if food.isDrink, let weight {                           // grams of a drink are near enough ml; a UK unit is 10 ml of alcohol
            out.alcoholUnits = abv.flatMap { $0 > 0 ? (weight * $0 / 10).rounded() / 100 : nil }
        }
        return (out, weight)
    }
}

/// POST /nutrition/api/log's body: a new entry with a client_id, or with an id the entry it replaces, every field of it.
struct FoodLogBody: Codable, Equatable, Sendable {
    var id: Int?
    var client_id: String?
    var date: String
    var name: String
    var barcode: String?
    var calories: Double?
    var protein: Double?
    var carbs: Double?
    var fat: Double?
    var fibre: Double?
    var sugar: Double?
    var sat_fat: Double?
    var salt: Double?
    var alcohol_units: Double?
    var abv: Double?
    var serving_g: Double?
    var quantity: Double = 1
    var meal_type: String
    var source: String
    var brand: String?
    var image_url: String?
    var nutri_score_grade: String?

    init(date: String, name: String, nutrients n: Nutrients, grams: Double?, quantity: Double = 1, meal: String, source: String) {
        self.date = date
        self.name = name
        calories = n.calories
        protein = n.protein
        carbs = n.carbs
        fat = n.fat
        fibre = n.fibre
        sugar = n.sugar
        sat_fat = n.satFat
        salt = n.salt
        alcohol_units = n.alcoholUnits
        serving_g = grams
        self.quantity = quantity
        meal_type = meal
        self.source = source
    }

    /// `serving` of its food for a meal.
    init(_ serving: Serving, date: String, meal: String, source: String) {
        let total = serving.total, food = serving.food
        self.init(date: date, name: food.name, nutrients: total.nutrients, grams: total.grams, quantity: serving.quantity, meal: meal, source: source)
        barcode = food.barcode
        brand = food.brand
        image_url = food.imageUrl
        nutri_score_grade = food.nutriScoreGrade
        abv = food.isDrink ? serving.abv.flatMap { $0 > 0 ? $0 : nil } : nil
    }

    /// An entry just as it was, to put a deleted one back.
    init(again e: FoodEntry, date: String) {
        self.init(date: date, name: e.foodName, nutrients: e.nutrients, grams: e.servingG, quantity: e.quantity ?? 1,
                  meal: e.mealType ?? "uncategorised", source: e.source ?? "manual")
        barcode = e.barcode
        brand = e.brand
        image_url = e.imageUrl
        nutri_score_grade = e.nutriScoreGrade
    }

    /// How the diary shows it until the server has it.
    var entry: FoodEntry {
        FoodEntry(id: id ?? 0, foodName: name, brand: brand, calories: calories, protein: protein, carbs: carbs, fat: fat, fibre: fibre, sugar: sugar,
                  satFat: sat_fat, salt: salt, alcoholUnits: alcohol_units, servingG: serving_g, quantity: quantity, barcode: barcode, mealType: meal_type,
                  source: source, imageUrl: image_url, nutriScoreGrade: nutri_score_grade)
    }
}

/// GET /nutrition/api/saved-meals: foods logged together, under one name.
struct SavedMeal: Decodable, Hashable, Identifiable, Sendable {
    var id: Int
    var name: String
    var totalCal: Double?
    var items: [FoodEntry]

    static let scales = [0.5, 1, 1.5, 2]
}

/// GET /nutrition/api/recent: a page of what's been logged for a meal, or with `fallback` of everything, nothing being logged for it yet.
struct RecentFoods: Decodable, Sendable {
    var items: [Food]
    var hasMore: Bool?
    var fallback: Bool?
}

/// The meal to start on by the time of day, as the Nutrition page guesses it (nutrition.js, guessMealType).
enum MealGuess {
    static func key(at date: Date = .now, calendar: Calendar = .current) -> String {
        switch calendar.component(.hour, from: date) {
        case ..<10: "breakfast"
        case ..<14: "lunch"
        case ..<17: "snacks"
        case ..<21: "dinner"
        default: "snacks"
        }
    }
}

/// Numbers in the food boxes, typed with a point or a comma whatever the phone's region.
enum FoodNumber {
    static func parse(_ text: String) -> Double? {
        let v = Double(text.trimmingCharacters(in: .whitespaces).replacingOccurrences(of: ",", with: "."))
        return v.flatMap { $0.isFinite && $0 >= 0 && $0 <= 100_000 ? $0 : nil }        // the most the server takes
    }

    static func text(_ v: Double, places: Int = 1) -> String {
        v.formatted(.number.precision(.fractionLength(0...places)).grouping(.never))
    }
}
