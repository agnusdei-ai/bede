import AppKit
import CryptoKit
import Foundation

/// The picker identifies one file. A name alone never authorizes cleanup.
struct InstallerCleanup: Equatable {
    let url: URL
    let source: String
    let run: UInt64
    private let device: UInt64
    private let inode: UInt64
    private let modified: Date
    private let digest: String?

    private struct Receipt: Decodable {
        let source_sha: String
        let build_run_url: String
        let digest: String?
        let environment: String?

        var run: UInt64? {
            let prefix = "https://github.com/agnusdei-ai/bede/actions/runs/"
            guard build_run_url.hasPrefix(prefix),
                  source_sha.range(of: "^[a-f0-9]{40}$", options: .regularExpression) != nil else { return nil }
            return UInt64(build_run_url.dropFirst(prefix.count))
        }
    }

    // Retained release, tested Mac baseline and the separate candidate on hold.
    private static let protectedSources: Set<String> = [
        "62a205b16f8de882bd6d2d76a6ef12fbd8f25433",
        "877a102ec2918a6411376f319eea69e1aacf13a6",
        "8de7748e38ad6c1458f5cfdcbe7eb3aaed3ff44d"
    ]

    private static func receipt(in directory: URL) throws -> Receipt {
        let file = directory.appendingPathComponent("RELEASE_PROVENANCE.json")
        let values = try file.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey, .isSymbolicLinkKey])
        guard values.isRegularFile == true, values.isSymbolicLink == false,
              (values.fileSize ?? Int.max) < 65536 else { throw CocoaError(.fileReadCorruptFile) }
        return try JSONDecoder().decode(Receipt.self, from: Data(contentsOf: file))
    }

    static func inspect(_ url: URL, current: URL, staging: Bool, home: URL) throws -> Self? {
        let fm = FileManager.default
        let parent = url.deletingLastPathComponent()
        let folders = ["Downloads", "Desktop", "Applications"].map { home.appendingPathComponent($0) }
        let allowed = (folders + [URL(fileURLWithPath: "/Applications")]).contains { root in
            let depth = url.pathComponents.count - root.pathComponents.count
            return url.path.hasPrefix(root.path + "/") && depth > 0 &&
                depth <= (root.lastPathComponent == "Applications" ? 1 : 3)
        }
        guard allowed, !parent.pathComponents.contains(where: { $0.lowercased().hasSuffix(".app") }),
              url.standardizedFileURL.path == url.resolvingSymlinksInPath().path,
              url.path != Bundle.main.bundleURL.resolvingSymlinksInPath().path else { return nil }
        let attributes = try fm.attributesOfItem(atPath: url.path)
        guard let device = attributes[.systemNumber] as? UInt64,
              let inode = attributes[.systemFileNumber] as? UInt64,
              let modified = attributes[.modificationDate] as? Date else { return nil }
        let active = try receipt(in: current)
        let previous: Receipt
        let digest: String?
        if url.pathExtension.lowercased() == "app" {
            let id = staging ? "ai.agnusdei.bede.staging.installer" : "ai.agnusdei.bede.installer"
            let payload = url.appendingPathComponent("Contents/Resources/bede-operator")
            guard attributes[.type] as? FileAttributeType == .typeDirectory,
                  Bundle(url: url)?.bundleIdentifier == id,
                  fm.fileExists(atPath: payload.appendingPathComponent("FAMILY_STAGE").path) == staging else { return nil }
            previous = try receipt(in: payload)
            let release = try String(contentsOf: payload.appendingPathComponent("RELEASE"), encoding: .utf8)
            guard release.trimmingCharacters(in: .whitespacesAndNewlines) == previous.source_sha else { return nil }
            digest = nil
        } else {
            let names = staging ? ["Bede-Staging-Mac-arm64.dmg"] :
                ["Bede-Engineering-Mac-arm64.dmg", "Bede-Engineering-Mac-amd64.dmg"]
            guard names.contains(url.lastPathComponent),
                  attributes[.referenceCount] as? Int == 1,
                  attributes[.type] as? FileAttributeType == .typeRegular else { return nil }
            previous = try receipt(in: parent)
            guard let hash = previous.digest, hash.range(of: "^[a-f0-9]{64}$", options: .regularExpression) != nil else { return nil }
            digest = hash
        }
        let expected = staging ? "staging" : nil
        guard active.environment == expected, previous.environment == expected,
              let run = previous.run, let now = active.run, run > 0, run < now,
              previous.source_sha != active.source_sha, !protectedSources.contains(previous.source_sha) else { return nil }
        return Self(url: url, source: previous.source_sha, run: run, device: device,
                    inode: inode, modified: modified, digest: digest)
    }

    /// Run the expensive work only for the selected item, off the main actor.
    func verified() throws -> Bool {
        if let digest {
            let file = try FileHandle(forReadingFrom: url)
            defer { try? file.close() }
            var hash = SHA256()
            while let data = try file.read(upToCount: 1024 * 1024), !data.isEmpty { hash.update(data: data) }
            return hash.finalize().map { String(format: "%02x", $0) }.joined() == digest
        }
        let check = Process()
        check.executableURL = URL(fileURLWithPath: "/usr/bin/codesign")
        check.arguments = ["--verify", "--deep", "--strict", url.path]
        check.standardError = FileHandle.nullDevice
        try check.run()
        check.waitUntilExit()
        return check.terminationStatus == 0
    }

    @MainActor func inUse() throws -> Bool {
        if digest == nil {
            return NSWorkspace.shared.runningApplications.contains {
                $0.bundleURL?.resolvingSymlinksInPath().path == url.path
            }
        }
        let task = Process()
        let pipe = Pipe()
        task.executableURL = URL(fileURLWithPath: "/usr/bin/hdiutil")
        task.arguments = ["info", "-plist"]
        task.standardOutput = pipe
        try task.run()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        task.waitUntilExit()
        guard task.terminationStatus == 0,
              let plist = try PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any],
              let images = plist["images"] as? [[String: Any]] else { return true }
        return images.contains {
            guard let path = $0["image-path"] as? String else { return true }
            return URL(fileURLWithPath: path).resolvingSymlinksInPath().path == url.path
        }
    }
}
