import Foundation

/// Synchronous atomic persistence before watchOS receives completion of a notification action.
/// The watch adapter owns one instance and serializes access on its main actor.
public final class MessageReadOutbox {
    private let root: URL
    private let lock = NSLock()
    public init(root: URL) { self.root = root }

    public func enqueue(_ receipt: MessageReadReceipt) throws {
        guard receipt.matches(watchID: receipt.watchID) else { throw CocoaError(.fileWriteInvalidFileName) }
        try transaction { entries in
            let first = entries.filter { $0.watchID == receipt.watchID && $0.id == receipt.id }
                .map(\.readAtMS).min() ?? receipt.readAtMS
            entries.removeAll { $0.watchID != receipt.watchID || $0.id == receipt.id }
            entries.append(MessageReadReceipt(watchID: receipt.watchID, id: receipt.id, readAtMS: min(first, receipt.readAtMS)))
        }
    }
    public func acknowledge(_ receipt: MessageReadReceipt) throws {
        try transaction { $0.removeAll { $0 == receipt } }
    }
    public func pending(watchID: String?) throws -> [MessageReadReceipt] {
        try transaction { entries in
            entries.removeAll { !$0.matches(watchID: watchID) }
            return entries
        }
    }
    @discardableResult private func transaction<T>(_ change: (inout [MessageReadReceipt]) -> T) throws -> T {
        lock.lock(); defer { lock.unlock() }
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        #if os(iOS) || os(watchOS)
        try FileManager.default.setAttributes([.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication], ofItemAtPath: root.path)
        #endif
        let url = root.appendingPathComponent("read-receipts.json")
        let data = FileManager.default.fileExists(atPath: url.path) ? try Data(contentsOf: url) : nil
        var entries = try data.map { try JSONDecoder().decode([MessageReadReceipt].self, from: $0) } ?? []
        let previous = entries
        let result = change(&entries)
        if previous != entries || data == nil {
            #if os(iOS) || os(watchOS)
            try JSONEncoder().encode(entries).write(to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
            #else
            try JSONEncoder().encode(entries).write(to: url, options: .atomic)
            #endif
        }
        return result
    }
}
