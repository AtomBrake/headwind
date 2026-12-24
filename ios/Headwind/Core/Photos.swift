import ImageIO
import SwiftUI
import UIKit

/// Photos for the server: iPhone pictures are HEIC, which the server can't read (services/photos.py PHOTO_EXTENSIONS), and full-size ones
/// waste mobile data, so each is redrawn as a JPEG no bigger than photos.FULL (1600 px) before it goes. Redrawing leaves the original's
/// metadata behind. An activity's photo (`keepingPlace`) keeps only where and when it was taken (the GPS position, DateTimeOriginal and its
/// offset), which the server reads to pin it on the activity's map (photos.place) before it strips the EXIF; nothing else goes, and nothing at
/// all from a picture that isn't for an activity.
enum PhotoPrep {
    static let maxSide: CGFloat = 1600

    static func jpeg(from data: Data, quality: CGFloat = 0.84, keepingPlace: Bool = false) -> Data? {
        UIImage(data: data).flatMap { jpeg(from: $0, quality: quality, metadata: keepingPlace ? place(in: data) : nil) }
    }

    /// `metadata`: image properties to write into the JPEG (place(in:), taken(_:)), or nil for none.
    static func jpeg(from image: UIImage, quality: CGFloat = 0.84, metadata: [CFString: Any]? = nil) -> Data? {
        let size = image.size
        let scale = min(1, maxSide / max(size.width, size.height, 1))
        let target = CGSize(width: (size.width * scale).rounded(), height: (size.height * scale).rounded())
        let format = UIGraphicsImageRendererFormat.default()
        format.scale = 1
        format.opaque = true
        let resized = UIGraphicsImageRenderer(size: target, format: format).image { _ in
            image.draw(in: CGRect(origin: .zero, size: target))     // draws upright, whatever the original's orientation
        }
        guard let metadata, !metadata.isEmpty, let cg = resized.cgImage else { return resized.jpegData(compressionQuality: quality) }
        let out = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(out, "public.jpeg" as CFString, 1, nil) else { return resized.jpegData(compressionQuality: quality) }
        var props = metadata
        props[kCGImageDestinationLossyCompressionQuality] = quality
        CGImageDestinationAddImage(dest, cg, props as CFDictionary)
        return CGImageDestinationFinalize(dest) ? out as Data : resized.jpegData(compressionQuality: quality)
    }

    /// Where and when a picture was taken, from its own metadata, and nothing else: the GPS position and DateTimeOriginal with its offset.
    /// nil when it has neither (a screenshot, or one shared without its location).
    static func place(in data: Data) -> [CFString: Any]? {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil),
              let props = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any] else { return nil }
        var out: [CFString: Any] = [:]
        if let gps = props[kCGImagePropertyGPSDictionary] as? [CFString: Any] {
            let keys = [kCGImagePropertyGPSLatitude, kCGImagePropertyGPSLatitudeRef, kCGImagePropertyGPSLongitude, kCGImagePropertyGPSLongitudeRef]
            let kept = gps.filter { keys.contains($0.key) }
            if kept.count == keys.count { out[kCGImagePropertyGPSDictionary] = kept }
        }
        if let exif = props[kCGImagePropertyExifDictionary] as? [CFString: Any], exif[kCGImagePropertyExifDateTimeOriginal] != nil {
            out[kCGImagePropertyExifDictionary] = exif.filter { [kCGImagePropertyExifDateTimeOriginal, kCGImagePropertyExifOffsetTimeOriginal].contains($0.key) }
        }
        return out.isEmpty ? nil : out
    }

    /// When a photo taken now with the camera was taken, as EXIF writes it (local clock time and its offset): the server places it on the
    /// activity's track by that.
    static func taken(_ date: Date = Date()) -> [CFString: Any] {
        let clock = DateFormatter()
        clock.locale = Locale(identifier: "en_US_POSIX")
        clock.dateFormat = "yyyy:MM:dd HH:mm:ss"
        let offset = DateFormatter()
        offset.locale = Locale(identifier: "en_US_POSIX")
        offset.dateFormat = "xxx"                       // +01:00
        return [kCGImagePropertyExifDictionary: [kCGImagePropertyExifDateTimeOriginal: clock.string(from: date),
                                                 kCGImagePropertyExifOffsetTimeOriginal: offset.string(from: date)]]
    }
}

/// A photo taken now with the camera (UIImagePickerController; the camera permission is NSCameraUsageDescription, shared with the QR scanner).
/// Calls `onImage` with the picture, or nothing when cancelled; either way the caller closes it.
struct CameraPicker: UIViewControllerRepresentable {
    var onImage: (UIImage?) -> Void

    static var isAvailable: Bool { UIImagePickerController.isSourceTypeAvailable(.camera) }

    func makeUIViewController(context: Context) -> UIImagePickerController {
        let picker = UIImagePickerController()
        picker.sourceType = .camera
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ picker: UIImagePickerController, context: Context) {}

    func makeCoordinator() -> Coordinator { Coordinator(onImage: onImage) }

    final class Coordinator: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate {
        let onImage: (UIImage?) -> Void
        init(onImage: @escaping (UIImage?) -> Void) { self.onImage = onImage }

        func imagePickerController(_ picker: UIImagePickerController, didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]) {
            onImage(info[.originalImage] as? UIImage)
        }

        func imagePickerControllerDidCancel(_ picker: UIImagePickerController) { onImage(nil) }
    }
}

/// An image the server serves only with the device token (GET /api/v1/photos/<name>), which AsyncImage can't send. Kept in memory for the
/// session so scrolling back doesn't fetch it again. Not a friend's photo (`friend`): their Headwind is asked each time the screen loads
/// (`photoLoads`), so one they've stopped sharing goes, and one that can't be had says "Not available now", as on the web.
struct AuthedImage: View {
    /// The server's path for it, e.g. "/api/v1/photos/act_1a2b.jpg".
    var path: String
    var query: [URLQueryItem] = []
    /// nil stretches it to the frame it's given (a Zwift world's map, which must cover its box exactly).
    var contentMode: ContentMode? = .fill
    /// Decode it no bigger than this on its longer side: a Zwift world's map is 8192 px across, about 200 MB once decoded whole.
    var maxPixels: Int?
    var friend = false
    /// Told whether it could be shown, each time it's fetched.
    var onLoad: (Bool) -> Void = { _ in }
    @Environment(Session.self) private var session
    @Environment(\.photoLoads) private var photoLoads
    @State private var image: UIImage?
    @State private var failed = false
    /// The `photoLoads` a friend's photo was last fetched for: scrolling back to it doesn't ask again.
    @State private var fetchedFor: Int?

    var body: some View {
        Group {
            if let image, let contentMode {
                Image(uiImage: image).resizable().aspectRatio(contentMode: contentMode)
            } else if let image {
                Image(uiImage: image).resizable()
            } else if failed, friend {
                Text("Not available now")
                    .font(.caption)
                    .multilineTextAlignment(.center)
                    .foregroundStyle(.secondary)
                    .padding(4)
            } else if failed {
                Image(systemName: "photo").foregroundStyle(.secondary)
            } else {
                ProgressView()
            }
        }
        .task(id: friend ? "\(key)#\(photoLoads)" : key) { if friend { await loadFriends() } else { await load() } }
    }

    private var key: String { ([path] + query.map { "\($0.name)=\($0.value ?? "")" }).joined(separator: "&") }

    private func load() async {
        if let cached = ImageCache.shared.object(forKey: key as NSString) {
            image = cached
            return
        }
        let relative = path.hasPrefix("/api/v1/") ? String(path.dropFirst("/api/v1/".count)) : path
        do throws(AppError) {
            let data = try await session.call { client async throws(AppError) in try await client.data(relative, query: query) }
            guard let loaded = maxPixels.map({ Self.downsampled(data, maxPixels: $0) }) ?? UIImage(data: data) else { failed = true; onLoad(false); return }
            ImageCache.shared.setObject(loaded, forKey: key as NSString)
            image = loaded
            onLoad(true)
        } catch {
            failed = true
            if !Task.isCancelled { onLoad(false) }              // scrolled away isn't a picture that can't be had
        }
    }

    private func loadFriends() async {
        guard fetchedFor != photoLoads else { return }
        let relative = path.hasPrefix("/api/v1/") ? String(path.dropFirst("/api/v1/".count)) : path
        let data = try? await session.call { client async throws(AppError) in try await client.data(relative) }
        guard !Task.isCancelled else { return }                 // scrolled away: it's asked for again on the way back
        fetchedFor = photoLoads
        image = data.flatMap { UIImage(data: $0) }
        failed = image == nil
        onLoad(!failed)
    }

    /// The image decoded straight to at most `maxPixels` on its longer side (ImageIO's thumbnail), never whole first.
    private static func downsampled(_ data: Data, maxPixels: Int) -> UIImage? {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
        let options: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceShouldCacheImmediately: true,
                                        kCGImageSourceCreateThumbnailWithTransform: true, kCGImageSourceThumbnailMaxPixelSize: maxPixels]
        return CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary).map { UIImage(cgImage: $0) }
    }
}

extension EnvironmentValues {
    /// How many times the activity on screen has been loaded: a pull to refresh asks for a friend's photos again.
    @Entry var photoLoads = 0
}

/// The pictures fetched this session, and the frames of its videos (VideoFrame), by their paths.
@MainActor
enum ImageCache {
    static let shared: NSCache<NSString, UIImage> = {
        let cache = NSCache<NSString, UIImage>()
        cache.countLimit = 120
        return cache
    }()
}
