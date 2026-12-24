import SwiftUI
import BeanKitCore

struct ControlsView: View {
    @StateObject private var model = WatchModel()
    @Environment(\.scenePhase) private var scenePhase
    @State private var setup = false
    @State private var entryReady = false
    @State private var alarmNavigationID = UUID()
    @State private var entryTask: Task<Void, Never>?
    var body: some View {
        Group {
          if scenePhase != .active || !entryReady {
            Color.black
          } else if model.showingAlarms {
            WatchAlarmHomeView(coordinator: WatchAlarmRuntime.shared.coordinator)
                .id(alarmNavigationID)
                .onAppear { model.alarmsPresented() }
                .tileSwipe(onSwipe: model.swipe)
          } else if model.showingPodcast {
            PodcastPlaybackView(onSwipe: model.swipe)
          } else if model.showingSettings {
            WatchSettingsView(model: model)
          } else if model.device?.panel?.type == "on_duty" {
            FlightTileView(state: model.observed, fresh: model.stateFresh, onSwipe: model.swipe)
                .id(model.flightEntryID)
          } else if model.device?.panel?.type == "exercise" {
            GeometryReader { geometry in
                VStack(spacing: 4) {
                    actionControl("start_exercise", "Start exercise", compact: true)
                    ExercisePlaybackView().frame(maxWidth: .infinity, maxHeight: .infinity)
                    actionControl("stop_exercise", "Stop exercise", compact: true)
                }
                .padding(.horizontal, 5)
                .frame(width: geometry.size.width, height: geometry.size.height)
                .tileSwipe(onSwipe: model.swipe)
            }
          } else {
           GeometryReader { geometry in
           ScrollView {
            VStack(spacing: 10) {
                if let d = model.device {
                    if let p = d.panel, p.type == "driving" {
                        let rgb = p.color ?? [92, 225, 193]
                        Rectangle().fill(Color(red: Double(rgb[0])/255, green: Double(rgb[1])/255, blue: Double(rgb[2])/255)).frame(height: 5).accessibilityHidden(true)
                    }
                    if let p = d.panel, p.type != "fan" { panel(p) } else { device(d) }
                } else if model.connection != nil {
                    Text("No panel selected").font(.headline)
                } else {
                    Image(systemName: "fan.fill").font(.largeTitle).foregroundStyle(.mint)
                    Text("BeanKit").font(.headline)
                    Text("Connect to BeanKit server").font(.caption)
                    Button("Pair watch") { setup = true }
                }
            }.padding(.horizontal, 5)
                .frame(maxWidth: .infinity, minHeight: geometry.size.height, alignment: .top)
                .tileSwipe(onSwipe: model.swipe)
        }
           }
          }
        }
        .persistentSystemOverlays(.hidden)
        .onReceive(NotificationCenter.default.publisher(for: .commandOutcomeSaved)) { note in
            if let id = note.object as? String { model.refreshCommandOutcome(id) }
        }
        .onReceive(NotificationCenter.default.publisher(for: .flightTripSaved)) { _ in model.refreshFlightTrip() }
        .onReceive(NotificationCenter.default.publisher(for: .companionSnapshotSaved)) { note in
            model.receiveCompanion(note.object as? CompanionSnapshot)
        }
        .onReceive(NotificationCenter.default.publisher(for: .serverConnectionSaved)) { _ in model.serverMigrated() }
        .onReceive(NotificationCenter.default.publisher(for: .panelSelectionSaved)) { note in
            if let selection = note.object as? PanelSelection { model.receivePanelSelection(selection) }
        }
        .onLongPressGesture { if !model.showingAlarms { setup = true } }
        .onOpenURL { url in
            if url.scheme == "fancontrol", url.host == "active" { entryTask?.cancel(); model.endOpening(); scheduleEntry() }
            if url.scheme == "fancontrol", url.host == "alarms" {
                entryTask?.cancel(); setup = false; alarmNavigationID = UUID(); model.openAlarms()
                entryReady = scenePhase == .active
            }
        }
        .sheet(isPresented: $setup, onDismiss: { model.enter(resetSelection: false); entryReady = scenePhase == .active }) { WatchSettingsView(model: model) }
        .task { await WatchAlarmRuntime.shared.foreground() }
        .onAppear { scheduleEntry() }
        .onDisappear { entryTask?.cancel(); entryReady = false; model.leave() }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active && !setup { scheduleEntry() }
            else { entryTask?.cancel(); entryReady = false; model.suspendOpening(background: phase == .background); model.leave() }
        }
        .onChange(of: setup) { _, value in if value { model.manualNavigation(); model.leave() } }
    }
    private func scheduleEntry() {
        entryTask?.cancel()
        entryReady = false
        entryTask = Task { @MainActor in
            // Let an incoming complication URL select its destination before entry work.
            await Task.yield()
            guard !Task.isCancelled, scenePhase == .active, !setup else { return }
            await model.prepareOpening()
            guard !Task.isCancelled, scenePhase == .active, !setup else { return }
            model.enter(); entryReady = true
        }
    }
    private func control(_ action: String, _ label: String, known: Bool = true, enabled: Bool = true) -> some View {
        let applies = model.feedback.map { $0.command == action || ToggleIntent.replaces(action, $0.command) } ?? false
        let feedback = applies ? model.feedback : nil
        let gray = feedback?.gray ?? (!model.stateFresh || !known)
        let shown = feedback?.label ?? label
        let blocked = model.busy && !ToggleIntent.replaces(action, model.feedback?.command)
        return Button { model.send(action, label: label) } label: {
            Text(shown).frame(maxWidth: .infinity, minHeight: 40).foregroundStyle(gray ? Color.gray : Color.mint)
        }
        .tint(gray ? Color.gray.opacity(0.25) : Color.mint.opacity(0.18))
        .disabled(blocked || !enabled)
    }
    @ViewBuilder private func device(_ d: Device) -> some View {
        let state = model.observed["state"] as? String
        let available = state == "on" || state == "off"
        if ["script", "scene"].contains(d.domain) {
            actionControl("activate", "Run")
        } else if ["fan", "light", "switch", "input_boolean"].contains(d.domain) {
            // Label projects the absolute next state immediately on the originating control.
            let pending = model.feedback?.phase != .confirmed && (model.feedback?.command == "turn_on" || model.feedback?.command == "turn_off")
            let action = pending ? ToggleIntent.opposite(model.feedback!.command)! : state == "on" ? "turn_off" : "turn_on"
            control(action, pending ? model.feedback!.label : state == "on" ? "ON" : "OFF", known: available)
                
            if d.domain == "fan" {
                let percentage = (model.observed["attributes"] as? [String: Any])?["percentage"] as? Int
                let speed = percentage.flatMap { value in Evidence.percentages.firstIndex(where: { $0 >= value }).map { $0 + 1 } }
                HStack {
                    Button("−") { model.adjust(-1) }.disabled(!model.canAdjustSpeed || model.displayedSpeed <= 1)
                    Text(model.speedDraft.map(String.init) ?? (model.feedback?.command.hasPrefix("speed") == true ? model.feedback!.label : speed.map(String.init) ?? "1"))
                        .foregroundStyle((model.feedback?.command.hasPrefix("speed") == true ? model.feedback!.gray : !model.stateFresh || percentage == nil || model.speedDraft != nil) ? Color.gray : Color.mint)
                    Button("+") { model.adjust(1) }.disabled(!model.canAdjustSpeed || model.displayedSpeed >= 6)
                }
                .tint(.mint)
                let direction = (model.observed["attributes"] as? [String: Any])?["direction"] as? String
                let directionKnown = available && ["forward", "reverse"].contains(direction ?? "")
                let directionPending = model.feedback?.phase != .confirmed && ToggleIntent.family(model.feedback?.command ?? "") == "direction"
                let directionAction = directionPending ? ToggleIntent.opposite(model.feedback!.command)! : directionKnown && direction == "forward" ? "direction_reverse" : "direction_forward"
                control(directionAction, directionPending ? model.feedback!.label : directionKnown ? (direction == "reverse" ? "Reverse" : "Forward") : "Forward / Reverse", known: directionKnown)
            }
        } else { Text("Controls unavailable").foregroundStyle(.gray) }
    }
    @ViewBuilder private func panel(_ p: Panel) -> some View {
        if p.type == "driving" {
            // Five controls fill a two-column, three-row grid; the final cell stays empty.
            LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 8) {
                cover("garage", "Garage")
                cover("trunk", "Trunk")
                climate(p)
                actionControl("honk", "Honk Horn")
                Button("Podcast", action: model.openPodcast)
                    .foregroundStyle(.gray).tint(Color.gray.opacity(0.25)).disabled(model.busy)
            }
        } else if p.type == "exercise" {
            actionControl("start_exercise", "Start exercise", compact: true)
            ExercisePlaybackView()
            actionControl("stop_exercise", "Stop exercise", compact: true)
        } else {
            let battery = model.observed["battery"] as? Double
            Text(battery.map { String(format: "%.0f%%", $0) } ?? "?%")
                .foregroundStyle(model.stateFresh && battery != nil ? Color.mint : Color.gray)
            climate(p)
            actionControl("leave", p.script_label ?? "Leave for work")
        }
    }
    @ViewBuilder private func actionControl(_ action: String, _ label: String, compact: Bool = false) -> some View {
        let receipt = model.actionFeedback(action)
        let gray = ActionReceipts.isGray(receipt)
        let button = Button { model.send(action, label: label) } label: {
            Text(receipt == nil ? label : "Activated")
                .frame(maxWidth: .infinity, minHeight: compact ? 36 : 40)
                .foregroundStyle(gray ? Color.gray : Color.mint)
        }
        .tint(gray ? Color.gray.opacity(0.25) : Color.mint.opacity(0.18))
        .disabled(model.busy)
        if compact {
            button.buttonStyle(.plain)
                .background(gray ? Color.gray.opacity(0.12) : Color.mint.opacity(0.10), in: RoundedRectangle(cornerRadius: 22))
        } else { button }
    }
    private func climate(_ p: Panel) -> some View {
        let on = model.stateFresh && model.observed["climate_on"] as? Bool == true
        let pending = model.feedback?.phase != .confirmed && model.feedback?.command.hasPrefix("climate_") == true
        let action = CommandPolicy.climateIntent(observedOn: on, fresh: model.stateFresh, previous: pending ? model.feedback?.command : nil)
        let available = model.observed[on && p.type == "driving" ? "climate_off_available" : "climate_available"] as? Bool == true
        return control(action, "\(p.climate_label ?? "Climate")\n\(on ? "ON" : "OFF")", known: available)
    }
    private func cover(_ role: String, _ title: String) -> some View {
        let observed = model.observed[role + "_state"] as? String
        let matching = model.feedback?.command.hasPrefix(role + "_") == true
        let action = matching && model.feedback?.phase != .confirmed ? ToggleIntent.opposite(model.feedback!.command)! : role + "_" + Evidence.coverIntent(observed)
        return control(action, title + "\n" + ToggleIntent.coverPresentation(observed), known: observed == "open" || observed == "closed")
    }
}

extension View {
    func tileSwipe(onSwipe: @escaping (Int) -> Void) -> some View {
        // Install on the content inside ScrollView, so its recognizer does not
        // take the horizontal drag before navigation can cancel a child button.
        // Recognize early, including over controls and the spaces between them.
        contentShape(Rectangle())
            .highPriorityGesture(DragGesture(minimumDistance: TileSwipe.minimumDistance)
                .onEnded { value in
                    if let direction = TileSwipe.direction(x: value.translation.width, y: value.translation.height) {
                        onSwipe(direction)
                    }
                })
    }
}
