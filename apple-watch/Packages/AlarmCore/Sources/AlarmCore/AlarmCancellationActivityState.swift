// SPDX-License-Identifier: MPL-2.0
import Foundation
import Dispatch

/// A single bounded OS activity, shared by its expiration callback and actor task.
public final class AlarmCancellationActivityState: @unchecked Sendable {
    private let lock = NSLock()
    private let completion = DispatchSemaphore(value: 0)
    private var task: Task<Void, Never>?
    private var expired = false
    private var finished = false
    public init() {}
    public func attach(_ task: Task<Void, Never>) {
        lock.lock()
        let cancel = expired || finished
        if !finished { self.task = task }
        lock.unlock()
        if cancel { task.cancel() }
    }
    public func expire() {
        lock.lock()
        expired = true
        let active = task
        task = nil
        let signal = !finished
        finished = true
        lock.unlock()
        active?.cancel()
        if signal { completion.signal() }
    }
    public func finish() {
        lock.lock()
        let signal = !finished
        finished = true
        task = nil
        lock.unlock()
        if signal { completion.signal() }
    }
    /// Called only on the OS activity's concurrent queue, never on the main actor.
    public func wait(timeout: TimeInterval) -> Bool {
        completion.wait(timeout: .now() + timeout) == .success
    }
}
