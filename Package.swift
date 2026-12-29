// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "DictationDerby", platforms: [.macOS(.v14)],
    products: [.executable(name: "derby-mac", targets: ["DerbyMac"])],
    targets: [
        .target(name: "DerbyCore"),
        .executableTarget(name: "DerbyMac", dependencies: ["DerbyCore"]),
        .testTarget(name: "DerbyCoreTests", dependencies: ["DerbyCore"]),
    ])
