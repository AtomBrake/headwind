import Foundation

/// What's kept to log again (saved meals, Go-Tos, My Foods), and a food's own figures and photo. Unlike the diary these need a connection, as the
/// estimate does: each is a request of its own, and the screen says when it fails.
extension FoodDiary {
    // MARK: - Saved meals

    /// These foods under one name, which one tap logs again: a meal in the diary (Save as meal), or one put together (Build a meal).
    func saveMeal(name: String, foods: [FoodLogBody]) async throws(AppError) {
        struct Item: Encodable {
            var foodName: String, barcode: String?, calories: Double?, protein: Double?, carbs: Double?, fat: Double?, fibre: Double?, sugar: Double?,
                satFat: Double?, salt: Double?, servingG: Double?
        }
        struct Body: Encodable { var name: String, items: [Item] }
        let items = foods.map {
            Item(foodName: $0.name, barcode: $0.barcode, calories: $0.calories, protein: $0.protein, carbs: $0.carbs, fat: $0.fat, fibre: $0.fibre,
                 sugar: $0.sugar, satFat: $0.sat_fat, salt: $0.salt, servingG: $0.serving_g)
        }
        try await make("saved-meals", Body(name: name, items: items))
    }

    /// What's waiting is sent first: the server logs a saved meal from its own copy, so one logged offline would have nothing to be logged from.
    func deleteSavedMeal(_ meal: SavedMeal) async throws(AppError) {
        func isWaiting(_ op: FoodOp) -> Bool { if case .meal(meal.id, _, _, _, _, _) = op.kind { !op.done } else { false } }
        if ops.contains(where: isWaiting) { await refresh(today: false) }
        if ops.contains(where: isWaiting) { throw .validationError(message: "The app did not send this meal to your Headwind yet. You can delete it after the app sends it.") }
        _ = try await transport(FoodCall(method: "DELETE", path: "/nutrition/api/saved-meals/\(meal.id)"))
    }

    // MARK: - My Foods and Go-Tos

    /// A new food of the athlete's own, or with its id one changed.
    func saveMyFood(_ food: MyFood, id: Int?) async throws(AppError) {
        if let id {
            _ = try await transport(FoodCall(method: "PUT", path: "/nutrition/api/my-foods/\(id)", body: try Self.json(food)))
        } else {
            try await make("my-foods", food)
        }
    }

    func deleteFood(_ id: Int, from list: FoodList) async throws(AppError) {
        _ = try await transport(FoodCall(method: "DELETE", path: "\(list.call.path)/\(id)"))
    }

    // MARK: - A food's own figures and photo

    /// Figures put right for a food, for every time it's looked up from now on.
    func save(_ correction: FoodCorrection) async throws(AppError) {
        _ = try await transport(FoodCall(method: "POST", path: "/nutrition/api/food-nutrition", body: try Self.json(correction)))
    }

    /// Photos to choose from. With no `terms` the server works out what to look for from the name and the brand.
    func photos(of food: Food, terms: String?) async throws(AppError) -> [FoodPhoto] {
        var query = [URLQueryItem(name: "name", value: food.name), URLQueryItem(name: "brand", value: food.brand ?? "")]
        if let terms { query.append(URLQueryItem(name: "q", value: terms)) }
        return try Self.decode(try await transport(FoodCall(path: "/nutrition/api/image-search", query: query, timeout: 45)))
    }

    /// The photo for this food everywhere it's stored; its address, as the server keeps it.
    func setPhoto(_ url: String, of food: Food) async throws(AppError) -> String {
        struct Body: Encodable { var name: String, brand: String, barcode: String, url: String }
        let body = Body(name: food.name, brand: food.brand ?? "", barcode: food.barcode ?? "", url: url)
        return try Self.imageURL(try await transport(FoodCall(method: "POST", path: "/nutrition/api/food-image", body: try Self.json(body), timeout: 45)))
    }

    func upload(photo jpeg: Data, of food: Food) async throws(AppError) -> String {
        let form = APIClient.form(fields: ["name": food.name, "brand": food.brand ?? "", "barcode": food.barcode ?? ""],
                                  files: [APIClient.FormFile(field: "photo", name: "photo.jpg", mimeType: "image/jpeg", data: jpeg)])
        return try Self.imageURL(try await transport(FoodCall(method: "POST", path: "/nutrition/api/food-image/upload", body: form.body,
                                                              contentType: form.contentType, timeout: 60)))
    }

    /// A product photo for a food known only by its name, or nil when there's none, or no connection.
    func stockPhoto(for name: String) async -> String? {
        struct Reply: Decodable { var imageUrl: String? }
        let data = try? await transport(FoodCall(path: "/nutrition/api/stock-image", query: [URLQueryItem(name: "name", value: name)]))
        return data.flatMap { try? JSONDecoder.headwind.decode(Reply.self, from: $0) }?.imageUrl
    }

    private static func imageURL(_ data: Data) throws(AppError) -> String {
        struct Reply: Decodable { var imageUrl: String }
        let reply: Reply = try decode(data)
        return reply.imageUrl
    }

    // MARK: - Requests

    /// POST something that makes one thing. Asked for again after a reply that never came, the same content goes with the same client_id, and the
    /// server answers with the one it made.
    private func make(_ path: String, _ body: some Encodable) async throws(AppError) {
        let plain = try Self.json(body)
        let key = path + String(decoding: plain, as: UTF8.self)
        let id = making[key] ?? UUID()
        making[key] = id
        guard var fields = (try? JSONSerialization.jsonObject(with: plain)) as? [String: Any] else { throw .unexpectedResponse }
        fields["client_id"] = id.uuidString
        guard let data = try? JSONSerialization.data(withJSONObject: fields) else { throw .unexpectedResponse }
        let _: Made = try Self.decode(try await transport(FoodCall(method: "POST", path: "/nutrition/api/\(path)", body: data)))   // a login page isn't one
        making[key] = nil
    }

    private struct Made: Decodable { var id: Int }

    private static func json(_ body: some Encodable) throws(AppError) -> Data {
        let encoder = JSONEncoder()
        encoder.outputFormatting = .sortedKeys                              // the same content is the same bytes
        do {
            return try encoder.encode(body)
        } catch {
            throw .validationError(message: "The app could not make the request: \(error.localizedDescription)")
        }
    }
}

/// A photo to choose for a food (GET /nutrition/api/image-search).
struct FoodPhoto: Decodable, Hashable, Identifiable, Sendable {
    var url: String
    var title: String?
    var source: String?
    var id: String { url }
}

/// Create food and Edit food's fields, per 100 g. The form has no boxes for the fibre, saturated fat and salt: left out, the server keeps them.
struct MyFood: Encodable, Equatable, Sendable {
    var name: String
    var brand: String?
    var kcal_per_100g: Double
    var protein_per_100g: Double?
    var carbs_per_100g: Double?
    var fat_per_100g: Double?
    var serving_g: Double?
    var image_url: String?
}

/// POST /nutrition/api/food-nutrition's body: a food's figures put right, per 100 g.
struct FoodCorrection: Encodable, Equatable, Sendable {
    var name: String
    var brand: String?
    var barcode: String?
    var kcal_per_100g: Double?
    var protein_per_100g: Double?
    var carbs_per_100g: Double?
    var fat_per_100g: Double?
    var fibre_per_100g: Double?
    var sat_fat_per_100g: Double?
    var salt_per_100g: Double?
    var serving_g: Double?
    var image_url: String?
}

/// Edit nutrition's sums (nutrition.js, fdSaveNutrition): the figures typed are for the whole amount on the card.
extension Serving {
    /// Per 100 g to a decimal place, or two for salt, a few grams at most.
    private static func per100(_ t: Nutrients, grams: Double) -> Nutrients {
        func r(_ v: Double?, _ places: Int = 1) -> Double? { v.map { MealReview.round($0 / grams * 100, places) } }
        return Nutrients(calories: r(t.calories), protein: r(t.protein), carbs: r(t.carbs), fat: r(t.fat), fibre: r(t.fibre), sugar: r(t.sugar),
                         satFat: r(t.satFat), salt: r(t.salt, 2))
    }

    /// nil without a weight, which per 100 g needs.
    func correction(to typed: Nutrients) -> FoodCorrection? {
        guard let weight = total.grams, weight > 0 else { return nil }
        let p = Self.per100(typed, grams: weight)
        return FoodCorrection(name: food.name, brand: food.brand, barcode: food.barcode, kcal_per_100g: p.calories, protein_per_100g: p.protein,
                              carbs_per_100g: p.carbs, fat_per_100g: p.fat, fibre_per_100g: p.fibre, sat_fat_per_100g: p.satFat, salt_per_100g: p.salt,
                              serving_g: grams, image_url: food.imageUrl)
    }

    /// The card with those figures.
    mutating func correct(to typed: Nutrients) {
        let was = total
        guard let weight = was.grams, weight > 0 else { return }
        switch food.basis {
        case .per100g:
            food.nutrients = Self.per100(typed, grams: weight)
        case .serving:
            food.nutrients = typed.scaled(by: 1 / quantity)
            food.nutrients.alcoholUnits = was.nutrients.alcoholUnits.map { $0 / quantity }
            food.servingG = weight / quantity
            baseGrams = nil
        }
    }
}

/// Drink: what its boxes hold, and what's logged (nutrition.js, drRecalc and drLog).
struct DrinkEntry: Equatable, Sendable {
    var name = ""
    var count: Double? = 1
    /// Of each.
    var ml: Double?
    var abv: Double?
    var kcal: Double?
    /// The server's figure for the alcohol alone.
    var kcalPerUnit = 55.2

    private var many: Double { max(1, count ?? 1) }
    var unitsEach: Double { (ml ?? 0) * (abv ?? 0) / 1000 }

    /// The calories box, filled in again whenever the count, the size or the strength changes.
    var kcalFromAlcohol: Double? {
        let k = (unitsEach * kcalPerUnit).rounded()
        return k > 0 ? k : nil
    }

    mutating func pick(_ preset: Today.Drink) {
        name = preset.name.replacing(#/ \(.*\)/#, with: "")
        (ml, abv, count) = (preset.ml, preset.abv, 1)
        kcal = kcalFromAlcohol
    }

    /// "5.1 units (2.6 each)"
    var summary: String? {
        let total = unitsEach * many
        guard total > 0 else { return nil }
        return "\(FoodNumber.text(MealReview.round(total, 1))) units" + (many > 1 ? " (\(FoodNumber.text(MealReview.round(unitsEach, 1))) each)" : "")
    }

    var canLog: Bool { (ml ?? 0) > 0 && (abv ?? 0) > 0 }

    func body(date: String, meal: String) -> FoodLogBody? {
        guard canLog, let ml else { return nil }
        let title = name.trimmingCharacters(in: .whitespaces), called = title.isEmpty ? "Drink" : title
        let n = Nutrients(calories: kcal.map { $0 * many } ?? (unitsEach * kcalPerUnit * many).rounded(), protein: 0, fat: 0,
                          alcoholUnits: MealReview.round(unitsEach * many, 2))
        return FoodLogBody(date: date, name: many > 1 ? "\(called) x\(FoodNumber.text(many))" : called, nutrients: n, grams: ml * many, meal: meal, source: "drink")
    }
}
