import SwiftUI

/// An activity's history (api 17's `changes`), as the web page's Changes card: what the checks changed and what you answered, newest first, with
/// the figures before and after, and Undo on each that can be undone (POST .../changes/<id>/undo). The words come from the server.
struct ChangesCard: View {
    var changes: [ActivityChange]
    /// The activity's path in the API (ActivityPath.of).
    var path: String
    var onUndone: (FindingReply) async -> Void
    @Environment(Session.self) private var session
    @State private var sending = false
    @State private var error: AppError?

    var body: some View {
        Card(title: "Changes") {
            ForEach(Array(changes.enumerated()), id: \.element.id) { i, change in
                if i > 0 { Divider() }
                row(change)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("changes")
        .alert("Headwind could not undo that", isPresented: Binding(get: { error != nil }, set: { if !$0 { error = nil } }), presenting: error) { _ in
            Button("OK", role: .cancel) {}
        } message: { e in
            Text(e.localizedDescription)
        }
    }

    private func row(_ c: ActivityChange) -> some View {
        HStack(alignment: .center, spacing: 12) {
            VStack(alignment: .leading, spacing: 3) {
                Text(c.what).font(.subheadline).foregroundStyle(c.undone ? .secondary : .primary)
                ForEach(c.figures, id: \.column) { f in
                    Text("\(f.label) \(f.before) → \(f.after)").font(.caption.weight(.medium)).monospacedDigit()
                        .foregroundStyle(c.undone ? .secondary : .primary)
                }
                Text(c.note).font(.caption).foregroundStyle(.secondary)
                if !c.canUndo, let later = c.blockedBy {
                    Text("Undo “\(later)” first").font(.caption).foregroundStyle(.secondary)
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            if c.canUndo {
                Button("Undo") { Task { await undo(c) } }
                    .buttonStyle(.bordered)
                    .font(.subheadline)
                    .disabled(sending)
                    .accessibilityIdentifier("change-undo-\(c.kind)")
            }
        }
    }

    private func undo(_ c: ActivityChange) async {
        sending = true
        defer { sending = false }
        do throws(AppError) {
            let reply = try await session.call { client async throws(AppError) in
                try await client.post(path + "/changes/\(c.id)/undo", json: [String: String](), as: FindingReply.self)
            }
            await onUndone(reply)
        } catch {
            self.error = error
        }
    }
}
