import Foundation
import Network
import BeanKitCore

private final class EventRedirects: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) { completionHandler(nil) }
}

@MainActor final class PhoneRefresh {
    static let shared = PhoneRefresh()
    static let carChanged = Notification.Name("BeanKitCarStatusChanged")
    private var active = false
    private var connectionTask: Task<Void, Never>?
    private var drainTask: Task<Void, Never>?
    private var socket: URLSessionWebSocketTask?
    private var changes = RefreshInvalidations()
    private let monitor = NWPathMonitor()
    private var online = false
    private var lifecycle: UUID { changes.session }
    private var visibleRequested = false
    private let session = URLSession(configuration: .ephemeral, delegate: EventRedirects(), delegateQueue: nil)

    init() {
        monitor.pathUpdateHandler = { [weak self] path in
            let online = path.status == .satisfied
            Task { @MainActor in
                guard let self else { return }
                let restored = online && !self.online
                self.online = online
                if restored && self.active { self.invalidate(["configuration", "flights", "car_automations"], visible: true) }
            }
        }
        monitor.start(queue: DispatchQueue(label: "dev.beankit.connectivity"))
    }

    func start() {
        stop(); active = true
        // Connect first; the initial server invalidation reconciles all families.
        connectionTask = Task { await listen() }
        invalidate(["configuration", "flights", "car_automations"], visible: true)
    }

    func restartIfActive() { if active { start() } }

    func stop() {
        changes.reset()
        active = false
        connectionTask?.cancel(); connectionTask = nil
        drainTask?.cancel(); drainTask = nil
        socket?.cancel(with: .goingAway, reason: nil); socket = nil
    }

    func invalidate(_ topics: Set<String>, visible: Bool = false) {
        guard active else { return }
        changes.insert(topics)
        visibleRequested = visibleRequested || visible
        guard drainTask == nil else { return }
        let generation = lifecycle
        drainTask = Task {
            defer { if generation == lifecycle { drainTask = nil } }
            while active && generation == lifecycle && !Task.isCancelled {
                let claimed = changes.claim(session: generation)
                let visible = visibleRequested
                visibleRequested = false
                if claimed.isEmpty { return }
                if claimed.contains("car_automations") {
                    NotificationCenter.default.post(name: Self.carChanged, object: nil, userInfo: ["visible": visible])
                }
                let success = await RefreshRecovery.run {
                    var success = true
                    if claimed.contains("configuration") || claimed.contains("observations") {
                        if PhoneModel.shared.connection != nil { success = await PhoneModel.shared.refresh() && success }
                    }
                    if claimed.contains("flights"), PhoneModel.shared.connection != nil {
                        success = await PhoneModel.shared.refreshFlights() && success
                    }
                    return success
                }
                guard generation == lifecycle && !Task.isCancelled else { return }
                if !success {
                    changes.insert(claimed, session: generation)
                    return // a new invalidation/connectivity event can retry; no idle timer
                }
            }
        }
    }

    private func listen() async {
        let generation = lifecycle
        var delay = 1
        while active && !Task.isCancelled {
            do {
                let owner = ServerSettings.shared.owner
                let companion = PhoneModel.shared.connection
                guard let base = owner?.url ?? companion?.remote_url else { return }
                var url = try Connection.remoteAddress(base).appendingPathComponent("v1/events")
                var components = URLComponents(url: url, resolvingAgainstBaseURL: false)!
                components.scheme = "wss"; url = components.url!
                var request = URLRequest(url: url)
                request.timeoutInterval = 20
                if let owner { request.setValue("Bearer " + owner.token, forHTTPHeaderField: "Authorization") }
                let ws = session.webSocketTask(with: request)
                ws.maximumMessageSize = 16384
                socket = ws; ws.resume()
                let handshake: [String: Any]
                if owner != nil { handshake = [:] }
                else if let companion { handshake = try CommandEnvelope.prepare(["action": "events_subscribe"], connection: companion).packet }
                else { return }
                try await ws.send(.string(String(decoding: JSONSerialization.data(withJSONObject: handshake), as: UTF8.self)))
                while active && !Task.isCancelled {
                    let message = try await ws.receive()
                    let data: Data
                    switch message {
                    case .data(let value): data = value
                    case .string(let value): data = Data(value.utf8)
                    @unknown default: throw ControlError.invalidResponse
                    }
                    guard let value = try JSONSerialization.jsonObject(with: data) as? [String: Any],
                          let topics = value["topics"] as? [String] else { throw ControlError.invalidResponse }
                    delay = 1
                    invalidate(Set(topics))
                }
            } catch {
                guard generation == lifecycle && !Task.isCancelled else { return }
                socket?.cancel(with: .goingAway, reason: nil); socket = nil
                guard active && !Task.isCancelled else { return }
                do { try await Task.sleep(for: .seconds(delay)) } catch { return }
                delay = min(30, delay * 2)
            }
        }
    }
}
