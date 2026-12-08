import XCTest
@testable import BeanKitCore

final class RefreshRecoveryTests: XCTestCase {
    func testChangeArrivingDuringRefreshRemainsPending() {
        var changes = RefreshInvalidations()
        changes.insert(["flights"])
        XCTAssertEqual(changes.claim(), ["flights"])
        changes.insert(["flights", "configuration"])
        XCTAssertEqual(changes.claim(), ["flights", "configuration"])
        XCTAssertTrue(changes.claim().isEmpty)
    }

    func testOldSessionCannotConsumeOrRequeueNewSessionUpdates() {
        var changes = RefreshInvalidations()
        changes.insert(["configuration"])
        let previous = changes.session
        let failedWork = changes.claim(session: previous)
        changes.reset()
        changes.insert(["flights"])
        XCTAssertTrue(changes.claim(session: previous).isEmpty)
        changes.insert(failedWork, session: previous)
        XCTAssertEqual(changes.claim(session: changes.session), ["flights"])
    }

    @MainActor func testFailedOpeningReadRecoversWithoutAnotherEvent() async {
        var attempts = 0
        let success = await RefreshRecovery.run {
            attempts += 1
            return attempts == 2
        }
        XCTAssertTrue(success)
        XCTAssertEqual(attempts, 2)
    }

    @MainActor func testCancellationStopsRecovery() async {
        var attempts = 0
        let task = Task { await RefreshRecovery.run { attempts += 1; return false } }
        await Task.yield()
        task.cancel()
        _ = await task.value
        XCTAssertLessThanOrEqual(attempts, 1)
    }
}
