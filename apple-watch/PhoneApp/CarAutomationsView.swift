import SwiftUI
import BeanKitCore

private struct ChargingConfiguration: Decodable, Equatable {
    let revision: Int
    let settings: [String: [String: Double]]
    let enabled: Bool
}

private struct ChargingStatus: Decodable {
    struct Temperature: Decodable { let temperature_f: Double; let source: String }
    struct Charging: Decodable {
        let state: String?
        let battery_percent: Double?
        let limit_percent: Double?
        let completion_at: String?
    }
    let visible: Bool
    let available: Bool
    let kind: String?
    let trip_time: String?
    let planned_at: String?
    let target_percent: Double?
    let at_location: Bool?
    let plugged_in: Bool?
    let available_amps: Double?
    let temperature: Temperature?
    let observed_at: String?
    let car_timezone: String?
    let charging: Charging?
}

private struct ChargingField: Identifiable {
    let section: String
    let key: String
    var id: String { section + "." + key }
    var unit: String {
        if key.contains("hours") { return "hours" }
        if key.contains("temperature") { return "°F" }
        if key.contains("percent") { return "%" }
        return "A"
    }
}

struct CarAutomationsView: View {
    @ObservedObject private var navigation = PhoneNavigation.shared
    @ObservedObject private var server = ServerSettings.shared
    @Environment(\.scenePhase) private var phase
    @Environment(\.timeZone) private var deviceTimeZone
    @Environment(\.locale) private var deviceLocale
    @State private var saved: ChargingConfiguration?
    @State private var draft: [String: [String: Double]] = [:]
    @State private var status: ChargingStatus?
    @State private var field: ChargingField?
    @State private var input = ""
    @State private var error = ""
    @State private var statusError = false
    @State private var statusWork: Task<Void, Never>?
    @State private var saving = false
    @State private var discardForReload = false
    private var dirty: Bool { saved != nil && draft != saved?.settings }
    private var editorDirty: Bool { field.map { parsedInput != draft[$0.section]?[$0.key] } ?? false }
    private var active: Bool { navigation.page == .carAutomations && phase == .active }

    var body: some View {
        Form {
            if server.owner == nil {
                NavigationLink("Connect to BeanKit") { ServerSettingsView() }
            } else {
                if statusError { Section("Charging automation status") { Text("Status unavailable").foregroundStyle(.secondary) } }
                else if let status, status.visible { statusSection(status) }
                if let saved {
                    if !saved.enabled { Text("Car automations are not enabled.").foregroundStyle(.secondary) }
                    Section("Pre-trip charging") {
                        sentence("Start charging {hours_before} hours before a trip starts. Charge to {base_percent}% unless the temperature is or is forecast to be at or below {cold_temperature_f}°F, in which case charge to {cold_percent}%.", section: "pre_trip")
                    }
                    Section("Trip-end charging") {
                        sentence("Start charging {hours_before} hours before a trip ends unless available amps are at or below {low_amps_threshold} A, in which case start charging {low_amps_hours_before} hours before trip end.", section: "trip_end")
                        sentence("Charge to {base_percent}%, or {cool_percent}% if the temperature is or is forecast to be at or below {cool_temperature_f}°F, or {cold_percent}% if it is or is forecast to be at or below {cold_temperature_f}°F.", section: "trip_end")
                    }
                }
                if !error.isEmpty {
                    Text(error).foregroundStyle(.red)
                    Button("Reload settings") { if dirty { discardForReload = true } else { Task { await load() } } }
                }
            }
        }
        .navigationTitle("Car Automations")
        .phoneMenu()
        .phoneUnsavedChanges(dirty || editorDirty) { field = nil; draft = saved?.settings ?? [:] }
        .confirmationDialog("Discard unsaved changes?", isPresented: $discardForReload, titleVisibility: .visible) {
            Button("Discard Changes", role: .destructive) { Task { await load() } }
            Button("Keep Editing", role: .cancel) { }
        }
        .toolbar { ToolbarItem(placement: .confirmationAction) {
            Button("Save") { Task { await save() } }.disabled(!dirty || saving)
        } }
        .environment(\.openURL, OpenURLAction { url in
            guard url.scheme == "beankit-edit", let section = url.host,
                  let key = url.pathComponents.last, let value = draft[section]?[key] else { return .systemAction }
            field = ChargingField(section: section, key: key)
            input = value.formatted(.number.grouping(.never))
            return .handled
        })
        .sheet(item: $field) { selected in
            NavigationStack {
                Form { TextField(selected.unit, text: $input).keyboardType(.numbersAndPunctuation) }
                    .navigationTitle(selected.unit)
                    .phoneMenu()
                    .toolbar {
                        ToolbarItem(placement: .cancellationAction) { Button("Cancel") { field = nil } }
                        ToolbarItem(placement: .confirmationAction) { Button("Done") {
                            guard let value = parsedInput else { return }
                            draft[selected.section]?[selected.key] = value
                            field = nil
                        }.disabled(parsedInput == nil) }
                    }
            }.phoneSheet().interactiveDismissDisabled(editorDirty)
        }
        .onChange(of: server.owner?.url) { _, _ in statusWork?.cancel(); saved = nil; draft = [:]; status = nil }
        .onChange(of: active) { _, visible in if !visible { statusWork?.cancel() } }
        .onDisappear { statusWork?.cancel() }
        .task(id: active ? server.owner?.token : nil) {
            guard active, server.owner != nil else { return }
            if saved == nil { await load() }
            _ = await RefreshRecovery.run { await refreshStatus(visible: true) }
        }
        .onReceive(NotificationCenter.default.publisher(for: PhoneRefresh.carChanged)) { event in
            guard active else { return }
            let visible = event.userInfo?["visible"] as? Bool ?? false
            statusWork?.cancel()
            statusWork = Task { _ = await RefreshRecovery.run { await refreshStatus(visible: visible) } }
        }
        .refreshable { if dirty { discardForReload = true } else { await load() }; _ = await refreshStatus(visible: true) }
    }

    private var parsedInput: Double? {
        guard let value = try? Double(input, format: .number), value.isFinite else { return nil }
        return value
    }

    private func sentence(_ template: String, section: String) -> some View {
        var output = AttributedString()
        var remainder = template[...]
        while let opening = remainder.firstIndex(of: "{"), let closing = remainder[opening...].firstIndex(of: "}") {
            output += AttributedString(String(remainder[..<opening]))
            let key = String(remainder[remainder.index(after: opening)..<closing])
            let value = draft[section]?[key]
            var token = AttributedString(value?.formatted(.number.grouping(.never)) ?? "—")
            token.link = URL(string: "beankit-edit://\(section)/\(key)")
            token.font = .body.bold()
            output += token
            remainder = remainder[remainder.index(after: closing)...]
        }
        output += AttributedString(String(remainder))
        return Text(output)
    }

    @ViewBuilder private func statusSection(_ value: ChargingStatus) -> some View {
        Section {
            if !value.available { Text("Trip status unavailable").foregroundStyle(.secondary) }
            else {
                let home = value.kind == "pre_trip"
                prerequisite(value.at_location, yes: home ? "Car at home" : "Car at work",
                             no: home ? "Car not at home" : "Car not at work", unknown: "Car location unavailable")
                prerequisite(value.plugged_in,
                             yes: "Car plugged in" + (value.available_amps.map { " — \($0.formatted()) A available" } ?? " — available amps unknown"),
                             no: "Car not plugged in", unknown: "Plug connection unavailable")
                if let temperature = value.temperature {
                    Text("\(temperature.temperature_f.formatted(.number.precision(.fractionLength(0...1))))°F — \(temperature.source == "forecast" ? "forecast" : "current")")
                } else { Text("Temperature unavailable").foregroundStyle(.secondary) }
                Text("Planned charge limit: \(percent(value.target_percent))")
                if let planned = date(value.planned_at) {
                    Text("Charging starts: \(ChargingStartTime.string(planned, locale: deviceLocale, timeZone: deviceTimeZone))")
                } else { Text("Charging start time unavailable").foregroundStyle(.secondary) }
                if value.at_location == true {
                    if let charging = value.charging {
                        if charging.state == "Charging" {
                            Text("Charging: \(percent(charging.battery_percent)) · limit \(percent(charging.limit_percent))")
                            if let completion = date(charging.completion_at), let zone = value.car_timezone.flatMap(TimeZone.init(identifier:)) {
                                Text("Estimated completion: \(time(completion, zone: zone, showZone: true))")
                            } else { Text("Completion time unavailable").foregroundStyle(.secondary) }
                        } else if charging.state == "Complete" {
                            Text("Charge complete: \(percent(charging.battery_percent)) · limit \(percent(charging.limit_percent))")
                        } else { Text(charging.state == nil ? "Charging status unavailable" : "Not charging") }
                    } else { Text("Charging status unavailable").foregroundStyle(.secondary) }
                }
                if let stamp = date(value.observed_at) {
                    Text("Updated \(stamp, style: .relative) ago").font(.caption).foregroundStyle(.secondary)
                }
            }
        } header: {
            VStack(alignment: .leading) {
                Text("Charging automation status")
                if let trip = date(value.trip_time) {
                    Text("Trip \(value.kind == "pre_trip" ? "starts" : "ends") \(time(trip))")
                }
            }
        }
    }

    private func prerequisite(_ value: Bool?, yes: String, no: String, unknown: String) -> some View {
        Text(value.map { $0 ? yes : no } ?? unknown)
            .foregroundStyle(value.map { $0 ? Color.green : Color.red } ?? Color.secondary)
    }
    private func percent(_ value: Double?) -> String { value.map { $0.formatted() + "%" } ?? "—" }
    private func date(_ value: String?) -> Date? {
        guard let value else { return nil }
        let formatter = ISO8601DateFormatter(); formatter.formatOptions.insert(.withFractionalSeconds)
        return formatter.date(from: value) ?? ISO8601DateFormatter().date(from: value)
    }
    private func time(_ value: Date, zone: TimeZone = .current, showZone: Bool = false) -> String {
        let formatter = DateFormatter(); formatter.timeZone = zone
        formatter.dateStyle = .medium; formatter.timeStyle = .short
        return formatter.string(from: value) + (showZone ? " " + (zone.abbreviation(for: value) ?? zone.identifier) : "")
    }
    @MainActor private func load() async {
        do {
            let response = try await server.request("car_automations")
            let value = try JSONDecoder().decode(ChargingConfiguration.self, from: JSONSerialization.data(withJSONObject: response))
            saved = value; draft = value.settings; error = ""
        } catch { self.error = "Could not load car automations." }
    }
    @MainActor @discardableResult private func refreshStatus(visible: Bool = false) async -> Bool {
        guard active, let original = server.owner, !Task.isCancelled else { return false }
        do {
            let response = try await server.request("car_automations_status", ["visible": visible])
            guard active, !Task.isCancelled, server.owner?.url == original.url, server.owner?.token == original.token else { return false }
            status = try JSONDecoder().decode(ChargingStatus.self, from: JSONSerialization.data(withJSONObject: response))
            statusError = false
            return true
        } catch {
            if active && !Task.isCancelled && server.owner?.url == original.url && server.owner?.token == original.token { statusError = true }
            return false
        }
    }
    @MainActor private func save() async {
        guard let saved, !saving else { return }
        saving = true; defer { saving = false }
        do {
            let response = try await server.request("car_automations_update", ["revision": saved.revision, "settings": draft])
            let value = try JSONDecoder().decode(ChargingConfiguration.self, from: JSONSerialization.data(withJSONObject: response))
            self.saved = value; draft = value.settings; error = ""
            await refreshStatus()
        } catch { self.error = "Could not save. Check the values or reload settings before trying again." }
    }
}
