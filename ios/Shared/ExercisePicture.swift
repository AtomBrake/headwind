import Observation
import SwiftUI

/// A line figure that shows an exercise (GET /api/v1/exercises, from api 38). Points are x, y, x, y with y down. One point is a dot: the head.
/// The frames are the points of each of the lines, and the movement goes from the last frame back to the first.
struct ExercisePicture: Codable, Sendable, Equatable {
    /// part: place (the floor or a wall), gear, far (the arm and leg away from you) or body.
    struct Still: Codable, Sendable, Equatable {
        var part: String
        var width: Double
        var points: [Double]
        var edge: Bool?
    }

    struct Line: Codable, Sendable, Equatable {
        var part: String
        var width: Double
        /// An empty edge around it, thus an arm shows in front of the body.
        var edge: Bool?
    }

    var width: Double
    var height: Double
    var frameMs: Double
    var still: [Still]
    var lines: [Line]
    var frames: [[[Double]]]

    var moves: Bool { frames.count > 1 && frameMs > 0 }

    /// The empty area above the figure, in all its frames: a plank uses only the bottom of the picture.
    var top: Double {
        let fixed = still.map { ($0.width, $0.points) }, moving = frames.flatMap { zip(lines, $0).map { ($0.width, $1) } }
        let highest = (fixed + moving).flatMap { width, points in stride(from: 1, to: points.count, by: 2).map { points[$0] - width / 2 } }.min() ?? 0
        return min(max(0, highest - 8), height / 2)
    }

    /// The width against the height of the part that is drawn.
    var aspect: Double { width / (height - top) }

    /// All of it at this moment, in the sequence to draw.
    func at(ms: Double) -> [Still] {
        guard !frames.isEmpty else { return still }
        let place = moves ? (ms / frameMs).truncatingRemainder(dividingBy: Double(frames.count)) : 0
        let from = frames[Int(place)], to = frames[(Int(place) + 1) % frames.count], share = place - Double(Int(place))
        return still + zip(lines, from).enumerated().map { i, pair in
            let (line, a) = pair
            let b = to.indices.contains(i) && to[i].count == a.count ? to[i] : a
            return Still(part: line.part, width: line.width, points: zip(a, b).map { $0 + ($1 - $0) * share }, edge: line.edge)
        }
    }
}

/// The pictures of the exercises in the plan. The device keeps them, thus they show without a signal.
@MainActor
@Observable
final class ExercisePictures {
    private struct Reply: Decodable, Sendable {
        struct Item: Decodable, Sendable {
            var id: String
            var picture: ExercisePicture?
        }

        var exercises: [Item]
    }

    private(set) var kept: [String: ExercisePicture]
    /// Asked for since the app started: a newer server can have a better picture, and an older one has none.
    @ObservationIgnored private var asked: Set<String> = []
    @ObservationIgnored private let file: URL

    static var standardFile: URL {
        let dir = (try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))
            ?? FileManager.default.temporaryDirectory
        return dir.appending(path: "exercises.json")
    }

    init(file: URL = ExercisePictures.standardFile) {
        self.file = file
        kept = (try? Data(contentsOf: file)).flatMap { try? JSONDecoder().decode([String: ExercisePicture].self, from: $0) } ?? [:]
    }

    func load(for workouts: [PlannedWorkout], with pairing: Pairing?) async {
        let ids = Set(workouts.flatMap { $0.exercises ?? [] }.map(\.id)).subtracting(asked)
        guard let pairing, !ids.isEmpty else { return }
        do throws(AppError) {
            let got = try await APIClient(pairing: pairing).get("exercises", query: [URLQueryItem(name: "ids", value: ids.sorted().joined(separator: ","))], as: Reply.self)
            asked.formUnion(ids)
            for e in got.exercises { if let picture = e.picture { kept[e.id] = picture } }
            try? JSONEncoder().encode(kept).write(to: file, options: .atomic)
        } catch {
            if error.isNotFound { asked.formUnion(ids) }        // else the text is sufficient, and the next load asks again
        }
    }
}

/// The figure moves, unless the device has Reduce Motion on.
struct ExerciseFigure: View {
    var picture: ExercisePicture
    var name: String
    @Environment(\.accessibilityReduceMotion) private var still
    @State private var start = Date.now

    var body: some View {
        let top = picture.top
        TimelineView(.animation(minimumInterval: 1 / 30, paused: still || !picture.moves)) { context in
            Canvas { canvas, size in
                let scale = min(size.width / picture.width, size.height / (picture.height - top))
                canvas.scaleBy(x: scale, y: scale)
                canvas.translateBy(x: 0, y: -top)
                for line in picture.at(ms: still ? 0 : max(0, context.date.timeIntervalSince(start) * 1000)) { draw(line, in: canvas) }
            }
        }
        .aspectRatio(picture.aspect, contentMode: .fit)
        .accessibilityElement()
        .accessibilityLabel("Picture of the exercise \(name)")
        .accessibilityIdentifier("exercise-picture")
    }

    private func draw(_ line: ExercisePicture.Still, in canvas: GraphicsContext) {
        let points = stride(from: 0, to: line.points.count - 1, by: 2).map { CGPoint(x: line.points[$0], y: line.points[$0 + 1]) }
        guard !points.isEmpty else { return }
        let shading: GraphicsContext.Shading = switch line.part {
        case "place": .color(.secondary.opacity(0.4))
        case "gear": .color(.accentColor)
        case "far": .color(.secondary.opacity(0.7))
        default: .color(.primary)
        }
        if line.edge == true {
            var clear = canvas
            clear.blendMode = .destinationOut
            stroke(points, width: line.width + 5, with: .color(.black), in: clear)
        }
        stroke(points, width: line.width, with: shading, in: canvas)
    }

    private func stroke(_ points: [CGPoint], width: Double, with shading: GraphicsContext.Shading, in canvas: GraphicsContext) {
        if points.count == 1 {
            canvas.fill(Path(ellipseIn: CGRect(x: points[0].x - width / 2, y: points[0].y - width / 2, width: width, height: width)), with: shading)
        } else {
            canvas.stroke(Path { $0.addLines(points) }, with: shading, style: StrokeStyle(lineWidth: width, lineCap: .round, lineJoin: .round))
        }
    }
}
