import Foundation
import BeanKitCore

extension Notification.Name { static let flightTripSaved = Notification.Name("flightTripSaved") }

@MainActor enum WatchFlightSync {
    private static func key(_ c: Connection) -> String { "phoneFlightTrip." + c.watch_id }
    static func state(_ c: Connection) -> [String: Any] {
        guard let raw = UserDefaults.standard.data(forKey: key(c)),
              let saved = try? JSONDecoder().decode(PhoneFlightSnapshot.self, from: raw), saved.watchID == c.watch_id,
              let trip = saved.trip else { return ["flights": [], "flightsync_paired": false, "available": false] }
        return trip.state()
    }
    static func refresh(_ c: Connection) async {
        do {
            let result = try await Integration(c).request(["action": "flight_snapshot"])
            let trip = try JSONDecoder().decode(FlightTrip.self, from: JSONSerialization.data(withJSONObject: result)).validated()
            guard !Task.isCancelled, Vault.load()?.token == c.token,
                  let generation = result["generation"] as? Int64 else { return }
            let snapshot = PhoneFlightSnapshot(watchID: c.watch_id, trip: trip, generation: generation)
            receive(try JSONEncoder().encode(snapshot), watchID: c.watch_id)
        } catch { } // Saved data remains available offline.
    }
    static func receive(_ data: Data, watchID: String?) {
        guard let c = Vault.load(), watchID == c.watch_id,
              let value = try? JSONDecoder().decode(PhoneFlightSnapshot.self, from: data), value.watchID == c.watch_id,
              value.generation > 0 else { return }
        if let trip = value.trip, (try? trip.validated()) == nil { return }
        if let old = UserDefaults.standard.data(forKey: key(c)),
           let saved = try? JSONDecoder().decode(PhoneFlightSnapshot.self, from: old), saved.generation >= value.generation { return }
        UserDefaults.standard.set(data, forKey: key(c))
        NotificationCenter.default.post(name: .flightTripSaved, object: nil)
    }
    static func clear() {
        for key in UserDefaults.standard.dictionaryRepresentation().keys where key.hasPrefix("phoneFlightTrip.") {
            UserDefaults.standard.removeObject(forKey: key)
        }
    }
}
