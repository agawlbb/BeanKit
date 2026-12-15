import SwiftUI
import UIKit
import UniformTypeIdentifiers
import BeanKitCore
import UserNotifications

struct CompanionView: View {
    @ObservedObject private var model = PhoneModel.shared
    @ObservedObject private var library = PhoneLibrary.shared
    @State private var importing = false
    @ObservedObject private var navigation = PhoneNavigation.shared
    @State private var restored = false
    @Environment(\.scenePhase) private var phase
    private var messageIDs: Set<String> { Set(model.messages.map(\.id)) }
    private var pairing: String? { model.connection.map { "\($0.url)|\($0.watch_id)" } }

    var body: some View {
        ZStack {
            ForEach(PhonePage.allCases.filter { navigation.visited.contains($0) }, id: \.self) { item in
                destination(item)
                    .id(navigation.resets[item])
                    .opacity(navigation.page == item ? 1 : 0)
                    .allowsHitTesting(navigation.page == item)
                    .accessibilityHidden(navigation.page != item)
            }
        }
        .tint(.mint)
        .task { await PhoneAlarmRuntime.shared.foreground() }
        .task {
            while !Task.isCancelled {
                library.updateProgress()
                model.expireMessages()
                do { try await Task.sleep(for: .seconds(1)) } catch { return }
            }
        }
        .fileImporter(isPresented: $importing, allowedContentTypes: [.mp3, .mpeg4Audio, UTType(filenameExtension: "aac") ?? .audio], allowsMultipleSelection: true) { result in
            switch result {
            case .success(let urls): library.importFiles(urls)
            case .failure: library.error = "Import failed"
            }
        }
        .onAppear {
            if !restored {
                if let data = UserDefaults.standard.data(forKey: "phonePageSelection"),
                   let saved = try? JSONDecoder().decode(PhonePageSelection.self, from: data) {
                    navigation.selection = saved; navigation.visited.insert(saved.page)
                }
                navigation.onSelect = { model.selectedMessage = nil; importing = false }
                restored = true
                route(opening: true)
            }
            #if DEBUG && targetEnvironment(simulator)
            if ProcessInfo.processInfo.arguments.contains("--preview-settings") { navigation.page = .settings }
            #endif
        }
        .onChange(of: phase) { _, value in if value == .active { route(opening: true) } }
        .onChange(of: pairing) { _, _ in
            navigation.pairingChanged()
            importing = false
            route(opening: true)
        }
        .onChange(of: messageIDs) { _, _ in route(opening: false) }
        .onChange(of: navigation.page) { _, value in navigation.visited.insert(value); markPresented(); persist() }
        .onChange(of: navigation.menuID) { _, value in if value == nil { markPresented() } }
        .onChange(of: navigation.sheets) { _, value in if value.isEmpty { markPresented() } }
        .onChange(of: importing) { _, _ in markPresented() }
        .onChange(of: model.selectedMessage?.id) { _, value in
            if value != nil {
                navigation.page = .messages
                importing = false
            } else { markPresented() }
        }
        .sheet(isPresented: Binding(
            get: { model.selectedMessage != nil },
            set: { if !$0 { model.selectedMessage = nil } }
        )) {
            NavigationStack {
                if let message = model.selectedMessage {
                    ScrollView {
                        VStack(alignment: .leading, spacing: 16) {
                            Text(message.title).font(.title2.bold())
                            Text(message.message).textSelection(.enabled)
                            Button("Delete", role: .destructive) { model.dismissMessage(message.id) }
                        }.frame(maxWidth: .infinity, alignment: .leading).padding()
                    }
                    .navigationTitle("Message")
                    .phoneMenu()
                    .task(id: message.id) { model.markMessageRead(message.id) }
                    .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { model.selectedMessage = nil } } }
                }
            }.environment(\.editMode, .constant(.inactive)).phoneSheet()
        }
    }

    @ViewBuilder private func destination(_ item: PhonePage) -> some View {
        switch item {
        case .messages: page(item) { messages }
        case .tiles: page(item) { WatchTilesView() }
        case .podcasts: page(item) { PodcastView() }
        case .music: page(item) { ExerciseMusicView(importing: $importing) }
        case .alarms: PhoneAlarmsView()
        case .carAutomations: NavigationStack { CarAutomationsView() }
        case .settings: NavigationStack { SettingsView() }
        }
    }

    private func page<Content: View>(_ item: PhonePage, @ViewBuilder content: () -> Content) -> some View {
        NavigationStack {
            Group {
                if model.connection == nil {
                    List {
                        NavigationLink("Connect to BeanKit") { ServerSettingsView() }
                        if !model.error.isEmpty { Text(model.error).foregroundStyle(.red) }
                    }
                } else { content() }
            }
                .navigationTitle(item.title)
                .phoneMenu()
        }
    }
    private var messages: some View {
        List {
            if model.messages.isEmpty { Text("No messages").foregroundStyle(.secondary) }
            ForEach(model.messages) { message in
                Button { model.selectedMessage = message } label: {
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            if model.isUnread(message.id) { Circle().fill(.mint).frame(width: 8, height: 8).accessibilityHidden(true) }
                            Text(message.title).font(model.isUnread(message.id) ? .headline : .body)
                        }
                        Text(message.message).lineLimit(2)
                    }.foregroundStyle(Color.primary).frame(maxWidth: .infinity, alignment: .leading).contentShape(Rectangle())
                }
                .accessibilityValue(model.isUnread(message.id) ? "Unread" : "Read")
                .swipeActions { Button("Delete", role: .destructive) { model.dismissMessage(message.id) } }
            }
            if !model.error.isEmpty { Text(model.error).foregroundStyle(.red) }
        }.refreshable { _ = await model.refresh() }
    }
    private func route(opening: Bool) {
        guard restored else { return }
        navigation.selection.updatePairing(pairing)
        if pairing != nil {
            if navigation.edits.isEmpty, navigation.menuID == nil {
                navigation.selection.route(messageIDs: messageIDs, playing: PodcastPlayer.shared.playing, opening: opening)
            }
            if model.selectedMessage != nil { navigation.page = .messages }
            markPresented()
        }
        persist()
    }
    private func markPresented() {
        guard phase == .active, pairing != nil, navigation.menuID == nil, navigation.sheets.isEmpty, !importing, model.selectedMessage == nil else { return }
        if navigation.page == .messages { model.markAllMessagesRead() }
        navigation.selection.present(messageIDs)
        persist()
    }
    private func persist() {
        guard restored, let data = try? JSONEncoder().encode(navigation.selection) else { return }
        UserDefaults.standard.set(data, forKey: "phonePageSelection")
    }
}

private struct WatchTilesView: View {
    @ObservedObject private var model = PhoneModel.shared
    @State private var editMode = EditMode.inactive
    var body: some View {
        List {
            Section("Watch Tiles") {
                ForEach(model.orderedTiles, id: \.self) { tile($0, included: true) }
                    .onMove(perform: model.moveTiles).moveDisabled(model.saving)
                if model.orderedTiles.isEmpty { Text("No swipe tiles").foregroundStyle(.secondary) }
            }
            if !model.availableTiles.isEmpty {
                Section("Available Tiles") { ForEach(model.availableTiles, id: \.self) { tile($0, included: false) } }
            }
            if !model.error.isEmpty { Text(model.error).foregroundStyle(.red) }
        }
        .toolbar { ToolbarItem(placement: .topBarLeading) { EditButton() } }
        .environment(\.editMode, $editMode)
        .refreshable { _ = await model.refresh() }
    }
    private func tile(_ id: String, included: Bool) -> some View {
        HStack {
            if editMode.isEditing {
                Button { model.setTileIncluded(id, included: !included) } label: {
                    Image(systemName: included ? "minus.circle.fill" : "plus.circle.fill")
                        .foregroundStyle(included ? Color.red : Color.green)
                }.buttonStyle(.borderless).disabled(model.saving)
                    .accessibilityLabel(included ? "Remove from watch tiles" : "Add to watch tiles")
                tileLabel(id)
                Spacer()
                openingCheckmark(id)
            } else {
                Button { model.selectOpeningTile(id) } label: {
                    HStack {
                        tileLabel(id)
                        Spacer()
                        openingCheckmark(id)
                    }.contentShape(Rectangle())
                }.buttonStyle(.plain)
                    .accessibilityValue(id == model.openingTile ? "Opening tile" : "")
                    .accessibilityAddTraits(id == model.openingTile ? .isSelected : [])
                    .accessibilityIdentifier("watchTile.select." + model.tileID(id))
            }
        }
    }
    private func tileLabel(_ id: String) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(id == PodcastTile.id ? "Podcast" : model.connection?.devices.first { $0.entity == id }?.title ?? id)
                .foregroundStyle(.primary)
            if editMode.isEditing {
                Text(model.tileID(id)).font(.caption.monospaced()).foregroundStyle(.secondary).textSelection(.enabled)
                    .accessibilityIdentifier("watchTile.id." + model.tileID(id))
            }
        }
    }
    @ViewBuilder private func openingCheckmark(_ id: String) -> some View {
        if id == model.openingTile { Image(systemName: "checkmark").foregroundStyle(.mint).accessibilityHidden(true) }
    }
}

private struct ExerciseMusicView: View {
    @ObservedObject private var library = PhoneLibrary.shared
    @Binding var importing: Bool
    @State private var editMode = EditMode.inactive
    var body: some View {
        List {
            ForEach(Array(library.tracks.enumerated()), id: \.element.fileName) { index, track in
                HStack {
                    if editMode.isEditing {
                        Button(role: .destructive) { library.remove(IndexSet(integer: index)) } label: {
                            Image(systemName: "minus.circle.fill")
                        }.buttonStyle(.borderless).accessibilityLabel("Delete \(track.name)")
                    }
                    Text((track.name as NSString).deletingPathExtension)
                }
            }.onMove(perform: library.move)
            HStack {
                Button("Add", systemImage: "plus") { importing = true }
                Spacer()
                Button("Sync", systemImage: "arrow.triangle.2.circlepath", action: library.sync)
            }.buttonStyle(.borderless).moveDisabled(true)
            if !library.status.isEmpty {
                VStack(alignment: .leading, spacing: 6) {
                    if library.status != "On watch" { ProgressView(value: library.progress) }
                    Text(library.status).foregroundStyle(.secondary).font(.caption)
                }
            }
            if !library.error.isEmpty { Text(library.error).foregroundStyle(.red) }
        }
        .toolbar { ToolbarItem(placement: .topBarLeading) { EditButton() } }
        .environment(\.editMode, $editMode)
    }
}

private struct SettingsView: View {
    @ObservedObject private var model = PhoneModel.shared
    @State private var headset = ""
    @State private var notificationStatus: UNAuthorizationStatus = .notDetermined
    @State private var enablingNotifications = false
    @Environment(\.scenePhase) private var phase
    @Environment(\.openURL) private var openURL
    var body: some View {
        Form {
            NavigationLink("BeanKit server") { ServerSettingsView() }
            NavigationLink("Rules") { RulesView() }
            Section("Headset") {
                TextField("Name", text: $headset)
                    .autocorrectionDisabled()
                    .onSubmit { model.settings.headset = headset; model.saveSettings() }
                Button("Save") { model.settings.headset = headset; model.saveSettings() }.disabled(model.saving)
            }
            Section("Notifications") {
                if notificationStatus == .notDetermined {
                    Button("Enable notifications") {
                        enablingNotifications = true
                        Task { @MainActor in
                            defer { enablingNotifications = false }
                            do {
                                _ = try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge])
                                notificationStatus = await UNUserNotificationCenter.current().notificationSettings().authorizationStatus
                                UIApplication.shared.registerForRemoteNotifications()
                                await model.registerPush()
                            } catch { model.error = "Could not enable notifications. Try again." }
                        }
                    }.disabled(enablingNotifications)
                } else {
                    LabeledContent("Alerts", value: notificationStatus == .denied ? "Disabled" : "Allowed")
                    Button("Notification settings") {
                        if let url = URL(string: UIApplication.openNotificationSettingsURLString) { openURL(url) }
                    }
                }
                Text("BeanKit sends alerts to this iPhone. They may appear on your Apple Watch depending on your settings.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Section("Connection") {
                LabeledContent("Watch", value: model.reachable ? "Connected" : "Unavailable")
                if let c = model.connection { Text(c.url).foregroundStyle(.secondary).textSelection(.enabled) }
                Button("Refresh") { Task { _ = await model.refresh() } }
                Button("Relink watch", action: model.link)
                Button("Unlink phone", role: .destructive, action: model.unlink)
            }
            NavigationLink("Diagnostics") {
                List {
                    if let date = model.refreshedAt { LabeledContent("Last update", value: date.formatted()) }
                    LabeledContent("Watch snapshot", value: model.watchSequence > 0 ? String(model.watchSequence) : "Unknown")
                    ForEach(Array(model.events.enumerated()), id: \.offset) { _, value in Text(value).font(.caption.monospaced()) }
                }.navigationTitle("Diagnostics").phoneMenu()
            }
            if !model.error.isEmpty { Text(model.error).foregroundStyle(.red) }
        }.navigationTitle("Settings")
            .phoneMenu()
            .phoneUnsavedChanges(headset != model.settings.headset) { headset = model.settings.headset }
            .onAppear { headset = model.settings.headset }
            .task(id: phase) {
                notificationStatus = await UNUserNotificationCenter.current().notificationSettings().authorizationStatus
            }
    }
}
