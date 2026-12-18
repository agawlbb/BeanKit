import XCTest
@testable import BeanKitCore

final class AlarmOpeningTests: XCTestCase {
    func testComplicationBeforeActivationSurvivesBackgroundCallbacks() {
        var alarms = AlarmOpening()
        alarms.request()
        alarms.background() // URL received before the scene becomes active.
        XCTAssertTrue(alarms.requested)
        var opening = PanelOpening()
        opening.begin(explicitNavigation: alarms.requested)
        XCTAssertFalse(opening.canChangeScreen) // Phone/default/playback replies lose.
        alarms.present()
        XCTAssertTrue(alarms.requested)
    }

    func testRepeatedForegroundEntryKeepsAlarmsUntilBackground() {
        var alarms = AlarmOpening()
        alarms.request()
        alarms.present()
        // Transient inactive/active transitions do not end a visible opening.
        alarms.present()
        XCTAssertTrue(alarms.requested)
        alarms.background()
        XCTAssertFalse(alarms.requested) // Ordinary reopening uses its default.
    }

    func testNewComplicationRequestWinsAfterPreviousAlarmOpening() {
        var alarms = AlarmOpening()
        alarms.request()
        alarms.present()
        alarms.request()
        alarms.background()
        XCTAssertTrue(alarms.requested)
        alarms.present()
        alarms.background()
        XCTAssertFalse(alarms.requested)
    }

    func testManualSwipeOrActivePanelClearsExplicitDestination() {
        var alarms = AlarmOpening()
        alarms.request()
        alarms.clear()
        alarms.present()
        XCTAssertFalse(alarms.requested)
        var opening = PanelOpening()
        opening.begin(explicitNavigation: alarms.requested)
        XCTAssertTrue(opening.canChangeScreen)
    }
}
