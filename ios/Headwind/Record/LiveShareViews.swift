import SwiftUI
import UIKit

/// The Record screen's "Share live location" switch: before Start, whether the recording starts with a link; mid-recording, starting one
/// (with the track so far) or stopping it. Only for sports with GPS: a timer has no position to share.
struct LiveShareSwitch: View {
    var recorder: PhoneRideRecorder
    @Environment(LiveShareController.self) private var live
    @Environment(Session.self) private var session

    var body: some View {
        if recorder.sport.usesGPS {
            VStack(alignment: .leading, spacing: 4) {
                Toggle(isOn: isOn) {
                    Label("Share live location", systemImage: "dot.radiowaves.left.and.right")
                        .font(.callout)
                }
                .disabled(session.pairing == nil || live.busy)
                .accessibilityIdentifier("share-live")
                if session.pairing == nil {
                    Text("First pair the phone with a server.").font(.caption).foregroundStyle(.secondary)
                } else if live.busy {
                    HStack(spacing: 6) { ProgressView().controlSize(.small); Text("Making the link…") }
                        .font(.caption).foregroundStyle(.secondary)
                } else if isOn.wrappedValue {
                    Text("You get a link to send. Each person with the link can see where you are.")
                        .font(.caption).foregroundStyle(.secondary)
                }
                if isOn.wrappedValue, session.pairing != nil {
                    ShowRouteToggle(recorder: recorder)
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        }
    }

    private var isOn: Binding<Bool> {
        Binding(get: {
            recorder.isRecording ? live.isSharing(recorder.recordingID) || live.busy : live.wanted
        }, set: { on in
            guard recorder.isRecording else {
                live.wanted = on
                return
            }
            Task {
                if on {
                    await live.start(recorder: recorder, pairing: session.pairing)
                } else {
                    await live.stop(recorder: recorder, pairing: session.pairing)
                }
            }
        })
    }
}

/// The link while it works: during the recording, and for the hour after it ends. Send it again, copy it, or stop it.
struct LiveLinkCard: View {
    var link: LiveShareController.Link
    var recorder: PhoneRideRecorder
    @Environment(LiveShareController.self) private var live
    @Environment(Session.self) private var session
    @State private var copied = false

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label(link.ended ? "Live link" : link.fromWatch == true ? "Sharing live location from your Watch" : "Sharing live location",
                  systemImage: link.ended ? "flag.checkered" : "dot.radiowaves.left.and.right")
                .font(.callout.weight(.semibold))
                .foregroundStyle(link.ended ? Color.primary : Color.good)
            Text(link.ended
                 ? "Your recording has ended. Each person with the link can see it until \(link.expiresAt.formatted(date: .omitted, time: .shortened))."
                 : "Each person with the link can see where you are, until one hour after you finish.")
                .font(.caption)
                .foregroundStyle(.secondary)
            if !link.ended, link.fromWatch != true, recorder.isRecording, link.recording == recorder.recordingID?.uuidString {
                ShowRouteToggle(recorder: recorder)
            }
            if link.routeMissing == true, !link.ended {
                Label("The link does not show your route, because the route is not on your server now.", systemImage: "exclamationmark.triangle")
                    .font(.caption)
                    .foregroundStyle(.caution)
                    .accessibilityIdentifier("live-link-route-missing")
            }
            if let recipients = link.recipients, let said = LiveRecipients.summary(recipients) {
                Label(said, systemImage: recipients.contains(where: \.isFailed) ? "exclamationmark.triangle" : "envelope")
                    .font(.caption)
                    .foregroundStyle(recipients.allSatisfy(\.isFailed) ? Color.caution : Color.secondary)
                    .accessibilityIdentifier("live-link-recipients")
            }
            HStack(spacing: 8) {
                Button {
                    live.outgoing = .init(url: link.url, sport: link.sport.map { Sport(stored: $0) } ?? recorder.sport)
                } label: {
                    Label("Send", systemImage: "square.and.arrow.up")
                }
                .buttonStyle(.borderedProminent)
                Button {
                    UIPasteboard.general.url = link.url
                    copied = true
                } label: {
                    Label(copied ? "Copied" : "Copy", systemImage: copied ? "checkmark" : "doc.on.doc")
                }
                .buttonStyle(.bordered)
                Spacer(minLength: 0)
                Button("Stop sharing", role: .destructive) {
                    Task { await live.stop(recorder: recorder, pairing: session.pairing) }
                }
                .buttonStyle(.bordered)
                .disabled(live.busy)
                .accessibilityIdentifier("stop-sharing")
            }
            .controlSize(.small)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }
}

/// The share sheet (Messages, WhatsApp, Mail ...) for a live link.
struct LiveLinkShareSheet: UIViewControllerRepresentable {
    var outgoing: LiveShareController.Outgoing

    func makeUIViewController(context: Context) -> UIActivityViewController {
        let what = outgoing.sport.title.lowercased()        // "ride", "e-bike ride", "run", "open water swim"
        let controller = UIActivityViewController(activityItems: ["Follow my \(what) live:", outgoing.url], applicationActivities: nil)
        controller.setValue("Follow my \(what) live", forKey: "subject")      // Mail's subject line
        return controller
    }

    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}
