import Foundation

/// FlightSync owns flight data and trip order. The watch chooses its opening scroll position locally.
public struct TripFlight: Codable, Sendable, Equatable {
    public let number: String
    public let city_pair: String
    public let departure: String
    public let departure_timezone: String?
    public let arrival: String
    public let scheduled_departure: String?
    public let scheduled_arrival: String?
    public let actual_departure: String?
    public let actual_arrival: String?
    public let status: String?
    public let route: String?
    public let delay_minutes: Double?
    public let crew: [FlightCrewMember]?
    public let departure_gate: String?
    public let meal: String?
    public let inbound: InboundFlight?
}

/// Optional enrichment; older snapshots and unknown future phases remain readable.
public struct InboundFlight: Codable, Sendable, Equatable {
    public let number: String?
    public let city_pair: String?
    public let status: String?
    public let estimated_arrival: String?
}

public struct FlightTrip: Codable, Sendable, Equatable {
    public let version: Int
    public let available: Bool
    public let flights: [TripFlight]
    public let source_last_success: String?
    public let source_valid_until: String?
    public let focused_flight_index: Int?
    public func validated() throws -> FlightTrip {
        guard version == 1, flights.count <= 200,
              focused_flight_index.map({ $0 >= 0 && $0 < max(1, flights.count) }) ?? true else { throw ControlError.invalidResponse }
        if let lease = source_valid_until {
            guard let until = FlightPresentation.departure(lease),
                  let source = FlightPresentation.departure(source_last_success),
                  until > source, until.timeIntervalSince(source) <= 43200 else {
                throw ControlError.invalidResponse
            }
        }
        for flight in flights {
            guard !flight.number.isEmpty, flight.number.count <= 160,
                  !flight.city_pair.isEmpty, flight.city_pair.count <= 160,
                  FlightPresentation.departure(flight.departure) != nil,
                  FlightPresentation.departure(flight.arrival) != nil else { throw ControlError.invalidResponse }
            guard (flight.crew?.count ?? 0) <= 20 else { throw ControlError.invalidResponse }
            guard (flight.departure_gate?.count ?? 0) <= 160,
                  (flight.meal?.count ?? 0) <= 160,
                  (flight.inbound?.number?.count ?? 0) <= 160,
                  (flight.inbound?.city_pair?.count ?? 0) <= 160,
                  (flight.inbound?.status?.count ?? 0) <= 64,
                  (flight.inbound?.estimated_arrival?.count ?? 0) <= 160 else { throw ControlError.invalidResponse }
            for member in flight.crew ?? [] {
                guard !member.employee_number.isEmpty, member.employee_number.count <= 160,
                      (member.first_name?.count ?? 0) <= 255,
                      (member.last_name?.count ?? 0) <= 255 else { throw ControlError.invalidResponse }
            }
        }
        return self
    }
    /// A presentation assumption only: keep elapsed flights above the opening flight.
    /// Each new estimate replaces the previous cutoff; no progress is written back.
    public func openingFlightIndex(now: Date = Date()) -> Int? {
        guard !flights.isEmpty else { return nil }
        var index = focused_flight_index ?? 0
        while index < flights.count - 1,
              let departure = FlightPresentation.departure(flights[index].departure),
              now.timeIntervalSince(departure) >= 40 * 60 {
            index += 1
        }
        return index
    }
    public func state(now: Date = Date()) -> [String: Any] {
        let source = FlightPresentation.departure(source_last_success)
        let fresh: Bool
        if let until = FlightPresentation.departure(source_valid_until) {
            fresh = available && now < until && source.map { now >= $0 } == true
        } else {
            fresh = available && source.map { (0...180).contains(now.timeIntervalSince($0)) } == true
        }
        var raw = (try? JSONEncoder().encode(flights)).flatMap {
            try? JSONSerialization.jsonObject(with: $0) as? [[String: Any]]
        } ?? []
        let opening = openingFlightIndex(now: now)
        for index in raw.indices {
            raw[index]["completed"] = index < (opening ?? 0)
        }
        var state: [String: Any] = ["version": 1, "flights": raw, "available": fresh, "flightsync_paired": true]
        if let index = openingFlightIndex(now: now) { state["opening_flight_index"] = index }
        return state
    }
}

/// A separate phone-owned snapshot: HA snapshots cannot overwrite this cache.
public struct PhoneFlightSnapshot: Codable, Sendable {
    public let watchID: String
    public let trip: FlightTrip?
    public let generation: Int64
    public init(watchID: String, trip: FlightTrip?, generation: Int64) {
        self.watchID = watchID; self.trip = trip; self.generation = generation
    }

    /// Older app versions discarded fields they did not decode. A refresh can
    /// restore meals without a server revision; never accept an equal-revision
    /// downgrade or a change to any other part of the captured trip.
    public func shouldReplace(_ saved: PhoneFlightSnapshot) -> Bool {
        guard watchID == saved.watchID, generation > 0 else { return false }
        if generation != saved.generation { return generation > saved.generation }
        guard let trip, let previous = saved.trip,
              trip.flights.count == previous.flights.count else { return false }
        var restoredMeal = false
        for (old, next) in zip(previous.flights, trip.flights) {
            if old.meal == next.meal { continue }
            guard old.meal == nil, let meal = next.meal,
                  !meal.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return false }
            restoredMeal = true
        }
        guard restoredMeal else { return false }
        func withoutMeals(_ trip: FlightTrip) throws -> Data {
            let encoded = try JSONEncoder().encode(trip)
            guard var object = try JSONSerialization.jsonObject(with: encoded) as? [String: Any],
                  var flights = object["flights"] as? [[String: Any]] else {
                throw ControlError.invalidResponse
            }
            for index in flights.indices { flights[index].removeValue(forKey: "meal") }
            object["flights"] = flights
            return try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
        }
        guard let next = try? withoutMeals(trip), let old = try? withoutMeals(previous) else { return false }
        return next == old
    }
}

/// Read-only crew fields from the private FlightSync snapshot; preserve leading zeros.
public struct FlightCrewMember: Codable, Sendable, Equatable {
    public let first_name: String?
    public let last_name: String?
    public let employee_number: String

    public var displayName: String {
        let parts = [first_name, last_name].compactMap { $0?.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        return parts.isEmpty ? "Name unavailable" : parts.joined(separator: " ")
    }
}
