#if DEBUG && targetEnvironment(simulator)
import SwiftUI

/// Synthetic simulator-only fixture: no pairing, persistence or network requests.
struct FlightTilePreview: View {
    private let args = ProcessInfo.processInfo.arguments
    private let now = Date.now
    @State private var loaded = false
    private var state: [String: Any] {
        if args.contains("--preview-flight-delayed") && !loaded { return ["flights": []] }
        let flights: [[String: Any]] = (0..<6).map { index in
            ["number": "AA\(100 + index)", "city_pair": index == 5 ? "KBOS → KCLT" : "KCLT → KBOS",
             "departure": now.addingTimeInterval(4800).ISO8601Format(),
             "arrival": now.addingTimeInterval(14400).ISO8601Format(),
             "departure_gate": args.contains("--preview-flight-long") ? "Terminal 2 B123" : "B12",
             "inbound": ["number": "AA4321", "city_pair": "KDFW → KBOS", "status": "AIRBORNE",
                         "estimated_arrival": now.addingTimeInterval(2400).ISO8601Format()],
             "departure_timezone": "America/New_York", "scheduled_departure": "2026-11-24T12:00:00Z", "completed": index < 5,
             "crew": [["first_name": "Lex", "last_name": "Example", "employee_number": "000001"],
                      ["first_name": "Sam", "last_name": "Sample", "employee_number": "000002"]]]
        }
        return ["flights": flights, "available": true,
                "opening_flight_index": args.contains("--preview-flight-completed") || args.contains("--preview-flight-completed-crew") ? 4 : 5]
    }
    var body: some View {
        Group {
            if args.contains("--preview-flight-crew") || args.contains("--preview-flight-completed-crew"),
               let flights = state["flights"] as? [[String: Any]],
               let index = state["opening_flight_index"] as? Int {
                FlightCrewView(flight: flights[index])
            } else {
                FlightTileView(state: state, fresh: true, onSwipe: { _ in })
            }
        }
            .persistentSystemOverlays(.hidden)
            .task {
                try? await Task.sleep(for: .seconds(1))
                loaded = true
            }
    }
}
#endif
