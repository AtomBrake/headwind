import AVFoundation
import CoreTransferable
import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

/// Where and when a video was taken, for the server to put it on the map of its activity: the smaller copy the app makes doesn't say it.
struct VideoPlace: Codable, Equatable, Sendable {
    var lat: Double?
    var lng: Double?
    /// ISO 8601, with its offset.
    var taken: String?

    /// `taken` in milliseconds since 1970: the library says it in UTC and a video's file in the clock where it was, "+0100" or "+01:00".
    var takenMs: Int? {
        guard let text = taken?.replacing(/([+-]\d\d)(\d\d)$/, with: { "\($0.1):\($0.2)" }) else { return nil }
        let date = (try? Date(text, strategy: Date.ISO8601FormatStyle(includingFractionalSeconds: true))) ?? (try? Date(text, strategy: .iso8601))
        return date.map { Int(($0.timeIntervalSince1970 * 1000).rounded()) }
    }

    var fields: [String: String] {
        var out: [String: String] = [:]
        if let lat, let lng {
            out["lat"] = String(lat)
            out["lng"] = String(lng)
        }
        out["taken"] = taken
        return out
    }

    /// What the photo library says of a video wins over its file, which says less of an edited one.
    func filled(from file: VideoPlace) -> VideoPlace {
        VideoPlace(lat: lat ?? file.lat, lng: lat == nil ? file.lng : lng, taken: taken ?? file.taken)
    }

    /// The position in "+51.5200-000.1003+012.300/" (ISO 6709), as phones write it.
    static func position(_ text: String) -> (lat: Double, lng: Double)? {
        guard let m = text.firstMatch(of: /^([+-]\d{1,3}(?:\.\d+)?)([+-]\d{1,3}(?:\.\d+)?)/), let lat = Double(m.1), let lng = Double(m.2) else { return nil }
        return (lat, lng)
    }
}

/// Videos for the server, which has no encoder (services/photos.save_video): a large one, or one that not every browser plays (HEVC, which
/// iPhones record), is made into a smaller H.264 copy before it goes up. The same limits as the Android app's VideoPlan.
enum VideoPrep {
    /// Below the 100 MB that Cloudflare lets through. The server takes 200 MB.
    static let targetBytes: Int64 = 90 * 1024 * 1024
    static let serverBytes: Int64 = 200 * 1024 * 1024
    static let maxMinutes = 10

    static let tooLong = AppError.validationError(message: "That video is too long. The maximum is \(maxMinutes) minutes.")
    static let unreadable = AppError.validationError(message: "The app could not read that video.")

    /// The export presets to try for a video, the best first, none larger than it is; empty for one that can go as it is. `plays`: H.264.
    static func presets(shortSide: Double, longSide: Double, seconds: Double, bytes: Int64, plays: Bool) throws(AppError) -> [String] {
        if plays && shortSide <= 1080 && longSide <= 1920 && bytes <= targetBytes { return [] }
        guard seconds <= Double(maxMinutes * 60) else { throw tooLong }
        let sized: [(Double, String)] = [(1080, AVAssetExportPreset1920x1080), (720, AVAssetExportPreset1280x720), (540, AVAssetExportPreset960x540),
                                         (480, AVAssetExportPreset640x480)]
        return sized.filter { $0.0 <= shortSide }.map(\.1) + [AVAssetExportPresetMediumQuality]
    }

    /// Makes `original` into `target`, small enough to send, and says where and when it was taken. Throws an AppError for a video that can't
    /// be sent, and any other error when iOS stopped the work (the app went to the background): that one can be tried again.
    static func prepare(_ original: URL, to target: URL) async throws -> VideoPlace {
        let asset = AVURLAsset(url: original)
        guard let track = try? await asset.loadTracks(withMediaType: .video).first,
              let (size, formats) = try? await track.load(.naturalSize, .formatDescriptions),
              let duration = try? await asset.load(.duration) else { throw unreadable }
        let bytes = Int64((try? original.resourceValues(forKeys: [.fileSizeKey]))?.fileSize ?? 0)
        let taken = await place(of: asset)
        let sides = [abs(size.width), abs(size.height)].sorted()
        let plays = formats.allSatisfy { $0.mediaSubType == .h264 }
        for preset in try presets(shortSide: sides[0], longSide: sides[1], seconds: duration.seconds, bytes: bytes, plays: plays) {
            if try await export(asset, preset: preset, to: target) { return taken }
        }
        // As it is: it needed nothing, or this phone can't make it smaller
        guard bytes <= serverBytes else { throw unreadable }
        try? FileManager.default.removeItem(at: target)
        do {
            try FileManager.default.copyItem(at: original, to: target)
        } catch {
            throw AppError.storage(underlying: error)
        }
        return taken
    }

    /// False when the result is too large, or this preset doesn't work for the video.
    private static func export(_ asset: AVURLAsset, preset: String, to target: URL) async throws -> Bool {
        guard let export = AVAssetExportSession(asset: asset, presetName: preset) else { return false }
        if let size = try? await export.estimatedOutputFileLengthInBytes, size > targetBytes { return false }
        try? FileManager.default.removeItem(at: target)
        export.outputURL = target
        export.outputFileType = .mp4
        export.shouldOptimizeForNetworkUse = true
        export.metadataItemFilter = .forSharing()                   // without its location, which goes beside it
        await export.export()
        switch export.status {
        case .completed:
            return Int64((try? target.resourceValues(forKeys: [.fileSizeKey]))?.fileSize ?? .max) <= targetBytes
        case .cancelled:
            throw CancellationError()
        default:
            if let error = export.error {
                AppLog.upload.error("Making a video smaller: \(why: error)")
                if (error as? AVError)?.code == .operationInterrupted { throw error }
            }
            return false
        }
    }

    private static func place(of asset: AVURLAsset) async -> VideoPlace {
        var out = VideoPlace()
        let items = (try? await asset.load(.metadata)) ?? []
        for id in [AVMetadataIdentifier.quickTimeMetadataLocationISO6709, .quickTimeUserDataLocationISO6709] where out.lat == nil {
            if let item = AVMetadataItem.metadataItems(from: items, filteredByIdentifier: id).first, let text = try? await item.load(.stringValue),
               let at = VideoPlace.position(text) {
                out.lat = at.lat
                out.lng = at.lng
            }
        }
        if let item = AVMetadataItem.metadataItems(from: items, filteredByIdentifier: .quickTimeMetadataCreationDate).first,
           let text = try? await item.load(.stringValue) {
            out.taken = text                                        // the clock where it was, with its offset
        } else if let item = try? await asset.load(.creationDate), let date = try? await item.load(.dateValue),
                  date > Date(timeIntervalSince1970: 946_684_800) { // a camera with no clock says 1904 or 1970
            out.taken = date.formatted(.iso8601)
        }
        return out
    }

    /// A frame half a second in, for a tile.
    static func frame(of file: URL, side: CGFloat = 480) async -> UIImage? {
        let generator = AVAssetImageGenerator(asset: AVURLAsset(url: file))
        generator.appliesPreferredTrackTransform = true
        generator.maximumSize = CGSize(width: side, height: side)
        return (try? await generator.image(at: CMTime(seconds: 0.5, preferredTimescale: 600)).image).map { UIImage(cgImage: $0) }
    }
}

/// A video picked from the library, copied to a file of the app's own: the picker's goes when this returns.
struct PickedVideo: Transferable {
    var file: URL

    static var transferRepresentation: some TransferRepresentation {
        FileRepresentation(importedContentType: .movie) { received in
            let copy = FileManager.default.temporaryDirectory.appending(path: "\(UUID().uuidString).mov")
            try FileManager.default.copyItem(at: received.file, to: copy)
            return PickedVideo(file: copy)
        }
    }
}

extension PhotosPickerItem {
    /// A video, and not a picture: a Live Photo is a picture.
    var isVideo: Bool { supportedContentTypes.contains { $0.conforms(to: .movie) } && !supportedContentTypes.contains { $0.conforms(to: .image) } }
}
