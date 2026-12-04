import XCTest
@testable import BeanKitCore

final class PhonePageSelectionTests: XCTestCase {
    func testSettingsAndLegacyPagePersistence() throws {
        var selection = PhonePageSelection()
        selection.page = .settings
        XCTAssertEqual(try JSONDecoder().decode(PhonePageSelection.self, from: JSONEncoder().encode(selection)).page, .settings)
        let old = Data("{\"page\":\"music\",\"presented\":[]}".utf8)
        XCTAssertEqual(try JSONDecoder().decode(PhonePageSelection.self, from: old).page, .music)
        XCTAssertEqual(PhonePage.allCases.last, .settings)
        XCTAssertEqual(PhonePage.allCases.dropLast().last, .carAutomations)
        selection.page = .carAutomations
        XCTAssertEqual(try JSONDecoder().decode(PhonePageSelection.self, from: JSONEncoder().encode(selection)).page, .carAutomations)
    }
    func testOpeningPriorityAndManualNavigation() {
        var selection = PhonePageSelection()
        selection.updatePairing("watch-a")
        selection.page = .music
        selection.route(messageIDs: [], playing: false, opening: true)
        XCTAssertEqual(selection.page, .music)
        selection.route(messageIDs: [], playing: true, opening: true)
        XCTAssertEqual(selection.page, .podcasts)
        selection.route(messageIDs: ["new"], playing: true, opening: true)
        XCTAssertEqual(selection.page, .messages)
        selection.present(["new"])
        selection.page = .tiles
        selection.route(messageIDs: ["new"], playing: true, opening: false)
        XCTAssertEqual(selection.page, .tiles)
        selection.route(messageIDs: ["new"], playing: true, opening: true)
        XCTAssertEqual(selection.page, .podcasts)
    }

    func testNewMessageInterruptsButDuplicateAndExpiryDoNot() {
        var selection = PhonePageSelection()
        selection.present(["old"])
        selection.page = .music
        selection.route(messageIDs: ["old"], playing: false, opening: false)
        XCTAssertEqual(selection.page, .music)
        selection.route(messageIDs: ["old", "new"], playing: false, opening: false)
        XCTAssertEqual(selection.page, .messages)
        // A selected page under a modal is not yet presented.
        selection.route(messageIDs: ["old", "new"], playing: true, opening: true)
        XCTAssertEqual(selection.page, .messages)
        selection.present(["old", "new"])
        selection.page = .tiles
        selection.route(messageIDs: ["new"], playing: false, opening: false)
        XCTAssertEqual(selection.page, .tiles)
        XCTAssertEqual(selection.presented, ["new"])
    }

    func testPersistenceAndPairingReset() throws {
        var selection = PhonePageSelection()
        selection.updatePairing("watch-a")
        selection.present(["seen"])
        selection.page = .music
        let data = try JSONEncoder().encode(selection)
        var restored = try JSONDecoder().decode(PhonePageSelection.self, from: data)
        XCTAssertEqual(restored, selection)
        restored.updatePairing("watch-a")
        XCTAssertEqual(restored, selection)
        restored.updatePairing(nil)
        XCTAssertEqual(restored, PhonePageSelection())
        restored.updatePairing("watch-b")
        XCTAssertTrue(restored.presented.isEmpty)
        XCTAssertEqual(restored.page, .messages)
    }
}
