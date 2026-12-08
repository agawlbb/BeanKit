import Foundation
import SwiftUI
import Security
import BeanKitCore

struct ServerOwner: Codable {
    let url: String
    let token: String
    private static var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "dev.beankit.owner", kSecAttrAccount as String: "server"]
    }
    static func load() -> Self? {
        var value: CFTypeRef?
        let request = query.merging([kSecReturnData as String: true, kSecMatchLimit as String: kSecMatchLimitOne]) { _, new in new }
        guard SecItemCopyMatching(request as CFDictionary, &value) == errSecSuccess, let data = value as? Data else { return nil }
        return try? JSONDecoder().decode(Self.self, from: data)
    }
    func save() throws {
        _ = try Connection.remoteAddress(url)
        let attributes: [String: Any] = [kSecValueData as String: try JSONEncoder().encode(self), kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly]
        let status = SecItemUpdate(Self.query as CFDictionary, attributes as CFDictionary)
        if status == errSecItemNotFound {
            guard SecItemAdd(Self.query.merging(attributes) { _, new in new } as CFDictionary, nil) == errSecSuccess else { throw ControlError.invalidConfiguration }
        } else if status != errSecSuccess { throw ControlError.invalidConfiguration }
    }
}

struct ServerEntity: Identifiable, Decodable {
    let id: String
    let name: String
}
struct ServerWatch: Identifiable, Decodable {
    let id: String
    let name: String
}

@MainActor final class ServerSettings: ObservableObject {
    static let shared = ServerSettings()
    @Published private(set) var owner = ServerOwner.load()
    @Published var entities: [ServerEntity] = []
    @Published var watches: [ServerWatch] = []
    @Published var error = ""
    @Published var busy = false
    private let http = HTTP()
    var bootstrap: ServerBootstrap? {
        guard let owner else { return nil }
        let key = "serverBootstrap." + owner.url
        let id = UserDefaults.standard.string(forKey: key) ?? UUID().uuidString.lowercased()
        UserDefaults.standard.set(id, forKey: key)
        return try? ServerBootstrap(id: id, url: owner.url)
    }
    func request(_ action: String, _ body: [String: Any] = [:]) async throws -> [String: Any] {
        guard let owner else { throw ControlError.invalidConfiguration }
        return try await http.post(owner.url, path: "v1/owner/" + action, body: body, authorization: owner.token, maximumResponseBytes: 1_048_576)
    }
    func setup(url: String, credential: String) async {
        guard !busy else { return }
        busy = true; defer { busy = false }
        do {
            _ = try Connection.remoteAddress(url)
            let result = try await http.post(url, path: "v1/owner/setup", body: ["credential": credential.trimmingCharacters(in: .whitespacesAndNewlines)])
            guard let token = result["token"] as? String, let address = result["url"] as? String else { throw ControlError.invalidResponse }
            let next = ServerOwner(url: address, token: token)
            try next.save(); owner = next; error = ""
        } catch { self.error = "Server setup failed. Check the address and setup credential." }
        if owner != nil { PhoneModel.shared.publish(); PhoneRefresh.shared.restartIfActive(); await reload() }
    }
    func reload() async {
        PhoneModel.shared.publish()
        do {
            let result = try await request("watches")
            watches = try JSONDecoder().decode([ServerWatch].self, from: JSONSerialization.data(withJSONObject: result["watches"] ?? []))
            error = ""
        } catch { self.error = "Server unavailable." }
    }
    func catalog() async throws {
        let result = try await request("catalog")
        entities = try JSONDecoder().decode([ServerEntity].self, from: JSONSerialization.data(withJSONObject: result["entities"] ?? []))
    }
    func link(_ watch: ServerWatch) async {
        do {
            let grant = try await request("link", ["watch_id": watch.id])
            try PhoneModel.shared.installServerGrant(grant)
            error = ""
        } catch { self.error = "Phone link failed." }
    }
}

struct ServerSettingsView: View {
    @ObservedObject private var server = ServerSettings.shared
    @State private var address = ""
    @State private var credential = ""
    @State private var code = ""
    @State private var fingerprint = ""
    @State private var name = "Watch"
    @State private var revoke: ServerWatch?
    var body: some View {
        Form {
            if let owner = server.owner {
                Section("Server") { Text(owner.url).textSelection(.enabled) }
                Section("Pair a watch") {
                    TextField("Watch code", text: $code).keyboardType(.numberPad)
                        .onChange(of: code) { _, _ in fingerprint = "" }
                    if fingerprint.isEmpty {
                        Button("Check code") {
                            Task { do {
                                let result = try await server.request("pair_lookup", ["code": code])
                                fingerprint = result["fingerprint"] as? String ?? ""
                            } catch { server.error = "Pairing code unavailable." } }
                        }.disabled(code.count != 8)
                    } else {
                        Text(fingerprint).font(.body.monospaced())
                        TextField("Watch name", text: $name)
                        Button("Fingerprint matches — approve") {
                            Task { do {
                                _ = try await server.request("pair_approve", ["code": code, "fingerprint": fingerprint, "name": name])
                                code = ""; fingerprint = ""; await server.reload()
                            } catch { server.error = "Pairing approval failed." } }
                        }
                    }
                }
                Section("Watches") {
                    ForEach(server.watches) { watch in
                        NavigationLink(watch.name) { WatchConfigurationView(watch: watch) }
                        Button("Use \(watch.name) on this phone") { Task { await server.link(watch) } }
                        Button("Revoke \(watch.name)", role: .destructive) { revoke = watch }
                    }
                }
            } else {
                Section("Connect to BeanKit") {
                    TextField("Server HTTPS address", text: $address).keyboardType(.URL)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                    SecureField("Setup credential", text: $credential).textInputAutocapitalization(.never).autocorrectionDisabled()
                    Button("Connect") {
                        Task { await server.setup(url: address.trimmingCharacters(in: .whitespacesAndNewlines), credential: credential); credential = "" }
                    }.disabled(server.busy || credential.isEmpty || address.isEmpty)
                }
            }
            if !server.error.isEmpty { Text(server.error).foregroundStyle(.red) }
        }
        .navigationTitle("BeanKit server")
        .phoneMenu()
        .phoneUnsavedChanges((server.owner == nil && (!address.isEmpty || !credential.isEmpty)) || !code.isEmpty) {
            address = ""; credential = ""; code = ""; fingerprint = ""; name = "Watch"
        }
        .task { if server.owner != nil { await server.reload() } }
        .refreshable { await server.reload() }
        .confirmationDialog("Revoke this watch and its linked phone?", isPresented: Binding(get: { revoke != nil }, set: { if !$0 { revoke = nil } })) {
            Button("Revoke", role: .destructive) {
                guard let watch = revoke else { return }
                Task { do {
                    _ = try await server.request("revoke", ["watch_id": watch.id]); await server.reload()
                    PhoneModel.shared.serverRevoked(watch.id)
                } catch { server.error = "Revocation not confirmed." } }
            }
        }
    }
}

private struct WatchConfigurationView: View {
    let watch: ServerWatch
    @ObservedObject private var server = ServerSettings.shared
    @State private var revision = 0
    @State private var selected = Set<String>()
    @State private var panels: [[String: Any]] = []
    @State private var loaded = false
    @State private var saving = false
    @State private var error = ""
    @State private var editing: PanelDraft?
    @State private var savedPanels: Data?
    @State private var savedSelected = Set<String>()
    var body: some View {
        Form {
            Section("Panels") {
                ForEach(Array(panels.enumerated()), id: \.offset) { index, panel in
                    Button(panel["name"] as? String ?? "Panel") { editing = PanelDraft(value: panel) }
                        .swipeActions { Button("Delete", role: .destructive) { panels.remove(at: index) } }
                }
                Button("Add panel") { editing = PanelDraft() }
            }
            Section("Controls") {
                ForEach(server.entities.filter { ["fan", "light", "switch", "input_boolean", "script", "scene"].contains(String($0.id.split(separator: ".")[0])) }) { entity in
                    Toggle(entity.name, isOn: Binding(get: { selected.contains(entity.id) }, set: { if $0 { selected.insert(entity.id) } else { selected.remove(entity.id) } }))
                }
            }
            Button("Save") { save() }.disabled(!loaded || saving)
            if !error.isEmpty { Text(error).foregroundStyle(.red) }
        }
        .disabled(saving)
        .navigationTitle(watch.name)
        .phoneMenu()
        .phoneUnsavedChanges(loaded && (selected != savedSelected || configurationData(panels) != savedPanels)) {
            selected = savedSelected
            if let savedPanels, let value = try? JSONSerialization.jsonObject(with: savedPanels) as? [[String: Any]] { panels = value }
        }
        .task { await load() }
        .refreshable { await load() }
        .sheet(item: $editing) { draft in
            NavigationStack {
                PanelEditor(draft: draft, entities: server.entities) { value in
                    let id = value["id"] as? String
                    if let index = panels.firstIndex(where: { $0["id"] as? String == id }) { panels[index] = value }
                    else { panels.append(value) }
                    editing = nil
                }
            }
            .phoneSheet()
        }
    }
    private func load() async {
        do {
            try await server.catalog()
            let value = try await server.request("configuration", ["watch_id": watch.id])
            revision = value["revision"] as? Int ?? 0
            selected = Set((value["devices"] as? [[String: Any]] ?? []).compactMap { $0["entity"] as? String })
            panels = value["panels"] as? [[String: Any]] ?? []
            savedPanels = configurationData(panels); savedSelected = selected
            loaded = true; error = ""
        } catch { self.error = "Configuration unavailable. Pull to refresh." }
    }
    private func save() {
        saving = true
        Task { defer { saving = false }
            do {
                _ = try await server.request("configure", ["watch_id": watch.id, "revision": revision, "entities": selected.sorted(), "panels": panels])
                await load()
                if PhoneModel.shared.connection?.watch_id == watch.id { _ = await PhoneModel.shared.refresh() }
            } catch { self.error = "Save not confirmed. Refresh and check the selected entities." }
        }
    }
}

private struct PanelDraft: Identifiable {
    let id = UUID()
    let existing: Bool
    var value: [String: Any]
    init(value: [String: Any]? = nil) {
        existing = value != nil
        self.value = value ?? ["type": "fan", "id": "panel_" + String(UUID().uuidString.prefix(6)).lowercased(), "name": "Panel"]
    }
}

private struct PanelEditor: View {
    @State var draft: PanelDraft
    let entities: [ServerEntity]
    let save: ([String: Any]) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var savedDraft: Data?
    private var type: String { draft.value["type"] as? String ?? "fan" }
    private var roles: [(String, String, [String])] {
        let climate = ("climate_entity", "Climate", type == "work_morning" ? ["climate", "switch", "input_boolean"] : ["climate"])
        let wake = [("wake_entity", "Wake", ["button"]), ("awake_entity", "Online", ["binary_sensor"])]
        switch type {
        case "fan": return [("fan_entity", "Fan", ["fan"])]
        case "on_duty": return []
        case "exercise": return [("lock_entity", "Lock", ["lock"]), climate] + wake
        case "driving": return [("garage_entity", "Garage", ["cover"]), ("trunk_entity", "Trunk", ["cover"]), climate] + wake + [("horn_entity", "Horn (optional)", ["button"]), ("podcast_entity", "Podcast (optional)", ["script"])]
        default: return [("battery_entity", "Battery", ["sensor"]), climate, ("script_entity", "Leave for work", ["script"])] + wake
        }
    }
    private func text(_ key: String) -> Binding<String> {
        Binding(get: { draft.value[key] as? String ?? "" }, set: { draft.value[key] = $0 })
    }
    var body: some View {
        Form {
            Picker("Type", selection: text("type")) {
                Text("Fan").tag("fan"); Text("Work Morning").tag("work_morning")
                Text("Driving").tag("driving"); Text("Exercise").tag("exercise"); Text("On a Trip").tag("on_duty")
            }.pickerStyle(.menu)
            TextField("ID", text: text("id")).textInputAutocapitalization(.never).autocorrectionDisabled().disabled(draft.existing)
            TextField("Name", text: text("name"))
            ForEach(roles, id: \.0) { role in
                Picker(role.1, selection: text(role.0)) {
                    Text("None").tag("")
                    ForEach(entities.filter { role.2.contains(String($0.id.split(separator: ".")[0])) }) { entity in
                        Text(entity.name).tag(entity.id)
                    }
                }.pickerStyle(.menu)
            }
            if type == "work_morning" {
                TextField("Climate label", text: text("climate_label"))
                TextField("Action label", text: text("script_label"))
            }
        }
        .navigationTitle("Panel")
        .phoneMenu()
        .onAppear { if savedDraft == nil { savedDraft = configurationData(draft.value) } }
        .phoneUnsavedChanges(savedDraft != nil && configurationData(draft.value) != savedDraft) {
            if let savedDraft, let value = try? JSONSerialization.jsonObject(with: savedDraft) as? [String: Any] { draft.value = value }
        }
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) { Button("Done") {
                var value = draft.value
                for key in ["climate_label", "script_label"] where (value[key] as? String ?? "").isEmpty { value.removeValue(forKey: key) }
                save(value)
            } }
        }
    }
}

private func configurationData(_ value: Any) -> Data? {
    try? JSONSerialization.data(withJSONObject: value, options: [.sortedKeys])
}
