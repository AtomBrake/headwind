import CoreLocation
import Photos
import SwiftUI

/// A photo or a video in the phone's library that was taken during an activity.
struct SuggestedPhoto: Identifiable, Equatable, Sendable {
    /// Its PHAsset.localIdentifier.
    var id: String
    /// Milliseconds since 1970, as the server has it (ActivityDetail.Photo.takenMs).
    var takenMs: Int
    var isVideo = false
    var lat: Double?
    var lng: Double?

    /// Goes up with it: the server puts it on the map by this, and the app knows it by its time later.
    var place: VideoPlace { VideoPlace(lat: lat, lng: lng, taken: Self.iso(takenMs)) }

    static func iso(_ ms: Int) -> String {
        let (second, part) = ms.quotientAndRemainder(dividingBy: 1000)
        return Date(timeIntervalSince1970: TimeInterval(second)).formatted(.iso8601).replacing("Z", with: String(format: ".%03dZ", part))
    }
}

/// Offers the photos and videos that were taken during an activity, on its page (api 34). Off until the athlete turns it on in Settings, as it
/// needs access to the library, which the photo picker doesn't. Nothing leaves the phone before the athlete adds it. The Android app's
/// PhotoSuggestions.
@MainActor
@Observable
final class PhotoSuggestions {
    enum Access: Equatable { case all, some, none }

    private(set) var isOn: Bool
    private(set) var access: Access
    /// The activities whose suggestions the athlete dismissed, the newest last.
    private var dismissed: [String]
    @ObservationIgnored private let defaults: UserDefaults
    private nonisolated static let onKey = "suggestPhotos", dismissedKey = "suggestPhotosDismissed"

    init(defaults: UserDefaults = .standard, access: Access? = nil) {
        self.defaults = defaults
        isOn = defaults.bool(forKey: Self.onKey)
        dismissed = defaults.stringArray(forKey: Self.dismissedKey) ?? []
        self.access = access ?? Self.currentAccess()
    }

    /// Turned on, and the phone still lets the app see at least some photos.
    var active: Bool { isOn && access != .none }

    /// Asks for access at the first time. Off again when the athlete refuses it.
    func turn(_ on: Bool) async {
        if on, access == .none {
            _ = await PHPhotoLibrary.requestAuthorization(for: .readWrite)
            refreshAccess()
        }
        isOn = on && access != .none
        defaults.set(isOn, forKey: Self.onKey)
        if on {                                         // those dismissed before come back
            dismissed = []
            defaults.removeObject(forKey: Self.dismissedKey)
        }
    }

    /// The athlete can change it in the iPhone's Settings.
    func refreshAccess() { access = Self.currentAccess() }

    private static func currentAccess() -> Access {
        switch PHPhotoLibrary.authorizationStatus(for: .readWrite) {
        case .authorized: .all
        case .limited: .some
        default: .none
        }
    }

    func offers(for activity: String) -> Bool { active && !dismissed.contains(activity) }

    func dismiss(_ activity: String) {
        dismissed = Array((dismissed.filter { $0 != activity } + [activity]).suffix(500))
        defaults.set(dismissed, forKey: Self.dismissedKey)
    }

    /// Those of `found` that the activity doesn't have yet. `have`: when each of its photos was taken. One that came from the web or the
    /// picker has its time to the second only.
    nonisolated static func missing(_ found: [SuggestedPhoto], have: [Int]) -> [SuggestedPhoto] {
        let exact = Set(have), seconds = Set(have.filter { $0 % 1000 == 0 }.map { $0 / 1000 })
        return found.filter { !exact.contains($0.takenMs) && !seconds.contains($0.takenMs / 1000) }
    }

    /// What the library has from that time, the oldest first. Not screenshots, and not what others shared in albums.
    nonisolated static func library(_ span: ActivityDetail.PhotoSpan) async -> [SuggestedPhoto] {
        await Task.detached(priority: .userInitiated) {
            let options = PHFetchOptions()
            options.includeAssetSourceTypes = .typeUserLibrary
            options.sortDescriptors = [NSSortDescriptor(key: "creationDate", ascending: true)]
            options.predicate = NSPredicate(format: "creationDate >= %@ AND creationDate <= %@ AND (mediaType == %d OR mediaType == %d)",
                                            Date(ms: span.fromMs) as NSDate, Date(ms: span.toMs) as NSDate,
                                            PHAssetMediaType.image.rawValue, PHAssetMediaType.video.rawValue)
            var found: [SuggestedPhoto] = []
            PHAsset.fetchAssets(with: options).enumerateObjects { asset, _, _ in
                guard let taken = asset.creationDate, !asset.mediaSubtypes.contains(.photoScreenshot) else { return }
                let at = asset.location?.coordinate
                found.append(SuggestedPhoto(id: asset.localIdentifier, takenMs: Int((taken.timeIntervalSince1970 * 1000).rounded()),
                                            isVideo: asset.mediaType == .video, lat: at?.latitude, lng: at?.longitude))
            }
            return found
        }.value
    }

    // MARK: - Reading one

    private nonisolated static func asset(_ photo: SuggestedPhoto) -> PHAsset? {
        PHAsset.fetchAssets(withLocalIdentifiers: [photo.id], options: nil).firstObject
    }

    nonisolated static func thumbnail(of photo: SuggestedPhoto, side: CGFloat) async -> UIImage? {
        guard let asset = asset(photo) else { return nil }
        let options = PHImageRequestOptions()
        options.deliveryMode = .highQualityFormat       // one answer, and not a rough one first
        options.resizeMode = .fast
        options.isNetworkAccessAllowed = true
        return await withCheckedContinuation { waiting in
            PHImageManager.default().requestImage(for: asset, targetSize: CGSize(width: side, height: side), contentMode: .aspectFill, options: options) { @Sendable image, _ in
                waiting.resume(returning: image)
            }
        }
    }

    /// The picture as the Photos app shows it, from iCloud if it isn't on the phone. nil when it can't be had.
    nonisolated static func picture(of photo: SuggestedPhoto) async -> Data? {
        guard let asset = asset(photo) else { return nil }
        let options = PHImageRequestOptions()
        options.deliveryMode = .highQualityFormat
        options.version = .current
        options.isNetworkAccessAllowed = true
        return await withCheckedContinuation { waiting in
            PHImageManager.default().requestImageDataAndOrientation(for: asset, options: options) { @Sendable data, _, _, _ in
                waiting.resume(returning: data)
            }
        }
    }

    /// The video in a file of the app's own, as VideoUploads takes it over.
    nonisolated static func video(of photo: SuggestedPhoto) async -> URL? {
        guard let asset = asset(photo) else { return nil }
        let resources = PHAssetResource.assetResources(for: asset)
        guard let resource = resources.first(where: { $0.type == .fullSizeVideo }) ?? resources.first(where: { $0.type == .video }) else { return nil }
        let options = PHAssetResourceRequestOptions()
        options.isNetworkAccessAllowed = true
        let file = FileManager.default.temporaryDirectory.appending(path: "\(UUID().uuidString).mov")
        do {
            try await PHAssetResourceManager.default().writeData(for: resource, toFile: file, options: options)
            return file
        } catch {
            AppLog.upload.error("Reading a suggested video: \(why: error)")
            try? FileManager.default.removeItem(at: file)
            return nil
        }
    }
}

private extension Date {
    init(ms: Int) { self.init(timeIntervalSince1970: TimeInterval(ms) / 1000) }
}

/// In the Photos card of an activity: what the phone has from its time, to select and add.
struct SuggestedPhotosView: View {
    var photos: [SuggestedPhoto]
    var add: ([SuggestedPhoto]) -> Void
    var dismiss: () -> Void
    @State private var selected: Set<String> = []

    private var chosen: [SuggestedPhoto] { photos.filter { selected.contains($0.id) } }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("On this phone from this activity").font(.subheadline.weight(.semibold))
            Text("\(Self.count(photos)). Select the ones to add.").font(.caption).foregroundStyle(.secondary)
            ScrollView(.horizontal, showsIndicators: false) {
                LazyHStack(spacing: 6) {
                    ForEach(Array(photos.enumerated()), id: \.element.id) { i, photo in tile(photo, i + 1) }
                }
            }
            .frame(height: 84)
            HStack(spacing: 20) {
                Button(chosen.isEmpty ? "Add" : "Add (\(chosen.count))") {
                    add(chosen)
                    selected = []
                }
                .bold()
                .disabled(chosen.isEmpty)
                .accessibilityIdentifier("suggested-add")
                Button(chosen.count == photos.count ? "Select none" : "Select all") {
                    selected = chosen.count == photos.count ? [] : Set(photos.map(\.id))
                }
                Spacer()
                Button("Dismiss", action: dismiss).accessibilityIdentifier("suggested-dismiss")
            }
            .buttonStyle(.borderless)
        }
        .padding(10)
        .background(Color(.tertiarySystemFill), in: RoundedRectangle(cornerRadius: 10))
    }

    private func tile(_ photo: SuggestedPhoto, _ number: Int) -> some View {
        let on = selected.contains(photo.id)
        return Button {
            if on { selected.remove(photo.id) } else { selected.insert(photo.id) }
        } label: {
            SuggestedThumb(photo: photo)
                .overlay(alignment: .topTrailing) {
                    Image(systemName: on ? "checkmark.circle.fill" : "circle")
                        .font(.title3)
                        .symbolRenderingMode(.palette)
                        .foregroundStyle(.white, on ? Color.accentColor : .black.opacity(0.3))
                        .padding(4)
                }
        }
        .buttonStyle(.plain)
        .accessibilityLabel("\(photo.isVideo ? "Video" : "Photo") \(number) of \(photos.count)")
        .accessibilityIdentifier("suggested-tile")
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    /// "1 photo", "3 videos" or "5 photos and 1 video".
    static func count(_ photos: [SuggestedPhoto]) -> String {
        let videos = photos.filter(\.isVideo).count, pictures = photos.count - videos
        return [(pictures, "photo"), (videos, "video")].filter { $0.0 > 0 }.map { "\($0.0) \($0.1)\($0.0 == 1 ? "" : "s")" }.joined(separator: " and ")
    }
}

private struct SuggestedThumb: View {
    var photo: SuggestedPhoto
    @State private var image: UIImage?

    var body: some View {
        ZStack {
            Color(.secondarySystemFill)
            if let image { Image(uiImage: image).resizable().scaledToFill() }
            if photo.isVideo {
                Image(systemName: "play.circle.fill")
                    .font(.title2)
                    .symbolRenderingMode(.palette)
                    .foregroundStyle(.white, .black.opacity(0.5))
            }
        }
        .frame(width: 84, height: 84)
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .contentShape(Rectangle())
        .task(id: photo.id) { image = await PhotoSuggestions.thumbnail(of: photo, side: 252) }
    }
}

/// Settings → Photos.
struct PhotoSuggestionsSection: View {
    @Environment(PhotoSuggestions.self) private var suggestions
    @Environment(\.openURL) private var openURL
    @State private var refused = false

    var body: some View {
        Section {
            Toggle("Suggest photos from activities", isOn: Binding(get: { suggestions.active }, set: { on in
                Task {
                    await suggestions.turn(on)
                    refused = on && !suggestions.isOn
                }
            }))
            .accessibilityIdentifier("settings-suggest-photos")
            if suggestions.active && suggestions.access == .some {
                Button("Let Headwind see more photos") { openSettings() }
            }
        } header: {
            Text("Photos")
        } footer: {
            Text("The page of an activity then offers the photos and videos on this phone that you took during it. Headwind asks for access to your photos for this. A photo stays on your phone until you select it and tap Add. To see suggestions again that you dismissed, set this switch to off and then to on.")
        }
        .alert("Headwind cannot see your photos", isPresented: $refused) {
            Button("Open Settings") { openSettings() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("To get suggestions, let Headwind see your photos in the Settings of your iPhone. Then set this switch to on again.")
        }
    }

    private func openSettings() {
        if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
    }
}
