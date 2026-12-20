import Foundation
import Testing
@testable import Headwind

/// Who an activity was done with (api 10): GET /api/v1/activities/<id>'s `with` and each list item's, as routes/api_v1._with and
/// activity_list write them from services/together.py.
struct WithTests {
    @Test func theDetailSaysWhoAndHowMuch() throws {
        let json = """
        {"id": "mine", "own": true, "with": [
          {"activity_id": "f1_r1", "rider_id": 2, "rider": "Sam", "own": false, "shared_s": 1815, "shared_m": 10083,
           "text": "Together for 30 min of 2 h 00"},
          {"activity_id": "f2_r9", "rider_id": 3, "rider": "Carol", "own": false, "shared_s": 7200, "shared_m": 40210, "text": null}]}
        """
        let d = try JSONDecoder.headwind.decode(ActivityDetail.self, from: Data(json.utf8))
        let people = try #require(d.with)
        #expect(people.map(\.id) == ["f1_r1", "f2_r9"])
        #expect(people[0].rider == "Sam" && people[0].own == false && people[0].sharedS == 1815)
        #expect(people[0].text == "Together for 30 min of 2 h 00" && people[1].text == nil)
    }

    @Test func anOlderServerSendsNone() throws {
        let d = try JSONDecoder.headwind.decode(ActivityDetail.self, from: Data(#"{"id": "a"}"#.utf8))
        #expect(d.with == nil)
        let item = try JSONDecoder.headwind.decode(ActivityItem.self, from: Data(#"{"id": "a", "date": "2026-06-06T10:00:00"}"#.utf8))
        #expect(item.with == nil)
    }

    @Test func aListItemNamesThem() throws {
        let json = #"{"id": "a", "date": "2026-06-06T10:00:00", "with": ["Sam", "Carol"]}"#
        let item = try JSONDecoder.headwind.decode(ActivityItem.self, from: Data(json.utf8))
        #expect(item.with == ["Sam", "Carol"])
    }
}
