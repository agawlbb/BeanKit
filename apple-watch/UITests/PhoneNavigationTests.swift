import XCTest

final class PhoneNavigationTests: XCTestCase {
    private var app: XCUIApplication!
    override func setUpWithError() throws {
        continueAfterFailure = false
        app = XCUIApplication()
        app.launchArguments = ["--preview-companion", "--preview-messages", "-phonePageSelection", ""]
        app.launch()
        XCTAssertTrue(app.buttons["navigation.menu"].waitForExistence(timeout: 10))
    }
    private func select(_ section: String) {
        app.buttons["navigation.menu"].tap()
        let destination = app.buttons["navigation.\(section)"]
        XCTAssertTrue(destination.waitForExistence(timeout: 3))
        destination.tap()
    }
    func testEverySectionAndNestedSettingsKeepMenuAvailable() {
        for section in ["tiles", "podcasts", "music", "alarms", "settings", "messages"] {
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
    func testMessageDetailMarksOnlyThatMessageReadAndRetainsContent() {
        XCTAssertEqual(app.buttons["navigation.menu"].value as? String, "1 unread messages")
        app.buttons.containing(.staticText, identifier: "Sample message").firstMatch.tap()
        XCTAssertTrue(app.navigationBars["Message"].waitForExistence(timeout: 3))
        XCTAssertTrue(app.buttons["navigation.menu"].exists)
        XCTAssertTrue(app.staticTexts["Synthetic message for navigation checks."].exists)
        let cleared = NSPredicate(format: "value == nil OR value == %@", "")
        expectation(for: cleared, evaluatedWith: app.buttons["navigation.menu"])
        waitForExpectations(timeout: 3)
        select("alarms")
        XCTAssertTrue(app.navigationBars["Alarms"].waitForExistence(timeout: 3))
        select("messages")
        XCTAssertTrue(app.staticTexts["Sample message"].exists)
    }
    func testUnsavedSetupRequiresDiscardAndAlarmSheetsHaveMenu() {
        select("settings")
        app.buttons["BeanKit server"].tap()
        let address = app.textFields["Server HTTPS address"]
        XCTAssertTrue(address.waitForExistence(timeout: 3))
        address.tap(); address.typeText("https://example.invalid")
        select("alarms")
        app.buttons["Keep Editing"].tap()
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
