import Foundation
import Testing
import UIKit
@testable import Headwind

/// What POST /nutrition/api/estimate-meal answers for a pub dinner. The figures expected of it below are the web page's own, from running
/// static/js/nutrition.js's review on the same reply.
private let pub = #"""
{"name": "Pub dinner", "confidence": "low", "assumptions": "A large plate.", "calories_low": 800, "calories_high": 1200, "image_url": "local:a.jpg",
 "totals": {"calories": 700, "drink_ml": 480}, "items": [
  {"name": "Fish", "kind": "food", "portion": "~150 g", "calories": 455, "protein": 22.5, "carbs": 31.3, "fat": 25.1, "fibre": 1.7, "sugar": 0.8,
   "sat_fat": null, "salt": 1.25, "ml": null, "abv": null, "grams": 150, "alcohol_units": null},
  {"name": "Bitter", "kind": "alcohol", "portion": "568 ml", "calories": 182, "protein": 1.7, "carbs": 13.1, "fat": 0, "fibre": 0, "sugar": null,
   "sat_fat": null, "salt": null, "ml": 568, "abv": 4.2, "grams": 568, "alcohol_units": 2.39},
  {"name": "Tap water", "kind": "water", "portion": "330 ml", "calories": 0, "protein": 0, "carbs": 0, "fat": 0, "fibre": 0, "sugar": null,
   "sat_fat": null, "salt": null, "ml": 330, "abv": null, "grams": 330, "alcohol_units": null},
  {"name": "Orange juice", "kind": "drink", "portion": "a small glass", "calories": 63, "protein": 1.1, "carbs": 14.6, "fat": 0.2, "fibre": 0.3,
   "sugar": 12.4, "sat_fat": null, "salt": 0.02, "ml": 150, "abv": null, "grams": 150, "alcohol_units": null}]}
"""#

private func review(_ json: String = pub, fromPhotos: Bool = true, countWater: Bool = true) throws -> MealReview {
    MealReview(try JSONDecoder.headwind.decode(MealEstimate.self, from: Data(json.utf8)), fromPhotos: fromPhotos, countWater: countWater)
}

private func close(_ a: Double?, _ b: Double) -> Bool { a.map { abs($0 - b) < 0.0001 } ?? false }

private func sent(_ call: FoodCall?) throws -> [String: Any] {
    let body = try #require(call?.body)
    return try #require(try JSONSerialization.jsonObject(with: body) as? [String: Any])
}

struct MealReviewTests {
    @Test func oneEntryAsTheWebLogsIt() throws {
        let r = try review()
        #expect(r.logLabel == "Log · 700 kcal + 480 ml water" && r.range.hasPrefix("The probable range is 800–1,200 kcal"))
        #expect(r.items.map(r.meta) == ["~150 g · P 22.5 · C 31.3 · F 25.1 g", "568 ml · P 1.7 · C 13.1 · F 0 g · 🍺 2.4 units (4.2%)", "💧 330 ml",
                                        "a small glass · P 1.1 · C 14.6 · F 0.2 g · 💧 150 ml"])
        let all = r.entries(date: "2026-12-24", meal: "dinner"), e = try #require(all.first)
        #expect(all.count == 1 && e.name == "Pub dinner" && e.source == "photo_ai" && e.meal_type == "dinner" && e.image_url == "local:a.jpg")
        #expect(e.calories == 700 && e.protein == 25.3 && e.carbs == 59 && e.fat == 25.3 && e.fibre == 2 && e.sugar == 13.2 && e.sat_fat == nil)
        #expect(e.salt == 1.27 && e.alcohol_units == 2.39 && e.serving_g == 868)                 // the counted tap water isn't in the weight
    }

    @Test func aPortionScalesEverything() throws {
        var r = try review()
        r.scale = 0.75
        #expect(r.logLabel == "Log · 525 kcal + 360 ml water" && r.units == 1.8 && r.meta(r.items[2]) == "💧 248 ml")
        let e = try #require(r.entries(date: "", meal: "").first)
        #expect(e.calories == 525 && e.protein == 19 && e.carbs == 44.3 && e.salt == 0.95 && e.alcohol_units == 1.79 && e.serving_g == 651)
    }

    @Test func aNewKcalTakesItsMacrosAlongButNotItsVolumeOrUnits() throws {
        var r = try review()
        r.scale = 0.75
        for typed in [3.0, 30, 0, 300] { r.setKcal(typed, of: r.items[0].id) }                  // as the keys are pressed, a 0 among them
        r.setKcal(nil, of: r.items[0].id)                                                       // an emptied box changes nothing yet
        #expect(r.meta(r.items[0]) == "~150 g · P 14.8 · C 20.6 · F 16.5 g")
        r.setKcal(300, of: r.items[1].id)
        #expect(r.units == 1.8 && r.items[1].ml == 568)
    }

    @Test func aTotalTypedOverIsLoggedAndScaled() throws {
        var r = try review()
        r.scale = 0.75
        r.setTotal(\.protein, to: 30)
        #expect(r.entries(date: "", meal: "").first?.protein == 30)
        r.scale = 1.5
        #expect(r.entries(date: "", meal: "").first?.protein == 60 && close(r.totals.protein, 40))
        r.setTotal(\.sugar, to: nil)
        r.setTotal(\.fat, to: nil)
        #expect(r.totals.sugar == nil && r.totals.fat == 0)                                     // unknown, and none
        r.setKcal(100, of: r.items[0].id)
        #expect(r.override == nil)
    }

    @Test func eachItemOnItsOwn() throws {
        var r = try review()
        r.scale = 1.5
        r.setSplit(true)
        r.items[1].name = "  "
        let e = r.entries(date: "", meal: "")
        #expect(r.logLabel.hasPrefix("Log 3 items · ") && r.count == "3 entries" && !r.isNamed)
        #expect(e.map(\.name) == ["Fish", "Item", "Orange juice"] && e.map(\.calories) == [683, 273, 95] && e.map(\.serving_g) == [225, 852, 225])
        #expect(e.map(\.alcohol_units) == [nil, 3.59, nil] && e.map(\.sugar) == [1.2, nil, 18.6])
        r.setTotal(\.protein, to: 99)
        #expect(r.override == nil)
    }

    @Test func waterNotCountedIsAnEntryLikeTheRest() throws {
        var r = try review()
        r.setCountWater(false)
        #expect(r.logLabel == "Log · 700 kcal" && r.waterMl == 0 && r.drinkMl == 480 && r.entries(date: "", meal: "").first?.serving_g == 1198)
        r.setSplit(true)
        #expect(r.entries(date: "", meal: "").count == 4)
    }

    @Test func onlyWaterIsNoEntryAtAll() throws {
        let json = #"{"name": "Water", "items": [{"name": "Water", "kind": "water", "portion": "500 ml", "calories": 0, "ml": 500, "grams": 500}]}"#
        let r = try review(json, fromPhotos: false)
        #expect(r.logLabel == "Add 500 ml water" && r.entries(date: "", meal: "").isEmpty && r.waterMl == 500 && !r.needsName && r.source == "text_ai")
    }

    @Test func removingItemsEndsWithOneEntry() throws {
        var r = try review()
        r.setSplit(true)
        for _ in 0..<5 { r.remove(r.items[0].id) }
        #expect(r.items.map(\.name) == ["Orange juice"] && !r.split && r.logLabel == "Log · 63 kcal + 150 ml water")
    }

    @Test func whatCanBeSavedIsWhatIsLogged() throws {
        var r = try review()
        #expect(r.saveChoices == [.no, .goTo, .food])
        r.save = .food
        r.setSplit(true)
        #expect(r.saveChoices == [.no, .meal] && r.save == .no)
        r.setSplit(false)
        r.items[0].grams = nil
        #expect(r.saveChoices == [.no, .goTo] && r.saveNote.hasPrefix("My Foods needs a weight"))
    }

    @Test func savedAsTheWebSavesIt() throws {
        var r = try review()
        r.scale = 0.75
        r.setKcal(300, of: r.items[0].id)
        r.scale = 1.5
        r.name = "Dinner out"
        r.setSplit(true)
        r.save = .meal
        var call = r.saveCall(r.entries(date: "", meal: "")), body = try sent(call)
        let items = try #require(body["items"] as? [[String: Any]])
        #expect(call?.path == "/nutrition/api/saved-meals" && body["name"] as? String == "Dinner out")
        #expect(items.map { $0["foodName"] as? String } == ["Fish", "Bitter", "Orange juice"] && items[0]["salt"] as? Double == 1.65)

        r.remove(r.items[1].id)
        r.setSplit(false)
        r.save = .food
        call = r.saveCall(r.entries(date: "", meal: ""))
        body = try sent(call)
        #expect(call?.path == "/nutrition/api/my-foods" && body["kcal_per_100g"] as? Double == 154.4 && body["protein_per_100g"] as? Double == 7)
        #expect(body["salt_per_100g"] as? Double == 0.37 && body["serving_g"] as? Double == 450 && body["sat_fat_per_100g"] == nil)

        r.save = .goTo
        call = r.saveCall(r.entries(date: "", meal: ""))
        body = try sent(call)
        #expect(call?.path == "/nutrition/api/favourites" && body["calories"] as? Double == 695 && body["servingG"] as? Double == 450)
        #expect(body["foodName"] as? String == "Dinner out" && body["imageUrl"] as? String == "local:a.jpg")
        r.save = .no
        #expect(r.saveCall(r.entries(date: "", meal: "")) == nil)
    }

    @Test func aSingleEntryNeedsAName() throws {
        var r = try review()
        r.name = " "
        #expect(r.needsName)
        r.setSplit(true)
        #expect(!r.needsName)
    }

    @Test func onlyAServerThatCanLogItOnceOffersIt() {
        #expect(PingInfo(api: 22).canEstimateMeal && !PingInfo(api: 19).canEstimateMeal && !PingInfo(api: 22, featuresOff: ["nutrition"]).canEstimateMeal)
    }

    @Test @MainActor func whyThereIsNoEstimate() {
        #expect(MealPhotoView.why(FakeServer.offline) == "An estimate needs a connection to your Headwind, and there is no connection now. The app keeps your photos and note here, thus you can try again.")
        #expect(MealPhotoView.why(FakeServer.timeout).hasPrefix("The estimate took too long."))
        #expect(MealPhotoView.why(.serverError(status: 502, message: "AI request failed: no credit")).hasPrefix("AI request failed: no credit The app keeps your photos"))
    }
}

@MainActor
struct MealLoggingTests {
    private let server = FakeServer()
    private let folder = FileManager.default.temporaryDirectory.appending(path: "meal-\(UUID().uuidString)")
    private static let home = URL(string: "https://bike.example.com")!
    private static let utc: Calendar = { var c = Calendar(identifier: .gregorian); c.timeZone = .gmt; return c }()
    private static let noon = utc.date(from: DateComponents(year: 2026, month: 12, day: 24, hour: 12))!

    private func opened(_ reply: @escaping @MainActor (FoodCall) throws(AppError) -> Data? = { _ in nil }) async -> FoodDiary {
        let server = server
        let d = FoodDiary(directory: folder, now: { Self.noon }, calendar: Self.utc, transport: { call async throws(AppError) in
            if let data = try reply(call) { return data }
            return try server.answer(call)
        })
        d.use(Self.home)
        await d.refresh()
        return d
    }

    @Test func aMealWhoseReplyWasLostIsLoggedOnceWaterAndAll() async throws {
        let d = await opened()
        var r = try review()
        r.setSplit(true)
        server.after = [FakeServer.timeout]
        d.log(r, for: "lunch", on: d.day)
        #expect(d.rows.map(\.entry.foodName) == ["Fish", "Bitter", "Orange juice"] && d.today?.waterMl == 480 && d.today?.eaten?.calories == 700)
        #expect(d.lastWater == nil && d.rows.allSatisfy { $0.waiting && $0.ref == nil })
        await d.refresh()
        await d.refresh()
        #expect(server.names == ["Fish", "Bitter", "Orange juice"] && server.water.map(\.ml) == [480] && d.ops.isEmpty && d.rows.count == 3)
        #expect(d.today?.waterMl == 480 && d.lastWater?.ml == 480)
    }

    @Test func loggedOfflineItWaitsThroughARestart() async throws {
        let d = await opened()
        server.down = true
        d.log(try review(), for: "lunch", on: d.day)
        await d.refresh()
        let later = await opened()
        #expect(later.rows.map(\.entry.foodName) == ["Pub dinner"] && later.waitingCount == 1)
        server.down = false
        await later.refresh()
        #expect(server.names == ["Pub dinner"] && server.water.count == 1 && later.waitingCount == 0)
    }

    @Test func oneEntryCanBeChangedWhileItWaits() async throws {
        let d = await opened()
        server.after = [FakeServer.timeout]
        d.log(try review(countWater: false), for: "lunch", on: d.day)
        await d.refresh()
        let row = try #require(d.rows.first)
        d.change(try #require(row.ref), to: FoodLogBody(date: d.day, name: "Pub lunch", nutrients: Nutrients(calories: 600), grams: nil, meal: "lunch", source: "manual"))
        await d.refresh()
        #expect(server.names == ["Pub lunch"] && d.rows.map(\.entry.foodName) == ["Pub lunch"])
    }

    @Test func notSavedForNextTimeIsSaid() async throws {
        let d = await opened { call throws(AppError) in
            if call.path.hasSuffix("/favourites") { throw AppError.serverError(status: 500, message: nil) }
            return nil
        }
        var r = try review()
        r.save = .goTo
        d.log(r, for: "lunch", on: d.day)
        for _ in 0..<100 where d.problem == nil { try await Task.sleep(for: .milliseconds(20)) }
        await d.refresh()
        #expect(d.problem == "Headwind logged it, but could not save it for the next time." && server.names == ["Pub dinner"])
    }

    @Test func thePhotosAndTheNoteGoInOneForm() async throws {
        var asked: FoodCall?
        let d = await opened { call throws(AppError) in
            guard call.path.hasSuffix("/estimate-meal") else { return nil }
            asked = call
            return Data(pub.utf8)
        }
        let e = try await d.estimate(photos: [Data("one".utf8), Data("two".utf8)], note: "half left\nno “sauce”")
        let call = try #require(asked), text = String(decoding: try #require(call.body), as: UTF8.self)
        let boundary = try #require(call.contentType.components(separatedBy: "boundary=").last)
        #expect(e.items.count == 4 && e.imageUrl == "local:a.jpg" && call.timeout == 300 && call.method == "POST")
        #expect(text.components(separatedBy: "name=\"photo\"; filename=").count == 3 && text.contains("name=\"hint\"\r\n\r\nhalf left\nno “sauce”\r\n"))
        #expect(text.contains("\r\n\r\none\r\n--\(boundary)\r\n") && text.hasSuffix("\r\n\r\ntwo\r\n--\(boundary)--\r\n"))
    }

    @Test func theDraftIsKeptUntilItsCleared() throws {
        let draft = MealDraft(folder: folder)
        #expect(draft.isEmpty && draft.keptFrom == nil && !FileManager.default.fileExists(atPath: folder.path(percentEncoded: false)))
        for n in 1...5 { draft.add(Data("\(n)".utf8)) }
        draft.setNote(String(repeating: "x", count: 700))
        #expect(draft.photos.count == 4 && draft.note.count == 600 && draft.room == 0)
        draft.remove(draft.photos[1].id)

        let again = MealDraft(folder: folder)
        #expect(again.photos == draft.photos && again.photos.map { String(decoding: $0.jpeg, as: UTF8.self) } == ["1", "3", "4"])
        #expect(again.note == draft.note && again.keptFrom != nil)
        again.clear()
        #expect(MealDraft(folder: folder).isEmpty && !FileManager.default.fileExists(atPath: folder.path(percentEncoded: false)))
    }

    @Test func unpairingForgetsTheDraft() async {
        let d = await opened()
        d.mealDraft.setNote("a pint of squash")
        d.use(nil)
        #expect(d.mealDraft.isEmpty)
    }
}
