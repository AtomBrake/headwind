import SwiftUI

/// The AI coach's analysis of one of your own activities, as the web page's card, with the button that writes it or writes it again
/// (POST /api/v1/activities/<id>/analysis, api 25), in the personality last selected on the web. Without a text, the card shows only if the
/// server can write one.
struct AnalysisCard: View {
    /// The activity's path in the API (ActivityPath.of).
    var path: String
    var text: String?
    /// The server writes the analysis of a new activity now.
    var analysing: Bool
    var onWritten: (String) -> Void
    @Environment(Session.self) private var session
    @State private var writing = false
    @State private var problem: String?

    /// The coach reads the activity's history and then writes: a local model can take minutes.
    private static let patience: TimeInterval = 300

    private struct Reply: Decodable { var kudos: String }

    private var canWrite: Bool { session.info?.canWriteAnalysis == true }

    var body: some View {
        if text != nil || canWrite || analysing {
            Card(title: "AI Coaching Analysis") {
                if let text {
                    Text(verbatim: text)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("ai-analysis")
                }
                if writing {
                    HStack(spacing: 8) {
                        ProgressView()
                        Text("The AI coach writes the analysis. This can take a minute.").font(.subheadline).foregroundStyle(.secondary)
                    }
                    .accessibilityElement(children: .combine)
                    .accessibilityIdentifier("ai-writing")
                } else if analysing, text == nil {
                    Text("The AI coach analyses this activity now. Pull down in a minute to see the text.")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                } else if canWrite {
                    Button(text == nil ? "Analyse activity" : "Regenerate", systemImage: "sparkles") { Task { await write() } }
                        .buttonStyle(.bordered)
                        .font(.subheadline)
                        .accessibilityIdentifier("ai-write")
                }
            }
            .alert("There is no new analysis", isPresented: Binding(get: { problem != nil }, set: { if !$0 { problem = nil } }), presenting: problem) { _ in
                Button("OK", role: .cancel) {}
            } message: { Text($0) }
        }
    }

    private func write() async {
        writing = true
        defer { writing = false }
        let before = text
        do throws(AppError) {
            let reply = try await session.call { client async throws(AppError) in
                try await client.post(path + "/analysis", json: [String: String](), timeout: Self.patience, as: Reply.self)
            }
            onWritten(reply.kudos)
        } catch {
            guard error.isNetworkError else { problem = error.localizedDescription; return }
            // The connection went (the phone locked, say), but the server continues: possibly the text is there
            if let now = try? await session.load(path, as: ActivityDetail.self).analysis(coachOn: true), now != before {
                onWritten(now)
            } else {
                problem = "\(error.localizedDescription) Possibly the server still writes the analysis. Pull down in a minute to see it."
            }
        }
    }
}
