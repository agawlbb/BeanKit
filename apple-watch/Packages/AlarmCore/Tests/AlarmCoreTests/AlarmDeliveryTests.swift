// SPDX-License-Identifier: MPL-2.0
import Foundation
import Testing
@testable import AlarmCore

@Test @MainActor func coldSessionRetainsCancellationAndAckUntilHandoff() throws {
    let outbox = AlarmMessageOutbox()
    let id = UUID()
    outbox.enqueue(AlarmMessage(.cancel, id: id))
    outbox.enqueue(AlarmMessage(.cancel, id: id))
    outbox.enqueue(AlarmMessage(.cancellationAcknowledged, id: id))
    #expect(outbox.count == 2)
    var active = false
    var sent: [AlarmMessage] = []
    #expect(throws: AlarmError.self) {
        try outbox.flush { message in
            guard active else { throw AlarmError.unavailable }
            sent.append(message)
        }
    }
    #expect(outbox.count == 2)
    active = true
    try outbox.flush { message in
        guard active else { throw AlarmError.unavailable }
        sent.append(message)
    }
    #expect(sent.map(\.kind) == [.cancel, .cancellationAcknowledged])
    #expect(outbox.count == 0)
}

@Test @MainActor func settingsCoalescingNeverErasesOtherOccurrenceCancellations() {
    let outbox = AlarmMessageOutbox()
    let a = UUID(), b = UUID()
    let latest = SettingsUpdate(value: AlarmSettings(hour: 9))
    outbox.enqueue(AlarmMessage(.settings, settings: SettingsUpdate()))
    outbox.enqueue(AlarmMessage(.cancel, id: a))
    outbox.enqueue(AlarmMessage(.settings, settings: latest))
    outbox.enqueue(AlarmMessage(.cancel, id: b))
    var sent: [AlarmMessage] = []
    outbox.flush { sent.append($0) }
    #expect(sent.filter { $0.kind == .cancel }.map(\.id) == [a, b])
    #expect(sent.first { $0.kind == .settings }?.settings?.id == latest.id)
}

@Test @MainActor func activationCanFinishAfterStopStarts() async throws {
    var active = false
    let activation = Task { @MainActor in
        try await Task.sleep(for: .milliseconds(10))
        active = true
    }
    try await AlarmActivation.wait(timeout: .seconds(1), pollInterval: .milliseconds(1)) { active }
    try await activation.value
    #expect(active)
}

@Test @MainActor func activationIsBoundedAndCancellationAware() async {
    do {
        try await AlarmActivation.wait(timeout: .milliseconds(5), pollInterval: .milliseconds(1)) { false }
        Issue.record("Activation must not wait indefinitely")
    } catch { #expect(error is AlarmError) }
    let task = Task { @MainActor in
        do {
            try await AlarmActivation.wait { false }
            Issue.record("Cancelled activation unexpectedly succeeded")
        } catch { #expect(error is CancellationError) }
    }
    task.cancel()
    await task.value
}

@Test @MainActor func expiredActivityCancelsLiveWorkButStillRunsDurableHandoff() async {
    let activity = AlarmCancellationActivityState()
    activity.expire()
    var journaled = false
    var liveRequest = false
    let task = Task { @MainActor in
        journaled = true
        if !Task.isCancelled { liveRequest = true }
        activity.finish()
    }
    activity.attach(task)
    await task.value
    #expect(journaled)
    #expect(!liveRequest)
}

@Test @MainActor func completionEndsItsActivityWithoutCancellingLaterWork() async {
    let activity = AlarmCancellationActivityState()
    var completed = false
    let task = Task { @MainActor in completed = true; activity.finish() }
    activity.attach(task)
    await task.value
    #expect(activity.wait(timeout: 0))
    activity.expire()
    #expect(completed)
}

@Test @MainActor func replyTimeoutAndLateCallbacksCannotDoubleComplete() async {
    let waiter = AlarmReplyWaiter()
    do {
        _ = try await waiter.wait(timeout: .milliseconds(5)) {}
        Issue.record("Missing reply must time out")
    } catch { #expect(error is AlarmError) }
    #expect(!waiter.resolve(.success(AlarmReply())))
}

@Test @MainActor func cancellationReleasesPendingReplyAndIgnoresLateAck() async {
    let waiter = AlarmReplyWaiter()
    var sent = false
    let task = Task { @MainActor in
        do {
            _ = try await waiter.wait { sent = true }
            Issue.record("Expired live request unexpectedly succeeded")
        } catch { #expect(error is CancellationError) }
    }
    while !sent { await Task.yield() }
    task.cancel()
    await task.value
    #expect(!waiter.resolve(.success(AlarmReply())))
}

@Test @MainActor func liveReplyWinsBeforeActivityExpiration() async throws {
    let waiter = AlarmReplyWaiter()
    let reply = try await waiter.wait {
        #expect(waiter.resolve(.success(AlarmReply())))
    }
    #expect(reply.success)
    #expect(!waiter.resolve(.failure(CancellationError())))
}

@Test @MainActor func contextFailureCannotBlockDurableCancellation() {
    let outbox = AlarmMessageOutbox()
    let id = UUID()
    outbox.enqueue(AlarmMessage(.settings, settings: SettingsUpdate()))
    outbox.enqueue(AlarmMessage(.cancel, id: id))
    var sent: [UUID] = []
    do {
        try outbox.flush { message in
            if message.kind == .settings { throw AlarmError.unavailable }
            if let id = message.id { sent.append(id) }
        }
        Issue.record("Settings transport should fail")
    } catch {}
    #expect(sent == [id])
    #expect(outbox.count == 1)
}
