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

    @Test func theirTrackAndColourCome() throws {
        let json = """
        {"id": "sams", "own": false, "track_colour": "blue", "with": [
          {"activity_id": "mine", "rider_id": 1, "rider": "Tom", "own": true, "shared_s": 1800, "colour": "accent",
           "track": [[53.3, -1.7], [53.31, -1.71]]}]}
        """
        let d = try JSONDecoder.headwind.decode(ActivityDetail.self, from: Data(json.utf8))
        #expect(d.trackColour == "blue")
        #expect(d.with?.first?.colour == "accent" && d.with?.first?.track?.count == 2)
        #expect(PersonColour.color("blue") == .blue && PersonColour.color("accent") == .accentColor && PersonColour.color(nil) == .accentColor)
    }

    /// GET /api/v1/activities/<id>/together/<other> (api 11), as routes/api_v1.activity_together writes it.
    @Test func sideBySideReadsAndSaysWhenTheyWereApart() throws {
        let json = """
        {"stretches": [{"from_s": 600, "to_s": 1800, "secs": 1200}, {"from_s": 2400, "to_s": 3000, "secs": 600}], "clock_s": 36000,
         "grid": [540, 1000, 2000, 3060], "style": "speed", "people": [
          {"activity_id": "mine", "activity_name": "Morning Ride", "sport": "Ride", "rider_id": 1, "rider": "Tom", "own": true,
           "colour": "accent", "track": [[53.3, -1.7]], "track_s": [600], "speed": [5.1, null, 6.2, 6.0], "hr": [120, 130, null, 140],
           "dist_m": 9000, "secs": 1800, "avg_mps": 5.0, "avg_hr": 131, "max_hr": 160},
          {"activity_id": "sams", "activity_name": null, "sport": "Ride", "rider_id": 2, "rider": "Sam", "own": false,
           "colour": "blue", "track": [[53.3, -1.7]], "track_s": [620], "speed": [5.0, 5.5, 6.1, 6.0], "hr": null,
           "dist_m": 9100, "secs": 1800, "avg_mps": 5.05, "avg_hr": null, "max_hr": null}]}
        """
        let t = try JSONDecoder.headwind.decode(Together.self, from: Data(json.utf8))
        #expect(t.people.map(\.rider) == ["Tom", "Sam"] && t.people[1].hr == nil && t.people[0].speed[1] == nil)
        #expect(t.sharedS == 1800)
        #expect(t.apart.map { [$0.0, $0.1] } == [[540, 600], [1800, 2400], [3000, 3060]])
        #expect(t.together(700) && !t.together(2000))
        #expect(t.clock(600) == "10:10" && t.clock(86400 - 36000 + 60) == "00:01")
        #expect(TogetherView.duration(1800) == "30 min" && TogetherView.duration(4200) == "1 h 10")
    }

    /// The Same route card names the friend on a friend's activity.
    @MainActor @Test func theSameRouteCardSaysWhoseTimesTheyAre() throws {
        func route(_ before: Int, listed: Int) throws -> SameRoute {
            let recent = (0..<listed).map { #"{"id": "\#($0)", "date": "2026-10-01", "moving_s": 1500}"# }.joined(separator: ",")
            let json = """
            {"total": 6, "rank": 1, "first": "2026-10-01", "wins": 0, "recent_count": \(before), "series": [],
             "best": {"id": "a", "date": "2026-10-01", "moving_s": 1500}, "recent": [\(recent)]}
            """
            return try JSONDecoder.headwind.decode(SameRoute.self, from: Data(json.utf8))
        }
        #expect(SameRouteCard.lastTimes(5, of: nil) == "your last 5" && SameRouteCard.lastTimes(5, of: "Sam") == "Sam's last 5")
        #expect(SameRouteCard.listTitle(try route(5, listed: 5), of: nil) == "Your last 5 here, newest first")
        #expect(SameRouteCard.listTitle(try route(1, listed: 1), of: nil) == "Your last time here")
        #expect(SameRouteCard.listTitle(try route(1, listed: 1), of: "Sam") == "Sam's last time here")
        #expect(SameRouteCard.listTitle(try route(0, listed: 5), of: "Sam") == "Since then, newest first")
    }
}
