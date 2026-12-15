import Foundation
import SwiftUI
import WatchConnectivity
import BackgroundTasks
import UserNotifications
import BeanKitCore

@MainActor final class PhoneModel: NSObject, ObservableObject, WCSessionDelegate {
    static let shared = PhoneModel()
    @Published private(set) var connection = Vault.load()
    @Published var settings = CompanionSettings()
    @Published private var inbox = MessageInbox()
    var messages: [AppMessage] { inbox.messages }
    var unreadCount: Int { inbox.unreadCount }
    func isUnread(_ id: String) -> Bool { inbox.isUnread(id) }
    @Published var selectedMessage: AppMessage?
    @Published var error = ""
    @Published private(set) var flightSyncPaired = PhoneFlightSync.shared.paired
    @Published private(set) var reachable = false
    @Published private(set) var refreshedAt: Date?
    @Published private(set) var watchSequence = 0
    @Published private(set) var events: [String] = []
    @Published private(set) var refreshing = false
    var pushToken: String?
    private let session = WCSession.default
    private var snapshot: CompanionSnapshot?
    private var foregroundWork: Task<Void, Never>?
    private var messageExpiry: Task<Void, Never>?
    private var publicationID = UUID()
    private let panelSelections = PanelSelectionStore(key: "phonePanelSelection")
    private let tileVisibility = TileVisibilityStore(key: "phoneTileVisibility")
    @Published private(set) var tilePreferenceVersion = 0
    private var enrolling = Set<String>()
    private var linkingServerWatch = false
    private var awaitingServerWatch: Bool {
        guard let bootstrap = ServerSettings.shared.bootstrap else { return false }
        return (try? connection.flatMap { try Connection.remoteAddress($0.remote_url) }) != (try? Connection.remoteAddress(bootstrap.url))
    }
    private var outbox: [[String: Any]] = []
    @Published private(set) var saving = false
    private var defaults: UserDefaults { .standard }
    override private init() {
        super.init()
        if let c = connection { settings = c.companion_settings ?? CompanionSettings() }
        if let raw = defaults.data(forKey: "phoneSnapshot"), let saved = try? JSONDecoder().decode(CompanionSnapshot.self, from: raw),
           let c = connection, (try? saved.resolved(for: c)) != nil { snapshot = saved; refreshedAt = Date(timeIntervalSince1970: Double(saved.atMS) / 1000) }
        restoreMessages()
        expireMessages()
        events = defaults.stringArray(forKey: "phoneEvents") ?? []
        outbox = defaults.array(forKey: "phoneReceipts") as? [[String: Any]] ?? []
        #if DEBUG && targetEnvironment(simulator)
        if ProcessInfo.processInfo.arguments.contains("--preview-companion") {
            let json = """
            {"url":"https://example.invalid","token":"\(String(repeating: "a", count: 64))","watch_id":"\(String(repeating: "b", count: 32))","entity":"panel.driving","companion":true,"devices":[{"entity":"panel.driving","title":"Driving"},{"entity":"panel.exercise","title":"Exercise"},{"entity":"fan.office","title":"Office fan"}]}
            """
            connection = try? JSONDecoder().decode(Connection.self, from: Data(json.utf8)).validated()
            settings = CompanionSettings(order: ["fan.office", "panel.driving", "panel.exercise"])
            if ProcessInfo.processInfo.arguments.contains("--preview-messages"), let c = connection {
                let sample = AppMessage(id: "preview-message", title: "Sample message", message: "Synthetic message for navigation checks.", atMS: messageTime)
                inbox = (try? MessageNotifications.store?.transaction { state in
                    state = MessageStore.State(); state.watchID = c.watch_id
                    state.inbox.receive(sample, now: messageTime)
                    return state.inbox
                }) ?? MessageInbox()
            }
            return
        }
        #endif
        session.delegate = self; session.activate()
    }
    func foreground() {
        publish()
        expireMessages(); updateBadge()
        Task { await PodcastPlayer.shared.refresh() }
        #if DEBUG && targetEnvironment(simulator)
        if ProcessInfo.processInfo.arguments.contains("--preview-companion") { return }
        #endif
        foregroundWork?.cancel()
        foregroundWork = Task {
            let center = UNUserNotificationCenter.current()
            let authorization = await center.notificationSettings().authorizationStatus
            if [.authorized, .provisional].contains(authorization), !defaults.bool(forKey: "messageBadgeAuthorizationRequested") {
                if (try? await center.requestAuthorization(options: [.alert, .sound, .badge])) != nil {
                    defaults.set(true, forKey: "messageBadgeAuthorizationRequested")
                }
            }
            await loadDeliveredMessages()
            updateBadge()
            await registerPush()
            guard !Task.isCancelled else { return }
            PhoneRefresh.shared.start()
        }
    }
    private func scheduleMessageExpiry() {
        messageExpiry?.cancel()
        guard let deadline = inbox.messages.compactMap({ inbox.readAt[$0.id].map { $0 + MessageInbox.lifetimeMS } }).min() else { return }
        messageExpiry = Task {
            do { try await Task.sleep(for: .milliseconds(max(0, deadline - messageTime))) } catch { return }
            expireMessages()
        }
    }
    private var messageTime: Int64 { Int64(Date().timeIntervalSince1970 * 1000) }
    private var badgeTask: Task<Void, Never>?
    private func restoreMessages() {
        guard let store = MessageNotifications.store else { error = "Message storage unavailable"; return }
        do {
            inbox = try store.transaction { state in
                if state.watchID != connection?.watch_id {
                    state = MessageStore.State(); state.watchID = connection?.watch_id
                }
                if connection != nil, let raw = defaults.data(forKey: "phoneMessages"),
                   let saved = try? JSONDecoder().decode([AppMessage].self, from: raw) {
                    let deleted = defaults.dictionary(forKey: "phoneMessageDismissals") as? [String: Int64] ?? [:]
                    state.inbox = MessageInbox(messages: state.inbox.messages,
                        dismissed: state.inbox.dismissed.merging(deleted) { first, _ in first }, readAt: state.inbox.readAt)
                    for message in saved {
                        _ = state.inbox.receive(message, now: messageTime)
                        state.inbox.markRead(message.id, at: messageTime, now: messageTime)
                    }
                }
                state.inbox.expire(now: messageTime)
                return state.inbox
            }
            defaults.removeObject(forKey: "phoneMessages"); defaults.removeObject(forKey: "phoneMessageDismissals")
            updateBadge(); scheduleMessageExpiry()
        } catch { self.error = "Messages unavailable" }
    }
    @discardableResult private func changeMessages(_ change: (inout MessageInbox) -> Void) -> Bool {
        guard let store = MessageNotifications.store else { return false }
        do {
            let updated = try store.transaction { state -> MessageInbox in
                guard state.watchID == connection?.watch_id else { throw ControlError.invalidConfiguration }
                change(&state.inbox)
                state.inbox.expire(now: messageTime)
                return state.inbox
            }
            if updated != inbox { inbox = updated; updateBadge() }
            scheduleMessageExpiry()
            if let selectedMessage, !messages.contains(where: { $0.id == selectedMessage.id }) { self.selectedMessage = nil }
            return true
        } catch { self.error = "Messages unavailable"; return false }
    }
    private func updateBadge() {
        let previous = badgeTask
        badgeTask = Task {
            await previous?.value
            let center = UNUserNotificationCenter.current()
            var count = unreadCount
            while !Task.isCancelled {
                try? await center.setBadgeCount(count)
                guard !Task.isCancelled else { return }
                let currentWatch = connection?.watch_id
                let latest = (try? MessageNotifications.store?.transaction {
                    $0.watchID == currentWatch ? $0.inbox.unreadCount : 0
                }) ?? unreadCount
                if latest == count { return }
                count = latest
            }
        }
    }
    private func clearMessages() {
        UNUserNotificationCenter.current().removeAllDeliveredNotifications()
        inbox = MessageInbox(); selectedMessage = nil
        do {
            try MessageNotifications.store?.transaction { state in
                state = MessageStore.State(); state.acceptAfterMS = messageTime
            }
        } catch { self.error = "Message reset failed" }
        updateBadge()
        defaults.removeObject(forKey: "phoneMessageDismissals")
    }
    func dismissMessage(_ id: String) {
        guard let original = connection else { return }
        guard changeMessages({ $0.dismiss(id, now: messageTime) }) else { return }
        if selectedMessage?.id == id { selectedMessage = nil }
        Task { await removeDeliveredMessages([id], original: original) }
    }
    func expireMessages() {
        let before = Set(messages.map(\.id))
        _ = changeMessages { $0.expire(now: messageTime) }
        let ids = before.subtracting(messages.map(\.id))
        if !ids.isEmpty, let original = connection { Task { await removeDeliveredMessages(ids, original: original) } }
    }
    func markMessageRead(_ id: String, at: Int64? = nil) {
        _ = changeMessages { $0.markRead(id, at: at ?? messageTime, now: messageTime) }
    }
    func markAllMessagesRead() {
        guard unreadCount > 0 else { return }
        let now = messageTime
        _ = changeMessages { $0.markAllRead(at: now) }
    }
    private func receiveMessageRead(_ data: Data) -> Bool {
        guard let receipt = try? JSONDecoder().decode(MessageReadReceipt.self, from: data),
              receipt.matches(watchID: connection?.watch_id),
              changeMessages({ $0.markRead(receipt.id, at: receipt.readAtMS, now: messageTime) }) else { return false }
        if let c = connection { Task { await removeDeliveredMessages([receipt.id], original: c) } }
        if session.activationState == .activated {
            session.transferUserInfo(["message_read_ack": data])
        }
        return true
    }
    @discardableResult func receiveNotification(_ content: UNNotificationContent, deliveredAt: Date = Date(), open: Bool = false) -> Bool {
        guard let (watch, message) = MessageNotifications.message(content, deliveredAt: deliveredAt),
              watch == connection?.watch_id, let store = MessageNotifications.store,
              (try? store.transaction { $0.watchID == watch && message.at_ms >= $0.acceptAfterMS }) == true else { return false }
        var accepted = false
        guard changeMessages({ accepted = $0.receive(message, now: messageTime) }) else { return false }
        if open, accepted { selectedMessage = messages.first { $0.id == message.id } }
        return accepted
    }
    private func removeDeliveredMessages(_ ids: Set<String>, original: Connection) async {
        let center = UNUserNotificationCenter.current()
        let delivered = await center.deliveredNotifications()
        guard connection?.watch_id == original.watch_id, connection?.token == original.token else { return }
        let identifiers = delivered.compactMap { notification -> String? in
            guard let hint = notification.request.content.userInfo["fancontrol"] as? [String: Any],
                  hint["watch_id"] as? String == original.watch_id,
                  let id = hint["update_id"] as? String, ids.contains(id) else { return nil }
            return notification.request.identifier
        }
        center.removeDeliveredNotifications(withIdentifiers: identifiers)
    }
    private func loadDeliveredMessages() async {
        expireMessages()
        guard let original = connection else { return }
        let center = UNUserNotificationCenter.current()
        let notifications = await center.deliveredNotifications()
        guard connection?.watch_id == original.watch_id, connection?.token == original.token else { return }
        var removed: [String] = []
        for notification in notifications {
            guard let hint = notification.request.content.userInfo["fancontrol"] as? [String: Any],
                  hint["notification"] as? Bool == true, hint["watch_id"] as? String == original.watch_id else { continue }
            if !receiveNotification(notification.request.content, deliveredAt: notification.date) { removed.append(notification.request.identifier) }
        }
        center.removeDeliveredNotifications(withIdentifiers: removed)
    }
    func background() {
        PodcastPlayer.shared.suspend()
        foregroundWork?.cancel(); foregroundWork = nil
        PhoneRefresh.shared.stop()
        messageExpiry?.cancel(); messageExpiry = nil
        BGTaskScheduler.shared.cancel(taskRequestWithIdentifier: PhoneDelegate.refreshID)
    }
    func installServerGrant(_ grant: [String: Any]) throws {
        let data = try JSONSerialization.data(withJSONObject: grant)
        let next = try JSONDecoder().decode(Connection.self, from: data).validated()
        guard next.companion == true else { throw ControlError.invalidConfiguration }
        receive(["grant": data])
        guard connection?.token == next.token else { throw ControlError.invalidConfiguration }
    }
    func serverRevoked(_ watchID: String) {
        guard connection?.watch_id == watchID else { return }
        panelSelections.clear()
        foregroundWork?.cancel(); connection = nil; snapshot = nil; Vault.clear()
        PhoneFlightSync.shared.forget(); flightSyncPaired = false
        clearMessages(); publish()
    }
    func link() {
        guard session.activationState == .activated, session.isReachable else { error = "Open BeanKit on your watch."; return }
        session.sendMessage(["action": "link"], replyHandler: nil, errorHandler: { _ in Task { @MainActor in self.error = "Watch unavailable" } })
    }
    func unlink() {
        guard let c = connection else { return }
        Task {
            do {
                _ = try await Integration(c).request(["action": "companion_unlink"])
                guard connection?.token == c.token else { return }
                panelSelections.clear()
                foregroundWork?.cancel(); connection = nil; flightSyncPaired = false; snapshot = nil; outbox = []; events = []; watchSequence = 0; refreshedAt = nil
                PhoneFlightSync.shared.forget(); clearMessages(); PhoneLibrary.shared.targetChanged(); PodcastPlayer.shared.pairingChanged()
                Vault.clear()
                for key in ["phoneSnapshot", "phoneReceipts", "phoneEvents", "phoneMessages", "phoneMessageDismissals"] { defaults.removeObject(forKey: key) }
                for transfer in session.outstandingFileTransfers { transfer.cancel() }
                for transfer in session.outstandingUserInfoTransfers where !CompanionContext.isAlarm(transfer.userInfo) { transfer.cancel() }
                try? session.updateApplicationContext(CompanionContext.replacingBeanKit([:], in: session.applicationContext))
            } catch { if connection?.token == c.token { self.error = "Unlink not confirmed. Try again." } }
        }
    }
    func registerPush() async {
        guard !awaitingServerWatch else { return }
        guard let c = connection, let pushToken,
              let environment = Bundle.main.object(forInfoDictionaryKey: "FanControlAPNSEnvironment") as? String else { return }
        do { _ = try await Integration(c).request(["action": "companion_push_register", "device_token": pushToken, "environment": environment == "development" ? "sandbox" : "production"]) }
        catch { if connection?.token == c.token, !Task.isCancelled { record("phone_failed"); self.error = "Push registration not confirmed" } }
    }
    @discardableResult func refresh(updateID: String? = nil, visible: Bool = false) async -> Bool {
        guard !awaitingServerWatch else { error = "Open BeanKit on your watch to finish connecting."; return false }
        guard let original = connection, !refreshing, !saving else { return false }
        refreshing = true; defer { refreshing = false }
        do {
            let response = try await Integration(original).request(["action": "companion_snapshot", "visible": visible])
            try Task.checkCancellation()
            guard connection?.token == original.token else { return false }
            let next = try CompanionSnapshot(response: response, connection: original, updateID: updateID)
            try install(next, original: original)
            record("phone_saved", updateID: updateID)
            await flushReceipts()
            return true
        } catch {
            guard connection?.token == original.token, !Task.isCancelled else { return false }
            record("phone_failed", updateID: updateID)
            self.error = "BeanKit server unavailable"
            await flushReceipts()
            return false
        }
    }
    func refreshHint(_ hint: [String: Any]) async -> Bool {
        guard let original = connection, hint["watch_id"] as? String == original.watch_id else { return false }
        let versions = hint["versions"] as? [String: Int64]
        let topics = versions.map { Set($0.keys) } ?? ["configuration", "flights"]
        var applied: [String: Int64] = [:]
        var success = false
        if topics.contains("configuration") {
            let refreshed = await refresh(updateID: hint["update_id"] as? String)
            success = refreshed || success
            if refreshed, let version = versions?["configuration"] { applied["configuration"] = version }
        }
        if topics.contains("flights") {
            let refreshed = await refreshFlights()
            success = refreshed || success
            if refreshed, let version = versions?["flights"] { applied["flights"] = version }
        }
        if !applied.isEmpty, connection?.token == original.token {
            _ = try? await Integration(original).request(["action": "refresh_ack", "versions": applied])
        }
        return success
    }
    private func install(_ next: CompanionSnapshot, original: Connection) throws {
        if let old = snapshot, old.watchID == next.watchID, old.sequence >= next.sequence { return }
        let c = try next.resolved(for: original)
        guard (c.revision ?? 0) >= (connection?.revision ?? 0) else { return }
        try Vault.save(c)
        defaults.set(try JSONEncoder().encode(next), forKey: "phoneSnapshot")
        connection = c; snapshot = next; settings = c.companion_settings ?? CompanionSettings()
        refreshedAt = Date(timeIntervalSince1970: Double(next.atMS) / 1000); error = ""
        publish()
    }
    @discardableResult func refreshFlights() async -> Bool {
        guard !awaitingServerWatch else { return false }
        let success = await PhoneFlightSync.shared.refresh()
        if success { flightSyncPaired = PhoneFlightSync.shared.paired; publish() }
        return success
    }
    func saveSettings() {
        guard let original = connection, !saving else { return }
        var value = settings
        value.order = value.ordered(original.devices.map(\.entity))
        saving = true
        Task {
            defer { saving = false }
            do {
                let raw = try JSONSerialization.jsonObject(with: JSONEncoder().encode(value))
                let response = try await Integration(original).request(["action": "companion_settings", "revision": original.revision ?? 0, "settings": raw])
                guard connection?.token == original.token else { return }
                let next = try CompanionSnapshot(response: response, connection: original)
                try install(next, original: original)
            } catch {
                guard connection?.token == original.token else { return }
                settings = connection?.companion_settings ?? CompanionSettings()
                self.error = "Settings not confirmed. Refresh to check."
            }
        }
    }
    @Published var podcastIndex: Int? = UserDefaults.standard.object(forKey: "podcastIndex") as? Int
    private var allTiles: [String] { PodcastTile.order(devices: orderedDevices.map(\.entity), index: podcastIndex) }
    private var hiddenTiles: Set<String> { connection.flatMap { tileVisibility.load($0)?.hidden } ?? [] }
    var orderedTiles: [String] { WatchTiles.included(allTiles, hidden: hiddenTiles) }
    var availableTiles: [String] { allTiles.filter { hiddenTiles.contains($0) } }
    var openingTile: String? { connection.flatMap { panelSelections.load($0)?.entity } }
    func tileID(_ entity: String) -> String { connection.flatMap { WatchTiles.id(for: entity, connection: $0) } ?? entity }
    func selectOpeningTile(_ entity: String) {
        guard let c = connection, let selection = PanelSelection(entity: entity, connection: c, source: "phone", after: panelSelections.load(c)?.sentAtMS ?? 0),
              panelSelections.save(selection, connection: c) else { return }
        tilePreferenceVersion += 1; publish()
    }
    func setTileIncluded(_ entity: String, included: Bool) {
        guard let c = connection, allTiles.contains(entity), !saving else { return }
        var hidden = hiddenTiles
        if included { hidden.remove(entity) } else { hidden.insert(entity) }
        let revision = max(messageTime, (tileVisibility.load(c)?.revision ?? 0) + 1)
        guard tileVisibility.save(TileVisibility(connection: c, hidden: hidden, revision: revision), connection: c) else { return }
        tilePreferenceVersion += 1
        if included { applyTileOrder(orderedTiles.filter { $0 != entity } + [entity]) }
        publish()
    }
    func moveTiles(_ indices: IndexSet, to destination: Int) {
        var tiles = orderedTiles; tiles.move(fromOffsets: indices, toOffset: destination)
        applyTileOrder(tiles)
    }
    private func applyTileOrder(_ visible: [String]) {
        let tiles = visible + allTiles.filter { !visible.contains($0) }
        podcastIndex = tiles.firstIndex(of: PodcastTile.id)
        defaults.set(podcastIndex, forKey: "podcastIndex")
        let devices = tiles.filter { $0 != PodcastTile.id }
        if devices != orderedDevices.map(\.entity) { settings.order = devices; saveSettings() }
        publish()
    }
    var orderedDevices: [Device] {
        guard let c = connection else { return [] }
        return settings.ordered(c.devices.map(\.entity)).compactMap { id in c.devices.first { $0.entity == id } }
    }
    func move(_ indices: IndexSet, to destination: Int) {
        var order = orderedDevices.map(\.entity); order.move(fromOffsets: indices, toOffset: destination)
        settings.order = order; saveSettings()
    }
    private func payload() -> [String: Any] {
        var value: [String: Any] = [:]
        if let bootstrap = ServerSettings.shared.bootstrap { value["server_bootstrap"] = try? JSONEncoder().encode(bootstrap) }
        if awaitingServerWatch { return value }
        if let snapshot, let raw = try? JSONEncoder().encode(snapshot) { value["snapshot"] = raw }
        if let manifest = PhoneLibrary.shared.manifest, manifest.watchID == connection?.watch_id,
           let raw = try? JSONEncoder().encode(manifest) { value["playlist"] = raw }
        if let c = connection {
            if let selection = panelSelections.load(c) {
                value["opening_panel"] = try? JSONEncoder().encode(selection)
            }
            if let visibility = tileVisibility.load(c) { value["tile_visibility"] = try? JSONEncoder().encode(visibility) }
            value["flight_trip"] = PhoneFlightSync.shared.snapshot(watchID: c.watch_id)
            value["flight_watch_id"] = c.watch_id
            value["podcast"] = try? JSONEncoder().encode(PodcastPlayer.shared.snapshot())
            value["podcast_watch_id"] = c.watch_id
            value["podcast_index"] = podcastIndex ?? orderedDevices.count
        }
        return value
    }
    func publish() {
        guard session.activationState == .activated, session.isPaired, session.isWatchAppInstalled else { return }
        let c = connection
        let value = payload()
        let ticket = UUID(); publicationID = ticket
        do { try session.updateApplicationContext(CompanionContext.replacingBeanKit(value, in: session.applicationContext)) }
        catch {
            let failure = error as NSError
            self.error = "Watch update failed (\(failure.domain) \(failure.code))."
        }
        // A context failure must not prevent delivery on a reachable live link.
        if session.isReachable {
            session.sendMessage(value, replyHandler: nil, errorHandler: { error in
                Task { @MainActor in
                    guard self.publicationID == ticket, self.connection?.token == c?.token else { return }
                    let failure = error as NSError
                    self.error = "Watch update failed (\(failure.domain) \(failure.code))."
                }
            })
        }
    }

    @discardableResult func receivePanelSelection(_ hint: [String: Any]) -> Bool {
        guard !awaitingServerWatch, let c = connection,
              let selection = PanelSelection(hint: hint, connection: c),
              panelSelections.save(selection, connection: c) else { return false }
        tilePreferenceVersion += 1; publish()
        return true
    }
    func record(_ phase: String, updateID: String? = nil) {
        guard let c = connection else { return }
        let at = Int(Date().timeIntervalSince1970 * 1000)
        var event: [String: Any] = ["id": UUID().uuidString.lowercased(), "phase": phase, "at_ms": at, "panel": c.entity, "revision": c.revision ?? 0, "watch_id": c.watch_id]
        if let updateID { event["update_id"] = updateID }
        outbox.append(event); outbox = Array(outbox.suffix(120)); defaults.set(outbox, forKey: "phoneReceipts")
        events.append("\(Date().formatted(date: .omitted, time: .standard)) · \(phase)")
        events = Array(events.suffix(120)); defaults.set(events, forKey: "phoneEvents")
    }
    private func flushReceipts() async {
        guard let c = connection, !outbox.isEmpty else { return }
        let batch = Array(outbox.prefix(12))
        guard let result = try? await Integration(c).request(["action": "push_receipts", "events": batch]) else { return }
        let acknowledged = Set((result["recorded"] as? [String] ?? []) + (result["discarded"] as? [String] ?? []))
        outbox.removeAll { acknowledged.contains($0["id"] as? String ?? "") }; defaults.set(outbox, forKey: "phoneReceipts")
    }
    private func receive(_ value: [String: Any]) {
        if let raw = value["opening_panel"] as? Data, let c = connection,
           let selection = try? JSONDecoder().decode(PanelSelection.self, from: raw), selection.source == "watch",
           panelSelections.save(selection, connection: c) { tilePreferenceVersion += 1; publish() }
        if let read = value["message_read"] as? Data { _ = receiveMessageRead(read); return }
        if let raw = value["server_pair_request"] as? Data { approveServerWatch(raw) }
        if let ready = value["server_pair_complete"] as? [String: String] { finishServerWatch(ready) }
        if let grant = value["grant"] as? Data, let c = try? JSONDecoder().decode(Connection.self, from: grant).validated(), c.companion == true {
            if let bootstrap = ServerSettings.shared.bootstrap,
               (try? Connection.remoteAddress(c.remote_url)) != (try? Connection.remoteAddress(bootstrap.url)) { return }
            do {
                if connection?.token != c.token {
                    let preserveMusic = connection?.watch_id == c.watch_id && ServerSettings.shared.bootstrap != nil
                    flightSyncPaired = false; snapshot = nil; outbox = []; events = []; watchSequence = 0; refreshedAt = nil
                    PhoneFlightSync.shared.forget(); clearMessages()
                    if !preserveMusic { PhoneLibrary.shared.targetChanged(); PodcastPlayer.shared.pairingChanged() }
                    for key in ["phoneSnapshot", "phoneReceipts", "phoneEvents", "phoneMessages", "phoneMessageDismissals"] { defaults.removeObject(forKey: key) }
                }
                try Vault.save(c); connection = c; settings = c.companion_settings ?? CompanionSettings(); error = ""
                do {
                    try MessageNotifications.store?.transaction { state in
                        if state.watchID != c.watch_id { state.watchID = c.watch_id; state.acceptAfterMS = messageTime }
                    }
                } catch { self.error = "Message storage unavailable" }
                Task { await registerPush(); _ = await refresh(); PhoneRefresh.shared.restartIfActive() }
            } catch { self.error = "Link failed" }
        }
        guard value["watch_id"] as? String == connection?.watch_id else { return }
        if value["watch_opened"] as? Bool == true {
            record("watch_opened")
            // Preserve the watch's actual first-display panel and time separately
            // from the phone's newer cached selection.
            if let last = outbox.indices.last {
                outbox[last]["panel"] = value["panel"] as? String ?? ""
                outbox[last]["revision"] = value["revision"] as? Int ?? 0
                outbox[last]["at_ms"] = value["at_ms"] as? Int ?? outbox[last]["at_ms"]
                defaults.set(outbox, forKey: "phoneReceipts")
            }
        }
        if let seq = value["watch_saved"] as? Int {
            watchSequence = max(watchSequence, seq)
            let update = (value["update_id"] as? String).flatMap { UUID(uuidString: $0)?.uuidString.lowercased() }
            record("watch_saved", updateID: update)
            Task { await flushReceipts() }
        }
        if value["music_sync_requested"] as? Bool == true { PhoneLibrary.shared.sync() }
        if let id = value["music_sync_failure"] as? String, let reason = value["reason"] as? String {
            PhoneLibrary.shared.watchFailed(id, message: reason)
        }
        if let id = value["playlist_saved"] as? String { PhoneLibrary.shared.acknowledge(id) }
    }
    private func approveServerWatch(_ raw: Data) {
        guard raw.count <= 65536, let expected = ServerSettings.shared.bootstrap,
              var request = try? JSONDecoder().decode(PhoneEnrollment.self, from: raw).validated(for: expected),
              enrolling.insert(request.code).inserted else { return }
        if connection?.watch_id == request.installation_id {
            let entities = request.configuration.entities + request.configuration.panels.map { "panel." + $0.id }
            request.configuration.settings = CompanionSettings(order: settings.ordered(entities), headset: settings.headset)
        }
        Task {
            defer { enrolling.remove(request.code) }
            do {
                let body = try JSONSerialization.jsonObject(with: JSONEncoder().encode(request)) as! [String: Any]
                _ = try await ServerSettings.shared.request("pair_phone", body)
            } catch { self.error = "Watch connection could not be approved. Open BeanKit on both devices to retry." }
        }
    }
    private func finishServerWatch(_ ready: [String: String]) {
        guard let expected = ServerSettings.shared.bootstrap, ready["id"] == expected.id,
              ready["url"] == expected.url, let watch = ready["watch_id"],
              !(connection?.watch_id == watch && !awaitingServerWatch), !linkingServerWatch else { return }
        linkingServerWatch = true
        Task {
            defer { linkingServerWatch = false }
            do {
                let grant = try await ServerSettings.shared.request("link", ["watch_id": watch])
                guard ServerSettings.shared.bootstrap == expected else { return }
                try installServerGrant(grant)
                await ServerSettings.shared.reload(); publish()
            } catch { self.error = "Watch connected; phone link could not finish. Open BeanKit on both devices to retry." }
        }
    }
    nonisolated func session(_ session: WCSession, activationDidCompleteWith activationState: WCSessionActivationState, error: Error?) {
        Task { @MainActor in
            self.reachable = session.isReachable
            self.publish()
            if CompanionContext.isAlarm(session.receivedApplicationContext) {
                _ = await AlarmConnectivity.shared.receive(session.receivedApplicationContext)
            }
            if activationState == .activated { await AlarmConnectivity.shared.reconnect() }
        }
    }
    nonisolated func session(_ session: WCSession, didFinish fileTransfer: WCSessionFileTransfer, error: Error?) {
        Task { @MainActor in PhoneLibrary.shared.transferFinished(fileTransfer, error: error) }
    }
    nonisolated func sessionReachabilityDidChange(_ session: WCSession) {
        Task { @MainActor in
            self.reachable = session.isReachable
            if self.reachable { self.publish(); await AlarmConnectivity.shared.reconnect() }
        }
    }
    nonisolated func sessionDidBecomeInactive(_ session: WCSession) { }
    nonisolated func sessionDidDeactivate(_ session: WCSession) {
        Task { @MainActor in
            self.panelSelections.clear()
            Vault.clear(); self.connection = nil; self.snapshot = nil; self.outbox = []; self.settings = CompanionSettings()
            self.events = []; self.watchSequence = 0; self.refreshedAt = nil; PhoneLibrary.shared.targetChanged(); PodcastPlayer.shared.pairingChanged()
            PhoneFlightSync.shared.forget(); self.flightSyncPaired = false
            self.clearMessages(); self.defaults.removeObject(forKey: "phoneMessages"); self.defaults.removeObject(forKey: "phoneMessageDismissals"); self.defaults.removeObject(forKey: "phoneSnapshot"); self.defaults.removeObject(forKey: "phoneReceipts"); self.defaults.removeObject(forKey: "phoneEvents")
            session.activate()
        }
    }
    nonisolated func session(_ session: WCSession, didReceiveUserInfo userInfo: [String: Any]) {
        Task { @MainActor in
            if CompanionContext.isAlarm(userInfo) { _ = await AlarmConnectivity.shared.receive(userInfo) }
            self.receive(userInfo)
        }
    }
    nonisolated func session(_ session: WCSession, didReceiveApplicationContext context: [String: Any]) {
        Task { @MainActor in
            if CompanionContext.isAlarm(context) { _ = await AlarmConnectivity.shared.receive(context) }
            self.receive(context)
        }
    }
    nonisolated func session(_ session: WCSession, didReceiveMessage message: [String: Any], replyHandler: @escaping ([String: Any]) -> Void) {
        Task { @MainActor in
            if message["action"] as? String == "opening_panel" {
                guard !self.awaitingServerWatch, let c = self.connection,
                      message["watch_id"] as? String == c.watch_id else { replyHandler([:]); return }
                let value = self.panelSelections.load(c).flatMap { try? JSONEncoder().encode($0) }
                replyHandler(value.map { ["opening_panel": $0] } ?? [:])
                return // Local lookup only: no configuration, flight or provider fetch.
            }
            if let data = message["message_read"] as? Data {
                replyHandler(receiveMessageRead(data) ? ["message_read_ack": data] : [:]); return
            }
            if CompanionContext.isAlarm(message) {
                replyHandler(await AlarmConnectivity.shared.receive(message)); return
            }
            if message["server_pair_request"] != nil || message["server_pair_complete"] != nil {
                self.receive(message); replyHandler(["received": true]); return
            }
            if message["music_chunk"] != nil {
                replyHandler(PhoneLibrary.shared.musicChunk(message)); return
            }
            if message["music_sync_requested"] as? Bool == true,
               let rawID = message["music_sync_id"] as? String, let requestID = UUID(uuidString: rawID) {
                let reply: MusicSyncReply
                if let c = self.connection {
                    if message["watch_id"] as? String != c.watch_id {
                        reply = MusicSyncReply(requestID: requestID, watchID: c.watch_id, failure: .differentWatch)
                    } else {
                        let old = PhoneLibrary.shared.manifest?.id
                        PhoneLibrary.shared.sync()
                        let manifest = PhoneLibrary.shared.manifest
                        reply = MusicSyncReply(requestID: requestID, watchID: c.watch_id,
                            playlist: manifest, failure: manifest?.id == old ? .transferUnavailable : nil)
                    }
                } else {
                    reply = MusicSyncReply(requestID: requestID, watchID: nil, failure: .notLinked)
                }
                replyHandler(["music_sync_reply": (try? JSONEncoder().encode(reply)) ?? Data()])
                return
            }
            if message["playlist_saved"] != nil || message["music_sync_requested"] != nil || message["music_sync_failure"] != nil {
                self.receive(message); replyHandler(["received": true]); return
            }
            if let raw = message["podcast_command"] as? Data {
                guard message["watch_id"] as? String == self.connection?.watch_id,
                      let command = try? JSONDecoder().decode(PodcastCommand.self, from: raw) else { replyHandler([:]); return }
                let original = self.connection
                let reply = await PodcastPlayer.shared.handle(command)
                guard self.connection?.watch_id == original?.watch_id, self.connection?.token == original?.token else { replyHandler([:]); return }
                replyHandler(["podcast_reply": (try? JSONEncoder().encode(reply)) ?? Data()])
                return
            }
            replyHandler(self.payload()) // Return cache promptly; fetch HA separately.
            if message["action"] as? String == "latest" {
                _ = await self.refreshFlights()
                _ = await self.refresh(visible: true)
            }
        }
    }
}
