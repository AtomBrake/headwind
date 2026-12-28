import CoreMotion
import Foundation

/// The Watch's altimeter during an outdoor recording: its absolute altitude and the air pressure, to compare with the GPS's altitude.
/// Core Motion's relative altitude is left out: it is wrong while a workout is paused, and after it. Apple doesn't say whether the readings
/// come from the Watch or from an iPhone near it (PointReadings and RidePoint.phoneNear).
@MainActor
final class Altimeter {
    enum Reading: Sendable { case altitude(metres: Double), pressure(kilopascals: Double) }

    /// Kept: Core Motion sends nothing once its CMAltimeter is gone.
    private let altimeter = CMAltimeter()
    private var running = false
    private var failed = false

    func start(_ heard: @escaping @MainActor @Sendable (Reading) -> Void) {
        guard !running else { return }
        running = true
        failed = false
        let status = CMAltimeter.authorizationStatus()
        if status == .denied || status == .restricted {
            AppLog.sensors.info("No altimeter: Motion & Fitness is off for Headwind")
            return
        }
        if CMAltimeter.isAbsoluteAltitudeAvailable() {
            altimeter.startAbsoluteAltitudeUpdates(to: .main) { @Sendable [weak self] data, error in
                let metres = data?.altitude
                Task { @MainActor in
                    if let metres { heard(.altitude(metres: metres)) }
                    if let error { self?.note(error) }
                }
            }
        } else {
            AppLog.sensors.info("This Watch gives no absolute altitude")
        }
        if CMAltimeter.isRelativeAltitudeAvailable() {
            altimeter.startRelativeAltitudeUpdates(to: .main) { @Sendable [weak self] data, error in
                let kilopascals = data?.pressure.doubleValue
                Task { @MainActor in
                    if let kilopascals { heard(.pressure(kilopascals: kilopascals)) }
                    if let error { self?.note(error) }
                }
            }
        } else {
            AppLog.sensors.info("This Watch gives no air pressure")
        }
    }

    func stop() {
        guard running else { return }
        running = false
        altimeter.stopAbsoluteAltitudeUpdates()
        altimeter.stopRelativeAltitudeUpdates()
    }

    /// The first one only: Core Motion can repeat it.
    private func note(_ error: any Error) {
        guard !failed else { return }
        failed = true
        AppLog.sensors.error("Altimeter: \(why: error)")
    }
}
