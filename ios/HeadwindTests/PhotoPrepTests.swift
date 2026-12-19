import Foundation
import ImageIO
import Testing
import UIKit
@testable import Headwind

/// What a photo keeps when PhotoPrep redraws it as a JPEG: an activity's keeps only where and when it was taken, for the server to pin it on
/// the activity's map (services/photos.place); any other picture keeps nothing.
struct PhotoPrepTests {
    /// A JPEG as a phone takes one: a GPS position, the time with its offset, and the camera's make.
    private func original() throws -> Data {
        let image = UIGraphicsImageRenderer(size: CGSize(width: 40, height: 30)).image { ctx in
            UIColor.green.setFill()
            ctx.fill(CGRect(x: 0, y: 0, width: 40, height: 30))
        }
        let out = NSMutableData()
        let dest = try #require(CGImageDestinationCreateWithData(out, "public.jpeg" as CFString, 1, nil))
        let props: [CFString: Any] = [
            kCGImagePropertyGPSDictionary: [kCGImagePropertyGPSLatitude: 51.52, kCGImagePropertyGPSLatitudeRef: "N",
                                            kCGImagePropertyGPSLongitude: 0.1, kCGImagePropertyGPSLongitudeRef: "W",
                                            kCGImagePropertyGPSAltitude: 30.0],
            kCGImagePropertyExifDictionary: [kCGImagePropertyExifDateTimeOriginal: "2026:10:01 08:30:00",
                                             kCGImagePropertyExifOffsetTimeOriginal: "+01:00", kCGImagePropertyExifLensModel: "Back camera"],
            kCGImagePropertyTIFFDictionary: [kCGImagePropertyTIFFMake: "Apple", kCGImagePropertyTIFFModel: "iPhone"],
        ]
        CGImageDestinationAddImage(dest, try #require(image.cgImage), props as CFDictionary)
        #expect(CGImageDestinationFinalize(dest))
        return out as Data
    }

    private func properties(_ data: Data) throws -> [CFString: Any] {
        let source = try #require(CGImageSourceCreateWithData(data as CFData, nil))
        return try #require(CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any])
    }

    @Test func anActivityPhotoKeepsOnlyWhereAndWhenItWasTaken() throws {
        let jpeg = try #require(PhotoPrep.jpeg(from: try original(), keepingPlace: true))
        let props = try properties(jpeg)
        let gps = try #require(props[kCGImagePropertyGPSDictionary] as? [CFString: Any])
        #expect((gps[kCGImagePropertyGPSLatitude] as? Double).map { abs($0 - 51.52) < 1e-6 } == true)
        #expect(gps[kCGImagePropertyGPSLongitudeRef] as? String == "W")
        #expect(gps[kCGImagePropertyGPSAltitude] == nil)
        let exif = try #require(props[kCGImagePropertyExifDictionary] as? [CFString: Any])
        #expect(exif[kCGImagePropertyExifDateTimeOriginal] as? String == "2026:10:01 08:30:00")
        #expect(exif[kCGImagePropertyExifOffsetTimeOriginal] as? String == "+01:00")
        #expect(exif[kCGImagePropertyExifLensModel] == nil)
        #expect((props[kCGImagePropertyTIFFDictionary] as? [CFString: Any])?[kCGImagePropertyTIFFMake] == nil)
    }

    @Test func anyOtherPictureKeepsNothing() throws {
        let jpeg = try #require(PhotoPrep.jpeg(from: try original()))
        let props = try properties(jpeg)
        #expect(props[kCGImagePropertyGPSDictionary] == nil)
        #expect((props[kCGImagePropertyExifDictionary] as? [CFString: Any])?[kCGImagePropertyExifDateTimeOriginal] == nil)
    }

    @Test func aCameraPhotoSaysWhenItWasTaken() throws {
        let image = UIGraphicsImageRenderer(size: CGSize(width: 20, height: 20)).image { _ in }
        let at = Date(timeIntervalSince1970: 1_759_303_800)     // 2026-10-01 07:30 UTC
        let jpeg = try #require(PhotoPrep.jpeg(from: image, metadata: PhotoPrep.taken(at)))
        let exif = try #require(try properties(jpeg)[kCGImagePropertyExifDictionary] as? [CFString: Any])
        let clock = DateFormatter()
        clock.locale = Locale(identifier: "en_US_POSIX")
        clock.dateFormat = "yyyy:MM:dd HH:mm:ss"
        #expect(exif[kCGImagePropertyExifDateTimeOriginal] as? String == clock.string(from: at))
        #expect((exif[kCGImagePropertyExifOffsetTimeOriginal] as? String)?.count == 6)
        #expect(try properties(jpeg)[kCGImagePropertyGPSDictionary] == nil)
    }
}
