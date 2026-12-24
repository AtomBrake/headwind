import SwiftUI

/// Hands the Watch's log to the iPhone, whose Settings → Export logs puts it in the same file as its own.
struct WatchLogButton: View {
    @Environment(PhoneLink.self) private var phone

    var body: some View {
        Button("Send log to iPhone") { phone.sendLog() }
            .font(.footnote)
            .accessibilityIdentifier("watch-send-log")
        switch phone.logTransfer {
        case .none: EmptyView()
        case .waiting: note("The Watch sends the log when your iPhone is near.")
        case .sent: note("Sent. Export it in Settings on your iPhone.")
        case .failed: note("The Watch could not send the log. Try again.")
        }
    }

    private func note(_ text: String) -> some View {
        Text(text).font(.footnote).foregroundStyle(.secondary).multilineTextAlignment(.center)
            .accessibilityIdentifier("watch-log-state")
    }
}
