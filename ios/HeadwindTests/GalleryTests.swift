import Foundation
import Testing
@testable import Headwind

/// The gallery (api 31), as routes/api_v1.gallery_list writes it (tests/test_phone_gallery.py).
struct GalleryTests {
    private func page(_ json: String) throws -> GalleryPage { try JSONDecoder.headwind.decode(GalleryPage.self, from: Data(json.utf8)) }

    @Test func theFirstPageAndItsMonths() throws {
        let page = try page("""
        {"items": [
          {"photo": {"id": 3, "caption": "At the top", "url": "/api/v1/photos/act_3.jpg", "video": false, "thumb_url": "/api/v1/photos/act_3_t.jpg"},
           "activity": {"id": "ride", "name": "Hill loop", "sport": "GravelRide", "label": "Gravel ride", "group": "ride", "date": "2026-10-20T08:00:00"}},
          {"photo": {"id": 2, "caption": null, "url": "/api/v1/photos/act_2.mp4", "video": true, "thumb_url": null},
           "activity": {"id": "ride", "name": "Hill loop", "sport": "GravelRide", "label": "Gravel ride", "group": "ride", "date": "2026-10-20T08:00:00"}},
          {"photo": {"id": 1, "caption": null, "url": "/api/v1/photos/act_1.jpg", "video": false, "thumb_url": "/api/v1/photos/act_1_t.jpg"},
           "activity": {"id": "run", "name": null, "sport": "TrailRun", "label": "Trail run", "group": "foot", "date": ""}}],
         "after": "2025-05-01T09:00:00|run|0|1", "photos": 1204, "videos": 1, "sport": "", "year": "2026", "show": "",
         "sport_choices": [{"group": "", "choices": [{"value": "run", "label": "Runs"}]},
                           {"group": "Rides", "choices": [{"value": "ride", "label": "All rides"}, {"value": "Ride", "label": "Ride"}]}],
         "years": ["2026", "2025"], "show_choices": [{"value": "photos", "label": "Photos only"}]}
        """)
        #expect(page.items.map(\.photo.isVideo) == [false, true, false])
        #expect(page.items.map(\.spoken) == ["At the top", "Video from Hill loop", "Photo from Trail run"])
        let months = GalleryPage.months(page.items)
        #expect(months.map(\.id) == ["2026-10", ""] && months.map(\.items.count) == [2, 1])
        #expect(page.year == "2026" && page.sportChoices?[1].choices[0].value == "ride" && page.showChoices?.count == 1)
    }

    @Test func aLaterPageHasNoCountsOrChoices() throws {
        let page = try page(#"{"items": [], "after": null}"#)
        #expect(page.after == nil && page.photos == nil && page.sportChoices == nil)
    }

    @Test func countsAndMonthsInWords() {
        #expect(GalleryPage.counted(photos: 1204, videos: 1) == "\(1204.formatted()) photos and 1 video")
        #expect(GalleryPage.counted(photos: 1, videos: 0) == "1 photo")
        #expect(GalleryPage.counted(photos: 0, videos: 2) == "2 videos")
        #expect(GalleryPage.counted(photos: 0, videos: 0) == "0 photos")
        #expect(ActivityDates.month("2026-10").contains("2026") && ActivityDates.month("") == "No date")
    }

    @Test func itNeedsApi31() throws {
        func ping(_ json: String) throws -> PingInfo { try JSONDecoder.headwind.decode(PingInfo.self, from: Data(json.utf8)) }
        #expect(try ping(#"{"api": 31}"#).hasGallery)
        #expect(try !ping(#"{"api": 30}"#).hasGallery)
        #expect(try !ping(#"{"api": 31, "features_off": ["gallery"]}"#).hasGallery)
    }
}
