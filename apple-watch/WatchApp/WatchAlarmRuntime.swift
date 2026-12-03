// SPDX-License-Identifier: MPL-2.0
import AlarmCore
import WatchKit
import WidgetKit

@MainActor final class WatchAlarmRuntime {
    static let shared = WatchAlarmRuntime()
    let scheduler = WatchAlarmScheduler()
    let coordinator: PairCoordinator

    private init() {
        coordinator = PairCoordinator(role: .watch, scheduler: scheduler, link: AlarmConnectivity.shared, persistence: makeStore())
        scheduler.coordinator = coordinator
        coordinator.onChange = { [weak scheduler] in
            scheduler?.refreshAlert()
            WidgetCenter.shared.reloadTimelines(ofKind: "BeanKitAlarms")
        }
    }

    func foreground() async { await coordinator.synchronize() }
}
