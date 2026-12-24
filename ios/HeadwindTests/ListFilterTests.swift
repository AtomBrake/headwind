import Foundation
import Testing
@testable import Headwind

/// The Activities list's Gear and Done with menus: what GET /api/v1/activities' first page offers, as routes/api_v1._list_filters writes it.
struct ListFilterTests {
    private func page(_ rest: String) throws -> ActivityPage {
        try JSONDecoder.headwind.decode(ActivityPage.self, from: Data(#"{"total": 0, "offset": 0, "items": []\#(rest)}"#.utf8))
    }

    @Test func theFirstPageHasTheChoices() throws {
        let p = try page("""
        , "gear_choices": [{"group": "", "choices": [{"value": "none", "label": "No gear (every sport)"}]},
                           {"group": "Bikes", "choices": [{"value": "bike-none", "label": "Rides with no bike"}, {"value": "bike-3", "label": "Old one (retired)"}]}],
          "with_choices": [{"value": "any", "label": "Anyone"}, {"value": "none", "label": "No one"}, {"value": "2", "label": "Sam"}]
        """)
        #expect(p.gearChoices?.map(\.group) == ["", "Bikes"])
        #expect(p.gearChoices?.last?.choices.map(\.value) == ["bike-none", "bike-3"])
        #expect(p.gearChoices?.last?.choices.last?.label == "Old one (retired)")
        #expect(p.withChoices?.map(\.value) == ["any", "none", "2"])
    }

    @Test func anOlderServerSendsNeither() throws {
        let p = try page("")
        #expect(p.gearChoices == nil && p.withChoices == nil)
    }

    @Test func aChoiceNoLongerOfferedIsNoFilter() {
        let offered = [ListChoice(value: "any", label: "Anyone"), ListChoice(value: "2", label: "Sam")]
        #expect(offered.keeping("2") == "2" && offered.keeping("3") == "" && offered.keeping("") == "")
        #expect([ListChoice]().keeping("any") == "")
    }
}
