import AVKit
import Combine
import SwiftUI

extension APIClient {
    /// A video on the server (GET /api/v1/photos/<name>.mp4), streamed: the server answers Range requests, so the player fetches what it needs
    /// as it needs it. Every one of those needs the device token, which AVURLAsset takes only through this option, one Apple has no
    /// public constant for (its public ones are for cookies and the user agent).
    func videoAsset(_ path: String) -> AVURLAsset {
        let request = request(path)
        let headers = ["Authorization": request.value(forHTTPHeaderField: "Authorization") ?? ""]
        return AVURLAsset(url: request.url ?? pairing.server, options: ["AVURLAssetHTTPHeaderFieldsKey": headers])
    }
}

/// A frame from a video, half a second in as the server's thumbnail is, for one that has none (an older server, or a video that it can't decode). Kept in memory for
/// the session, as AuthedImage's are.
struct VideoFrame: View {
    /// The server's path for the video, e.g. "/api/v1/photos/act_1a2b.mp4".
    var path: String
    @Environment(Session.self) private var session
    @State private var image: UIImage?
    @State private var failed = false

    var body: some View {
        Group {
            if let image {
                Image(uiImage: image).resizable().aspectRatio(contentMode: .fill)
            } else if failed {
                Image(systemName: "video").foregroundStyle(.secondary)
            } else {
                ProgressView()
            }
        }
        .task(id: path) { await load() }
    }

    private func load() async {
        if let cached = ImageCache.shared.object(forKey: path as NSString) {
            image = cached
            return
        }
        guard let pairing = session.pairing else { return }
        let generator = AVAssetImageGenerator(asset: APIClient(pairing: pairing).videoAsset(path))
        generator.appliesPreferredTrackTransform = true                          // upright, for one filmed in portrait
        generator.maximumSize = CGSize(width: 480, height: 480)
        generator.requestedTimeToleranceBefore = CMTime(seconds: 0.5, preferredTimescale: 600)
        generator.requestedTimeToleranceAfter = CMTime(seconds: 1, preferredTimescale: 600)
        do {
            let frame = UIImage(cgImage: try await generator.image(at: CMTime(seconds: 0.5, preferredTimescale: 600)).image)
            ImageCache.shared.setObject(frame, forKey: path as NSString)
            image = frame
        } catch {
            if !Task.isCancelled { failed = true }                               // scrolled away: tried again when it's back
        }
    }
}

/// A video playing with the system's controls, from when it opens to when it closes, with its sound even when the phone is set to silent.
struct AuthedVideo: View {
    var path: String
    @Environment(Session.self) private var session
    @State private var player = AVPlayer()
    @State private var failed = false
    @State private var attempt = 0

    var body: some View {
        Group {
            if failed {
                ContentUnavailableView {
                    Label("The app could not play this video", systemImage: "video.slash")
                } actions: {
                    Button("Try again") {
                        failed = false
                        attempt += 1
                    }
                }
            } else {
                VideoPlayer(player: player)
            }
        }
        .task(id: attempt) { await play() }
        .onDisappear(perform: stop)
    }

    private func play() async {
        guard let pairing = session.pairing else { return }
        let item = AVPlayerItem(asset: APIClient(pairing: pairing).videoAsset(path))
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .moviePlayback)
        player.replaceCurrentItem(with: item)
        player.play()
        for await status in item.publisher(for: \.status).values where status == .failed {
            failed = true
            return
        }
    }

    /// The sound goes back to how it was, and to whatever was playing before.
    private func stop() {
        player.pause()
        player.replaceCurrentItem(with: nil)
        let audio = AVAudioSession.sharedInstance()
        try? audio.setActive(false, options: .notifyOthersOnDeactivation)
        try? audio.setCategory(.soloAmbient, mode: .default)
    }
}
