// SPDX-License-Identifier: MPL-2.0
import AlarmCore
import AlarmKit
import SwiftUI
import Observation
import UIKit

@MainActor @Observable final class PhoneAlarmRuntime {
    static let shared = PhoneAlarmRuntime()
    let scheduler = PhoneAlarmScheduler()
    let coordinator: PairCoordinator
    private var observation: Task<Void, Never>?
    var authorizationState = AlarmManager.shared.authorizationState
    var permissionError: String?
    private var requestingPermission = false

    private init() {
        coordinator = PairCoordinator(role: .phone, scheduler: scheduler, link: AlarmConnectivity.shared, persistence: makeStore())
        observation = Task { [weak self] in
            for await _ in AlarmManager.shared.alarmUpdates {
                guard let self else { return }
                await AlarmBackgroundCancellation.run { await self.coordinator.reconcilePhone() }.value
            }
        }
    }

    func foreground() async {
        #if DEBUG && targetEnvironment(simulator)
        if ProcessInfo.processInfo.arguments.contains("--preview-companion") { return }
        #endif
        await checkAuthorization()
        await coordinator.synchronize()
    }

    func checkAuthorization() async {
        authorizationState = AlarmManager.shared.authorizationState
        if authorizationState == .authorized { permissionError = nil }
        guard UIApplication.shared.applicationState == .active,
              authorizationState == .notDetermined, !requestingPermission else { return }
        requestingPermission = true
        defer { requestingPermission = false }
        do {
            authorizationState = try await AlarmManager.shared.requestAuthorization()
            permissionError = nil
        } catch {
            permissionError = error.localizedDescription
            authorizationState = AlarmManager.shared.authorizationState
        }
    }
}

struct PhoneAlarmsView: View {
    private let runtime = PhoneAlarmRuntime.shared
    var body: some View {
        AlarmHomeView(coordinator: runtime.coordinator,
                      phoneAlarmsDenied: runtime.authorizationState == .denied,
                      permissionError: runtime.permissionError)
    }
}
