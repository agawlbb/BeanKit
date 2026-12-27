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
    let work_trip: WorkChargingTrip?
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
    @State private var field: ChargingRuleField?
    @State private var input = ""
    @State private var error = ""
    @State private var statusError = false
    @State private var statusWork: Task<Void, Never>?
    @State private var saving = false
    @State private var loading = false
    @State private var discardForReload = false
    @State private var editingOffset = false
    @State private var offsetInput = ""
    @State private var offsetTrip: WorkChargingTrip?
    @State private var updatingTrip = false
    private var dirty: Bool { saved != nil && draft != saved?.settings }
    private var editorDirty: Bool { field.map { parsedInput != draft[$0.section]?[$0.key] } ?? false }
    private var active: Bool { navigation.page == .carAutomations && phase == .active }
    private var preview: Bool {
        #if DEBUG && targetEnvironment(simulator)
        ProcessInfo.processInfo.arguments.contains("--preview-car-automations")
        #else
        false
        #endif
    }
    private var valid: Bool { ["pre_trip", "trip_end"].allSatisfy { ChargingRuleField.validationErrors(draft, section: $0).isEmpty } }

    var body: some View {
        Form {
            if server.owner == nil && !preview {
                NavigationLink("Connect to BeanKit") { ServerSettingsView() }
            } else {
                if statusError { Section("Charging plan") { Text("Status unavailable").foregroundStyle(.secondary) } }
                else if let status {
                    if status.visible { statusSection(status) }
                    else { Section("Charging plan") { Text("No charging plan to display").foregroundStyle(.secondary) } }
                } else { Section("Charging plan") { ProgressView("Loading status…") } }
                Section {
                    statusRow("Current charge", percent(status?.charging?.battery_percent))
                    statusRow("Set limit", percent(status?.charging?.limit_percent))
                }
                if let saved {
                    if !saved.enabled { Section { Label("Car automations are disabled", systemImage: "pause.circle").foregroundStyle(.secondary) } }
                    settingsSection("pre_trip", title: "Home · Before trip", footer: "The lowest current or forecast temperature during charging determines the limit. Missing weather or current uses the highest limit and longest time.")
                    settingsSection("trip_end", title: "Work · Before trip end", footer: "The trip’s charging test determines when to change the limit. Cold conditions take priority over cool conditions.")
                } else if loading { Section { ProgressView("Loading settings…") } }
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
            Button(saving ? "Saving…" : "Save") { Task { await save() } }.disabled(!dirty || saving || !valid || loading || editorDirty)
        } }
        .sheet(item: $field) { selected in
            NavigationStack {
                Form {
                    Section {
                        HStack {
                            TextField(selected.title, text: $input).keyboardType(.numbersAndPunctuation)
                                .accessibilityLabel(selected.title).accessibilityIdentifier("charging.value")
                            Text(selected.unit).foregroundStyle(.secondary)
                        }
                        if let error = selected.error(for: parsedInput) { Text(error).foregroundStyle(.red) }
                    }
                }
                    .navigationTitle(selected.title)
                    .navigationBarTitleDisplayMode(.inline)
                    .phoneMenu()
                    .toolbar {
                        ToolbarItem(placement: .cancellationAction) { Button("Cancel") { field = nil } }
                        ToolbarItem(placement: .confirmationAction) { Button("Done") {
                            guard let value = parsedInput else { return }
                            draft[selected.section]?[selected.key] = value
                            field = nil
                        }.disabled(selected.error(for: parsedInput) != nil) }
                    }
            }.phoneSheet().interactiveDismissDisabled(editorDirty)
        }
        .sheet(isPresented: $editingOffset) {
            NavigationStack {
                Form {
                    LabeledContent("Start before departure") {
                        TextField("Hours", text: $offsetInput).keyboardType(.decimalPad)
                            .accessibilityIdentifier("charging.offset.value")
                        Text("hours")
                    }
                }
                .navigationTitle("Start before departure")
                .phoneMenu()
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("Cancel") { editingOffset = false } }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Save") { Task { await updateTrip(offsetHours: parsedOffset) } }
                            .disabled(parsedOffset == nil || updatingTrip)
                    }
                }
            }.phoneSheet()
        }
        .onChange(of: server.owner?.url) { _, _ in statusWork?.cancel(); saved = nil; draft = [:]; status = nil }
        .onChange(of: active) { _, visible in if !visible { statusWork?.cancel() } }
        .onDisappear { statusWork?.cancel() }
        .task(id: active ? (server.owner?.token ?? (preview ? "preview" : nil)) : nil) {
            guard active else { return }
            if preview { await load(); return }
            guard server.owner != nil else { return }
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
    private var parsedOffset: Double? {
        guard let value = try? Double(offsetInput, format: .number), value.isFinite, value > 0, value <= 168 else { return nil }
        return value
    }

    private func settingsSection(_ section: String, title: String, footer: String) -> some View {
        Section {
            ForEach(ChargingRuleField.fields(section)) { selected in
                Button {
                    guard let value = draft[section]?[selected.key] else { return }
                    input = value.formatted(.number.grouping(.never)); field = selected
                } label: {
                    ViewThatFits(in: .horizontal) {
                        HStack(alignment: .firstTextBaseline, spacing: 12) {
                            Text(selected.title).foregroundStyle(.primary).fixedSize()
                            Spacer(minLength: 0)
                            ruleValue(selected)
                        }
                        VStack(alignment: .leading, spacing: 6) {
                            Text(selected.title).foregroundStyle(.primary).fixedSize(horizontal: false, vertical: true)
                            HStack { Spacer(minLength: 0); ruleValue(selected) }
                        }
                    }.padding(.vertical, 4).contentShape(Rectangle())
                }.buttonStyle(.plain).disabled(saving || loading)
                    .accessibilityAddTraits(.isButton)
                    .accessibilityLabel(selected.title).accessibilityValue(fieldValue(selected))
                    .accessibilityIdentifier("charging." + selected.id)
            }
            ForEach(ChargingRuleField.validationErrors(draft, section: section), id: \.self) { Text($0).foregroundStyle(.red) }
        } header: { Text(title) } footer: { Text(footer) }
    }
    private func fieldValue(_ field: ChargingRuleField) -> String {
        guard let value = draft[field.section]?[field.key] else { return "—" }
        if ["%", "°F"].contains(field.unit) { return value.formatted() + field.unit }
        return value.formatted() + " " + (field.unit == "hours" && value == 1 ? "hour" : field.unit)
    }
    private func ruleValue(_ field: ChargingRuleField) -> some View {
        HStack(spacing: 6) {
            Text(fieldValue(field)).monospacedDigit().foregroundStyle(.secondary)
            Image(systemName: "chevron.right").font(.caption.weight(.semibold)).foregroundStyle(.tertiary)
        }.fixedSize()
    }

    @ViewBuilder private func statusSection(_ value: ChargingStatus) -> some View {
        Section("Charging plan") {
            if !value.available { Text("Trip status unavailable").foregroundStyle(.secondary) }
            else {
                if let trip = date(value.trip_time) { statusRow(value.kind == "pre_trip" ? "Trip starts" : "Trip ends", time(trip)) }
                if let trip = value.work_trip {
                    if trip.disabled { Text("Disabled for this trip") }
                    else {
                        if trip.showsTest, let test = date(trip.test_at) {
                            statusRow("Charging test", ChargingStartTime.string(test, locale: deviceLocale, timeZone: deviceTimeZone))
                        } else if trip.showsChargeChange, let planned = date(trip.planned_at) {
                            statusRow("Charging starts", ChargingStartTime.string(planned, locale: deviceLocale, timeZone: deviceTimeZone))
                        }
                        if trip.canEditOffset, let minutes = trip.offset_minutes {
                            Button {
                                offsetTrip = trip
                                offsetInput = (minutes / 60).formatted(.number.grouping(.never).precision(.fractionLength(0...4)))
                                editingOffset = true
                            } label: { statusRow("Start before departure", Duration.seconds(minutes * 60).formatted(.units(allowed: [.hours, .minutes]))) }
                            .accessibilityIdentifier("charging.offset")
                        }
                        Button("Disable for this trip", role: .destructive) {
                            offsetTrip = trip
                            Task { await updateTrip(disable: true) }
                        }.disabled(updatingTrip)
                    }
                } else if value.kind == "pre_trip" {
                    statusRow("Planned charge limit", percent(value.target_percent))
                    if let planned = date(value.planned_at) {
                        statusRow("Charging starts", ChargingStartTime.string(planned, locale: deviceLocale, timeZone: deviceTimeZone))
                    }
                }
            }
        }
    }
    private func statusRow(_ label: String, _ value: String) -> some View {
        LabeledContent(label) { Text(value).foregroundStyle(.secondary).multilineTextAlignment(.trailing) }
    }
    @MainActor private func updateTrip(disable: Bool = false, offsetHours: Double? = nil) async {
        guard let trip = offsetTrip, let original = server.owner, !updatingTrip else { return }
        updatingTrip = true; defer { updatingTrip = false }
        var body: [String: Any] = ["trip_id": trip.trip_id, "revision": trip.revision]
        if disable { body["disable"] = true }
        else if let offsetHours { body["offset_minutes"] = offsetHours * 60 }
        else { return }
        do {
            let response = try await server.request("car_automations_trip_update", body)
            guard server.owner?.url == original.url, server.owner?.token == original.token else { return }
            status = try JSONDecoder().decode(ChargingStatus.self, from: JSONSerialization.data(withJSONObject: response))
            editingOffset = false; offsetTrip = nil; error = ""
        } catch {
            if server.owner?.url == original.url && server.owner?.token == original.token {
                error = "Could not update this trip. Refresh and try again."
            }
        }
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
        #if DEBUG && targetEnvironment(simulator)
        if preview {
            let configuration = """
            {"revision":1,"enabled":true,"settings":{"pre_trip":{"hours_before":11,"base_percent":95,"cold_temperature_f":50,"cold_percent":100},"trip_end":{"hours_before":5,"low_amps_threshold":20,"low_amps_hours_before":11,"base_percent":90,"cool_temperature_f":50,"cool_percent":95,"cold_temperature_f":40,"cold_percent":100}}}
            """
            let observation = """
            {"visible":true,"available":true,"kind":"pre_trip","trip_time":"2026-12-16T15:00:00Z","planned_at":"2026-12-16T04:00:00Z","target_percent":100,"at_location":true,"plugged_in":true,"available_amps":48,"temperature":{"temperature_f":38,"source":"forecast"},"observed_at":"2026-12-15T18:00:00Z","car_timezone":"America/New_York","charging":{"state":"Charging","battery_percent":67,"limit_percent":100,"completion_at":"2026-12-16T10:00:00Z"}}
            """
            saved = try? JSONDecoder().decode(ChargingConfiguration.self, from: Data(configuration.utf8))
            draft = saved?.settings ?? [:]
            status = try? JSONDecoder().decode(ChargingStatus.self, from: Data(observation.utf8))
            return
        }
        #endif
        guard let original = server.owner, !loading else { return }
        loading = true; defer { loading = false }
        do {
            let response = try await server.request("car_automations")
            let value = try JSONDecoder().decode(ChargingConfiguration.self, from: JSONSerialization.data(withJSONObject: response))
            guard server.owner?.url == original.url, server.owner?.token == original.token else { return }
            saved = value; draft = value.settings; error = ""
        } catch { if server.owner?.token == original.token { self.error = "Could not load car automations." } }
    }
    @MainActor @discardableResult private func refreshStatus(visible: Bool = false) async -> Bool {
        if preview { return true }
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
        #if DEBUG && targetEnvironment(simulator)
        if preview, let saved, valid {
            self.saved = ChargingConfiguration(revision: saved.revision + 1, settings: draft, enabled: saved.enabled)
            return
        }
        #endif
        guard let saved, let original = server.owner, !saving, valid else { return }
        saving = true; defer { saving = false }
        do {
            let response = try await server.request("car_automations_update", ["revision": saved.revision, "settings": draft])
            let value = try JSONDecoder().decode(ChargingConfiguration.self, from: JSONSerialization.data(withJSONObject: response))
            guard server.owner?.url == original.url, server.owner?.token == original.token else { return }
            self.saved = value; draft = value.settings; error = ""
            await refreshStatus()
        } catch { self.error = "Could not save. Check the values or reload settings before trying again." }
    }
}
