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
    var water: [(id: Int, ml: Double, date: String)] = []
    var seen: [String: Int] = [:]
    var date = "2026-12-24"
    var calls: [String] = []
    /// What happens to the next calls: a failure before the server has it, or after (its reply lost).
    var before: [AppError?] = []
    var after: [AppError?] = []
    var down = false
    /// From before api 24: ?date= is ignored.
    var old = false
    private var next = 1

    static let offline = AppError.networkError(underlying: URLError(.notConnectedToInternet))
    static let timeout = AppError.networkError(underlying: URLError(.timedOut))

    func answer(_ call: FoodCall) throws(AppError) -> Data {
        calls.append("\(call.method) \(call.path)" + (call.query.first { $0.name == "date" }?.value).map { "?date=\($0)" }.orEmpty)
        if down { throw Self.offline }
        if call.path != "today", !before.isEmpty, let e = before.removeFirst() { throw e }
        let reply = handle(call)
        if call.path != "today", !after.isEmpty, let e = after.removeFirst() { throw e }
        return reply
    }

    private func handle(_ call: FoodCall) -> Data {
        let body = call.body.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } ?? [:]
        let tail = Int(call.path.split(separator: "/").last ?? "")
        if call.path == "today" { return today(old ? nil : call.query.first { $0.name == "date" }?.value) }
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
        if let from = body["from_date"] as? String {                          // copy-day
            let found = rows.filter { $0.body["date"] as? String == from && (body["meal_type"] == nil || $0.body["meal_type"] as? String == body["meal_type"] as? String) }
            if found.isEmpty { return Data(#"{"ok": true, "count": 0}"#.utf8) }
            seen[cid] = id
            for row in found { rows.append(Row(id: next, body: row.body.merging(["date": body["to_date"] ?? ""]) { _, b in b })); next += 1 }
            return Data(#"{"ok": true, "id": \#(id), "count": \#(found.count)}"#.utf8)
        }
        if let items = body["items"] as? [[String: Any]] {                    // log-batch: entries and water together
            seen[cid] = items.isEmpty ? 0 : id
            for item in items { rows.append(Row(id: next, body: item.merging(["date": body["date"] ?? ""]) { a, _ in a })); next += 1 }
            if let ml = body["water_ml"] as? Double { water.append((next, ml, body["date"] as? String ?? "")); next += 1 }
            return Data(#"{"ok": true, "id": \#(items.isEmpty ? "null" : String(id))}"#.utf8)
        }
        next += 1
        seen[cid] = id
        if call.path.hasSuffix("/water") {
            water.append((id, body["ml"] as? Double ?? 0, body["date"] as? String ?? ""))
        } else {
            rows.append(Row(id: id, body: body))
        }
        return Data(#"{"ok": true, "id": \#(id)}"#.utf8)
    }

    private func today(_ day: String?) -> Data {
        let date = day ?? date, water = water.filter { $0.date == date }
        let entries = rows.filter { $0.body["date"] as? String == date }.map { r in
            ["id": r.id, "foodName": r.body["name"] ?? "meal", "calories": r.body["calories"] ?? 0, "mealType": r.body["meal_type"] ?? "", "quantity": 1] as [String: Any]
        }
        var t: [String: Any] = ["date": date, "entries": entries, "water_ml": water.reduce(0) { $0 + $1.ml }, "eaten": ["calories": entries.reduce(0) { $0 + (($1["calories"] as? NSNumber)?.doubleValue ?? 0) }], "goals": ["cal": 2000, "protein": 100],
                                "meals": [["key": "lunch", "label": "Lunch"]]]
        if let last = water.last { t["last_water"] = ["id": last.id, "ml": last.ml] }
        return (try? JSONSerialization.data(withJSONObject: t)) ?? Data()
    }

    var names: [String] { rows.compactMap { $0.body["name"] as? String } }
    func names(on date: String) -> [String] { rows.filter { $0.body["date"] as? String == date }.compactMap { $0.body["name"] as? String } }
}

private extension String? { var orEmpty: String { self ?? "" } }

@MainActor
struct FoodDiaryTests {
    private let server = FakeServer()
    private let folder = FileManager.default.temporaryDirectory.appending(path: "food \(UUID().uuidString)")      // a space, as in Application Support
    private static let home = URL(string: "https://bike.example.com")!
    private static let utc: Calendar = { var c = Calendar(identifier: .gregorian); c.timeZone = .gmt; return c }()

    /// 24 December 2026 at noon, and `days` later.
    private static func noon(_ days: Int = 0) -> Date { utc.date(from: DateComponents(year: 2026, month: 12, day: 24 + days, hour: 12))! }

    private func diary(at now: Date = noon(), canSend: Bool = true, canPickDay: Bool = true) -> FoodDiary {
        let server = server
        return FoodDiary(directory: folder, now: { now }, calendar: Self.utc, transport: { call async throws(AppError) in try server.answer(call) },
                         canSend: { canSend }, canPickDay: { canPickDay })
    }

    /// Paired and loaded.
    private func opened(at now: Date = noon(), canSend: Bool = true, canPickDay: Bool = true) async -> FoodDiary {
        let d = diary(at: now, canSend: canSend, canPickDay: canPickDay)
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
        d.delete(try #require(d.rows.first?.ref), name: "Soup", on: d.day)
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
        d.delete(try #require(d.rows.first?.ref), name: "Soup", on: d.day)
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
        d.delete(try #require(row.ref), name: "Soup", on: d.day)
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
        #expect(d.problem == "Headwind could not log Bad: calories must be a number between 0 and 100000")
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
        #expect(FoodDiary.outcome(of: .serverError(status: 403, message: "Nutrition is off in Settings.")) == .stop)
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

    /// The pairing changes first, and the diary hears of it after: what it sends meanwhile names its own server, and waits.
    @Test func anEntryNamesItsServerAndWaitsWhenThePhoneHasLeftIt() async throws {
        var paired = Self.home
        let d = FoodDiary(directory: folder, now: { Self.noon() }, calendar: Self.utc, transport: { call async throws(AppError) in
            guard call.server == paired else { throw .notPaired }
            return try server.answer(call)
        })
        d.use(Self.home)
        await d.refresh()
        paired = try #require(URL(string: "https://other.example.com"))
        d.log(body("Soup"))
        await d.refresh()
        #expect(server.names.isEmpty && d.waitingCount == 1)
        paired = Self.home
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
        d.log(meal, scale: 0.5, for: "dinner", on: d.day)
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
        let kept = (try? FileManager.default.contentsOfDirectory(atPath: folder.path(percentEncoded: false))) ?? []
        #expect(kept == ["queue.json"])
    }

    // MARK: Other days, and Copy yd

    private static let before = "2026-12-23"

    /// On the day before, loaded.
    private func lookedBack(_ d: FoodDiary) async {
        d.go(to: Self.before)
        await d.refresh(today: false)
    }

    @Test func anotherDayHasItsOwnFoodAndTodayKeepsIts() async {
        let d = await opened()
        d.log(body("Soup"))
        await d.refresh()
        await lookedBack(d)
        #expect(!d.isToday && d.isLoaded && d.rows.isEmpty && d.shown?.date == Self.before && d.label(d.day) == "Yesterday")
        d.log(body("Toast", 80, on: d.day))
        d.addWater(ml: 250)
        #expect(d.rows.map(\.entry.foodName) == ["Toast"] && d.shown?.waterMl == 250 && d.shown?.eaten?.calories == 80 && d.today?.eaten?.calories == 100)
        await d.refresh()
        #expect(server.names(on: Self.before) == ["Toast"] && server.names(on: "2026-12-24") == ["Soup"] && server.water.map(\.date) == [Self.before])
        #expect(d.ops.isEmpty && d.rows.count == 1 && d.lastWater?.ml == 250)
        d.undoWater()
        await d.refresh()
        #expect(server.water.isEmpty && d.shown?.waterMl == 0)
        d.go(to: nil)
        #expect(d.isToday && d.rows.map(\.entry.foodName) == ["Soup"])
    }

    @Test func whatIsLoggedOfflineForAnotherDayLandsThereOnce() async {
        let d = await opened()
        await lookedBack(d)
        server.down = true
        d.log(body("Toast", on: d.day))
        d.addWater(ml: 500)
        await d.refresh()
        #expect(d.offline && d.rows.map(\.waiting) == [true])

        let next = await opened(at: Self.noon(1))                              // closed, and opened the next day, still with no connection
        #expect(next.isToday && next.rows.isEmpty && next.waitingCount == 2)
        await lookedBack(next)
        #expect(next.isLoaded && next.rows.map(\.entry.foodName) == ["Toast"] && next.shown?.waterMl == 500)
        server.down = false
        server.date = "2026-12-25"
        server.after = [FakeServer.timeout]                                    // and the first reply is lost
        await next.refresh()
        await next.refresh()
        await next.refresh()
        #expect(server.names(on: Self.before) == ["Toast"] && server.rows.count == 1 && server.water.map(\.date) == [Self.before] && next.ops.isEmpty)
        #expect(next.rows.count == 1 && next.shown?.waterMl == 500)
    }

    @Test func anEntryChangedAndDeletedOnAnotherDayStaysOnIt() async throws {
        let d = await opened()
        await lookedBack(d)
        d.log(body("Toast", 80, on: d.day))
        await d.refresh()
        let ref = try #require(d.rows.first?.ref), day = d.day
        d.go(to: nil)                                                          // the card is still open on it
        d.change(ref, to: body("Toast", 160, on: day))
        await d.refresh()
        #expect(server.rows.map { $0.body["calories"] as? Double } == [160] && server.names(on: Self.before) == ["Toast"] && d.rows.isEmpty)
        await lookedBack(d)
        #expect(d.rows.map(\.entry.calories) == [160])
        d.delete(ref, name: "Toast", on: day)
        #expect(d.rows.isEmpty)
        await d.refresh()
        #expect(server.rows.isEmpty && d.rows.isEmpty && d.ops.isEmpty)
    }

    @Test func aDayLeftAndLookedAtOfflineHasWhatWasSentForIt() async {
        let d = await opened()
        await lookedBack(d)
        d.log(body("Toast", on: d.day))
        d.go(to: nil)
        await d.refresh()
        server.down = true
        await lookedBack(d)
        #expect(d.rows.map(\.entry.foodName) == ["Toast"] && d.isLoaded)
    }

    @Test func aDayNeverLoadedSaysSoAndStillTakesFood() async {
        let d = await opened()
        server.down = true
        d.go(to: "2026-12-10")
        await d.refresh(today: false)
        #expect(!d.isLoaded && d.offline && d.shown?.meals?.count == 1 && d.shown?.goals?.cal == 2000 && d.rows.isEmpty)
        d.log(body("Pie", on: d.day))
        #expect(d.rows.count == 1)
        server.down = false
        await d.refresh()
        #expect(d.isLoaded && server.names(on: "2026-12-10") == ["Pie"] && d.rows.count == 1)
    }

    @Test func theNextDayTheAppIsBackOnToday() async {
        var now = Self.noon()
        let server = server
        let d = FoodDiary(directory: folder, now: { now }, calendar: Self.utc, transport: { call async throws(AppError) in try server.answer(call) })
        d.use(Self.home)
        await d.refresh()
        await lookedBack(d)
        #expect(d.day == Self.before && d.todayAt == Self.noon())
        now = Self.noon(1)
        #expect(d.isToday && d.day == "2026-12-25")
        #expect(d.todayAt == nil)               // not loaded yet, so the widget keeps yesterday's figures and their time (WidgetFeed)
    }

    @Test func onlyTheLastFourteenDaysAreKeptOnThePhone() async throws {
        let d = await opened()
        for _ in 0..<17 {
            d.step(-1)
            await d.refresh(today: false)
        }
        #expect(d.day == "2026-12-07")
        let kept = try FileManager.default.contentsOfDirectory(at: folder.appending(path: "Saved"), includingPropertiesForKeys: nil)
            .map(\.lastPathComponent).filter { $0.hasPrefix("day-") }.sorted()
        #expect(kept.count == 14 && kept.last == "day-2026-12-23.json")
    }

    @Test func theDaysGoAsFarAsTomorrow() async {
        let d = await opened()
        #expect(d.hasNextDay)
        d.step(1)
        #expect(d.day == "2026-12-25" && !d.hasNextDay)
        d.step(-1)
        #expect(d.isToday)
        d.step(-1)
        d.step(-1)
        #expect(d.day == "2026-12-22" && d.hasNextDay)
        await d.refresh()
    }

    @Test func anOlderServerHasOnlyToday() async {
        let d = await opened(canPickDay: false)
        d.go(to: Self.before)
        #expect(d.isToday)
        server.old = true
        let mistaken = await opened()                                          // its version isn't known yet: today's reply isn't taken for another day's
        await lookedBack(mistaken)
        #expect(!mistaken.isLoaded && mistaken.rows.isEmpty)
    }

    @Test func yesterdaysDiaryIsKeptWhenANewDayLoads() async {
        let d = await opened()
        d.log(body("Soup"))
        await d.refresh()
        server.date = "2026-12-25"
        let next = await opened(at: Self.noon(1))
        #expect(next.rows.isEmpty)
        server.down = true
        next.go(to: "2026-12-24")
        #expect(next.isLoaded && next.rows.map(\.entry.foodName) == ["Soup"])
        await next.refresh()
    }

    @Test func copyingAMealShowsItAtOnceAndCopiesItOnce() async {
        let d = await opened()
        await lookedBack(d)
        d.log(body("Soup", 250, on: d.day))
        await d.refresh()
        d.go(to: nil)
        await d.refresh()
        server.after = [FakeServer.timeout]
        d.copy(Today.Meal(key: "lunch", label: "Lunch"), to: d.day)
        #expect(d.rows.map(\.entry.foodName) == ["Soup"] && d.rows[0].waiting && d.rows[0].ref == nil && d.today?.eaten?.calories == 250)
        await d.refresh()
        await d.refresh()
        #expect(server.names(on: "2026-12-24") == ["Soup"] && server.names(on: Self.before) == ["Soup"])
        #expect(d.ops.isEmpty && d.rows.count == 1 && d.rows[0].ref != nil && d.problem == nil)
    }

    @Test func aCopyMadeOfflineGoesOnTheDayItWasMadeFor() async {
        let d = await opened()
        await lookedBack(d)
        server.down = true
        d.log(body("Soup", on: d.day))
        d.go(to: nil)
        d.copy(nil, to: d.day)                                                 // of an entry that hasn't been sent either
        #expect(d.rows.map(\.entry.foodName) == ["Soup"])
        await d.refresh()
        server.down = false
        server.date = "2026-12-25"
        let next = await opened(at: Self.noon(1))
        #expect(server.names(on: Self.before) == ["Soup"] && server.names(on: "2026-12-24") == ["Soup"] && server.rows.count == 2)
        #expect(next.isToday && next.rows.isEmpty && next.ops.isEmpty)
    }

    @Test func copyingFromAnEmptyDaySaysSo() async {
        let d = await opened()
        d.copy(Today.Meal(key: "lunch", label: "Lunch"), to: d.day)
        await d.refresh()
        #expect(d.problem == "Nothing logged for Lunch on Yesterday." && d.rows.isEmpty && d.ops.isEmpty)
    }

    /// A queue written by the app before it had other days.
    @Test func aQueueFromBeforeIsStillSent() async throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let old = #"[{"id":"5F6C3D0E-0000-4000-8000-000000000001","server":"https://bike.example.com","attempted":true,"done":false,"kind":{"delete":{"_0":{"server":{"_0":7}},"name":"Soup"}}},{"id":"5F6C3D0E-0000-4000-8000-000000000002","server":"https://bike.example.com","attempted":false,"done":false,"kind":{"water":{"ml":250,"date":"2026-12-24"}}}]"#
        try Data(old.utf8).write(to: folder.appending(path: "queue.json"))
        let d = diary()
        #expect(d.ops.count == 2)
        d.use(Self.home)
        await d.refresh()
        #expect(server.calls.contains("DELETE /nutrition/api/log/7") && server.water.count == 1 && d.ops.isEmpty)
    }

    // MARK: Saved meals and My Foods

    @Test func somethingMadeIsAskedForAgainWithTheSameId() async throws {
        var sent: [[String: Any]] = []
        var fail = true
        let d = FoodDiary(directory: folder, now: { Self.noon() }, calendar: Self.utc, transport: { call async throws(AppError) in
            if call.path == "today" { throw FakeServer.offline }
            sent.append(call.body.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } ?? [:])
            if fail { throw FakeServer.timeout }
            return Data(#"{"id": 3, "name": "Lunch"}"#.utf8)
        })
        await #expect(throws: AppError.self) { try await d.saveMeal(name: "Lunch", foods: [self.body("Soup")]) }
        fail = false
        try await d.saveMeal(name: "Lunch", foods: [body("Soup")])
        try await d.saveMeal(name: "Lunch", foods: [body("Soup")])                // asked for on purpose, it's another
        let ids = sent.compactMap { $0["client_id"] as? String }
        #expect(ids.count == 3 && ids[0] == ids[1] && ids[1] != ids[2])
        #expect((sent[0]["items"] as? [[String: Any]])?.first?["foodName"] as? String == "Soup")
    }

    @Test func aSavedMealWaitingToBeLoggedIsntDeleted() async throws {
        let d = await opened()
        let meal = try JSONDecoder.headwind.decode(SavedMeal.self, from: Data(#"{"id": 7, "name": "Big day out", "items": [{"id": 4, "foodName": "Chilli", "calories": 440}]}"#.utf8))
        server.down = true
        d.log(meal, scale: 1, for: "dinner", on: d.day)
        await d.refresh()
        await #expect(throws: AppError.self) { try await d.deleteSavedMeal(meal) }
        #expect(!server.calls.contains("DELETE /nutrition/api/saved-meals/7"))
        server.down = false
        try await d.deleteSavedMeal(meal)                                      // sent first, then deleted
        let logged = try #require(server.calls.lastIndex(of: "POST /nutrition/api/saved-meals/7/log")), deleted = try #require(server.calls.lastIndex(of: "DELETE /nutrition/api/saved-meals/7"))
        #expect(logged < deleted)
    }
}

/// The sums of Edit nutrition and Drink, as nutrition.js does them (fdSaveNutrition, drRecalc and drLog), and what the photo search starts on.
struct FoodCardTests {
    @Test func correctedFiguresAreSavedPer100g() throws {
        var s = Serving(of: try food(FoodTests.weetabix))
        s.quantity = 2                                                         // 2 × 37.5 g
        let typed = Nutrients(calories: 270, protein: 9, carbs: 51, fat: 1.5, fibre: 7.5, sugar: 3.2, satFat: nil, salt: 0.21)
        let c = try #require(s.correction(to: typed))
        #expect(c.kcal_per_100g == 360 && c.protein_per_100g == 12 && c.carbs_per_100g == 68 && c.fat_per_100g == 2 && c.fibre_per_100g == 10)
        #expect(c.sat_fat_per_100g == nil && c.salt_per_100g == 0.28 && c.serving_g == 37.5 && c.barcode == "5010029000023")
        s.correct(to: typed)
        #expect(s.total.nutrients.calories == 270 && s.total.grams == 75 && s.food.nutrients.sugar == 4.3)
    }

    @Test func correctingAnEntryKeepsWhatWasTyped() throws {
        var s = Serving(of: Food(entry: FoodEntry(id: 1, foodName: "Rice", calories: 277, protein: 6, servingG: 200, quantity: 2)))
        s.grams = 150                                                          // each, now 300 g in all
        s.correct(to: Nutrients(calories: 390, protein: 8))
        #expect(s.total.nutrients.calories == 390 && s.total.nutrients.protein == 8 && s.total.grams == 300 && s.food.servingG == 150)
        let noWeight = Serving(of: Food(entry: FoodEntry(id: 1, foodName: "Pie", calories: 400)))
        #expect(noWeight.correction(to: Nutrients(calories: 500)) == nil)
    }

    @Test func aDrinksPresetFillsItInAndLogsItsUnits() throws {
        var d = DrinkEntry()
        #expect(!d.canLog && d.summary == nil && d.body(date: "2026-12-24", meal: "dinner") == nil)
        d.pick(Today.Drink(name: "Medium wine (175 ml)", ml: 175, abv: 13))
        #expect(d.name == "Medium wine" && d.kcal == 126 && d.summary == "2.3 units")
        d.count = 2
        #expect(d.summary == "4.6 units (2.3 each)")
        let b = try #require(d.body(date: "2026-12-23", meal: "dinner"))
        #expect(b.name == "Medium wine x2" && b.calories == 252 && b.serving_g == 350 && b.quantity == 1 && b.alcohol_units == 4.55 && b.source == "drink")
        #expect(b.date == "2026-12-23" && b.protein == 0 && b.fat == 0 && b.carbs == nil)
        d.kcal = nil                                                           // an emptied box: from the alcohol, for them all
        #expect(d.body(date: "2026-12-23", meal: "dinner")?.calories == 251)
        d.name = " "
        d.count = 1
        #expect(d.body(date: "2026-12-23", meal: "dinner")?.name == "Drink")
    }

    @Test func thePhotoSearchStartsOnTheBrandAndTheName() throws {
        let terms = { (name: String, brand: String) in
            FoodPhotoSheet.terms(for: try food("{\"name\": \"\(name)\", \"brand\": \"\(brand)\", \"kcal_per_100g\": 1}"))
        }
        #expect(try terms("Baked Beans (no sugar) 4 x 415g", "Heinz") == "Heinz Baked Beans")
        #expect(try terms("Heinz Beans 415 g", "Heinz") == "Heinz Beans" && terms("Milk 2L", "") == "Milk")
    }

    @Test func daysAreGregorianAndNamedAsOnTheWeb() throws {
        var thai = Calendar(identifier: .buddhist)
        thai.timeZone = try #require(TimeZone(identifier: "Asia/Bangkok"))
        let noon = try #require(DiaryDay.date("2026-12-24", calendar: thai))
        #expect(DiaryDay.text(noon, calendar: thai) == "2026-12-24")
        var london = Calendar(identifier: .gregorian)
        london.timeZone = try #require(TimeZone(identifier: "Europe/London"))
        #expect(DiaryDay.move("2026-03-29", by: -1, calendar: london) == "2026-03-28" && DiaryDay.move("2026-10-25", by: 1, calendar: london) == "2026-10-26")
        #expect(DiaryDay.move("2027-01-01", by: -1, calendar: london) == "2026-12-31")
        let label = { DiaryDay.label($0, today: "2026-12-24", calendar: london) }
        #expect(label("2026-12-24") == "Today" && label("2026-12-23") == "Yesterday" && label("2026-12-22").contains("22"))
    }

    @Test func onlyANewEnoughServerHasTheWholeDiary() {
        #expect(PingInfo(api: 24).hasWholeDiary && !PingInfo(api: 23).hasWholeDiary && !PingInfo(api: 24, featuresOff: ["nutrition"]).hasWholeDiary)
    }

    @Test func aFoodOfYourOwnKnowsItsRow() throws {
        #expect(try food(#"{"id": 12, "name": "Flapjack", "kcal_per_100g": 450}"#).id == 12)
        let sent = try JSONSerialization.jsonObject(with: JSONEncoder().encode(MyFood(name: "Flapjack", kcal_per_100g: 450))) as? [String: Any]
        #expect(sent?["fibre_per_100g"] == nil && sent?["name"] as? String == "Flapjack")          // left out, so the server keeps it
    }
}
