import SwiftUI
import UIKit
import UniformTypeIdentifiers
import BeanKitCore
import UserNotifications

struct CompanionView: View {
    @ObservedObject private var model = PhoneModel.shared
    @ObservedObject private var library = PhoneLibrary.shared
    @State private var importing = false
    @State private var showingSettings = false
    @State private var navigation = PhonePageSelection()
    @State private var restored = false
    @Environment(\.scenePhase) private var phase
    private var messageIDs: Set<String> { Set(model.messages.map(\.id)) }
    private var pairing: String? { model.connection.map { "\($0.url)|\($0.watch_id)" } }

    var body: some View {
        Group {
            if model.connection == nil {
                NavigationStack {
                    List {
                        Button("Link watch", action: model.link)
                        if !model.error.isEmpty { Text(model.error).foregroundStyle(.red) }
                    }.navigationTitle("BeanKit")
                }
            } else {
                VStack(spacing: 0) {
                    TabView(selection: $navigation.page) {
                        page(.messages) { messages }.tag(PhonePage.messages)
                        page(.tiles) { WatchTilesView() }.tag(PhonePage.tiles)
                        page(.podcasts) { PodcastView() }.tag(PhonePage.podcasts)
                        page(.music) { ExerciseMusicView(importing: $importing) }.tag(PhonePage.music)
                    }
                    .tabViewStyle(.page(indexDisplayMode: .never))
                    HStack(spacing: 0) {
                        ForEach(PhonePage.allCases, id: \.self) { item in
                            Button { navigation.page = item } label: {
                                VStack(spacing: 4) {
                                    Image(systemName: item.symbol).font(.title3)
                                    Text(item.title).font(.caption2).multilineTextAlignment(.center)
                                }.frame(maxWidth: .infinity, minHeight: 48)
                            }
                            .foregroundStyle(navigation.page == item ? Color.mint : Color.secondary)
                            .accessibilityAddTraits(navigation.page == item ? .isSelected : [])
                        }
                    }.padding(.horizontal, 4).padding(.vertical, 6).background(.bar)
                }
            }
        }
        .tint(.mint)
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
                   let saved = try? JSONDecoder().decode(PhonePageSelection.self, from: data) { navigation = saved }
                restored = true
                route(opening: true)
            }
            #if DEBUG && targetEnvironment(simulator)
            if ProcessInfo.processInfo.arguments.contains("--preview-settings") { showingSettings = true }
            #endif
        }
        .onChange(of: phase) { _, value in if value == .active { route(opening: true) } }
        .onChange(of: pairing) { _, _ in
            showingSettings = false
            importing = false
            route(opening: true)
        }
        .onChange(of: messageIDs) { _, _ in route(opening: false) }
        .onChange(of: navigation.page) { _, _ in markPresented(); persist() }
        .onChange(of: showingSettings) { _, _ in markPresented() }
        .onChange(of: importing) { _, _ in markPresented() }
        .onChange(of: model.selectedMessage?.id) { _, value in
            if value != nil {
                navigation.page = .messages
                showingSettings = false
                importing = false
            } else { markPresented() }
        }
        .sheet(isPresented: Binding(
            get: { model.selectedMessage != nil || showingSettings },
            set: { if !$0 { model.selectedMessage = nil; showingSettings = false } }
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
                    .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { model.selectedMessage = nil } } }
                } else {
                    SettingsView()
                        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { showingSettings = false } } }
                }
            }.environment(\.editMode, .constant(.inactive))
        }
    }

    private func page<Content: View>(_ item: PhonePage, @ViewBuilder content: () -> Content) -> some View {
        NavigationStack {
            content()
                .navigationTitle(item.title)
                .toolbar {
                    ToolbarItem(placement: .topBarTrailing) {
                        Button { showingSettings = true } label: { Image(systemName: "gearshape") }
                            .accessibilityLabel("Settings")
                    }
                }
        }
    }
    private var messages: some View {
        List {
            if model.messages.isEmpty { Text("No messages").foregroundStyle(.secondary) }
            ForEach(model.messages) { message in
                Button { model.selectedMessage = message } label: {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(message.title).font(.headline)
                        Text(message.message).lineLimit(2)
                    }.foregroundStyle(Color.primary).frame(maxWidth: .infinity, alignment: .leading).contentShape(Rectangle())
                }
            }
            if !model.error.isEmpty { Text(model.error).foregroundStyle(.red) }
        }.refreshable { _ = await model.refresh() }
    }
    private func route(opening: Bool) {
        guard restored else { return }
        navigation.updatePairing(pairing)
        if pairing != nil {
            navigation.route(messageIDs: messageIDs, playing: PodcastPlayer.shared.playing, opening: opening)
            if model.selectedMessage != nil { navigation.page = .messages }
            markPresented()
        }
        persist()
    }
    private func markPresented() {
        guard phase == .active, pairing != nil, !showingSettings, !importing, model.selectedMessage == nil else { return }
        navigation.present(messageIDs)
        persist()
    }
    private func persist() {
        guard restored, let data = try? JSONEncoder().encode(navigation) else { return }
        UserDefaults.standard.set(data, forKey: "phonePageSelection")
    }
}

private struct WatchTilesView: View {
    @ObservedObject private var model = PhoneModel.shared
    var body: some View {
        List {
            ForEach(model.orderedTiles, id: \.self) { id in
                HStack {
                    Text(id == PodcastTile.id ? "Podcast" : model.connection?.devices.first { $0.entity == id }?.title ?? id)
                    Spacer()
                    if id == model.connection?.entity { Image(systemName: "checkmark").foregroundStyle(.mint).accessibilityLabel("Active panel") }
                }
            }.onMove(perform: model.moveTiles).moveDisabled(model.saving)
            if !model.error.isEmpty { Text(model.error).foregroundStyle(.red) }
        }
        .toolbar { ToolbarItem(placement: .topBarLeading) { EditButton() } }
        .refreshable { _ = await model.refresh() }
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
    @State private var flightSecret = ""
    @State private var pairingFlight = false
    @State private var notificationStatus: UNAuthorizationStatus = .notDetermined
    @State private var enablingNotifications = false
    @Environment(\.scenePhase) private var phase
    @Environment(\.openURL) private var openURL
    var body: some View {
        Form {
            Section("FlightSync") {
                if model.flightSyncPaired { Text("Paired").foregroundStyle(.secondary) }
                SecureField("Server secret", text: $flightSecret)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                Button(model.flightSyncPaired ? "Pair again" : "Pair FlightSync") {
                    pairingFlight = true
                    Task { @MainActor in
                        defer { pairingFlight = false }
                        if await model.pairFlightSync(flightSecret) { flightSecret = "" }
                    }
                }.disabled(pairingFlight || flightSecret.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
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
                                _ = try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])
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
                Text("Home Assistant automations can send alerts to this iPhone. They may appear on your Apple Watch depending on your settings.")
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
                }.navigationTitle("Diagnostics")
            }
            if !model.error.isEmpty { Text(model.error).foregroundStyle(.red) }
        }.navigationTitle("Settings")
            .onAppear { headset = model.settings.headset }
            .task(id: phase) {
                notificationStatus = await UNUserNotificationCenter.current().notificationSettings().authorizationStatus
            }
    }
}
