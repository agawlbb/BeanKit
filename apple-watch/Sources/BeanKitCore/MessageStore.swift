import Foundation
#if canImport(Darwin)
import Darwin
#else
import Glibc
#endif

/// A separate lock inode survives atomic replacement of the data file by either process.
public final class MessageStore: @unchecked Sendable {
    public struct State: Codable, Equatable, Sendable {
        public var watchID: String?
        public var acceptAfterMS: Int64 = 0
        public var inbox = MessageInbox()
        public init() {}
    }
    private let root: URL
    public init(root: URL) { self.root = root }

    @discardableResult public func transaction<T>(_ body: (inout State) throws -> T) throws -> T {
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        #if os(iOS) || os(watchOS)
        try FileManager.default.setAttributes([.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication], ofItemAtPath: root.path)
        #endif
        let descriptor = open(root.appendingPathComponent("messages.lock").path, O_CREAT | O_RDWR, S_IRUSR | S_IWUSR)
        guard descriptor >= 0 else { throw CocoaError(.fileWriteUnknown) }
        defer { close(descriptor) }
        #if os(iOS) || os(watchOS)
        try FileManager.default.setAttributes([.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication], ofItemAtPath: root.appendingPathComponent("messages.lock").path)
        #endif
        guard flock(descriptor, LOCK_EX) == 0 else { throw CocoaError(.fileWriteUnknown) }
        defer { flock(descriptor, LOCK_UN) }
        let url = root.appendingPathComponent("messages.json")
        let data = FileManager.default.fileExists(atPath: url.path) ? try Data(contentsOf: url) : nil
        var state = try data.map { try JSONDecoder().decode(State.self, from: $0) } ?? State()
        let original = state
        let result = try body(&state)
        if state != original || data == nil {
            #if os(iOS) || os(watchOS)
            try JSONEncoder().encode(state).write(to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
            #else
            try JSONEncoder().encode(state).write(to: url, options: .atomic)
            #endif
        }
        return result
    }
}
