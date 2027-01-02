import Foundation
import Testing
@testable import Headwind

/// The same point on all the charts of an activity and on its map (api 42), as ChartPlaceTest of the Android app.
struct ChartPlaceTests {
    private func decode(_ json: String) throws -> ActivityDetail {
        try JSONDecoder.headwind.decode(ActivityDetail.self, from: Data(json.utf8))
    }

    @Test func theNearestValue() {
        let values = [0.0, 10, 20, 40]
        #expect([-5.0, 5, 6, 20, 31, 90].map { ChartPlace.nearest(values, to: $0) } == [0, 0, 1, 2, 3, 3])
        #expect(ChartPlace.nearest([], to: 1) == nil)
    }

    @Test func aPointIsTheSameMomentOnEachChartAndOnTheMap() throws {
        // Three readings at 50 m, while the athlete stood still: only the place tells them from each other
        let d = try decode("""
        {"id": "a", "track": [[51.0, -3.0], [51.1, -3.0], [51.2, -3.0]], "track_i": [0, 20, 40], "series": {
          "elevation": [{"d": 0, "v": 5, "i": 0}, {"d": 50, "v": 6, "i": 10}, {"d": 50, "v": 7, "i": 20}, {"d": 50, "v": 8, "i": 30}, {"d": 90, "v": 9, "i": 40}],
          "heartrate": [{"d": 0, "v": 100, "i": 0}, {"d": 50, "v": 130, "i": 21}, {"d": 90, "v": 150, "i": 40}]}}
        """)
        let elevation = try #require(d.series?.elevation), heartrate = try #require(d.series?.heartrate)
        let at = elevation[2].place
        #expect(at == 20)
        #expect(ChartPlace.on(heartrate, at)?.v == 130)
        #expect(d.spot(at) == [51.1, -3.0])
        #expect(ChartPlace.hasDistance(elevation))
    }

    @Test func noPointPastTheEndsOrInAGap() {
        let points = (Array(0...50) + Array(150...200)).map { ActivityDetail.Point(d: Double($0) * 3, v: 1, i: Double($0)) }
        #expect(ChartPlace.on(points, 51)?.place == 50)
        #expect(ChartPlace.on(points, 100) == nil)
        #expect(ChartPlace.on(points, 260) == nil)
        #expect(ChartPlace.on([], 1) == nil)
    }

    @Test func anOlderServerHasTheDistanceAndNoPlaceOnTheMap() throws {
        let d = try decode(#"{"id": "a", "track": [[51.0, -3.0], [51.1, -3.0]], "series": {"elevation": [{"d": 0, "v": 5}, {"d": 50, "v": 6}]}}"#)
        let elevation = try #require(d.series?.elevation)
        #expect(elevation[1].place == 50)
        #expect(d.spot(50) == nil)
        #expect(ChartPlace.hasDistance(elevation))
        #expect(!ChartPlace.hasDistance([.init(d: 0, v: 90, i: 0), .init(d: 4, v: 95, i: 4)]))
    }

    @Test func whereEachWasInTheComparison() throws {
        let json = """
        {"stretches": [], "clock_s": 0, "grid": [], "people": [
          {"activity_id": "sams", "track": [[51.0, -3.0], [51.1, -3.0]], "track_s": [600, 660], "speed": []},
          {"activity_id": "none", "track": [], "track_s": [], "speed": []}]}
        """
        let t = try JSONDecoder.headwind.decode(Together.self, from: Data(json.utf8))
        #expect(t.spot(t.people[0], at: 640) == [51.1, -3.0])
        #expect(t.spot(t.people[0], at: 545) == [51.0, -3.0])
        #expect(t.spot(t.people[0], at: 500) == nil)                 // more than a minute before the start
        #expect(t.spot(t.people[1], at: 600) == nil)
    }
}
