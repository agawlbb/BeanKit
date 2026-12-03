// SPDX-License-Identifier: MPL-2.0
import Foundation

/// One reply, cancellation or timeout wins; later transport callbacks are inert.
@MainActor public final class AlarmReplyWaiter {
    private var continuation: CheckedContinuation<AlarmReply, Error>?
    private var timeoutTask: Task<Void, Never>?
    private var started = false
    public init() {}

    public func wait(timeout: Duration = .seconds(12), send: () -> Void) async throws -> AlarmReply {
        guard !started else { throw AlarmError.unavailable }
        started = true
        return try await withTaskCancellationHandler {
            try Task.checkCancellation()
            return try await withCheckedThrowingContinuation { continuation in
                self.continuation = continuation
                timeoutTask = Task { @MainActor [weak self] in
                    do { try await Task.sleep(for: timeout) } catch { return }
                    self?.resolve(.failure(AlarmError.timedOut))
                }
                send()
            }
        } onCancel: {
            Task { @MainActor in self.resolve(.failure(CancellationError())) }
        }
    }

    @discardableResult public func resolve(_ result: Result<AlarmReply, Error>) -> Bool {
        guard let continuation else { return false }
        self.continuation = nil
        timeoutTask?.cancel(); timeoutTask = nil
        continuation.resume(with: result)
        return true
    }
}
