import HealthKit

extension Sport {
    /// What Apple Health records it as. There's no e-bike type: an e-bike ride is cycling. Nor one for padel: tennis is the nearest.
    var workoutType: HKWorkoutActivityType {
        switch self {
        case .ride, .ebike, .indoorRide, .gravelRide, .mountainBikeRide, .eMountainBikeRide: .cycling
        case .run, .treadmill, .trailRun: .running
        case .walk: .walking
        case .hike: .hiking
        case .poolSwim, .openWaterSwim: .swimming
        case .strength: .traditionalStrengthTraining
        case .hiit: .highIntensityIntervalTraining
        case .yoga: .yoga
        case .surf, .kitesurf, .wingfoil, .windsurf: .surfingSports
        case .sail: .sailing
        case .standUpPaddle, .kayak, .canoe, .paddle: .paddleSports
        case .row, .indoorRow: .rowing
        case .waterSport: .waterSports
        case .alpineSki: .downhillSkiing
        case .backcountrySki, .snowshoe, .ski: .snowSports
        case .nordicSki: .crossCountrySkiing
        case .snowboard: .snowboarding
        case .pilates: .pilates
        case .elliptical: .elliptical
        case .stairStepper: .stairClimbing
        case .workout, .other: .other
        case .tennis, .padel: .tennis
        case .pickleball: .pickleball
        case .squash: .squash
        case .badminton: .badminton
        case .racquetball: .racquetball
        case .tableTennis: .tableTennis
        case .climb: .climbing
        case .golf: .golf
        case .iceSkate, .inlineSkate, .skate: .skatingSports
        }
    }

    /// The HealthKit distance the sport measures: what the Watch counts in a timed session (lengths swum, a treadmill's steps), and what
    /// a workout from another app carries.
    var distanceType: HKQuantityType? {
        switch self {
        case .ride, .ebike, .indoorRide, .gravelRide, .mountainBikeRide, .eMountainBikeRide: HKQuantityType(.distanceCycling)
        case .run, .walk, .hike, .treadmill, .trailRun: HKQuantityType(.distanceWalkingRunning)
        case .poolSwim, .openWaterSwim: HKQuantityType(.distanceSwimming)
        default: nil
        }
    }
}
