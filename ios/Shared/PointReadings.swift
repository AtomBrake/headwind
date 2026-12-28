import Foundation

/// The latest of each of the Watch's sensors, for the points of a recording. HealthKit and Core Motion say nothing when a sensor stops, so a reading
/// goes on a point only when it was taken near that point's time: an old heart rate isn't the heart rate now.
struct PointReadings: Sendable {
    /// Heart rate comes about every 5 s during a workout, and now and then only after 15.
    static let heartRateLasts: TimeInterval = 15
    static let sensorLasts: TimeInterval = 10
    static let formLasts: TimeInterval = 30
    /// Core Motion's altitude can be far off for some seconds after a pause; the pressure isn't.
    static let settling: TimeInterval = 5

    var heartRate: Latest<Int>?
    var power: Latest<Int>?
    var cadence: Latest<Int>?
    var stride: Latest<Double>?
    var contact: Latest<Double>?
    var oscillation: Latest<Double>?
    private(set) var altimeter: Latest<Double>?
    private(set) var pressure: Latest<Double>?
    private var settledAt = Date.distantPast

    /// Metres above sea level, from Core Motion's absolute altitude.
    mutating func heard(altitude metres: Double, at now: Date) {
        guard now >= settledAt, (-500...9_000).contains(metres) else { return }
        altimeter = Latest(value: metres, at: now)
    }

    /// Core Motion gives kPa; weather and maps use hPa.
    mutating func heard(kilopascals: Double, at now: Date) {
        guard (30...115).contains(kilopascals) else { return }
        pressure = Latest(value: kilopascals * 10, at: now)
    }

    mutating func resumed(at now: Date) {
        altimeter = nil
        settledAt = now.addingTimeInterval(Self.settling)
    }

    /// The point with every reading that was taken near its time.
    func filled(_ point: RidePoint, phoneNear: Bool?) -> RidePoint {
        var p = point
        p.hr = heartRate?.value(near: p.time, within: Self.heartRateLasts)
        p.power = power?.value(near: p.time, within: Self.sensorLasts)
        p.cadence = cadence?.value(near: p.time, within: Self.sensorLasts)
        p.stride = stride?.value(near: p.time, within: Self.formLasts)
        p.contact = contact?.value(near: p.time, within: Self.formLasts)
        p.oscillation = oscillation?.value(near: p.time, within: Self.formLasts)
        p.altimeter = altimeter?.value(near: p.time, within: Self.sensorLasts)
        p.pressure = pressure?.value(near: p.time, within: Self.sensorLasts)
        p.phoneNear = p.altimeter != nil || p.pressure != nil ? phoneNear : nil
        return p
    }
}

extension Latest {
    /// The value when it was taken within so many seconds of a time, before or after it: fixes can arrive late, several at once.
    func value(near time: Date, within limit: TimeInterval) -> Value? {
        abs(time.timeIntervalSince(at)) <= limit ? value : nil
    }
}
