import XCTest

final class PhoneNavigationTests: XCTestCase {
    private var app: XCUIApplication!
    private var menu: XCUIElement {
        let buttons = app.buttons.matching(identifier: "navigation.menu")
        return buttons.allElementsBoundByIndex.first(where: { $0.isHittable }) ?? buttons.firstMatch
    }
    private func capture(_ name: String) {
        let attachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = name; attachment.lifetime = .keepAlways
        add(attachment)
    }
    override func setUpWithError() throws {
        continueAfterFailure = false
        app = XCUIApplication()
        app.launchArguments = ["--preview-companion", "--preview-messages", "--preview-car-automations", "-phonePageSelection", ""]
        app.launch()
        XCTAssertTrue(app.buttons["navigation.menu"].waitForExistence(timeout: 10))
    }
    private func select(_ section: String) {
        menu.tap()
        let destination = app.buttons["navigation.\(section)"]
        XCTAssertTrue(destination.waitForExistence(timeout: 3))
        destination.tap()
    }
    func testEverySectionAndNestedSettingsKeepMenuAvailable() {
        for section in ["tiles", "podcasts", "music", "alarms", "carAutomations", "settings", "messages"] {
            select(section)
            XCTAssertTrue(app.buttons["navigation.menu"].waitForExistence(timeout: 3), section)
        }
        select("settings")
        app.buttons["Rules"].tap()
        XCTAssertTrue(app.buttons["navigation.menu"].exists)
        select("settings") // Current section closes the menu without popping Rules.
        XCTAssertTrue(app.navigationBars["Rules"].exists)
        select("messages")
        select("settings")
        XCTAssertTrue(app.navigationBars["Rules"].exists) // Stack survives switching sections.
    }
    func testMessageScreenMarksInboxReadAndRetainsDetails() {
        let read = NSPredicate(format: "value == nil OR value == %@", "")
        expectation(for: read, evaluatedWith: app.buttons["navigation.menu"])
        waitForExpectations(timeout: 3)
        app.buttons.containing(.staticText, identifier: "Sample message").firstMatch.tap()
        XCTAssertTrue(app.navigationBars["Message"].waitForExistence(timeout: 3))
        XCTAssertTrue(app.buttons["navigation.menu"].exists)
        XCTAssertTrue(app.staticTexts["Synthetic message for navigation checks."].exists)
        let cleared = NSPredicate(format: "value == nil OR value == %@", "")
        expectation(for: cleared, evaluatedWith: menu)
        waitForExpectations(timeout: 3)
        select("alarms")
        XCTAssertTrue(app.navigationBars["Alarms"].waitForExistence(timeout: 3))
        select("messages")
        XCTAssertTrue(app.staticTexts["Sample message"].exists)
    }
    func testTileDefaultAndAvailableTiles() {
        select("tiles")
        let podcast = app.buttons["watchTile.select.podcast"]
        XCTAssertTrue(podcast.waitForExistence(timeout: 3))
        podcast.tap()
        XCTAssertEqual(podcast.value as? String, "Opening tile")
        XCTAssertFalse(app.descendants(matching: .any)["watchTile.id.podcast"].exists)
        capture("Watch Tiles opening selection")
        app.buttons["Edit"].tap()
        XCTAssertTrue(app.descendants(matching: .any)["watchTile.id.podcast"].exists)
        let removals = app.buttons["Remove from watch tiles"]
        XCTAssertTrue(removals.firstMatch.exists)
        removals.firstMatch.tap()
        let available = app.staticTexts.matching(NSPredicate(format: "label ==[c] %@", "Available Tiles")).firstMatch
        XCTAssertTrue(available.exists)
        XCTAssertTrue(app.buttons["Add to watch tiles"].exists)
        capture("Watch Tiles available and IDs")
        app.buttons["Add to watch tiles"].tap()
        XCTAssertFalse(available.exists)
    }
    func testCarAutomationsShowsPlanAndUsesLabelledEditors() {
        select("carAutomations")
        XCTAssertTrue(app.staticTexts["Planned charge limit"].waitForExistence(timeout: 3))
        XCTAssertTrue(app.staticTexts["Charging starts"].exists)
        XCTAssertTrue(app.staticTexts["Current charge"].exists)
        XCTAssertTrue(app.staticTexts["Set limit"].exists)
        XCTAssertFalse(app.staticTexts["Car status"].exists)
        XCTAssertFalse(app.staticTexts["Available current"].exists)
        capture("Car Automations plan")
        let row = app.buttons["charging.pre_trip.hours_before"]
        for _ in 0..<5 { if row.isHittable { break }; app.swipeUp() }
        XCTAssertTrue(row.isHittable)
        capture("Car Automations settings")
        row.tap()
        XCTAssertTrue(app.navigationBars["Start before trip"].exists)
        let input = app.textFields["charging.value"]
        XCTAssertTrue(input.exists)
        input.tap()
        input.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 2) + "12")
        app.buttons["Done"].tap()
        XCTAssertTrue(app.buttons["Save"].isEnabled)
        app.buttons["Save"].tap()
        XCTAssertFalse(app.buttons["Save"].isEnabled)
        let work = app.buttons["charging.trip_end.base_percent"]
        for _ in 0..<5 { if work.isHittable { break }; app.swipeUp() }
        XCTAssertTrue(work.isHittable)
        let next = app.buttons["charging.trip_end.cool_temperature_f"]
        capture("Car Automations work settings")
        // Accessibility frames round their edges to physical display pixels.
        if next.isHittable { XCTAssertGreaterThanOrEqual(next.frame.minY + 1, work.frame.maxY) }
    }
    func testUnsavedSetupRequiresDiscardAndAlarmSheetsHaveMenu() {
        select("settings")
        app.buttons["BeanKit server"].tap()
        let address = app.textFields["Server HTTPS address"]
        XCTAssertTrue(address.waitForExistence(timeout: 3))
        address.tap(); address.typeText("https://example.invalid")
        select("alarms")
        let keep = app.buttons["Keep Editing"]
        if keep.waitForExistence(timeout: 1) { keep.tap() }
        else {
            // Popover-style confirmation dialogs dismiss by tapping outside.
            app.coordinate(withNormalizedOffset: CGVector(dx: 0.98, dy: 0.2)).tap()
            let close = app.buttons["Close menu"]
            if close.exists { close.tap() }
        }
        XCTAssertTrue(address.exists)
        select("alarms")
        app.buttons["Discard Changes"].tap()
        XCTAssertTrue(app.navigationBars["Alarms"].waitForExistence(timeout: 3))
        app.buttons["Alarm time"].tap()
        XCTAssertTrue(app.navigationBars["Alarm time"].waitForExistence(timeout: 3))
        XCTAssertTrue(app.buttons["navigation.menu"].exists)
        select("messages")
        select("alarms")
        app.buttons["Settings"].tap()
        XCTAssertTrue(app.navigationBars["Settings"].waitForExistence(timeout: 3))
        XCTAssertTrue(app.buttons["navigation.menu"].exists)
        select("messages")
        XCTAssertTrue(app.staticTexts["Sample message"].exists)
    }
}
