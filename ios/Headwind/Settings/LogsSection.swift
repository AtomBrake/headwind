import SwiftUI

/// Settings → Export logs: the app's log, and the Watch's when it has sent one, as a text file for the share sheet (Shared/AppLog.swift).
struct LogsSection: View {
    @Environment(WatchBridge.self) private var watch
    @State private var file: LogFileItem?
    @State private var problem: String?

    var body: some View {
        Section {
            Button {
                do throws(AppError) {
                    file = LogFileItem(url: try LogExport.write())
                } catch {
                    problem = error.localizedDescription
                }
            } label: {
                Label("Export logs", systemImage: "square.and.arrow.up")
            }
            .accessibilityIdentifier("settings-export-logs")
            .sheet(item: $file) { LogShareSheet(file: $0.url).presentationDetents([.medium, .large]) }
            if let date = watch.watchLogDate {
                LabeledContent("Apple Watch log", value: date.formatted(.relative(presentation: .named)))
            }
            if let problem {
                Label(problem, systemImage: "exclamationmark.triangle").font(.caption).foregroundStyle(.caution)
            }
        } header: {
            Text("Logs")
        } footer: {
            Text("The log shows what the app did and the cause of each failure. Use it to find a problem. It contains no tokens, links, friend codes, positions, health figures or server address. To include the log of the Watch, first tap Send log to iPhone at the bottom of the start screen of the Watch app.")
        }
    }
}

private struct LogFileItem: Identifiable {
    let url: URL
    var id: URL { url }
}

private struct LogShareSheet: UIViewControllerRepresentable {
    let file: URL

    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: [file], applicationActivities: nil)
    }

    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}
