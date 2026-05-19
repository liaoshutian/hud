// swift-tools-version: 5.9

import PackageDescription

let package = Package(
    name: "hud-ui",
    platforms: [.macOS(.v13)],
    products: [
        .executable(name: "hud-ui", targets: ["HudUI"])
    ],
    targets: [
        .executableTarget(name: "HudUI", path: "Sources/HudUI")
    ]
)
