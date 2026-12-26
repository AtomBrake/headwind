import Foundation
import Testing
@testable import Headwind

/// The photos on the phone from the time of an activity (api 34, tests/test_photo_places.py). The Android app's PhotoSuggestionsTest has the same cases.
@MainActor
struct PhotoSuggestionTests {
    private let start = 1_790_838_000_000           // 2026-10-01T07:00:00Z

    @Test func theDetailHasTheSpanAndWhenEachPhotoWasTaken() throws {
        let detail = try JSONDecoder.headwind.decode(ActivityDetail.self, from: Data("""
        {"id": "5", "photo_span": {"from_ms": 1790837700000, "to_ms": 1790841900000},
         "photos": [{"id": 1, "url": "/a.jpg", "thumb_url": "/a_t.jpg", "taken_ms": 1790838000123}, {"id": 2, "url": "/b.jpg", "thumb_url": "/b_t.jpg", "taken_ms": null}]}
        """.utf8))
        #expect(detail.photoSpan == .init(fromMs: start - 300_000, toMs: start + 3_900_000))
        #expect(detail.photos?.map(\.takenMs) == [start + 123, nil])
        let older = try JSONDecoder.headwind.decode(ActivityDetail.self, from: Data(#"{"id": "5"}"#.utf8))
        #expect(older.photoSpan == nil)
    }

    @Test func onesThatTheActivityHasAreNotOffered() {
        let found = [0, 123, 456, 5000].map { SuggestedPhoto(id: "\($0)", takenMs: start + $0) }
        #expect(PhotoSuggestions.missing(found, have: []) == found)
        #expect(PhotoSuggestions.missing(found, have: [start + 123]).map(\.id) == ["0", "456", "5000"], "another one in the same second stays")
        #expect(PhotoSuggestions.missing(found, have: [start]).map(\.id) == ["5000"], "one from the web has its time to the second")
    }

    @Test func itsTimeGoesUpToTheMillisecond() {
        #expect(SuggestedPhoto(id: "a", takenMs: start + 7, lat: 51.5, lng: -0.1).place.fields == ["lat": "51.5", "lng": "-0.1", "taken": "2026-10-01T07:00:00.007Z"])
        #expect(SuggestedPhoto(id: "a", takenMs: start).place.fields == ["taken": "2026-10-01T07:00:00.000Z"])
    }

    @Test func aVideoOnItsWayFromThePickerIsNotOffered() {
        for (taken, ms) in [("2026-10-01T08:30:00+0100", 1_800_000), ("2026-10-01T08:30:00+01:00", 1_800_000), ("2026-10-01T07:30:00Z", 1_800_000), ("2026-10-01T07:30:00.007Z", 1_800_007)] {
            #expect(VideoPlace(taken: taken).takenMs == start + ms, "\(taken)")
        }
        #expect(VideoPlace(taken: "yesterday").takenMs == nil && VideoPlace().takenMs == nil)
        let video = SuggestedPhoto(id: "v", takenMs: start + 1_800_400, isVideo: true)
        #expect(PhotoSuggestions.missing([video], have: [VideoPlace(taken: "2026-10-01T08:30:00+0100").takenMs!]).isEmpty, "its file says it to the second, in local time")
    }

    @Test func whatTheLibrarySaysOfAVideoWinsOverItsFile() {
        let file = VideoPlace(lat: 51.7, lng: -3.4, taken: "2026-10-01T08:30:00+0100")
        #expect(VideoPlace().filled(from: file) == file)
        #expect(VideoPlace(taken: "t").filled(from: file) == VideoPlace(lat: 51.7, lng: -3.4, taken: "t"))
        #expect(VideoPlace(lat: 1, lng: 2, taken: "t").filled(from: file) == VideoPlace(lat: 1, lng: 2, taken: "t"))
    }

    @Test func itIsOffUntilTurnedOnAndADismissedActivityStaysDismissed() async {
        let defaults = UserDefaults(suiteName: "suggestions-\(UUID().uuidString)")!
        let first = PhotoSuggestions(defaults: defaults, access: .all)
        #expect(!first.offers(for: "activities/5"))
        await first.turn(true)
        #expect(first.offers(for: "activities/5"))
        first.dismiss("activities/5")
        let again = PhotoSuggestions(defaults: defaults, access: .some)          // the app started again
        #expect(!again.offers(for: "activities/5") && again.offers(for: "activities/6"))
        #expect(!PhotoSuggestions(defaults: defaults, access: PhotoSuggestions.Access.none).offers(for: "activities/6"), "access was taken away")
        await again.turn(false)
        #expect(!again.offers(for: "activities/6"))
        await again.turn(true)
        #expect(again.offers(for: "activities/5"), "off and on shows the dismissed ones again")
    }

    @Test func theyAreCountedInWords() {
        let photo = SuggestedPhoto(id: "a", takenMs: 0), video = SuggestedPhoto(id: "b", takenMs: 0, isVideo: true)
        #expect(SuggestedPhotosView.count([photo]) == "1 photo")
        #expect(SuggestedPhotosView.count([video, video]) == "2 videos")
        #expect(SuggestedPhotosView.count([photo, photo, video]) == "2 photos and 1 video")
    }
}
