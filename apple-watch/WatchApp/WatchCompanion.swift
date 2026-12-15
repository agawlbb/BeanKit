import Foundation
import WatchConnectivity
import WatchKit
import BeanKitCore

extension Notification.Name { static let companionSnapshotSaved = Notification.Name("companionSnapshotSaved") }
extension Notification.Name { static let serverConnectionSaved = Notification.Name("serverConnectionSaved") }
extension Notification.Name { static let panelSelectionSaved = Notification.Name("panelSelectionSaved") }

@MainActor final class WatchCompanion: NSObject, WCSessionDelegate {
    static let shared = WatchCompanion()
    private var granting = false
    private var serverBootstrap: ServerBootstrap?
    private var serverPairing: Task<Void, Never>?
    private var queuedPairingCode: String?
    private func sendEnrollment(_ message: [String: Any], queued: Bool) {
        if queued { session.transferUserInfo(message) }
        if session.isReachable { session.sendMessage(message, replyHandler: { _ in }, errorHandler: { _ in }) }
    }
    private func serverReady(_ bootstrap: ServerBootstrap, _ connection: Connection) {
        sendEnrollment(["server_pair_complete": ["id": bootstrap.id, "url": bootstrap.url, "watch_id": connection.watch_id]], queued: false)
    }
    private func connectServer(_ raw: Data) {
        guard let decoded = try? JSONDecoder().decode(ServerBootstrap.self, from: raw),
              let bootstrap = try? decoded.validated() else { return }
        if bootstrap != serverBootstrap { serverPairing?.cancel(); serverPairing = nil; queuedPairingCode = nil; serverBootstrap = bootstrap }
        if let c = Vault.load(), (try? Connection.remoteAddress(c.remote_url)) == (try? Connection.remoteAddress(bootstrap.url)) {
            serverReady(bootstrap, c); return
        }
        guard serverPairing == nil else { return }
        let previous = Vault.load()
        let installationKey = "phoneWatchInstallation"
        let installation = previous?.watch_id ?? UserDefaults.standard.string(forKey: installationKey) ?? UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        UserDefaults.standard.set(installation, forKey: installationKey)
        serverPairing = Task {
            defer { if serverBootstrap == bootstrap { serverPairing = nil } }
            do {
                while !CommandDelivery.shared.canMigrateServer { try await Task.sleep(for: .seconds(5)) }
                _ = try await Pairing().run(address: bootstrap.url, progress: { _ in }, approval: { code, fingerprint in
                    guard self.serverBootstrap == bootstrap,
                          let request = try? PhoneEnrollment(bootstrap: bootstrap, code: code, fingerprint: fingerprint, installationID: installation, connection: previous),
                          let data = try? JSONEncoder().encode(request) else { return }
                    self.sendEnrollment(["server_pair_request": data], queued: self.queuedPairingCode != code)
                    self.queuedPairingCode = code
                }, prepareInstall: { next in
                    guard self.serverBootstrap == bootstrap, Vault.load() == previous,
                          CommandDelivery.shared.canMigrateServer, next.watch_id == installation else { throw ControlError.invalidConfiguration }
                    if let previous { try ExercisePlayer.shared.preserveLibrary(from: previous, to: next) }
                })
                guard self.serverBootstrap == bootstrap, let saved = Vault.load() else { return }
                CommandDelivery.shared.clear()
                PushNotifications.register(); PushNotifications.syncRegistration()
                self.provision()
                NotificationCenter.default.post(name: .serverConnectionSaved, object: nil)
                self.sendEnrollment(["server_pair_complete": ["id": bootstrap.id, "url": bootstrap.url, "watch_id": saved.watch_id]], queued: true)
            } catch { /* Keep old connection/library; next context or activation retries. */ }
        }
    }
    private var protectedEntities = Set<String>()
    func protectIntent(_ entity: String) { protectedEntities.insert(entity) }
    func beginEntry() { protectedEntities.removeAll() }
    private let session = WCSession.default
    private let panelSelections = PanelSelectionStore(key: "watchPanelSelection")
    private let tileVisibility = TileVisibilityStore(key: "watchTileVisibility")
    func selectDefault(_ entity: String, connection: Connection) {
        guard let selection = PanelSelection(entity: entity, connection: connection, source: "watch", after: panelSelections.load(connection)?.sentAtMS ?? 0),
              panelSelections.save(selection, connection: connection) else { return }
        publishDefault()
    }
    private func publishDefault() {
        guard session.activationState == .activated, let c = Vault.load(),
              let selection = panelSelections.load(c), selection.source == "watch",
              let raw = try? JSONEncoder().encode(selection) else { return }
        var context = session.applicationContext
        context["opening_panel"] = raw
        try? session.updateApplicationContext(context)
        let marker = "openingTileQueued." + c.watch_id
        if UserDefaults.standard.string(forKey: marker) != selection.updateID.uuidString {
            session.transferUserInfo(["opening_panel": raw])
            UserDefaults.standard.set(selection.updateID.uuidString, forKey: marker)
        }
        if session.isReachable { session.sendMessage(["opening_panel": raw], replyHandler: nil, errorHandler: nil) }
    }
    nonisolated private let deliveries = ConnectivityDrain()
    nonisolated private let musicInbox = BackgroundMusicInbox(root: BackgroundMusicInbox.applicationRoot)
    private var backgroundTasks: [WKWatchConnectivityRefreshBackgroundTask] = []
    private var pendingObservation: NSKeyValueObservation?
    private var activationObservation: NSKeyValueObservation?
    func start() {
        session.delegate = self
        pendingObservation = session.observe(\.hasContentPending, options: [.new]) { [weak self] _, _ in
            Task { @MainActor in self?.finishBackgroundTasks() }
        }
        activationObservation = session.observe(\.activationState, options: [.new]) { [weak self] _, _ in
            Task { @MainActor in self?.finishBackgroundTasks() }
        }
        session.activate()
        installBackgroundMusic()
    }
    func reconnect(_ task: WKWatchConnectivityRefreshBackgroundTask) {
        backgroundTasks.append(task)
        installBackgroundMusic()
        finishBackgroundTasks()
    }
    private func finishBackgroundTasks() {
        guard deliveries.canComplete(activated: session.activationState == .activated,
                                     hasContentPending: session.hasContentPending) else { return }
        let completed = backgroundTasks; backgroundTasks.removeAll()
        for task in completed { task.setTaskCompletedWithSnapshot(false) }
    }
    func requestLatest(completion: ((Bool) -> Void)? = nil) {
        if let c = Vault.load(), panelSelections.load(c) == nil, let entity = DefaultWatchTile().load(c) {
            selectDefault(entity, connection: c)
        }
        WatchMessageReads.shared.flush()
        installBackgroundMusic()
        ExercisePlayer.shared.connectivityReady()
        provision()
        if let c = Vault.load(), session.activationState == .activated {
            session.transferUserInfo(["watch_opened": true, "watch_id": c.watch_id, "panel": c.entity,
                                      "revision": c.revision ?? 0, "at_ms": Int(Date().timeIntervalSince1970 * 1000)])
        }
        guard session.activationState == .activated, session.isReachable else { return }
        session.sendMessage(["action": "latest"], replyHandler: { message in
            Task { @MainActor in
                self.receive(message, live: true)
                if let c = Vault.load(), message["podcast_watch_id"] as? String == c.watch_id,
                   let raw = message["podcast"] as? Data,
                   let playback = try? JSONDecoder().decode(PodcastSnapshot.self, from: raw) {
                    // The visible Podcast screen may have a state read in flight;
                    // its UI receipt guard must not hide this opening-only read.
                    let newer = (WatchPodcast.shared.snapshot?.sequence ?? -1) > playback.sequence
                    completion?(newer ? WatchPodcast.shared.isPlaying(for: c) : playback.playing)
                }
            }
        }, errorHandler: { _ in })
    }
    func requestOpeningPanel(completion: @escaping () -> Void) {
        guard let c = Vault.load(), session.activationState == .activated, session.isReachable else {
            completion(); return
        }
        session.sendMessage(["action": "opening_panel", "watch_id": c.watch_id], replyHandler: { message in
            Task { @MainActor in
                if let current = Vault.load(), current.watch_id == c.watch_id,
                   current.url == c.url, current.token == c.token { self.receive(message, live: true) }
                completion()
            }
        }, errorHandler: { _ in Task { @MainActor in completion() } })
    }
    func provision() {
        guard !granting, session.activationState == .activated, let c = Vault.load() else { return }
        // A credential is transferred only once per pairing. A relink request
        // explicitly resets this marker; routine wrist raises do no HA reads.
        let marker = "companionGranted." + c.watch_id
        guard !UserDefaults.standard.bool(forKey: marker) else { return }
        granting = true
        Task {
            defer { granting = false }
            do {
                var grant = try await Integration(c).request(["action": "companion_grant"])
                guard Vault.load()?.token == c.token else { return }
                grant["watch_id"] = c.watch_id
                let data = try JSONSerialization.data(withJSONObject: grant)
                _ = try JSONDecoder().decode(Connection.self, from: data).validated()
                session.transferUserInfo(["grant": data])
                UserDefaults.standard.set(true, forKey: marker)
            } catch { /* Companion can retry Link; direct watch commands remain independent. */ }
        }
    }
    private func receive(_ message: [String: Any], live: Bool = false) {
        if let ack = message["message_read_ack"] as? Data { WatchMessageReads.shared.acknowledge(ack); return }
        if let raw = message["server_bootstrap"] as? Data { connectServer(raw) }
        if serverPairing != nil { return }
        WatchPodcast.shared.receive(message, live: live)
        if let flight = message["flight_trip"] as? Data {
            WatchFlightSync.receive(flight, watchID: message["flight_watch_id"] as? String)
        }
        if message["action"] as? String == "link", let c = Vault.load() {
            UserDefaults.standard.removeObject(forKey: "companionGranted." + c.watch_id); provision()
        }
        if let data = message["snapshot"] as? Data { applySnapshot(data) }
        if let raw = message["tile_visibility"] as? Data, let c = Vault.load(),
           let value = try? JSONDecoder().decode(TileVisibility.self, from: raw) { tileVisibility.save(value, connection: c) }
        if let raw = message["opening_panel"] as? Data, let c = Vault.load(),
           let selection = try? JSONDecoder().decode(PanelSelection.self, from: raw),
           panelSelections.save(selection, connection: c) {
            DefaultWatchTile().save(selection.entity, connection: c)
            if !selection.defaultOnly { NotificationCenter.default.post(name: .panelSelectionSaved, object: selection) }
        }
        if let raw = message["playlist"] as? Data,
           let manifest = try? JSONDecoder().decode(OfflinePlaylist.self, from: raw) {
            ExercisePlayer.shared.receive(manifest)
        }
    }
    private func applySnapshot(_ data: Data) {
        guard let snapshot = try? JSONDecoder().decode(CompanionSnapshot.self, from: data), let c = Vault.load() else { return }
            let key = "companionSequence." + c.watch_id
            guard snapshot.sequence > UserDefaults.standard.integer(forKey: key),
                  let next = try? snapshot.resolved(for: c),
                  (next.revision ?? 0) >= (c.revision ?? 0) else { return }
            do {
                ExercisePlayer.shared.stopIfTargetChanged(next)
                try Vault.save(next)
                for d in next.devices where !protectedEntities.contains(d.entity) {
                    if let raw = snapshot.states[d.entity], let state = try JSONSerialization.jsonObject(with: raw) as? [String: Any] {
                        ObservationCache.shared.save(state, connection: next, device: d)
                    }
                }
                UserDefaults.standard.set(snapshot.sequence, forKey: key)
                PushDiagnostics.shared.record("watch_saved", connection: next, updateID: snapshot.updateID)
                NotificationCenter.default.post(name: .companionSnapshotSaved, object: snapshot)
                session.transferUserInfo(["watch_saved": snapshot.sequence, "update_id": snapshot.updateID ?? "", "watch_id": c.watch_id])
            } catch { }
    }
    nonisolated func session(_ session: WCSession, activationDidCompleteWith activationState: WCSessionActivationState, error: Error?) {
        deliveries.begin()
        Task { @MainActor in
            defer { deliveries.end(); finishBackgroundTasks() }
            if CompanionContext.isAlarm(session.receivedApplicationContext) {
                _ = await AlarmConnectivity.shared.receive(session.receivedApplicationContext)
            }
            self.receive(session.receivedApplicationContext)
            self.installBackgroundMusic(); self.provision()
            if activationState == .activated { self.publishDefault(); WatchMessageReads.shared.flush(); await AlarmConnectivity.shared.reconnect() }
            if WKExtension.shared().applicationState == .active { self.requestLatest() }
        }
    }
    nonisolated func sessionReachabilityDidChange(_ session: WCSession) {
        deliveries.begin()
        Task { @MainActor in
            defer { deliveries.end(); finishBackgroundTasks() }
            guard session.isReachable else { return }
            self.publishDefault()
            WatchMessageReads.shared.flush()
            await AlarmConnectivity.shared.reconnect()
            if WKExtension.shared().applicationState == .active { self.requestLatest() }
        }
    }
    nonisolated private func deliver(_ message: [String: Any], live: Bool = false) {
        deliveries.begin()
        Task { @MainActor in
            defer { deliveries.end(); finishBackgroundTasks() }
            if CompanionContext.isAlarm(message) { _ = await AlarmConnectivity.shared.receive(message) }
            receive(message, live: live)
        }
    }
    nonisolated func session(_ session: WCSession, didReceiveApplicationContext applicationContext: [String: Any]) { deliver(applicationContext) }
    nonisolated func session(_ session: WCSession, didReceiveUserInfo userInfo: [String: Any]) { deliver(userInfo) }
    nonisolated func session(_ session: WCSession, didReceiveMessage message: [String: Any]) { deliver(message, live: true) }
    nonisolated func session(_ session: WCSession, didReceiveMessage message: [String: Any],
                             replyHandler: @escaping ([String: Any]) -> Void) {
        deliveries.begin()
        Task { @MainActor in
            defer { deliveries.end(); finishBackgroundTasks() }
            if CompanionContext.isAlarm(message) {
                replyHandler(await AlarmConnectivity.shared.receive(message))
            } else {
                receive(message, live: true)
                replyHandler(["received": true])
            }
        }
    }

    private func installBackgroundMusic() {
        // Runs during a WC background wake as well as launch/activation. No
        // applicationState/isReachable gate: receipt is already local on disk.
        // Wait for session activation so installation can enqueue its receipt.
        guard session.activationState == .activated else { return }
        musicInbox.installPending { delivery, file in
            ExercisePlayer.shared.receiveFile(file, manifest: delivery.playlist, name: delivery.fileName)
        }
    }
    nonisolated func session(_ session: WCSession, didReceive file: WCSessionFile) {
        guard let raw = file.metadata?["playlist"] as? Data,
              let manifest = try? JSONDecoder().decode(OfflinePlaylist.self, from: raw),
              let name = file.metadata?["file"] as? String else { return }
        deliveries.begin()
        do {
            // Persist before returning to WCSession. A later suspension or
            // process termination cannot orphan bytes from their manifest.
            try musicInbox.enqueue(file: file.fileURL, playlist: manifest, fileName: name)
            Task { @MainActor in
                defer { deliveries.end(); finishBackgroundTasks() }
                installBackgroundMusic()
            }
        } catch {
            Task { @MainActor in
                defer { deliveries.end(); finishBackgroundTasks() }
                ExercisePlayer.shared.backgroundMusicFailed(manifest, error: error)
            }
        }
    }
}
