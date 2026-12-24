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
        func receipt(_ folder: URL, _ source: String, _ run: Int, arch: String = "arm64", pin: String = "f") throws {
            let data = try JSONSerialization.data(withJSONObject: [
                "public_spki_sha256": String(repeating: pin, count: 64), "architecture": arch, "source_sha": source, "digest": digest, "environment": "staging",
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
        try receipt(downloads, old, 90, arch: "amd64")
        precondition(read(image) == nil)
        try receipt(downloads, old, 90, pin: "e")
        precondition(read(image) == nil)
        try receipt(downloads, old, 90)
        guard let item = read(image), try item.verified() else { fatalError("Eligible image was refused") }
        let checksum = image.appendingPathExtension("sha256")
        try Data("\(digest)  \(image.lastPathComponent)\n".utf8).write(to: checksum)
        precondition(item.companions() == [checksum, downloads.appendingPathComponent("RELEASE_PROVENANCE.json")])
        try Data("edited".utf8).write(to: checksum)
        precondition(!item.companions().contains(checksum))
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
        let installed = home.appendingPathComponent("bede-operator", isDirectory: true)
        try fm.createDirectory(at: installed, withIntermediateDirectories: false)
        for (dir, sha) in [(current, active), (installed, old)] {
            for name in ["RELEASE", "FAMILY_STAGE", "start.sh", "compose.yaml", ".env.example"] {
                try Data(sha.utf8).write(to: dir.appendingPathComponent(name))
            }
        }
        try receipt(installed, old, 90)
        let preserved = [".env", ".env.backup", ".family-device", "family.backup", "lesson.txt", "snapshot-status", "bede-root-ca.crt"]
        for name in preserved { try body.write(to: installed.appendingPathComponent(name)) }
        let support = installed.appendingPathComponent("bede-support")
        try fm.createDirectory(at: support, withIntermediateDirectories: false)
        let report = support.appendingPathComponent("setup-20261224T120000Z-$.log")
        try Data("timestamp_utc=test\nrelease_sha=\(old)\nphase=test\nresult=ready\n".utf8).write(to: report)
        func oldBuild() -> InstallerCleanup? {
            try? InstallerCleanup.olderPayload(installed, current: current, staging: true)
        }
        guard let candidate = oldBuild() else { fatalError("Older installation not recognized") }
        precondition(!InstallerCleanup.matchesCurrent(installed, current: current))
        let marked = try InstallerCleanup.programFiles(in: installed, current: current, source: old)
        precondition(marked.contains(report) && marked.contains(installed.appendingPathComponent("RELEASE")))
        precondition(marked.allSatisfy { !preserved.contains($0.lastPathComponent) })
        try receipt(installed, old, 101)
        precondition(oldBuild() == nil)
        try receipt(installed, old, 90)
        // Replace Finder Trash with a local folder in this fixture.
        guard let refreshed = oldBuild() else { fatalError("Cannot revalidate old fixture") }
        precondition(candidate.source == refreshed.source)
        try refreshed.preflight(current: current, staging: true)
        let bin = home.appendingPathComponent("test-bin")
        try refreshed.retire(current: current, staging: true) { try fm.moveItem(at: $0, to: bin) }
        precondition(!fm.fileExists(atPath: report.path))
        let foreign = home.appendingPathComponent("foreign")
        try fm.createDirectory(at: foreign, withIntermediateDirectories: false)
        try body.write(to: foreign.appendingPathComponent(".env"))
        do {
            try InstallerCleanup.install(current, at: foreign)
            fatalError("Unverified settings accepted")
        } catch { precondition(!fm.fileExists(atPath: foreign.appendingPathComponent("RELEASE").path)) }
        let collision = installed.appendingPathComponent("compose.yaml")
        try body.write(to: collision)
        do {
            try InstallerCleanup.install(current, at: installed)
            fatalError("Overwrote a different file")
        } catch {
            let data = try Data(contentsOf: collision)
            precondition(data == body && !fm.fileExists(atPath: installed.appendingPathComponent("RELEASE").path))
        }
        try fm.removeItem(at: collision)
        try InstallerCleanup.install(current, at: installed)
        precondition(InstallerCleanup.matchesCurrent(installed, current: current) && oldBuild() == nil)
        for name in preserved {
            let data = try Data(contentsOf: installed.appendingPathComponent(name))
            precondition(data == body)
        }
        print("PASS older build, matched companions, personal records and reinstall")
        print("PASS previous installer receipt, scope, protection, replacement and symlink checks")
    }
}
