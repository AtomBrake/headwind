import CoreLocation
import Foundation

/// One GPS fix as it goes into the GPX file. Shared by the iPhone and Watch recorders.
struct RidePoint: Codable, Equatable, Sendable {
    var time: Date
    var lat: Double
    var lon: Double
    var ele: Double?
    /// Horizontal accuracy in metres (CLLocation.horizontalAccuracy); used to drop poor fixes.
    var accuracy: Double?
    /// The accuracy of `ele` in metres (CLLocation.verticalAccuracy).
    var verticalAccuracy: Double? = nil
    /// m/s as reported by Core Location; nil when the device didn't know.
    var speed: Double?
    /// Beats per minute, from the Watch's heart-rate sensor (or a strap paired with it).
    var hr: Int?
    /// Watts and rpm from a power meter or cadence sensor paired with the Watch (HealthKit's cyclingPower / cyclingCadence).
    var power: Int?
    var cadence: Int?
    /// The Watch's other heights, to compare with `ele`, the GPS's (PointReadings): the altimeter in metres, and the air pressure in hPa.
    var altimeter: Double? = nil
    var pressure: Double? = nil
    /// Whether the iPhone was in reach of the Watch. Apple doesn't say which of the two measured the pressure.
    var phoneNear: Bool? = nil
    /// How a run goes, measured by the Watch: the length of a stride in metres, the time a foot is on the ground in ms, and the bounce in cm.
    var stride: Double? = nil
    var contact: Double? = nil
    var oscillation: Double? = nil

    init(time: Date, lat: Double, lon: Double, ele: Double? = nil, accuracy: Double? = nil, speed: Double? = nil, hr: Int? = nil,
         power: Int? = nil, cadence: Int? = nil) {
        self.time = time
        self.lat = lat
        self.lon = lon
        self.ele = ele
        self.accuracy = accuracy
        self.speed = speed
        self.hr = hr
        self.power = power
        self.cadence = cadence
    }

    init(_ location: CLLocation, hr: Int? = nil, power: Int? = nil, cadence: Int? = nil) {
        self.init(
            time: location.timestamp,
            lat: location.coordinate.latitude,
            lon: location.coordinate.longitude,
            ele: location.verticalAccuracy >= 0 ? location.altitude : nil,
            accuracy: location.horizontalAccuracy,
            speed: location.speed >= 0 ? location.speed : nil,
            hr: hr,
            power: power,
            cadence: cadence
        )
        verticalAccuracy = location.verticalAccuracy >= 0 ? location.verticalAccuracy : nil
    }

    var coordinate: CLLocationCoordinate2D { CLLocationCoordinate2D(latitude: lat, longitude: lon) }

    /// Great-circle distance in metres (same formula as the server's services/parser.py _haversine).
    func distance(to other: RidePoint) -> Double {
        let r = 6_371_000.0
        let p1 = lat * .pi / 180, p2 = other.lat * .pi / 180
        let dp = (other.lat - lat) * .pi / 180, dl = (other.lon - lon) * .pi / 180
        let a = sin(dp / 2) * sin(dp / 2) + cos(p1) * cos(p2) * sin(dl / 2) * sin(dl / 2)
        return 2 * r * asin(min(1, sqrt(a)))
    }
}
