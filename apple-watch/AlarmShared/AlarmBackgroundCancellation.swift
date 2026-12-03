// SPDX-License-Identifier: MPL-2.0
import AlarmCore
import Foundation

enum AlarmBackgroundCancellation {
    /// Request the assertion before hopping to the main actor (notably from
    /// WatchKit's system Stop callback). Keep it alive until handoff finishes.
    @discardableResult nonisolated static func run(
        _ operation: @escaping @MainActor @Sendable () async -> Void
    ) -> Task<Void, Never> {
        let activity = AlarmCancellationActivityState()
        ProcessInfo.processInfo.performExpiringActivity(withReason: "Finish paired alarm cancellation") { expired in
            if expired { activity.expire(); return }
            if !activity.wait(timeout: 20) { activity.expire() }
        }
        let task = Task { @MainActor in
            // Even if already expired, enter the coordinator so it persists the
            // tombstone and enqueues cancellation before any cancellable await.
            await operation()
            activity.finish()
        }
        activity.attach(task)
        return task
    }
}
