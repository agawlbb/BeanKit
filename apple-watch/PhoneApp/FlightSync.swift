import Foundation
import BeanKitCore

/// FlightSync data comes only from the paired BeanKit server.
@MainActor final class PhoneFlightSync {
    static let shared = PhoneFlightSync()
    private var active = false
    private var generation = Int64(UserDefaults.standard.double(forKey: "flightGeneration"))
    private(set) var paired = false
    private var trip: FlightTrip? {
        guard let raw = UserDefaults.standard.data(forKey: "flightTrip") else { return nil }
        return try? JSONDecoder().decode(FlightTrip.self, from: raw).validated()
    }
    func snapshot(watchID: String) -> Data? {
        try? JSONEncoder().encode(PhoneFlightSnapshot(watchID: watchID, trip: trip, generation: generation))
    }
    @discardableResult func refresh() async -> Bool {
        guard let original = Vault.load(), !active else { return false }
        active = true; defer { active = false }
        do {
            let result = try await Integration(original).request(["action": "flight_snapshot"])
            let next = try JSONDecoder().decode(FlightTrip.self, from: JSONSerialization.data(withJSONObject: result)).validated()
            guard Vault.load()?.token == original.token, !Task.isCancelled else { return false }
            paired = result["beankit_configured"] as? Bool == true
            UserDefaults.standard.set(try JSONEncoder().encode(next), forKey: "flightTrip")
            generation = result["generation"] as? Int64 ?? max(generation + 1, Int64(Date().timeIntervalSince1970 * 1000))
            UserDefaults.standard.set(Double(generation), forKey: "flightGeneration")
            return true
        } catch { return false }
    }
    func forget() {
        paired = false
        UserDefaults.standard.removeObject(forKey: "flightTrip")
        generation = max(generation + 1, Int64(Date().timeIntervalSince1970 * 1000))
        UserDefaults.standard.set(Double(generation), forKey: "flightGeneration")
    }
}
