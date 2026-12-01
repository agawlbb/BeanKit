// swift-tools-version: 5.9
import PackageDescription
let package = Package(name: "BeanKitCore", platforms: [.iOS(.v17), .watchOS(.v10), .macOS(.v13)], products: [.library(name: "BeanKitCore", targets: ["BeanKitCore"])], targets: [.target(name: "BeanKitCore"), .testTarget(name: "BeanKitCoreTests", dependencies: ["BeanKitCore"], resources: [.process("Fixtures")])])
