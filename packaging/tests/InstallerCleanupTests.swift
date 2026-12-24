import Foundation
import CryptoKit

// Only inspect disposable fixtures. No process in this test can request Trash.
@main
struct InstallerCleanupTests {
    static func main() throws {
        let fm = FileManager.default
        let home = fm.temporaryDirectory.resolvingSymlinksInPath().appendingPathComponent(UUID().uuidString)
        let current = home.appendingPathComponent("Current")
        let downloads = home.appendingPathComponent("Downloads")
        try fm.createDirectory(at: current, withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: home) }
        try fm.createDirectory(at: downloads, withIntermediateDirectories: true)
        let image = downloads.appendingPathComponent("Bede-Staging-Mac-arm64.dmg")
        let body = Data("installer fixture".utf8)
        try body.write(to: image)
        let digest = SHA256.hash(data: body).map { String(format: "%02x", $0) }.joined()
        let old = String(repeating: "a", count: 40)
        let active = String(repeating: "b", count: 40)
        func receipt(_ folder: URL, _ source: String, _ run: Int) throws {
            let data = try JSONSerialization.data(withJSONObject: [
                "source_sha": source, "digest": digest, "environment": "staging",
                "build_run_url": "https://github.com/agnusdei-ai/bede/actions/runs/\(run)"
            ])
            try data.write(to: folder.appendingPathComponent("RELEASE_PROVENANCE.json"))
        }
        func read(_ url: URL, staging: Bool = true) -> InstallerCleanup? {
            try? InstallerCleanup.inspect(url, current: current, staging: staging, home: home)
        }
        try receipt(current, active, 100)
        precondition(read(image) == nil)
        for (sha, run) in [(active, 90), (old, 100), (old, 101),
                           ("62a205b16f8de882bd6d2d76a6ef12fbd8f25433", 80),
                           ("877a102ec2918a6411376f319eea69e1aacf13a6", 70)] {
            try receipt(downloads, sha, run)
            precondition(read(image) == nil)
        }
        try receipt(downloads, old, 90)
        guard let item = read(image), try item.verified() else { fatalError("Eligible image was refused") }
        precondition(read(image, staging: false) == nil)
        let outside = home.appendingPathComponent(image.lastPathComponent)
        try receipt(home, old, 90)
        try body.write(to: outside)
        precondition(read(outside) == nil)
        try Data("replacement".utf8).write(to: image, options: .atomic)
        let accepted = try item.verified()
        precondition(!accepted && read(image) != item)
        try fm.removeItem(at: image)
        try fm.createSymbolicLink(at: image, withDestinationURL: outside)
        precondition(read(image) == nil && fm.fileExists(atPath: outside.path))
        let app = downloads.appendingPathComponent("Bede Staging.app")
        let payload = app.appendingPathComponent("Contents/Resources/bede-operator")
        try fm.createDirectory(at: payload, withIntermediateDirectories: true)
        let plist = try PropertyListSerialization.data(fromPropertyList: [
            "CFBundleIdentifier": "ai.agnusdei.bede.staging.installer",
            "CFBundlePackageType": "APPL"
        ], format: .xml, options: 0)
        try plist.write(to: app.appendingPathComponent("Contents/Info.plist"))
        try receipt(payload, old, 90)
        try Data(old.utf8).write(to: payload.appendingPathComponent("RELEASE"))
        precondition(read(app) == nil)
        try Data(old.utf8).write(to: payload.appendingPathComponent("FAMILY_STAGE"))
        guard let unsigned = read(app) else { fatalError("Matching staging app not recognized") }
        let signed = try unsigned.verified()
        precondition(!signed && read(app, staging: false) == nil)
        try Data(active.utf8).write(to: payload.appendingPathComponent("RELEASE"))
        precondition(read(app) == nil)
        print("PASS previous installer receipt, scope, protection, replacement and symlink checks")
    }
}
