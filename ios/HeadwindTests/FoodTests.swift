import Foundation
import Testing
@testable import Headwind

private func food(_ json: String) throws -> Food { try JSONDecoder.headwind.decode(Food.self, from: Data(json.utf8)) }

/// Foods as the nutrition endpoints send them, and the amounts the card works out, which match the Nutrition page's (nutrition.js).
struct FoodTests {
    static let weetabix = #"{"barcode": "5010029000023", "brand": "Weetabix", "name": "Original", "kcal_per_100g": 362, "protein_per_100g": 12, "carbs_per_100g": "69", "fat_per_100g": 2, "fibre_per_100g": 10, "sat_fat_per_100g": 0.6, "salt_per_100g": 0.28, "sugars_per_100g": 4.2, "serving_g": 37.5, "image_url": "https://images.openfoodfacts.org/x.jpg", "nutri_score_grade": "a", "nutri_score_label": "Excellent", "verified": false, "tags": [{"color": "fibre", "label": "High Fibre"}]}"#
    static let beer = #"{"name": "Guinness", "barcode": "5000213000000", "kcal_per_100g": 35, "serving_g": 440, "alcoholic": true, "abv": null, "abv_guess": 4.2}"#

    @Test func aProductHasItsFiguresPer100g() throws {
        let f = try food(Self.weetabix)
        #expect(f.basis == .per100g && f.name == "Original" && f.brand == "Weetabix" && f.servingG == 37.5)
        #expect(f.nutrients.carbs == 69)                                    // text, as Open Food Facts sometimes has it
        #expect(f.nutrients.sugar == 4.2 && f.nutrients.satFat == 0.6 && f.imageUrl != nil && f.tags.first?.label == "High Fibre")
        #expect(f.meta == "38g · 136 kcal")
        var s = Serving(of: f)
        s.grams = 50
        s.quantity = 2
        #expect(s.total.nutrients.calories == 362 && s.total.grams == 100)
    }

    @Test func aProductWithNoServingStartsAt100g() throws {
        #expect(Serving(of: try food(#"{"name": "Oats", "kcal_per_100g": 370, "serving_g": null}"#)).total.nutrients.calories == 370)
    }

    @Test func aRecentFoodOfTwoServingsIsLoggedAsItWas() throws {
        // The diary keeps totals: 2 × 50 g came to 200 kcal
        let f = try food(#"{"foodName": "Toast", "calories": 200, "protein": 8, "servingG": 100, "quantity": 2, "mealType": "breakfast"}"#)
        #expect(f.basis == .serving && f.servingG == 50 && f.nutrients.calories == 100)
        let total = Serving.quick(f).total
        #expect(total.nutrients.calories == 200 && total.grams == 100 && f.meta == "100g · 200 kcal")
    }

    @Test(arguments: [0.5, 1, 2, 3]) func anEntrySavedUnchangedStaysTheSame(quantity: Double) {
        let e = FoodEntry(id: 1, foodName: "Rice", calories: 277, protein: 6.1, servingG: 205.5, quantity: quantity, mealType: "dinner")
        let body = FoodLogBody(Serving(of: Food(entry: e)), date: "2026-12-24", meal: "dinner", source: "manual")
        #expect(abs((body.calories ?? 0) - 277) < 1e-9 && abs((body.protein ?? 0) - 6.1) < 1e-9 && abs((body.serving_g ?? 0) - 205.5) < 1e-9)
        #expect(body.quantity == quantity)
    }

    @Test func theFirstWeightOfAnEntryWithoutOneScalesNothing() {
        var s = Serving(of: Food(entry: FoodEntry(id: 1, foodName: "Pie", calories: 400)))
        #expect(s.needsBase && s.total.grams == nil && s.total.nutrients.calories == 400)
        s.grams = 250
        #expect(s.total.nutrients.calories == 400 && s.total.grams == 250)
        s.baseGrams = 250
        s.grams = 125
        #expect(!s.needsBase && s.total.nutrients.calories == 200)
    }

    @Test func aDrinksUnitsComeFromItsStrength() throws {
        let f = try food(Self.beer)
        #expect(f.isDrink && f.startingABV == 4.2)
        var s = Serving(of: f)
        #expect(s.total.nutrients.alcoholUnits == 1.85)                      // 440 ml at 4.2%
        s.abv = nil
        #expect(s.total.nutrients.alcoholUnits == nil)
        // + logs no units from a strength nobody has checked
        let quick = FoodLogBody(.quick(f), date: "2026-12-24", meal: "dinner", source: "barcode")
        #expect(quick.alcohol_units == nil && quick.abv == nil)
        let logged = Food(entry: FoodEntry(id: 1, foodName: "Pint", calories: 220, alcoholUnits: 2.56, servingG: 568))
        #expect(logged.startingABV == 4.5)
        let noWeight = Serving(of: Food(entry: FoodEntry(id: 1, foodName: "Pint", calories: 220, alcoholUnits: 2.5)))
        #expect(noWeight.total.nutrients.alcoholUnits == 2.5)
    }

    @Test func theBodyIsWhatTheServerReads() throws {
        let body = FoodLogBody(Serving(of: try food(Self.weetabix)), date: "2026-12-24", meal: "breakfast", source: "barcode")
        let json = try #require(JSONSerialization.jsonObject(with: JSONEncoder().encode(body)) as? [String: Any])
        #expect(json["serving_g"] as? Double == 37.5 && json["meal_type"] as? String == "breakfast" && json["nutri_score_grade"] as? String == "a")
        #expect(json["sat_fat"] != nil && json["alcohol_units"] == nil && json["id"] == nil)
    }

    @Test func theLineUnderAnEntry() {
        let e = FoodEntry(id: 1, foodName: "Beer", calories: 300, protein: 7, carbs: 40, fat: 0, alcoholUnits: 2.25, servingG: 60, quantity: 2, source: "photo_ai")
        #expect(e.meta == "60g · ×2 · P7g · C40g · 2.2 units · ≈ AI estimate")
    }

    @Test func numbersWithAPointOrAComma() {
        #expect(FoodNumber.parse("37,5") == 37.5 && FoodNumber.parse(" 40 ") == 40)
        #expect(FoodNumber.parse("") == nil && FoodNumber.parse("-3") == nil && FoodNumber.parse("nan") == nil && FoodNumber.parse("1e9") == nil)
    }

    @Test func theMealByTheTimeOfDay() throws {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = try #require(TimeZone(identifier: "Europe/London"))
        let at = { (h: Int) in MealGuess.key(at: cal.date(from: DateComponents(year: 2026, month: 12, day: 24, hour: h))!, calendar: cal) }
        #expect([0, 9, 10, 13, 14, 16, 17, 20, 21].map(at)
                == ["breakfast", "breakfast", "lunch", "lunch", "snacks", "snacks", "dinner", "dinner", "snacks"])
    }

    @Test func onlyANewEnoughServerWithNutritionOnCanLog() {
        #expect(PingInfo(api: 19).canLogFood && PingInfo(api: 20, featuresOff: ["gear"]).canLogFood)
        #expect(!PingInfo(api: 18).canLogFood && !PingInfo().canLogFood && !PingInfo(api: 19, featuresOff: ["nutrition"]).canLogFood)
    }

    @Test func aBarcodeIsOnlyLettersAndDigits() {
        #expect(BarcodeSheet.digits(" 5010-0290/00023 ") == "5010029000023")
    }

    @Test func nutritionPathsAreFromTheServersRoot() throws {
        let client = APIClient(pairing: Pairing(server: try #require(URL(string: "https://bike.example.com/hw")), token: "hw_x"))
        #expect(client.request("today").url?.absoluteString == "https://bike.example.com/hw/api/v1/today")
        #expect(client.request("/nutrition/api/search", query: [URLQueryItem(name: "q", value: "fish & chips")]).url?.absoluteString
                == "https://bike.example.com/hw/nutrition/api/search?q=fish%20%26%20chips")
    }
}

/// A Headwind small enough to read: it keeps the diary, and the client ids it has seen as routes/nutrition.py does.
@MainActor
final class FakeServer {
    struct Row { var id: Int; var body: [String: Any] }

    var rows: [Row] = []
    var water: [(id: Int, ml: Double)] = []
    var seen: [String: Int] = [:]
    var date = "2026-12-24"
    var calls: [String] = []
    /// What happens to the next calls: a failure before the server has it, or after (its reply lost).
    var before: [AppError?] = []
    var after: [AppError?] = []
    var down = false
    private var next = 1

    static let offline = AppError.networkError(underlying: URLError(.notConnectedToInternet))
    static let timeout = AppError.networkError(underlying: URLError(.timedOut))

    func answer(_ call: FoodCall) throws(AppError) -> Data {
        calls.append("\(call.method) \(call.path)")
        if down { throw Self.offline }
        if call.path != "today", !before.isEmpty, let e = before.removeFirst() { throw e }
        let reply = handle(call)
        if call.path != "today", !after.isEmpty, let e = after.removeFirst() { throw e }
        return reply
    }

    private func handle(_ call: FoodCall) -> Data {
        let body = call.body.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } ?? [:]
        let tail = Int(call.path.split(separator: "/").last ?? "")
        if call.path == "today" { return today() }
        if call.method == "DELETE" {
            rows.removeAll { call.path.contains("/log/") && $0.id == tail }
            water.removeAll { call.path.contains("/water/") && $0.id == tail }
            return Data(#"{"ok": true}"#.utf8)
        }
        if let id = body["id"] as? Int {
            if let i = rows.firstIndex(where: { $0.id == id }) { rows[i].body = body }
            return Data(#"{"ok": true, "id": \#(id)}"#.utf8)
        }
        let cid = body["client_id"] as? String ?? ""
        if let id = seen[cid] { return Data(#"{"ok": true, "id": \#(id), "duplicate": true}"#.utf8) }
        let id = next
        if let items = body["items"] as? [[String: Any]] {                    // log-batch: entries and water together
            seen[cid] = items.isEmpty ? 0 : id
            for item in items { rows.append(Row(id: next, body: item.merging(["date": body["date"] ?? ""]) { a, _ in a })); next += 1 }
            if let ml = body["water_ml"] as? Double { water.append((next, ml)); next += 1 }
            return Data(#"{"ok": true, "id": \#(items.isEmpty ? "null" : String(id))}"#.utf8)
        }
        next += 1
        seen[cid] = id
        if call.path.hasSuffix("/water") {
            water.append((id, body["ml"] as? Double ?? 0))
        } else {
            rows.append(Row(id: id, body: body))
        }
        return Data(#"{"ok": true, "id": \#(id)}"#.utf8)
    }

    private func today() -> Data {
        let entries = rows.filter { $0.body["date"] as? String == date }.map { r in
            ["id": r.id, "foodName": r.body["name"] ?? "meal", "calories": r.body["calories"] ?? 0, "mealType": r.body["meal_type"] ?? "", "quantity": 1] as [String: Any]
        }
        var t: [String: Any] = ["date": date, "entries": entries, "water_ml": water.reduce(0) { $0 + $1.ml }, "goals": ["cal": 2000, "protein": 100],
                                "meals": [["key": "lunch", "label": "Lunch"]]]
        if let last = water.last { t["last_water"] = ["id": last.id, "ml": last.ml] }
        return (try? JSONSerialization.data(withJSONObject: t)) ?? Data()
    }

    var names: [String] { rows.compactMap { $0.body["name"] as? String } }
}

@MainActor
struct FoodDiaryTests {
    private let server = FakeServer()
    private let folder = FileManager.default.temporaryDirectory.appending(path: "food-\(UUID().uuidString)")
    private static let home = URL(string: "https://bike.example.com")!
    private static let utc: Calendar = { var c = Calendar(identifier: .gregorian); c.timeZone = .gmt; return c }()

    /// 24 December 2026 at noon, and `days` later.
    private static func noon(_ days: Int = 0) -> Date { utc.date(from: DateComponents(year: 2026, month: 12, day: 24 + days, hour: 12))! }

    private func diary(at now: Date = noon(), canSend: Bool = true) -> FoodDiary {
        let server = server
        return FoodDiary(directory: folder, now: { now }, calendar: Self.utc, transport: { call async throws(AppError) in try server.answer(call) },
                         canSend: { canSend })
    }

    /// Paired and loaded.
    private func opened(at now: Date = noon(), canSend: Bool = true) async -> FoodDiary {
        let d = diary(at: now, canSend: canSend)
        d.use(Self.home)
        await d.refresh()
        return d
    }

    private func body(_ name: String, _ kcal: Double = 100, on day: String = "2026-12-24") -> FoodLogBody {
        FoodLogBody(date: day, name: name, nutrients: Nutrients(calories: kcal), grams: nil, meal: "lunch", source: "manual")
    }

    @Test func whatIsLoggedShowsAtOnceAndReachesTheServer() async {
        let d = await opened()
        d.log(body("Soup", 250))
        #expect(d.rows.map(\.entry.foodName) == ["Soup"] && d.rows[0].waiting)
        #expect(d.today?.eaten?.calories == 250 && d.today?.remaining?.calories == 1750)
        await d.refresh()
        #expect(server.names == ["Soup"] && d.ops.isEmpty && d.rows.count == 1 && !d.rows[0].waiting)
    }

    @Test func anEntryWhoseReplyWasLostIsLoggedOnce() async {
        let d = await opened()
        server.after = [FakeServer.timeout]
        d.log(body("Soup"))
        await d.refresh()
        #expect(server.names == ["Soup"])
        await d.refresh()
        #expect(server.names == ["Soup"] && d.ops.isEmpty && d.rows.count == 1)
    }

    @Test func offlineEntriesWaitThroughARestartAndGoOnce() async {
        let d = await opened()
        server.down = true
        d.log(body("Soup"))
        d.addWater(ml: 250)
        await d.refresh()
        #expect(d.offline && d.waitingCount == 2 && d.today?.waterMl == 250)

        let later = diary()                                                   // the app was closed and opened again, still offline
        later.use(Self.home)
        await later.refresh()
        #expect(later.rows.map(\.entry.foodName) == ["Soup"] && later.today?.waterMl == 250)
        server.down = false
        await later.refresh()
        await later.refresh()
        #expect(server.names == ["Soup"] && server.water.count == 1 && later.waitingCount == 0 && !later.offline)
    }

    @Test func killedAfterSendingItIsStillLoggedOnce() async throws {
        let d = await opened()
        server.after = [FakeServer.timeout]
        d.log(body("Soup"))
        await d.refresh()
        let again = await opened()                                            // the queue on disk still has it
        #expect(server.names == ["Soup"] && again.ops.isEmpty && again.rows.count == 1)
    }

    @Test func changingAnEntryNotYetSentChangesTheOneThatArrives() async throws {
        let d = await opened()
        server.after = [FakeServer.timeout]                                   // the server has it, the phone doesn't know
        d.log(body("Soup", 250))
        await d.refresh()
        let ref = try #require(d.rows.first?.ref)
        d.change(ref, to: body("Soup", 125))
        #expect(d.rows.map(\.entry.calories) == [125])
        await d.refresh()
        #expect(server.rows.count == 1 && server.rows[0].body["calories"] as? Double == 125 && d.rows.map(\.entry.calories) == [125])
    }

    @Test func deletingAnEntryNeverSentSendsNothing() async throws {
        let d = await opened()
        server.down = true
        d.log(body("Soup"))
        await d.refresh()
        d.delete(try #require(d.rows.first?.ref), name: "Soup")
        #expect(d.ops.isEmpty && d.rows.isEmpty)
        server.down = false
        await d.refresh()
        #expect(server.names.isEmpty && server.seen.isEmpty)
    }

    @Test func deletingAnEntryTheServerMayHaveDeletesItThere() async throws {
        let d = await opened()
        server.after = [FakeServer.timeout]
        d.log(body("Soup"))
        await d.refresh()
        d.delete(try #require(d.rows.first?.ref), name: "Soup")
        #expect(d.rows.isEmpty)
        await d.refresh()
        #expect(server.rows.isEmpty && d.ops.isEmpty)
    }

    @Test func aCardOpenedBeforeItWasSentStillFindsItsEntry() async throws {
        let d = await opened()
        d.log(body("Soup", 250))
        let ref = try #require(d.rows.first?.ref)
        await d.refresh()
        d.change(ref, to: body("Soup", 125))
        await d.refresh()
        #expect(server.rows.count == 1 && server.rows[0].body["calories"] as? Double == 125)
    }

    @Test func deletingAndUndoing() async throws {
        let d = await opened()
        d.log(body("Soup"))
        await d.refresh()
        let row = try #require(d.rows.first)
        d.delete(try #require(row.ref), name: "Soup")
        d.log(FoodLogBody(again: row.entry, date: d.day))
        await d.refresh()
        #expect(server.names == ["Soup"] && d.rows.count == 1)
    }

    @Test func aRefusedEntryIsSaidAndDoesntHoldUpTheRest() async {
        let d = await opened()
        server.before = [.serverError(status: 400, message: "calories must be a number between 0 and 100000")]
        d.log(body("Bad"))
        d.log(body("Good"))
        await d.refresh()
        #expect(server.names == ["Good"] && d.ops.isEmpty)
        #expect(d.problem == "Couldn't log Bad: calories must be a number between 0 and 100000")
    }

    @Test func oneTheServerFailsOverWaitsAndTheRestGo() async {
        let d = await opened()
        server.before = [.serverError(status: 500, message: nil)]
        d.log(body("Unlucky"))
        d.log(body("Good"))
        await d.refresh()
        #expect(server.names.contains("Good"))
        await d.refresh()
        #expect(Set(server.names) == ["Unlucky", "Good"] && server.names.count == 2 && d.ops.isEmpty && d.problem == nil)
    }

    @Test func onlyHeadwindsOwnWordDropsAnEntry() {
        #expect(FoodDiary.outcome(of: .serverError(status: 404, message: "Meal not found or empty")) == .refused)
        #expect(FoodDiary.outcome(of: .serverError(status: 404, message: nil)) == .later)             // a proxy, with Headwind down behind it
        #expect(FoodDiary.outcome(of: .serverError(status: 403, message: "Nutrition is turned off in Settings.")) == .stop)
        #expect(FoodDiary.outcome(of: .serverError(status: 502, message: nil)) == .unreachable)
        #expect(FoodDiary.outcome(of: .unexpectedResponse) == .unreachable && FoodDiary.outcome(of: .unauthorised) == .unreachable)
    }

    @Test func aLoginPageDoesntCountAsLogged() async {
        let d = FoodDiary(directory: folder, now: { Self.noon() }, calendar: Self.utc, transport: { _ async throws(AppError) in Data("<html>Welcome to Hotel Wi-Fi</html>".utf8) })
        d.use(Self.home)
        d.log(body("Soup"))
        await d.refresh()
        #expect(d.waitingCount == 1)
    }

    @Test func withNutritionOffEntriesWait() async {
        let d = await opened(canSend: false)
        d.log(body("Soup"))
        await d.refresh()
        #expect(server.names.isEmpty && d.waitingCount == 1 && !d.offline)
    }

    @Test func waterUndoTakesAwayTheLast() async {
        let d = await opened()
        d.addWater(ml: 250)
        d.addWater(ml: 500)
        await d.refresh()
        #expect(d.today?.waterMl == 750 && d.lastWater?.ml == 500)
        d.undoWater()
        #expect(d.today?.waterMl == 250 && d.lastWater == nil)                // which came before isn't known until the next load
        await d.refresh()
        #expect(server.water.map(\.ml) == [250] && d.today?.waterMl == 250 && d.lastWater?.ml == 250)
    }

    @Test func anotherServersEntriesWaitForIt() async throws {
        let d = await opened()
        server.down = true
        d.log(body("Soup"))
        await d.refresh()
        server.down = false
        d.use(try #require(URL(string: "https://other.example.com")))
        await d.refresh()
        #expect(server.names.isEmpty && d.rows.isEmpty && d.waitingCount == 0 && d.waitingCount(for: Self.home) == 1)
        d.use(Self.home)
        await d.refresh()
        #expect(server.names == ["Soup"])
    }

    @Test func aServersNewAddressTakesItsEntriesAlong() async throws {
        let d = await opened()
        server.down = true
        d.log(body("Soup"))
        await d.refresh()
        let new = try #require(URL(string: "https://new.example.com"))
        d.serverMoved(from: Self.home, to: new)
        d.use(new)
        server.down = false
        await d.refresh()
        #expect(server.names == ["Soup"])
    }

    @Test func offlineTheNextDayTheDiaryStartsEmptyAndEntriesGoOnThatDay() async {
        let d = await opened()
        d.log(body("Soup"))
        await d.refresh()
        server.down = true
        let next = await opened(at: Self.noon(1))
        #expect(next.day == "2026-12-25" && next.rows.isEmpty && next.today?.date == "2026-12-25")
        #expect(next.today?.eaten?.calories == 0 && next.today?.remaining?.calories == 2000 && next.today?.meals?.count == 1)
        next.log(body("Toast", on: next.day))
        #expect(next.rows.map(\.entry.foodName) == ["Toast"])
    }

    @Test func anEntryLeftOvernightGoesOnTheDayItWasEaten() async {
        let d = await opened()
        server.down = true
        d.log(body("Soup"))
        await d.refresh()
        server.down = false
        server.date = "2026-12-25"
        let next = await opened(at: Self.noon(1))
        #expect(server.rows.first?.body["date"] as? String == "2026-12-24" && next.rows.isEmpty)
    }

    @Test func aSavedMealShowsItsFoodsScaled() async throws {
        let d = await opened()
        let json = #"{"id": 7, "name": "Big day out", "totalCal": 717, "items": [{"id": 4, "foodName": "Chilli", "calories": 440, "servingG": 383}, {"id": 5, "foodName": "Rice", "calories": 277}]}"#
        let meal = try JSONDecoder.headwind.decode(SavedMeal.self, from: Data(json.utf8))
        d.log(meal, scale: 0.5, for: "dinner")
        #expect(d.rows.map(\.entry.calories) == [220, 138.5] && d.rows.allSatisfy { $0.ref == nil && $0.entry.mealType == "dinner" })
        await d.refresh()
        #expect(server.calls.contains("POST /nutrition/api/saved-meals/7/log"))
    }

    @Test func unpairingForgetsTheDiaryButNotWhatIsWaiting() async {
        let d = await opened()
        server.down = true
        d.log(body("Soup"))
        await d.refresh()
        d.use(nil)
        #expect(d.today == nil && d.waitingCount(for: Self.home) == 1)
        let kept = (try? FileManager.default.contentsOfDirectory(atPath: folder.path())) ?? []
        #expect(kept == ["queue.json"])
    }
}
