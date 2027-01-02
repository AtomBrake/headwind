import SwiftUI

/// The point that all the charts of a page and its map show together, as on the web (static/js/chart_link.js). A class of its own, so that only
/// the charts and the map draw again while a finger moves, and not the page.
@MainActor @Observable final class ChartPoint {
    /// The place in the recording (ActivityDetail.Point.place), or the second on the clock of the comparison (Together.grid); nil for none.
    var at: Double?

    /// What a chart's finger writes to. It reads each move at once: with onChange, the last move of a quick drag was lost, because the finger
    /// left before the chart drew again, and the point stayed behind.
    func reads(_ finger: Binding<Double?>, _ place: @escaping @MainActor (Double) -> Double?) -> Binding<Double?> {
        Binding {
            finger.wrappedValue
        } set: { now in
            finger.wrappedValue = now
            if let now, let place = place(now) { self.at = place }
        }
    }
}

/// Where the point is on the map, in the colour of the web's, or of the athlete.
struct PointDot: View {
    var colour: Color = .yellow

    var body: some View {
        Circle().fill(colour).frame(width: 16, height: 16).overlay { Circle().strokeBorder(.white, lineWidth: 2) }
            .allowsHitTesting(false)
            .accessibilityElement()
            .accessibilityLabel("The point on the charts")
            .accessibilityIdentifier("chart-point")
    }
}
