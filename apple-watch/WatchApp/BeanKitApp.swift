import SwiftUI
import WatchKit
import UserNotifications
import BeanKitCore

@main struct BeanKitApp: App {
    @Environment(\.scenePhase) private var scenePhase
    @WKApplicationDelegateAdaptor(PushNotifications.self) private var pushDelegate
    init() { _ = WatchAlarmRuntime.shared; MessageNotifications.register(); UNUserNotificationCenter.current().delegate = CommandAlerts.shared; WatchCompanion.shared.start(); CommandDelivery.shared.recover() }
    var body: some Scene {
        WindowGroup {
            root.onChange(of: scenePhase) { _, phase in
                if phase != .active { CommandDelivery.shared.appInactive() }
                else { Task { await WatchAlarmRuntime.shared.foreground() } }
            }
        }
            .backgroundTask(.appRefresh(BackgroundRefresh.identifier)) { await BackgroundRefresh.run() }
    }
    @ViewBuilder private var root: some View {
        #if DEBUG && targetEnvironment(simulator)
        if ProcessInfo.processInfo.arguments.contains("--preview-flight") {
            FlightTilePreview()
        } else {
            ControlsView()
        }
        #else
        ControlsView()
        #endif
    }

}
@MainActor final class WatchModel: ObservableObject {
    @Published var connection = Vault.load()
    @Published var observed: [String: Any] = [:]
    @Published var stateFresh = false
    @Published private(set) var flightEntryID = UUID()
    @Published var feedback: Feedback?
    @Published private(set) var commandPending = false
    @Published var speedDraft: Int?
    @Published private var actionReceipts = ActionReceipts()
    private var work: Task<Void, Never>?
    private var command: Task<Void, Never>?
    private var vehicleIntent: (client: Integration, id: String, alert: String?)?
    private var activeIntent: (id: String, connection: Connection, device: Device, feedback: Feedback)?
    private var generation = UUID()
    private var visible = false
    private let defaultTile = DefaultWatchTile()
    private var panelOpening = PanelOpening()
    private var receivedPanelThisOpening = false
    private var alarmOpening = AlarmOpening()
    private var explicitAlarmOpening: Bool { alarmOpening.requested }
    private var wakeAfter: ContinuousClock.Instant?
    @Published private var sessionTarget: String?
    @Published private(set) var showingSettings = false
    var showingAlarms: Bool { sessionTarget == AlarmTile.id && !showingSettings }
    var showingPodcast: Bool { sessionTarget == PodcastTile.id && !showingSettings }
    var device: Device? {
        guard !showingSettings, !showingPodcast, !showingAlarms else { return nil }
        return connection?.devices.first { $0.entity == (sessionTarget ?? connection?.entity) }
    }
    var busy: Bool { commandPending }
    var canAdjustSpeed: Bool { visible && device?.domain == "fan" && (!busy || feedback?.command == "turn_on" || feedback?.command.hasPrefix("speed") == true) }
    var displayedSpeed: Int {
        if let speedDraft { return speedDraft }
        if let command = feedback?.command, command.hasPrefix("speed"), let value = Int(command.dropFirst(5)) { return value }
        let percentage = (observed["attributes"] as? [String: Any])?["percentage"] as? Int ?? 16
        return Evidence.percentages.firstIndex(where: { $0 >= percentage }).map { $0 + 1 } ?? 6
    }
    func leave(resetReceipts: Bool = true) {
        if resetReceipts { actionReceipts.clear() }
        if showingPodcast { WatchPodcast.shared.leave() }
        visible = false; generation = UUID(); work?.cancel(); command?.cancel(); speedDraft = nil
        commandPending = false; activeIntent = nil
        if feedback?.phase == .pending { feedback?.phase = .unconfirmed }
        stateFresh = false
    }
    func prepareOpening() async {
        panelOpening.begin(explicitNavigation: explicitAlarmOpening)
        receivedPanelThisOpening = false
        // Local alarms need neither a phone lookup nor an ordinary default.
        if explicitAlarmOpening { return }
        await PanelOpeningCheck().wait { WatchCompanion.shared.requestOpeningPanel(completion: $0) }
    }
    func manualNavigation() { panelOpening.navigate() }
    func receivePanelSelection(_ selection: PanelSelection) {
        guard visible, panelOpening.canChangeScreen, let c = Vault.load(), selection.matches(c) else { return }
        receivedPanelThisOpening = true
        guard sessionTarget != selection.entity else { return }
        leave(resetReceipts: false); observed = [:]; feedback = nil
        connection = c; showingSettings = false; sessionTarget = selection.entity
        // A received selection is not authorization for a vehicle-entry wake.
        wakeAfter = nil
        enter(resetSelection: false, allowEntryWake: false, refreshCompanion: false)
    }
    func enter(resetSelection: Bool = true, allowEntryWake: Bool = true, refreshCompanion: Bool = true) {
        // A refresh launch can instantiate the view without user-visible entry.
        guard WKExtension.shared().applicationState == .active else { return }
        let openingVehicleControls = !visible
        flightEntryID = UUID()
        leave(resetReceipts: resetSelection); visible = true
        if resetSelection { WatchCompanion.shared.beginEntry(); connection = Vault.load(); sessionTarget = explicitAlarmOpening ? AlarmTile.id : connection.map { defaultTile.opening($0, podcastPlaying: WatchPodcast.shared.isPlaying(for: $0)) } ?? defaultTile.unpairedOpening; showingSettings = false; feedback = nil; wakeAfter = .now.advanced(by: .milliseconds(1500)) }
        if openingVehicleControls && allowEntryWake { wakeAfter = .now.advanced(by: .milliseconds(1500)) }
        // Migrate older unlocked-only keychain entries before the next wrist-down push.
        if let connection { try? Vault.save(connection) }
        if let connection, resetSelection {
            PushDiagnostics.shared.record("opened", connection: connection)
            CommandDelivery.shared.foregroundEntry()
            Task {
                await CommandAlerts.shared.recover()
                await CommandAlerts.shared.prepareNotifications()
            }
        }
        observed = connection.flatMap { c in device.map { $0.panel?.type == "on_duty" ? WatchFlightSync.state(c) : ObservationCache.shared.load(c, $0) } } ?? [:]
        #if DEBUG && targetEnvironment(simulator)
        if ProcessInfo.processInfo.arguments.contains("--preview-podcast") {
            sessionTarget = PodcastTile.id
            WatchPodcast.shared.preview()
            return
        }
        #endif
        if showingAlarms && !resetSelection { observed = [:]; return }
        let openingTicket = generation
        let openingPodcastInteraction = WatchPodcast.shared.interactionID
        let openingDeadline = ContinuousClock.now.advanced(by: .seconds(3))
        let openingFallback = connection.map { defaultTile.opening($0, podcastPlaying: false) }
        if refreshCompanion { WatchCompanion.shared.requestLatest(completion: resetSelection ? { playing in
            guard self.visible, self.generation == openingTicket, ContinuousClock.now <= openingDeadline,
                  self.panelOpening.canChangeScreen, !self.receivedPanelThisOpening,
                  WatchPodcast.shared.interactionID == openingPodcastInteraction,
                  self.feedback == nil, self.speedDraft == nil, !self.showingSettings,
                  let current = self.connection, Vault.load()?.token == current.token else { return }
            // A phone default received during this request applies on the next
            // opening. Only the returned playback priority may change this one.
            let target = playing ? PodcastTile.id : (openingFallback ?? self.defaultTile.opening(current, podcastPlaying: false))
            guard target != self.sessionTarget else { return }
            self.leave(resetReceipts: false); self.observed = [:]; self.sessionTarget = target
            self.enter(resetSelection: false, allowEntryWake: false)
        } : nil) }
        if showingAlarms { observed = [:]; return }
        if showingPodcast { WatchPodcast.shared.enter(); return }
        // Settings is local navigation, with no device reads, entry wake or controls.
        if showingSettings { observed = [:]; return }
        #if DEBUG
        if let preview = ControlPreview.snapshot() {
            connection = preview.0; observed = preview.1; stateFresh = true
            #if targetEnvironment(simulator)
            if ProcessInfo.processInfo.arguments.contains("--preview-exercise") {
                ExercisePlayer.shared.preview(playing: ProcessInfo.processInfo.arguments.contains("--preview-playing"))
            }
            #endif
            if ProcessInfo.processInfo.arguments.contains("--preview-pending") {
                feedback = Feedback(target: preview.0.identity, command: "climate_off", label: "Climate OFF")
            }
            let args = ProcessInfo.processInfo.arguments
            if args.contains("--preview-settings") { showingSettings = true; observed = [:]; return }
            if args.contains("--preview-action-pending") || args.contains("--preview-action-accepted") {
                let action = args.contains("--preview-exercise") ? "start_exercise" : "honk"
                let f = Feedback(target: preview.0.watch_id + "|panel.preview", command: action, label: "Activated")
                actionReceipts.begin(f)
                if args.contains("--preview-action-accepted") { actionReceipts.finish(f, accepted: true) }
                else { feedback = f }
            }
            return
        }
        #endif
        guard let connection else { return }
        if let d = device { resumeCommand(connection, d) }
        let ticket = generation
        let entryID = UUID().uuidString.lowercased()
        let vehicleEntry = allowEntryWake && device?.panel?.vehicle == true
        if vehicleEntry { CommandDelivery.shared.trace(entryID, "entry_displayed") }
        work = Task {
            defer { if vehicleEntry { CommandDelivery.shared.trace(entryID, Task.isCancelled ? "entry_cancelled" : "entry_finished") } }
            if let deadline = wakeAfter {
                do { try await Task.sleep(until: deadline, clock: .continuous) } catch { return }
            }
            guard !Task.isCancelled, ticket == generation, visible, let d = device else { return }
            if d.panel?.type == "on_duty" {
                refreshFlightTrip()
                await WatchFlightSync.refresh(connection)
                guard !Task.isCancelled, ticket == generation, visible else { return }
                refreshFlightTrip()
                return
            }
            let client = Integration(connection)
            if d.panel?.vehicle != true {
                // Refresh the displayed nonvehicle target once, even without a phone
                // or a command tap. A passive cache alone is never fresh evidence.
                guard feedback == nil, speedDraft == nil else { return }
                do {
                    guard let state = try await VisibleStateRefresh.read(d, using: { try await client.request($0) }),
                          !Task.isCancelled, ticket == generation, visible,
                          let current = self.connection, current.watch_id == connection.watch_id, current.token == connection.token,
                          device?.sameCommandTarget(as: d) == true, feedback == nil, speedDraft == nil else { return }
                    stateFresh = VisibleStateRefresh.available(state, for: d)
                    if stateFresh {
                        observed = state
                        ObservationCache.shared.save(state, connection: current, device: d)
                    }
                } catch {
                    // Keep the saved observation gray. Never affect a later command
                    // or another screen, and never turn this read into a retry loop.
                }
                return
            }
            guard allowEntryWake, let p = d.panel, p.vehicle else { return }
            let id = entryID
            let issued = Int(Date().timeIntervalSince1970 * 1000)
            CommandDelivery.shared.trace(id, "entry_displayed_settled")
            var body = panelBody(p, command: "wake")
            body["action"] = "operation_submit"; body["operation_id"] = id; body["issued_at_ms"] = issued
            do {
                let state = try await client.request(body)
                guard state["operation_id"] as? String == id else { return }
                CommandDelivery.shared.trace(id, "entry_ack_received")
                guard visible, ticket == generation, !Task.isCancelled,
                      device?.sameCommandTarget(as: d) == true else { return }
                if state["observation_fresh"] as? Bool == true {
                    observed = state; stateFresh = true
                    ObservationCache.shared.save(state, connection: connection, device: d)
                }
            } catch { /* Entry wake is best effort; HA owns accepted execution. */ }
        }
    }

    func swipe(_ direction: Int) {
        manualNavigation()
        alarmOpening.clear()
        let current: WatchPage = showingSettings ? .settings : showingAlarms ? .alarms : showingPodcast ? .podcast : .device(sessionTarget ?? connection?.entity ?? AlarmTile.connectionPage)
        let index = UserDefaults.standard.object(forKey: "podcastIndex") as? Int
        let existing = connection.map { c in
            PodcastTile.order(devices: (c.companion_settings ?? CompanionSettings()).ordered(c.devices.map(\.entity)), index: index)
        } ?? [AlarmTile.connectionPage]
        let hidden = connection.flatMap { TileVisibilityStore(key: "watchTileVisibility").load($0)?.hidden } ?? []
        let next = WatchPage.next(current, entities: WatchTiles.included(existing, hidden: hidden), direction: direction)
        guard next != current else { return }
        leave(resetReceipts: false); observed = [:]; feedback = nil
        switch next {
        case .settings: showingSettings = true
        case .alarms:
            showingSettings = false; sessionTarget = AlarmTile.id
        case .podcast:
            showingSettings = false; sessionTarget = PodcastTile.id
            if let c = connection { rememberTile(PodcastTile.id, connection: c) }
        case .device(let entity):
            showingSettings = false; sessionTarget = entity
            if let c = connection { rememberTile(entity, connection: c) }
            else { defaultTile.clear() }
        }
        wakeAfter = .now.advanced(by: .milliseconds(1500))
        enter(resetSelection: false)
    }
    func openAlarms() {
        manualNavigation()
        leave(resetReceipts: false); observed = [:]; feedback = nil
        connection = Vault.load(); showingSettings = false; sessionTarget = AlarmTile.id
        alarmOpening.request()
        enter(resetSelection: false, allowEntryWake: false)
    }
    func endOpening() { alarmOpening.clear(); manualNavigation() }
    func alarmsPresented() { if showingAlarms { alarmOpening.present() } }
    func suspendOpening(background: Bool) {
        // URL delivery can precede activation. Do not discard an unpresented
        // complication request, or a destination during transient inactivity.
        if background { alarmOpening.background() }
        manualNavigation()
    }
    func openPodcast() {
        guard visible, !busy, let c = connection else { return }
        manualNavigation()
        leave(resetReceipts: false); observed = [:]; feedback = nil
        showingSettings = false; sessionTarget = PodcastTile.id; visible = true
        rememberTile(PodcastTile.id, connection: c)
        WatchPodcast.shared.enter(play: true)
    }
    private func rememberTile(_ entity: String, connection: Connection) {
        defaultTile.save(entity, connection: connection)
        WatchCompanion.shared.selectDefault(entity, connection: connection)
    }
    private func panelBody(_ p: Panel, command: String? = nil) -> [String: Any] {
        var body: [String: Any] = ["action": command == nil ? "panel_state" : "panel_command", "panel_id": p.id]
        if command == nil { body["visible"] = true }
        if p.type == "exercise" { body["music_mode"] = "local" }
        if let command { body["command"] = command; body["panel_config"] = try? JSONSerialization.jsonObject(with: JSONEncoder().encode(p)) }
        return body
    }
    func actionFeedback(_ action: String) -> Feedback? {
        guard let c = connection, let d = device else { return nil }
        return actionReceipts.feedback(target: c.watch_id + "|" + d.entity, command: action)
    }
    func adjust(_ delta: Int) {
        guard canAdjustSpeed else { return }
        let speed = min(6, max(1, displayedSpeed + delta))
        speedDraft = speed
        // HA owns the quiet window too: a saved request cannot vanish on wrist-down.
        send("speed\(speed)", label: "Speed \(speed)", quietWindow: true)
    }
    func send(_ action: String, label: String, quietWindow: Bool = false) {
        let replacing = busy && (ToggleIntent.replaces(action, feedback?.command) || quietWindow)
        guard (!busy || replacing), visible, let c = connection, let d = device else { return }
        defer {
            if action == "stop_exercise", let target = DefaultWatchTile.afterStop(c) {
                manualNavigation()
                leave(resetReceipts: false); observed = [:]; feedback = nil
                showingSettings = false; sessionTarget = target
                rememberTile(target, connection: c)
                wakeAfter = nil
                enter(resetSelection: false, allowEntryWake: false)
            }
        }
        WatchCompanion.shared.protectIntent(d.entity)
        command?.cancel()
        if !quietWindow { speedDraft = nil }
        let f = Feedback(target: ActionReceipts.applies(action) ? c.watch_id + "|" + d.entity : c.identity,
                         command: action, label: RequestedPresentation.label(command: action, original: label))
        feedback = f; commandPending = true
        if ActionReceipts.applies(action) { actionReceipts.begin(f) }
        if action == "start_exercise" { ExercisePlayer.shared.start(c, target: d) }
        if action == "stop_exercise" { ExercisePlayer.shared.stop() }
        var body = d.panel.map { panelBody($0, command: action) } ?? ["entity": d.entity, "command": action]
        let identity = UUID().uuidString.lowercased()
        let issued = Int(Date().timeIntervalSince1970 * 1000)
        body["action"] = "operation_submit"; body["operation_id"] = identity; body["issued_at_ms"] = issued
        if quietWindow { body["not_before_ms"] = issued + 1000 }
        do { try CommandDelivery.shared.enqueue(body, connection: c, device: d) }
        catch {
            feedback?.phase = .unconfirmed; commandPending = false
            if ActionReceipts.applies(f.command) { actionReceipts.finish(f, accepted: false) }
            CommandAlerts.shared.outcome(identity, state: ["operation_id": identity, "operation_status": "failed", "local_error": true])
            return
        }
        monitor(identity, body: body, connection: c, device: d, feedback: f)
    }
    private func monitor(_ identity: String, body: [String: Any], connection c: Connection, device d: Device, feedback f: Feedback) {
        activeIntent = (identity, c, d, f)
        commandPending = true
        // Only listen for the upload receipt. No second submission or status polling.
        refreshCommandOutcome(identity)
    }
    func refreshCommandOutcome(_ id: String) {
        guard visible, let intent = activeIntent, intent.id == id,
              let c = connection, c.watch_id == intent.connection.watch_id, c.token == intent.connection.token,
              let current = device, current.sameCommandTarget(as: intent.device), feedback?.id == intent.feedback.id,
              let entry = CommandDelivery.shared.record(id), let data = entry.result,
              let state = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              state["operation_id"] as? String == id else { return }
        let status = state["operation_status"] as? String ?? "unknown"
        let acknowledgedAt = CommandDelivery.shared.record(id)?.timings?["ack_received"]
            .map { Date(timeIntervalSince1970: $0 / 1000) } ?? Date()
        if CommandPolicy.owns(state), !entry.acknowledgedDuringHandoff {
            // Save late evidence and clear alerts without replaying expired UI feedback.
            actionReceipts.remove(intent.feedback)
            commandPending = false; feedback = nil; activeIntent = nil
            return
        }
        if CommandPolicy.owns(state) {
            if feedback?.phase != .accepted { CommandDelivery.shared.trace(id, "ack_displayed") }
            feedback?.phase = .accepted; speedDraft = nil
            if ActionReceipts.applies(intent.feedback.command) { actionReceipts.finish(intent.feedback, accepted: true, now: acknowledgedAt) }
        } else if ["failed", "unconfirmed", "cancelled"].contains(status) {
            feedback?.phase = .unconfirmed
            if ActionReceipts.applies(intent.feedback.command) { actionReceipts.finish(intent.feedback, accepted: false) }
        }
        // Acknowledgment ends watch responsibility, even while HA is still waking.
        commandPending = false
        let f = intent.feedback
        if ActionReceipts.applies(f.command) {
            if CommandPolicy.owns(state) {
                Task { [weak self] in
                    let remaining = max(0, acknowledgedAt.addingTimeInterval(ActionReceipts.acceptedSeconds).timeIntervalSinceNow)
                    try? await Task.sleep(nanoseconds: UInt64(remaining * 1_000_000_000))
                    guard let self else { return }
                    self.actionReceipts.remove(f)
                    if self.feedback?.id == f.id { self.feedback = nil; self.activeIntent = nil }
                }
            } else {
                feedback = nil; activeIntent = nil
            }
        } else {
            activeIntent = nil
        }
        // Subsequent HA execution/failure events must not restart receipt UI.
        activeIntent = nil
        if state["observation_fresh"] as? Bool == true {
            observed = state; stateFresh = true
            ObservationCache.shared.save(state, connection: c, device: current)
        }
    }
    private func resumeCommand(_ c: Connection, _ d: Device) {
        guard let entry = CommandDelivery.shared.pending(connection: c, device: d),
              let body = try? JSONSerialization.jsonObject(with: entry.body) as? [String: Any],
              let action = body["command"] as? String else { return }
        let recentActionReceipt = ActionReceipts.applies(action) && entry.showsActionReceipt()
        guard entry.awaitingHandoff() || recentActionReceipt else { return }
        let label = action.hasPrefix("garage_") ? "Garage"
            : action.hasPrefix("trunk_") ? "Trunk"
            : action.hasPrefix("speed") ? "Speed " + String(action.dropFirst(5)) : "Run"
        let f = Feedback(target: ActionReceipts.applies(action) ? c.watch_id + "|" + d.entity : c.identity,
                         command: action, label: RequestedPresentation.label(command: action, original: label))
        feedback = f
        if ActionReceipts.applies(action) { actionReceipts.begin(f) }
        monitor(entry.id, body: body, connection: c, device: d, feedback: f)
    }
    func cancel() {
        if let intent = vehicleIntent {
            Task { _ = try? await intent.client.request(["action": "operation_cancel", "operation_id": intent.id]) }
        }
        command?.cancel(); speedDraft = nil
        if let intent = activeIntent { CommandAlerts.shared.clear(intent.id) }
        if busy { feedback?.phase = .unconfirmed }; commandPending = false
    }
    func refreshFlightTrip() {
        guard visible, device?.panel?.type == "on_duty", let c = connection else { return }
        observed = WatchFlightSync.state(c)
        stateFresh = observed["available"] as? Bool == true
    }
    func receiveCompanion(_ snapshot: CompanionSnapshot?) {
        guard let saved = Vault.load() else { return }
        // Validate local history without letting configuration select a tile.
        _ = defaultTile.load(saved)
        // Persisted snapshots can arrive during a command. Never clear or
        // recolor that intent; apply configuration on its next safe entry.
        guard feedback == nil, speedDraft == nil else { return }
        if showingPodcast || showingAlarms {
            connection = saved
            return
        }
        let prior = device
        let nextEntity = sessionTarget ?? saved.entity
        let next = saved.devices.first { $0.entity == nextEntity }
        let same = prior.flatMap { old in next.map { old.sameCommandTarget(as: $0) } } ?? false
        connection = saved
        if !same {
            // Keep a still-approved local tile even when its roles change.
            if next == nil { sessionTarget = defaultTile.opening(saved, podcastPlaying: false) }
            enter(resetSelection: false, allowEntryWake: false)
        } else if visible, device?.panel?.type == "on_duty" {
            refreshFlightTrip()
        } else if !stateFresh, let d = device {
            observed = ObservationCache.shared.load(saved, d)
            // A passive snapshot cannot cancel the active entry coordinator or confirm a command.
        }
    }

    func serverMigrated() {
        leave(); connection = Vault.load(); observed = [:]; feedback = nil
        if WKExtension.shared().applicationState == .active { enter(allowEntryWake: false) }
    }
    func paired(_ value: Connection) { if connection?.watch_id != value.watch_id || connection?.token != value.token { CommandDelivery.shared.clear(); WatchPodcast.shared.clear(); WatchFlightSync.clear() }; connection = value; WatchCompanion.shared.provision(); enter() }
    func forget() { WatchFlightSync.clear(); WatchPodcast.shared.clear(); CommandDelivery.shared.clear(); defaultTile.clear(); PanelSelectionStore(key: "watchPanelSelection").clear(); leave(); showingSettings = false; sessionTarget = nil; ExercisePlayer.shared.forget(); ObservationCache.shared.clear(); PushDiagnostics.shared.clear(); Vault.clear(); connection = nil; observed = [:]; feedback = nil }
}





