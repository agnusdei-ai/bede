import Darwin
import AppKit
import CryptoKit
import Foundation

/// Only older builds with matching receipts qualify. Never infer age from a filename.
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
        let public_spki_sha256: String?
        let architecture: String?

        func compatible(with other: Receipt) -> Bool {
            guard environment == other.environment, architecture == other.architecture,
                  architecture == "arm64" || architecture == "amd64" else { return false }
            if environment == nil { return other.public_spki_sha256 == nil && public_spki_sha256 == nil }
            return environment == "staging" && public_spki_sha256 == other.public_spki_sha256 &&
                public_spki_sha256?.range(of: "^[a-f0-9]{64}$", options: .regularExpression) != nil
        }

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
                ["Engineering", "Pilot", "Trusted"].flatMap { kind in
                    ["arm64", "amd64"].map { "Bede-\(kind)-Mac-\($0).dmg" }
                }
            guard names.contains(url.lastPathComponent),
                  attributes[.referenceCount] as? Int == 1,
                  attributes[.type] as? FileAttributeType == .typeRegular else { return nil }
            previous = try receipt(in: parent)
            guard let hash = previous.digest, hash.range(of: "^[a-f0-9]{64}$", options: .regularExpression) != nil else { return nil }
            digest = hash
        }
        return try checked(url, previous: previous, active: active, staging: staging, digest: digest)
    }

    private static func checked(_ url: URL, previous: Receipt, active: Receipt, staging: Bool, digest: String?) throws -> Self? {
        let expected = staging ? "staging" : nil
        guard active.environment == expected, previous.compatible(with: active),
              let run = previous.run, let now = active.run, run > 0, run < now,
              previous.source_sha != active.source_sha, !protectedSources.contains(previous.source_sha) else { return nil }
        let attributes = try FileManager.default.attributesOfItem(atPath: url.path)
        guard let device = attributes[.systemNumber] as? UInt64,
              let inode = attributes[.systemFileNumber] as? UInt64,
              let modified = attributes[.modificationDate] as? Date else { return nil }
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

    func inUse() async throws -> Bool {
        if digest == nil {
            return await MainActor.run {
                NSWorkspace.shared.runningApplications.contains {
                    $0.bundleURL?.resolvingSymlinksInPath().path == url.path
                }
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

extension InstallerCleanup {
    private static func direct(_ url: URL) -> Bool {
        url.standardizedFileURL.path == url.resolvingSymlinksInPath().path &&
            (try? url.resourceValues(forKeys: [.isSymbolicLinkKey]).isSymbolicLink) == false
    }

    private static func smallFile(_ url: URL) -> String? {
        guard direct(url), let a = try? FileManager.default.attributesOfItem(atPath: url.path),
              a[.type] as? FileAttributeType == .typeRegular, a[.referenceCount] as? Int == 1,
              let size = a[.size] as? Int, size <= 65536 else { return nil }
        return try? String(contentsOf: url, encoding: .utf8)
    }

    static func matchesCurrent(_ url: URL, current: URL) -> Bool {
        guard direct(url), let installed = try? receipt(in: url), let active = try? receipt(in: current),
              let run = installed.run, run == active.run, installed.compatible(with: active),
              installed.source_sha == active.source_sha, !protectedSources.contains(installed.source_sha) else { return false }
        return smallFile(url.appendingPathComponent("RELEASE"))?.trimmingCharacters(in: .whitespacesAndNewlines) == active.source_sha
    }

    static func olderPayload(_ url: URL, current: URL, staging: Bool) throws -> Self? {
        guard direct(url), url.lastPathComponent == "bede-operator" ||
                url.lastPathComponent == "bede-operator.pending" else { return nil }
        let previous = try receipt(in: url)
        let release = smallFile(url.appendingPathComponent("RELEASE"))?.trimmingCharacters(in: .whitespacesAndNewlines)
        let marker = url.appendingPathComponent("FAMILY_STAGE")
        guard release == previous.source_sha,
              staging ? smallFile(marker)?.trimmingCharacters(in: .whitespacesAndNewlines) == release :
                !FileManager.default.fileExists(atPath: marker.path),
              direct(url.appendingPathComponent("compose.yaml")),
              direct(url.appendingPathComponent("start.sh")) else { return nil }
        return try checked(url, previous: previous, active: receipt(in: current), staging: staging, digest: nil)
    }

    // Only names shipped in the sealed app and release-specific setup diagnostics.
    // Never move the operator directory as a unit when records can be mixed in.
    static func programFiles(in folder: URL, current: URL, source: String) throws -> [URL] {
        let fm = FileManager.default
        var files = [URL]()
        func collect(_ directory: URL, template: URL) throws {
            for file in try fm.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil) {
                let name = file.lastPathComponent
                let sample = template.appendingPathComponent(name)
                guard direct(file) else { throw CocoaError(.fileReadInvalidFileName) }
                if directory.path == folder.path && name == "bede-support" {
                    for log in try fm.contentsOfDirectory(at: file, includingPropertiesForKeys: nil)
                    where log.lastPathComponent.range(of: #"^setup-[0-9]{8}T[0-9]{6}Z-([0-9]+|\$)\.log$"#, options: .regularExpression) != nil {
                        if let body = smallFile(log), body.hasPrefix("timestamp_utc="),
                           body.contains("\nrelease_sha=\(source)\nphase="), body.contains("\nresult=") {
                            files.append(log)
                        }
                    }
                } else if name == "simulation" && directory.path == folder.path && direct(sample) {
                    try collect(file, template: sample)
                } else if (!name.hasPrefix(".") || name == ".env.example"),
                          direct(sample), try sample.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile == true,
                          try file.resourceValues(forKeys: [.isRegularFileKey, .linkCountKey]).isRegularFile == true,
                          try file.resourceValues(forKeys: [.linkCountKey]).linkCount == 1 {
                    files.append(file)
                }
            }
        }
        try collect(folder, template: current)
        return files.sorted { $0.path < $1.path }
    }

    // Keep the old build identity beside the retained credentials. Bind it to
    // this folder and settings file without recording credential contents.
    private struct Retained: Codable, Equatable {
        let source: String
        let run: UInt64
        let settings: UInt64
        let directory: UInt64
        let volume: UInt64
        let environment: String?
        let architecture: String?
        let identity: String?

        init(_ folder: URL, build: Receipt) throws {
            let env = folder.appendingPathComponent(".env")
            let fm = FileManager.default
            let file = try fm.attributesOfItem(atPath: env.path)
            let dir = try fm.attributesOfItem(atPath: folder.path)
            guard direct(folder), direct(env), file[.type] as? FileAttributeType == .typeRegular,
                  file[.referenceCount] as? Int == 1, let id = file[.systemFileNumber] as? UInt64,
                  let parent = dir[.systemFileNumber] as? UInt64, let device = dir[.systemNumber] as? UInt64,
                  let number = build.run else { throw CocoaError(.fileReadCorruptFile) }
            source = build.source_sha
            run = number
            settings = id
            directory = parent
            volume = device
            environment = build.environment
            architecture = build.architecture
            identity = build.public_spki_sha256
        }
    }

    private static let marker = ".bede-retained.json"

    // Check the removal and reinstall plan before stopping a working service.
    func preflight(current: URL, staging: Bool) throws {
        guard try Self.olderPayload(url, current: current, staging: staging) == self,
              !FileManager.default.fileExists(atPath: url.appendingPathComponent(Self.marker).path) else {
            throw CocoaError(.fileReadCorruptFile)
        }
        _ = try Retained(url, build: Self.receipt(in: url))
        let files = try Self.programFiles(in: url, current: current, source: source)
        let names = Set(files.map { $0.path })
        let fm = FileManager.default
        for name in try fm.contentsOfDirectory(atPath: current.path) {
            let old = url.appendingPathComponent(name)
            guard fm.fileExists(atPath: old.path) else { continue }
            if name == "simulation" {
                for item in try fm.contentsOfDirectory(atPath: old.path) {
                    guard names.contains(old.appendingPathComponent(item).path) else { throw CocoaError(.fileWriteFileExists) }
                }
            } else if !names.contains(old.path) { throw CocoaError(.fileWriteFileExists) }
        }
        for name in ["RELEASE", "RELEASE_PROVENANCE.json", "compose.yaml", "start.sh"] {
            guard names.contains(url.appendingPathComponent(name).path) else { throw CocoaError(.fileReadCorruptFile) }
        }
    }

    // Group the old program in one recoverable Trash item. Never stage personal data.
    func retire(current: URL, staging: Bool, trash: (URL) throws -> Void = {
        try FileManager.default.trashItem(at: $0, resultingItemURL: nil)
    }) throws {
        let fm = FileManager.default
        guard try Self.olderPayload(url, current: current, staging: staging) == self else {
            throw CocoaError(.fileReadCorruptFile)
        }
        let files = try Self.programFiles(in: url, current: current, source: source)
        guard Set(["RELEASE", "RELEASE_PROVENANCE.json", "compose.yaml", "start.sh"]).isSubset(of: Set(files.map { $0.lastPathComponent })) else {
            throw CocoaError(.fileReadCorruptFile)
        }
        let marker = url.appendingPathComponent(Self.marker)
        let retained = url.lastPathComponent == "bede-operator" ?
            try Retained(url, build: Self.receipt(in: url)) : nil
        let group = url.deletingLastPathComponent().appendingPathComponent("Bede build \(run) - \(UUID().uuidString)")
        try fm.createDirectory(at: group, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        var moved = [(URL, URL)]()
        var recorded = false
        do {
            if let retained {
                try JSONEncoder().encode(retained).write(to: marker, options: .withoutOverwriting)
                recorded = true
            }
            for file in files {
                let destination = group.appendingPathComponent(String(file.path.dropFirst(url.path.count + 1)))
                try fm.createDirectory(at: destination.deletingLastPathComponent(), withIntermediateDirectories: true)
                try fm.moveItem(at: file, to: destination)
                moved.append((file, destination))
            }
            try trash(group)
        } catch {
            for (original, temporary) in moved.reversed() { try fm.moveItem(at: temporary, to: original) }
            if recorded { try fm.removeItem(at: marker) }
            try? fm.removeEmptyFolders(group)
            throw error
        }
        try fm.removeEmptyFolders(url)
    }

    // Reinstall alongside records left in place. Never replace existing files.
    static func install(_ sealed: URL, at target: URL) throws {
        let fm = FileManager.default
        let scratch = try fm.url(for: .itemReplacementDirectory, in: .userDomainMask,
                                 appropriateFor: target.deletingLastPathComponent(), create: true)
        defer { try? fm.removeItem(at: scratch) }
        let pending = scratch.appendingPathComponent("bede-operator")
        try fm.copyItem(at: sealed, to: pending)
        if !fm.fileExists(atPath: target.path) {
            try fm.moveItem(at: pending, to: target)
            return
        }
        let marker = target.appendingPathComponent(Self.marker)
        let active = try receipt(in: pending)
        guard let raw = smallFile(marker)?.data(using: .utf8),
              let saved = try? JSONDecoder().decode(Retained.self, from: raw),
              let run = active.run, saved.run > 0, saved.run < run,
              saved.source != active.source_sha, !protectedSources.contains(saved.source),
              saved.source.range(of: "^[a-f0-9]{40}$", options: .regularExpression) != nil else {
            throw CocoaError(.fileWriteFileExists)
        }
        let previous = Receipt(source_sha: saved.source,
            build_run_url: "https://github.com/agnusdei-ai/bede/actions/runs/\(saved.run)",
            digest: nil, environment: saved.environment, public_spki_sha256: saved.identity,
            architecture: saved.architecture)
        guard previous.compatible(with: active), try Retained(target, build: previous) == saved else {
            throw CocoaError(.fileReadCorruptFile)
        }
        let names = try fm.contentsOfDirectory(atPath: pending.path).filter { $0 != "RELEASE" } + ["RELEASE"]
        var moved = [String]()
        do {
            for name in names {
                try fm.moveItem(at: pending.appendingPathComponent(name), to: target.appendingPathComponent(name))
                moved.append(name)
            }
            try fm.removeItem(at: marker)
        } catch {
            for name in moved.reversed() {
                try fm.moveItem(at: target.appendingPathComponent(name), to: pending.appendingPathComponent(name))
            }
            throw error
        }
    }

    struct Review {
        var marked = [InstallerCleanup]()
        var skipped = [URL]()
    }

    static func review(home: URL, installation: URL, current: URL, staging: Bool) async -> Review {
        var result = Review()
        let fm = FileManager.default
        let roots = ["Downloads", "Desktop", "Applications"].map { home.appendingPathComponent($0) }
        for root in roots + [URL(fileURLWithPath: "/Applications")] where fm.fileExists(atPath: root.path) {
            guard direct(root), let entries = fm.enumerator(at: root, includingPropertiesForKeys: [.isDirectoryKey],
                  options: [.skipsHiddenFiles, .skipsPackageDescendants]) else { result.skipped.append(root); continue }
            for case let file as URL in entries {
                if entries.level >= (root.lastPathComponent == "Applications" ? 1 : 3) { entries.skipDescendants() }
                let name = file.lastPathComponent.lowercased()
                if name.contains("backup") || name.hasSuffix(".app") { entries.skipDescendants() }
                guard name.hasPrefix("bede"), ["app","dmg"].contains(file.pathExtension.lowercased()) else { continue }
                do {
                    guard let copy = try inspect(file, current: current, staging: staging, home: home),
                          try await copy.inUse() == false, try copy.verified() else { result.skipped.append(file); continue }
                    result.marked.append(copy)
                } catch { result.skipped.append(file) }
            }
        }
        let pending = installation.appendingPathComponent("bede-operator.pending")
        if fm.fileExists(atPath: pending.path) {
            if let item = try? olderPayload(pending, current: current, staging: staging) {
                result.marked.append(item)
            } else { result.skipped.append(pending) }
        }
        return result
    }

    func companions() -> [URL] {
        guard let digest else { return [] }
        var files = [URL]()
        let checksum = url.appendingPathExtension("sha256")
        if Self.smallFile(checksum)?.trimmingCharacters(in: .whitespacesAndNewlines) == "\(digest)  \(url.lastPathComponent)" {
            files.append(checksum)
        }
        let record = url.deletingLastPathComponent().appendingPathComponent("RELEASE_PROVENANCE.json")
        if Self.smallFile(record) != nil, let receipt = try? Self.receipt(in: url.deletingLastPathComponent()),
           receipt.source_sha == source, receipt.run == run, receipt.digest == digest { files.append(record) }
        return files
    }

    func remove(current: URL, home: URL, staging: Bool, reviewed: [URL]) async throws {
        if url.lastPathComponent == "bede-operator.pending" {
            try retire(current: current, staging: staging)
            return
        }
        guard try verified(), try await inUse() == false,
              try Self.inspect(url, current: current, staging: staging, home: home) == self,
              companions() == reviewed else { throw CocoaError(.fileReadCorruptFile) }
        let fm = FileManager.default
        try fm.trashItem(at: url, resultingItemURL: nil)
        for file in reviewed {
            guard companions().contains(file) else { throw CocoaError(.fileReadCorruptFile) }
            try fm.trashItem(at: file, resultingItemURL: nil)
        }
    }
}

private extension FileManager {
    // rmdir fails on nonempty folders, including a concurrent write.
    func removeEmptyFolders(_ folder: URL) throws {
        for dir in ["simulation", "bede-support", ""] {
            let path = dir.isEmpty ? folder.path : folder.appendingPathComponent(dir).path
            if rmdir(path) != 0 && errno != ENOENT && errno != ENOTEMPTY { throw POSIXError(.EIO) }
        }
    }
}
