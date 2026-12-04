import Foundation

public struct MessageReadReceipt: Codable, Equatable, Identifiable, Sendable {
    public let watchID: String
    public let id: String
    public let readAtMS: Int64
    public init(watchID: String, id: String, readAtMS: Int64) {
        self.watchID = watchID; self.id = id; self.readAtMS = readAtMS
    }
    public func matches(watchID: String?) -> Bool {
        self.watchID == watchID && !id.isEmpty && id.utf8.count <= 256 && readAtMS > 0
    }
}
