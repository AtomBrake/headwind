import Foundation
import Testing
@testable import Headwind

/// Links anyone can open to a route or an activity's track (GET /api/v1/shares/<kind>/<id>, routes/api_v1.shares).
struct ShareLinkTests {
    private func info(_ json: String) throws -> ShareInfo {
        try JSONDecoder.headwind.decode(ShareInfo.self, from: Data(json.utf8))
    }

    @Test func whatTheServerSays() throws {
        let got = try info("""
        {"links": [{"id": 3, "name": "For Jo", "url": "https://h.example/share/hws_x", "created": "2026-12-20 08:00:00", "expires": "2026-12-27 08:00:00"},
                   {"id": 2, "name": "Shared route", "url": null, "created": "2026-12-19 08:00:00", "expires": null}],
         "name": "Ridge & back", "days": [1, 7, 30, 90], "cut": true, "hidden": false, "why": null, "settings_url": null,
         "zones_url": "/settings/sharing#privacy"}
        """)
        #expect(got.links.map(\.id) == [3, 2] && got.links[0].url?.absoluteString == "https://h.example/share/hws_x" && got.links[1].url == nil)
        #expect(got.name == "Ridge & back" && got.days == [1, 7, 30, 90] && got.cut == true && got.why == nil)
        #expect(got.zonesUrl == "/settings/sharing#privacy")
        #expect(got.links[1].terms.hasSuffix("works until you switch it off") && !got.links[0].terms.contains("switch it off"))
    }

    @Test func noOutsideAddress() throws {
        let got = try info(#"{"links": [], "why": "Headwind has no outside address.", "settings_url": "/settings/address#address"}"#)
        #expect(got.why == "Headwind has no outside address." && got.settingsUrl == "/settings/address#address")
    }

    @Test func whereEachIsAsked() {
        #expect(ShareTarget.route(4).path == "shares/route/4" && ShareTarget.activity("g12").path == "shares/activity/g12")
    }

    @Test func noExpiryIsLeftOutOfTheRequest() throws {
        let forever = try JSONSerialization.jsonObject(with: JSONEncoder().encode(NewSharedLink(name: "x", days: nil))) as? [String: Any]
        #expect(forever?.keys.sorted() == ["name"])
        let week = try JSONSerialization.jsonObject(with: JSONEncoder().encode(NewSharedLink(name: "x", days: 7))) as? [String: Any]
        #expect(week?["days"] as? Int == 7)
    }

    @Test func onlyWithAServerThatHasThem() throws {
        #expect(PingInfo(api: 20).hasShareLinks && !PingInfo(api: 19).hasShareLinks && !PingInfo().hasShareLinks)
        let older = try JSONDecoder.headwind.decode(ActivityDetail.self, from: Data(#"{"id": "a1", "own": true}"#.utf8))
        #expect(older.canShare == nil)
    }

    @Test(arguments: [("Ridge & back", "Ridge & back.gpx"), ("", "Shared route.gpx"), ("Out: A/B  \"loop\"\n", "Out A B loop.gpx"), ("../..", "Shared route.gpx")])
    func aSafeFileName(name: String, file: String) {
        #expect(ShareWords.filename(name) == file)
    }

    @Test func theExpiriesInWords() {
        #expect([nil, 1, 7, 30].map(ShareWords.lasts) == ["Until you switch it off", "For a day", "For a week", "For 30 days"])
    }
}
