import AVFoundation
import Foundation
import Testing
@testable import Headwind

/// An activity's videos among its photos (api 21), as routes/api_v1._photo_list writes them (tests/test_strava_videos.py).
struct VideoTests {
    private func photos(_ json: String) throws -> [ActivityDetail.Photo] {
        try JSONDecoder.headwind.decode(PhotoList.self, from: Data(json.utf8)).photos
    }

    @Test func aVideoComesWithNoThumbnail() throws {
        let these = try photos("""
        {"photos": [
          {"id": 1, "caption": null, "url": "/api/v1/photos/act_1.jpg", "thumb_url": "/api/v1/photos/act_1_t.jpg", "video": false, "lat": null, "lng": null},
          {"id": 2, "caption": "The drop", "url": "/api/v1/photos/act_2.mp4", "thumb_url": null, "video": true, "lat": 51.7, "lng": -3.4, "placed_by": "manual"}]}
        """)
        #expect(these.map(\.isVideo) == [false, true])
        #expect(these[0].thumbUrl == "/api/v1/photos/act_1_t.jpg" && these[1].thumbUrl == nil)
        #expect(these.map(\.spoken) == ["Photo", "Video: The drop"] && these[1].coordinate != nil)
        #expect(ActivityDetail.Photo.nouns(these) == "photos and videos")
        #expect(ActivityDetail.Photo.nouns([these[0]]) == "photos" && ActivityDetail.Photo.nouns([these[1]]) == "videos")
    }

    @Test func aVideosThumbnailIsAFrameOfIt() throws {
        let these = try photos(#"{"photos": [{"id": 2, "url": "/api/v1/photos/act_2.mp4", "thumb_url": "/api/v1/photos/act_2_t.jpg", "video": true}]}"#)
        #expect(these[0].isVideo && these[0].thumbUrl == "/api/v1/photos/act_2_t.jpg")
    }

    @Test func anOlderServersPhotosStillRead() throws {
        let these = try photos(#"{"photos": [{"id": 1, "url": "/api/v1/photos/a.jpg", "thumb_url": "/api/v1/photos/a_t.jpg"}]}"#)
        #expect(these[0].isVideo == false && these[0].thumbUrl == "/api/v1/photos/a_t.jpg")
    }

    @Test func everyPhotoCallAsksForTheVideos() throws {
        let client = APIClient(pairing: Pairing(server: URL(string: "https://bike.example.com")!, token: "hw_t"))
        let order = try client.jsonRequest("activities/5/photos/order", method: "POST", query: PhotoList.withVideos, json: ["ids": [2, 1]])
        #expect(order.url?.absoluteString == "https://bike.example.com/api/v1/activities/5/photos/order?videos=1")
        #expect(order.httpMethod == "POST" && order.httpBody != nil)
        let add = client.uploadRequest("activities/5/photos", query: PhotoList.withVideos, file: Data(), filename: "p.jpg", mimeType: "image/jpeg")
        #expect(add.url?.query() == "videos=1")
        #expect(client.videoAsset("/api/v1/photos/act_2.mp4").url.absoluteString == "https://bike.example.com/api/v1/photos/act_2.mp4")
    }
}
