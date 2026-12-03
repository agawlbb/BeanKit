// swift-tools-version: 5.9
import PackageDescription
let package = Package(name: "BeanKitCore", platforms: [.iOS("26.0"), .watchOS("26.0"), .macOS("15.0")], products: [.library(name: "BeanKitCore", targets: ["BeanKitCore"])], dependencies: [.package(path: "Packages/AlarmCore")], targets: [.target(name: "BeanKitCore"), .testTarget(name: "BeanKitCoreTests", dependencies: ["BeanKitCore", .product(name: "AlarmCore", package: "AlarmCore")], resources: [.process("Fixtures")])])
