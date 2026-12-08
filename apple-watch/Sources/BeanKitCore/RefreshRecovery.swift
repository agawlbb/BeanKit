import Foundation

/// Work claimed for one read cannot consume invalidations received during it.
public struct RefreshInvalidations: Sendable {
    public private(set) var pending = Set<String>()
    public private(set) var session = UUID()
    public init() {}
    public mutating func reset() { session = UUID(); pending.removeAll() }
    public mutating func insert(_ topics: Set<String>, session token: UUID? = nil) {
        guard token == nil || token == session else { return }
        pending.formUnion(topics)
    }
    public mutating func claim(session token: UUID? = nil) -> Set<String> {
        guard token == nil || token == session else { return [] }
        let claimed = pending
        pending.removeAll()
        return claimed
    }
}

@MainActor public enum RefreshRecovery {
    public static func run(_ operation: @escaping @MainActor @Sendable () async -> Bool) async -> Bool {
        await withTaskGroup(of: Bool.self) { group in
            group.addTask { @MainActor in
                for delay in [0, 1, 3] {
                    guard !Task.isCancelled else { return false }
                    if delay > 0 {
                        do { try await Task.sleep(for: .seconds(delay)) } catch { return false }
                    }
                    if await operation() { return true }
                }
                return false
            }
            group.addTask {
                do { try await Task.sleep(for: .seconds(20)) } catch { return false }
                return false
            }
            let result = await group.next() ?? false
            group.cancelAll()
            return result
        }
    }
}
