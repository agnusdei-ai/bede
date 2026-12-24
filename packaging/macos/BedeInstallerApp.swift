import SwiftUI
import AppKit
import Foundation

/// The setup script's progress pipe, read on one serial path. The readability
/// handler and the final read after the script exits both run on `queue`, so
/// clearing the handler cannot race a read already under way, and nothing is
/// read after the final one.
final class SetupOutput: @unchecked Sendable {
    private let queue = DispatchQueue(label: "ai.agnusdei.bede.setup-output")
    private var finished = false

    /// From the readability handler. The read is the same non-blocking one
    /// as finish's, so even an event with nothing left to read never holds
    /// the queue (and with it finish) on a blocking read.
    func readAvailable(_ handle: FileHandle, then deliver: (Data) -> Void) {
        queue.sync {
            guard !finished else { return }
            let data = Self.readBuffered(handle.fileDescriptor)
            if !data.isEmpty { deliver(data) }
        }
    }

    /// Once, after the script has exited: stop the handler and take what is
    /// already buffered without waiting for EOF. The handler is cleared
    /// BEFORE taking the queue, never inside it: FileHandle may hold its own
    /// lock while it runs the handler, and that handler waits on this queue,
    /// so calling into FileHandle from inside the queue could deadlock. A
    /// handler call already under way then finds `finished` and reads nothing.
    func finish(_ handle: FileHandle, then deliver: (Data) -> Void) {
        handle.readabilityHandler = nil
        queue.sync {
            guard !finished else { return }
            finished = true
            let rest = Self.readBuffered(handle.fileDescriptor)
            if !rest.isEmpty { deliver(rest) }
        }
    }

    /// Everything already in the pipe, up to 64 KiB. The descriptor is made
    /// non-blocking first, so an empty pipe whose write end another process
    /// still holds answers EAGAIN at once instead of waiting.
    static func readBuffered(_ fd: Int32) -> Data {
        let flags = fcntl(fd, F_GETFL)
        guard flags >= 0, fcntl(fd, F_SETFL, flags | O_NONBLOCK) >= 0 else { return Data() }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 4096)
        while data.count < 65536 {
            let count = buffer.withUnsafeMutableBytes { read(fd, $0.baseAddress, $0.count) }
            if count > 0 {
                data.append(contentsOf: buffer[0..<count])
            } else if count < 0 && errno == EINTR {
                continue
            } else {
                break  // 0: end of file; -1: nothing more buffered (EAGAIN) or an error
            }
        }
        return data
    }
}

// This is the only supported Mac setup entry point. The app runs the sealed
// operator runtime. It never reports success before the runtime health check.
enum SetupStage: String, CaseIterable, Identifiable {
    case requirements = "Checking this Mac"
    case files = "Preparing Bede"
    case settings = "Completing setup"
    case services = "Starting Bede"
    case health = "Confirming secure access"
    case model = "Checking Bede's AI"

    var id: String { rawValue }
}

enum InstallContext: String, CaseIterable, Identifiable {
    case campus = "Campus"
    case homeschool = "Homeschool"
    var id: String { rawValue }
}

enum DeploymentArchitecture: String, CaseIterable, Identifiable {
    case native = "Native macOS"
    case containerized = "Containerized"
    var id: String { rawValue }
}

#if BEDE_STAGING
private let familyStaging = true
#else
private let familyStaging = false
#endif

struct MacCheck {
    let architecture: String
    let memoryGiB: Int
    let diskGiB: Int
    let dockerReady: Bool
    // Docker Desktop is installed but its engine is not answering. This
    // status check never opens it; choosing Install does (start.sh's
    // docker-ready.sh), which is Bede's explicit startup path.
    let dockerInstalled: Bool
    var engineCanStart: Bool { dockerReady || dockerInstalled }
    static let dockerDesktopApp = "/Applications/Docker.app"

    static func inspect() -> MacCheck {
        var memory: Int64 = 0
        var length = MemoryLayout<Int64>.size
        let result = sysctlbyname("hw.memsize", &memory, &length, nil, 0)
        let freeSpace = (try? FileManager.default.attributesOfFileSystem(
            forPath: NSHomeDirectory())[.systemFreeSize] as? NSNumber)?.int64Value ?? 0
        let cpu: String
        #if arch(arm64)
        cpu = "Apple Silicon"
        #else
        cpu = "Intel"
        #endif
        let docker = Process()
        docker.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        docker.arguments = ["docker", "info", "--format", "{{.Architecture}}"]
        docker.environment = InstallerController.commandEnvironment()
        docker.standardOutput = Pipe()
        docker.standardError = Pipe()
        var working = false
        do {
            try docker.run()
            docker.waitUntilExit()
            working = docker.terminationStatus == 0
        } catch {
            working = false
        }
        return MacCheck(
            architecture: cpu,
            memoryGiB: result == 0 ? Int(memory / 1_073_741_824) : 0,
            diskGiB: Int(freeSpace / 1_073_741_824),
            dockerReady: working,
            dockerInstalled: FileManager.default.fileExists(atPath: dockerDesktopApp)
        )
    }
}

@MainActor
final class InstallerController: ObservableObject {
    @Published var current: SetupStage = .requirements
    @Published var finished = Set<SetupStage>()
    @Published var running = false
    @Published var removing = false
    @Published var removalError: String? = nil
    @Published var checkingInstaller = false
    @Published var completed = false
    @Published var browserTrustReady = false
    // Whether a lesson could reach Bede's model (GET /api/health's "ready").
    // nil until asked. Running containers alone never make Bede "ready".
    @Published var modelReady: Bool? = nil
    @Published var stopped = false
    @Published var message = "Bede will guide you through the installation."
    @Published var details = false
    // Report completed checkpoints, not estimated transfer bytes.
    var verifiedPercent: Int { finished.count * 100 / SetupStage.allCases.count }
    var pullingImages: Bool { running && current == .files && !finished.contains(.files) }
    @Published var architecture: DeploymentArchitecture = .containerized
    @Published var context: InstallContext = familyStaging ? .homeschool : .campus
    @Published var campusID = "bede-mac-pilot-2026"
    @Published var check = MacCheck(architecture: "Checking", memoryGiB: 0, diskGiB: 0, dockerReady: false, dockerInstalled: false)
    @Published var checkingMac = false

    private var process: Process?
    private var pending = ""
    // A stage the script reported as failed carries its own next step (for
    // example what to do about Docker); it replaces the generic sentence.
    private var stageFailure: String? = nil

    nonisolated static func commandEnvironment() -> [String: String] {
        let home = NSHomeDirectory()
        var env = familyStaging ? ["HOME": home] : ProcessInfo.processInfo.environment
        env["PATH"] = [
            "/opt/homebrew/bin", "/usr/local/bin", home + "/.docker/bin",
            "/usr/bin", "/bin", "/usr/sbin", "/sbin"
        ].joined(separator: ":")
        if familyStaging {
            let socket = home + "/.docker/run/docker.sock"
            env["DOCKER_HOST"] = FileManager.default.fileExists(atPath: socket) ? "unix://" + socket : "unix:///var/run/docker.sock"
        }
        env["BEDE_GUI_PROGRESS"] = "1"
        return env
    }

    var validContext: Bool {
        if context == .homeschool { return true }
        return campusID.range(of: "^[a-z0-9][a-z0-9_-]{2,63}$", options: .regularExpression) != nil
    }

    // The native choice must never silently fall back to a Docker-backed runtime.
    // Native installation becomes available only with a complete, qualified payload.
    var nativeRuntimeReady: Bool {
        guard let root = Bundle.main.resourceURL?.appendingPathComponent("bede-native", isDirectory: true) else { return false }
        let fm = FileManager.default
        let manifest = root.appendingPathComponent("NATIVE_RUNTIME_MANIFEST.json")
        guard let data = try? Data(contentsOf: manifest),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              object["architecture"] as? String == "arm64",
              object["signature_status"] as? String == "verified",
              object["pilot_go"] as? String == "HOLD",
              let components = object["components"] as? [String: String] else { return false }
        for name in ["bede-api", "bede-inference", "bede-teacher"] {
            guard let expected = components[name], expected.count == 64,
                  expected.allSatisfy({ $0.isHexDigit }),
                  fm.isExecutableFile(atPath: root.appendingPathComponent("bin/\\(name)").path) else { return false }
        }
        // Integrity and code-signature verification must be enforced by the native
        // runtime installer before this flag may be used to enable installation.
        return false
    }

    var prepared: Bool {
        let resourcesReady = check.diskGiB >= 30 && check.memoryGiB >= 16 && validContext
        return resourcesReady && (architecture == .containerized ? check.engineCanStart : nativeRuntimeReady)
    }

    private var installationDirectory: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent(familyStaging ? "Bede Staging" : "Bede", isDirectory: true)
        if context == .campus {
            return base.appendingPathComponent("Campus", isDirectory: true)
                .appendingPathComponent(campusID, isDirectory: true)
        }
        return base.appendingPathComponent("Homeschool", isDirectory: true)
            .appendingPathComponent("local", isDirectory: true)
    }

    var installed: Bool {
        FileManager.default.fileExists(atPath: installationDirectory.appendingPathComponent("bede-operator/RELEASE").path)
    }

    @Published var snapshotting = false
    @Published var backupStatus = ""

    /// What the backup script last recorded. Reads files only; a status that
    /// cannot be read is left blank rather than shown as good.
    func refreshBackupStatus() {
        guard !familyStaging && installed && validContext,
              let script = bundleDirectory?.appendingPathComponent("snapshot.sh"),
              FileManager.default.fileExists(atPath: script.path) else { backupStatus = ""; return }
        let task = Process()
        task.executableURL = URL(fileURLWithPath: "/bin/bash")
        task.arguments = [script.path, "status", installationDirectory.appendingPathComponent("bede-operator").path]
        task.environment = Self.commandEnvironment()
        let output = Pipe()
        task.standardOutput = output
        task.standardError = FileHandle.nullDevice
        do { try task.run() } catch { backupStatus = ""; return }
        let data = output.fileHandleForReading.readDataToEndOfFile()
        task.waitUntilExit()
        backupStatus = task.terminationStatus == 0
            ? String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines) : ""
    }

    /// One-click full snapshot or restore. The sealed script asks its own
    /// questions in dialogs; nothing is typed into a terminal.
    func snapshot(_ action: String) {
        guard !familyStaging && !running && !removing && !snapshotting && installed && validContext,
              let script = bundleDirectory?.appendingPathComponent("snapshot.sh"),
              FileManager.default.fileExists(atPath: script.path) else {
            message = "Backup tools are missing from this installer. Please use an updated Bede installer."
            return
        }
        let task = Process()
        task.executableURL = URL(fileURLWithPath: "/bin/bash")
        task.arguments = [script.path, action, installationDirectory.appendingPathComponent("bede-operator").path]
        task.environment = Self.commandEnvironment()
        task.standardOutput = FileHandle.nullDevice
        task.standardError = FileHandle.nullDevice
        task.terminationHandler = { [weak self] _ in
            Task { @MainActor [weak self] in
                self?.snapshotting = false
                self?.refreshBackupStatus()
            }
        }
        snapshotting = true
        do { try task.run() } catch {
            snapshotting = false
            message = "Could not start the backup tools."
        }
    }

    private var payload: URL { installationDirectory.appendingPathComponent("bede-operator") }

    var sameBuild: Bool {
        guard let current = bundleDirectory else { return false }
        return InstallerCleanup.matchesCurrent(payload, current: current)
    }

    struct Removal: Equatable {
        let location: URL
        let previous: InstallerCleanup?
        let family: Bool
    }

    var removal: Removal? {
        guard validContext, let current = bundleDirectory else { return nil }
        let older = try? InstallerCleanup.olderPayload(payload, current: current, staging: familyStaging)
        guard older != nil || sameBuild else { return nil }
        return Removal(location: payload, previous: older, family: context == .homeschool)
    }

    private var cleanAfterSetup = false

    func removeInstallation(_ approved: Removal, updating: Bool = false) {
        guard architecture == .containerized else {
            removalError = "Native campus removal is not available until the native runtime is qualified."
            return
        }
        guard !running && !removing && installed && validContext else { return }
        guard let script = Bundle.main.resourceURL?.appendingPathComponent("BedeUninstall.sh"),
              FileManager.default.fileExists(atPath: script.path) else {
            removalError = "Removal tools are missing from this installer. Please use an updated Bede installer."
            return
        }
        guard let current = bundleDirectory else { return }
        let previous = approved.previous
        guard approved == removal, !updating || (familyStaging && previous != nil) else {
            removalError = "This build is protected or its age could not be verified. Nothing was removed."
            return
        }
        if let previous {
            do { try previous.preflight(current: current, staging: familyStaging) }
            catch {
                removalError = "Bede could not verify the previous setup and its settings. Services were left running."
                return
            }
        }
        removalError = nil
        removing = true
        let family = context == .homeschool || previous != nil
        message = family ? "Removing Bede services and keeping local data..." : "Removing Bede services and their saved data..."
        let task = Process()
        task.executableURL = URL(fileURLWithPath: "/bin/bash")
        task.arguments = [script.path, context == .campus ? "campus" : "homeschool", context == .campus ? campusID : ""]
        if let previous { task.arguments?.append("--previous=" + previous.source) }
        task.environment = Self.commandEnvironment()
        let errors = Pipe()
        task.standardOutput = FileHandle.nullDevice
        task.standardError = errors
        task.terminationHandler = { [weak self] ended in
            let diagnostic = String(decoding: errors.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
            Task { @MainActor [weak self] in
                guard let self else { return }
                self.removing = false
                self.completed = false
                self.finished = []
                self.current = .requirements
                if ended.terminationStatus == 0 {
                    if let previous {
                        do {
                            try previous.retire(current: current, staging: familyStaging)
                            if updating && self.payload.path == approved.location.path {
                                self.begin()
                            } else {
                                self.message = "Older program removed. Records, keys, backups and any unrecognized files remain."
                            }
                        } catch {
                            self.removalError = "Services stopped. File cleanup is incomplete. Keep the Bede folder and contact support."
                        }
                        return
                    }
                    self.message = family ? "Services removed. Keep Docker data and the Bede folder for reinstall." : "Bede was removed from this Mac. You can install it again."
                } else {
                    self.message = "Bede could not be completely removed."
                    self.removalError = diagnostic.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                        ? "Removal stopped. Check Docker Desktop and retry." :
                        String(diagnostic.suffix(1400))
                }
            }
        }
        do {
            try task.run()
        } catch {
            removing = false
            removalError = "Could not start removal. Please verify the installer is complete."
        }
    }

    func reviewPreviousInstallers(automatic: Bool = false) {
        guard validContext, !running, !removing, !snapshotting, !checkingInstaller, let current = bundleDirectory else { return }
        let home = FileManager.default.homeDirectoryForCurrentUser
        let location = installationDirectory
        checkingInstaller = true
        message = "Checking for older Bede installers…"
        Task {
            defer { checkingInstaller = false }
            let review = await InstallerCleanup.review(home: home, installation: location, current: current, staging: familyStaging)
            guard !running, !removing, !snapshotting, location == installationDirectory else { return }
            let items = review.marked.map { ($0, $0.companions()) }
            if !automatic {
                let paths = items.map { item, files in
                    (["Build \(item.run) · \(item.source.prefix(12))", item.url.path] + files.map { $0.path }).joined(separator: "\n")
                }
                let skipped = review.skipped.map { "Kept · " + $0.path }
                let alert = NSAlert()
                alert.messageText = items.isEmpty ? "No verified older installers found" : "Remove the marked installer files?"
                alert.informativeText = "Bede checked Downloads, Desktop, Applications and this setup folder. Records and backups stay here. Use Remove Older Bede separately to uninstall an older running version."
                let scroll = NSScrollView(frame: NSRect(x: 0, y: 0, width: 460, height: 190))
                scroll.hasVerticalScroller = true
                let list = NSTextView(frame: scroll.contentView.bounds)
                list.isEditable = false
                list.isVerticallyResizable = true
                list.textContainer?.widthTracksTextView = true
                list.string = (paths + skipped).joined(separator: "\n\n")
                scroll.documentView = list
                alert.accessoryView = scroll
                alert.addButton(withTitle: items.isEmpty ? "OK" : "Keep All")
                if !items.isEmpty { alert.addButton(withTitle: "Move Marked Files to Trash") }
                guard alert.runModal() == .alertSecondButtonReturn else {
                    message = "No installer files were moved."
                    return
                }
            }
            var failed = [String]()
            for (copy, files) in items {
                do {
                    try await copy.remove(current: current, home: home, staging: familyStaging, reviewed: files)
                } catch { failed.append(copy.url.lastPathComponent) }
            }
            message = failed.isEmpty ? (automatic ? "Bede is ready. " : "") +
                "Moved \(items.count) older packages to Trash. Kept \(review.skipped.count) other items or locations." :
                "Cleanup incomplete. Check these items in Finder · " + failed.joined(separator: ", ")
        }
    }

    func reconcileInstallationState() {
        guard !running && !removing && !checkingMac && !checkingInstaller else { return }
        checkingMac = true
        // Docker subprocesses may block or fail during
        // the first Gatekeeper-authorized launch. Keep both off SwiftUI's main
        // actor, and avoid reentrant refreshes on window activation.
        Task.detached(priority: .userInitiated) {
            let inspected = MacCheck.inspect()
            await MainActor.run { [weak self] in
                guard let self else { return }
                self.check = inspected
                self.checkingMac = false
                if !self.installed {
                    self.completed = false
                    self.finished = []
                    self.current = .requirements
                    self.removalError = nil
                    self.message = "Bede is not installed for this location. You can install it now."
                } else if self.completed && !inspected.dockerReady {
                    self.completed = false
                    self.finished = []
                    self.message = inspected.dockerInstalled
                        ? "Bede is installed, but Docker is not running. Choose Install Bede to open Docker Desktop and start Bede."
                        : "Bede is installed, but Docker is not running. Start Docker and check again."
                }
            }
        }
    }

    var bundleDirectory: URL? {
        guard let resources = Bundle.main.resourceURL else { return nil }
        let payload = resources.appendingPathComponent("bede-operator", isDirectory: true)
        let script = payload.appendingPathComponent("start.sh")
        let manifest = payload.appendingPathComponent("RELEASE")
        return FileManager.default.fileExists(atPath: script.path)
            && FileManager.default.fileExists(atPath: manifest.path) ? payload : nil
    }

    func begin() {
        guard architecture == .containerized else {
            message = "Native runtime components have not passed integrity, signing and service qualification. Installation was not started; no changes were made."
            return
        }
        guard !running && !checkingMac && !removing && !snapshotting && !checkingInstaller else { return }
        stopped = false
        completed = false
        browserTrustReady = false
        modelReady = nil
        stageFailure = nil
        finished = []
        current = .requirements
        guard prepared else {
            if !validContext { message = "Enter the campus ID shown in your pilot license."; return }
            message = check.engineCanStart
                ? "This Mac needs at least 16 GB of memory and 30 GB of free space."
                : "Install Docker Desktop, or start your container engine, then choose Check again."
            return
        }
        guard let sealed = bundleDirectory else {
            message = "Installation files are missing. Open the official Bede installer package."
            return
        }
        let support = installationDirectory
        let payload = support.appendingPathComponent("bede-operator", isDirectory: true)
        do {
            try FileManager.default.createDirectory(at: support, withIntermediateDirectories: true)
            if !FileManager.default.fileExists(atPath: payload.appendingPathComponent("RELEASE").path) {
                message = "Preparing the local installation files..."
                try InstallerCleanup.install(sealed, at: payload)
                cleanAfterSetup = true
            } else {
                let currentRelease = (try? String(contentsOf: payload.appendingPathComponent("RELEASE"), encoding: .utf8))?.trimmingCharacters(in: .whitespacesAndNewlines)
                let sealedRelease = (try? String(contentsOf: sealed.appendingPathComponent("RELEASE"), encoding: .utf8))?.trimmingCharacters(in: .whitespacesAndNewlines)
                let sameProfile = !familyStaging || ["FAMILY_STAGE", "WIZARD_IMAGE"].allSatisfy { name in
                    guard let expected = try? Data(contentsOf: sealed.appendingPathComponent(name)),
                          let existing = try? Data(contentsOf: payload.appendingPathComponent(name)) else { return false }
                    return !expected.isEmpty && existing == expected
                }
                if familyStaging, let request = removal, request.previous != nil {
                    removeInstallation(request, updating: true)
                    return
                }
                guard currentRelease != nil && currentRelease == sealedRelease && sameProfile else {
                    message = "This Mac has another Bede pilot build. Review the installation before upgrading."
                    return
                }
            }
        } catch {
            message = "Could not prepare the local installation files. Check available disk space."
            return
        }

        let task = Process()
        task.executableURL = URL(fileURLWithPath: "/bin/bash")
        task.arguments = ["./start.sh"]
        task.currentDirectoryURL = payload
        var environment = Self.commandEnvironment()
        environment["BEDE_INSTALL_CONTEXT"] = context == .campus ? "campus" : "homeschool"
        if context == .campus { environment["BEDE_CAMPUS_ID"] = campusID }
        task.environment = environment
        let stdout = Pipe()
        let stderr = Pipe()
        task.standardOutput = stdout
        task.standardError = stderr

        // Every read of the script's output, and the final one, go through
        // one serial queue, and each hands its lines to the main queue from
        // inside it. So the termination block below is always queued on main
        // after every line read before it, even a read already in progress
        // when the script ended.
        let output = SetupOutput()
        let deliver: @Sendable (Data) -> Void = { [weak self] data in
            DispatchQueue.main.async { [weak self] in
                MainActor.assumeIsolated { self?.consumeOutput(data) }
            }
        }
        stdout.fileHandleForReading.readabilityHandler = { handle in
            output.readAvailable(handle, then: deliver)
        }
        // Errors are only reported through the script's safe stage diagnostic.
        // Never display raw Docker output or credentials in the installer.
        stderr.fileHandleForReading.readabilityHandler = { handle in
            _ = handle.availableData
        }

        task.terminationHandler = { [weak self] ended in
            stderr.fileHandleForReading.readabilityHandler = nil
            // The script's last line (often the failed stage's next step) can
            // still be in the pipe: take what is already there, never waiting
            // for EOF, which only comes once every process holding the pipe
            // (a helper start.sh left running) has closed it.
            output.finish(stdout.fileHandleForReading, then: deliver)
            let code = ended.terminationStatus
            DispatchQueue.main.async { [weak self] in MainActor.assumeIsolated {
                guard let self else { return }
                self.process = nil
                self.running = false
                if self.stopped || code == 130 {
                    self.message = "Setup was stopped. You can return when you are ready."
                    self.completed = false
                } else if code == 0 {
                    // The model step is checked only if it actually passed.
                    self.finished = Set(SetupStage.allCases.filter { $0 != .model || self.modelReady == true })
                    self.completed = true
                    self.browserTrustReady = false
                    self.message = "Bede services started. Checking macOS HTTPS trust before opening the browser."
                    self.verifyBrowserTrust()
                } else {
                    self.completed = false
                    self.message = self.stageFailure ?? "Setup stopped before Bede was ready. Open the support report for details."
                }
            } }
        }
        do {
            try task.run()
            process = task
            running = true
            message = "Checking this Mac..."
        } catch {
            message = "Bede could not start the installer. Please use the official package."
        }
    }

    private func consumeOutput(_ data: Data) {
        pending += String(decoding: data, as: UTF8.self)
        // Bound memory growth if an external tool prints a long line.
        if pending.count > 8192 { pending = String(pending.suffix(4096)) }
        while let cut = pending.firstIndex(of: "\n") {
            let line = String(pending[..<cut])
            pending = String(pending[pending.index(after: cut)...])
            guard line.hasPrefix("BEDE_PROGRESS|") else { continue }
            let fields = line.split(separator: "|", maxSplits: 3, omittingEmptySubsequences: false)
            guard fields.count == 4, let stage = SetupStage(rawValue: String(fields[1])) else { continue }
            if fields[2] == "done" { finished.insert(stage) }
            if fields[2] == "working" { current = stage }
            if !familyStaging && stage == .model && fields[2] == "done" { modelReady = true }
            if stage == .model && fields[2] == "failed" { modelReady = false }
            if stage != .model && fields[2] == "failed" { stageFailure = String(fields[3]) }
            message = String(fields[3])
        }
    }

    // Default system trust evaluation: no custom CA bypass and no URLSession
    // challenge delegate. An independently verified service certificate is
    // insufficient until macOS trusts it for browser access.
    func verifyBrowserTrust() {
        guard installed && !running && !removing else { return }
        let session = URLSession(configuration: .ephemeral)
        var request = URLRequest(url: URL(string: "https://localhost/api/health")!)
        request.timeoutInterval = 7
        session.dataTask(with: request) { [weak self] data, response, error in
            let trusted = error == nil && (response as? HTTPURLResponse)?.statusCode == 200
            // The same answer carries whether a lesson could reach the model.
            // Trust and model are separate: a model that is not answering is
            // never reported as a certificate problem, or the reverse.
            var lessonsReady: Bool? = nil
            var modelReason: String? = nil
            if trusted, let data,
               let body = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                lessonsReady = body["ready"] as? Bool
                if familyStaging && body["membership_verified"] as? Bool != true {
                    lessonsReady = false
                    modelReason = "membership_pending"
                }
                if modelReason == nil { modelReason = (body["model"] as? [String: Any])?["reason"] as? String }
            }
            Task { @MainActor [weak self] in
                guard let self else { return }
                self.browserTrustReady = trusted
                if trusted || familyStaging { self.modelReady = trusted && (lessonsReady ?? false) }
                if self.modelReady == true { self.finished.insert(.model) } else { self.finished.remove(.model) }
                if !trusted {
                    self.message = "Bede services are installed, but macOS has not trusted the Bede HTTPS certificate. Review the certificate in Keychain Access, approve it explicitly, then check again."
                } else if self.modelReady == true {
                    self.message = "Secure access is verified by macOS. You can open Bede."
                    if familyStaging && self.completed && self.cleanAfterSetup && self.sameBuild {
                        self.cleanAfterSetup = false
                        self.reviewPreviousInstallers(automatic: true)
                    }
                } else if modelReason == "membership_pending" {
                    self.message = "Connect to finish verifying this computer. If you need help, contact bede@agnusdei.ai."
                } else if modelReason == "model_missing" || modelReason == "model_not_chosen" {
                    self.message = "Bede is running, but the AI model it was set up with is not on the model server, so lessons will not start until it is. Choose Check again once it is installed."
                } else {
                    self.message = "Bede is running, but it cannot reach its AI model, so lessons will not start yet. Make sure Ollama is open. Bede keeps trying on its own; choose Check again to see whether it is ready."
                }
            }
            session.invalidateAndCancel()
        }.resume()
    }

    func revealCertificate() {
        let certificate = installationDirectory.appendingPathComponent("bede-operator/bede-root-ca.crt")
        guard FileManager.default.fileExists(atPath: certificate.path) else {
            message = "The local certificate is not available yet. Complete service setup before approving trust."
            return
        }
        NSWorkspace.shared.activateFileViewerSelecting([certificate])
        message = "Open the Bede root CA in Keychain Access. After reviewing its fingerprint and approving its trust settings, choose Check secure access."
    }

    func stop() {
        guard running else { return }
        stopped = true
        message = "Stopping setup..."
        process?.interrupt()
    }

    func refresh() {
        reconcileInstallationState()
        if installed { message = "Bede installation files detected. Verify the running service before using Bede." }
    }

    func openSupport() {
        let directory = installationDirectory.appendingPathComponent("bede-operator/bede-support")
        NSWorkspace.shared.open(directory)
    }
}

struct InstallerView: View {
    @StateObject private var installer = InstallerController()
    @Environment(\.scenePhase) private var scenePhase
    @State private var confirmRemoval = false
    @State private var reviewed: InstallerController.Removal?
    // The window is always light cream, so every colour in it is set here and
    // none is left to the system's adaptive text colours: in macOS Dark Mode
    // those turn near-white and were unreadable on the cream (1.07:1).
    // Contrast on cream: green 10.7:1, softGreen 6.6:1; gold on green 5.7:1.
    private let green = Color(red: 0.12, green: 0.24, blue: 0.17)      // #1F3D2B
    private let softGreen = Color(red: 0.25, green: 0.36, blue: 0.29)  // #3F5C4A
    private let gold = Color(red: 0.83, green: 0.69, blue: 0.22)       // #D4AF37
    private let cream = Color(red: 0.97, green: 0.95, blue: 0.92)

    @ViewBuilder private var headerSection: some View {
        HStack(alignment: .center, spacing: 16) {
            if let image = Bundle.main.url(forResource: "BedeIcon", withExtension: "png"),
               let icon = NSImage(contentsOf: image) {
                Image(nsImage: icon)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 72, height: 72)
                    .clipShape(RoundedRectangle(cornerRadius: 13))
                    .accessibilityLabel("Bede")
            }
            VStack(alignment: .leading, spacing: 4) {
                Text("Welcome to Bede").font(.system(size: 29, weight: .semibold, design: .serif))
                    .foregroundStyle(gold)
                Text(installer.context == .campus ? "Prepare Bede for your pilot on this Mac." : "Prepare Bede for your family on this Mac.")
                    .foregroundStyle(cream)
            }
            Spacer()
        }
        .padding(16)
        .background(green, in: RoundedRectangle(cornerRadius: 14))
    }

    private var contextSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Install for").font(.headline)
            Picker("Install for", selection: $installer.context) {
                ForEach(familyStaging ? [InstallContext.homeschool] : InstallContext.allCases) { item in
                    Text(item.rawValue).tag(item)
                }
            }.pickerStyle(.segmented).disabled(installer.running || installer.completed)
            Picker("Runtime (requires a container engine)", selection: $installer.architecture) {
                ForEach(DeploymentArchitecture.allCases.filter { $0 == .containerized || installer.nativeRuntimeReady }) { item in
                    Text(item.rawValue).tag(item)
                }
            }.pickerStyle(.segmented).disabled(installer.running || installer.completed)
            if installer.architecture == .native {
                Text("Native installation requires signed and verified native API, inference and teacher components.")
                    .font(.caption).foregroundStyle(softGreen)
            }
            if installer.context == .campus {
                TextField("Campus ID", text: $installer.campusID)
                    .textFieldStyle(.roundedBorder)
                    .disabled(installer.running || installer.completed)
                Text("Use the campus ID printed with your pilot license.")
                    .font(.caption).foregroundStyle(softGreen)
            }
        }
    }

    @ViewBuilder private var stagesSection: some View {
        Text(installer.completed && installer.browserTrustReady
             ? (installer.modelReady == true ? "Bede is ready" : "Bede is running, but not ready for lessons")
             : "Installation")
            .font(.title3.weight(.semibold))
        VStack(alignment: .leading, spacing: 13) {
            ForEach(SetupStage.allCases) { stage in
                HStack(spacing: 11) {
                    if installer.finished.contains(stage) {
                        Image(systemName: "checkmark.circle.fill").foregroundStyle(green)
                    } else if installer.running && installer.current == stage {
                        ProgressView().controlSize(.small)
                    } else {
                        Image(systemName: "circle").foregroundStyle(softGreen)
                    }
                    Text(stage.rawValue)
                        .foregroundStyle(installer.finished.contains(stage) || installer.current == stage
                            ? green : softGreen)
                    Spacer()
                }
                .accessibilityElement(children: .combine)
            }
        }
        .padding(18)
        .background(.white.opacity(0.80), in: RoundedRectangle(cornerRadius: 14))
    }

    @ViewBuilder private var statusSection: some View {
        if installer.running || installer.completed {
            VStack(alignment: .leading, spacing: 5) {
                HStack {
                    Text("Setup checkpoints")
                    Spacer()
                    Text("\(installer.verifiedPercent)% complete").monospacedDigit()
                }
                .font(.caption)
                ProgressView(value: Double(installer.verifiedPercent), total: 100)
                    .progressViewStyle(.linear)
                    .accessibilityLabel("Verified setup checkpoints")
                    .accessibilityValue("\(installer.verifiedPercent) percent")
                if installer.pullingImages {
                    HStack(spacing: 8) {
                        ProgressView().controlSize(.small)
                        Text("Downloading verified images — transfer percentage unavailable")
                            .font(.caption)
                            .foregroundStyle(softGreen)
                    }
                }
            }
        } else if installer.removing {
            ProgressView().progressViewStyle(.linear)
                .accessibilityLabel("Bede removal in progress")
        }

        Text(installer.message)
            .foregroundStyle(installer.completed ? green : softGreen)
            .frame(maxWidth: .infinity, alignment: .leading)

        if !installer.backupStatus.isEmpty {
            Text(installer.backupStatus)
                .font(.callout)
                .foregroundStyle(softGreen)
                .frame(maxWidth: .infinity, alignment: .leading)
        }

        if let error = installer.removalError {
            VStack(alignment: .leading, spacing: 4) {
                Text("Removal needs attention").font(.headline)
                Text(error).font(.caption).textSelection(.enabled)
            }
            .foregroundStyle(.red)
        }

        if installer.details || !installer.prepared {
            VStack(alignment: .leading, spacing: 5) {
                Text("Mac: \(installer.check.architecture)")
                Text("Memory: \(installer.check.memoryGiB) GB")
                Text("Free space: \(installer.check.diskGiB) GB")
                if installer.architecture == .containerized {
                    Text("Container engine: \(installer.check.dockerReady ? "Ready" : installer.check.dockerInstalled ? "Docker Desktop will be opened when you install" : "Not running")")
                } else {
                    Text("Native runtime: \(installer.nativeRuntimeReady ? "Verified" : "Not yet qualified")")
                }
            }
            .font(.callout)
            .foregroundStyle(softGreen)
        }
    }

    // Tools on one side, the next step on the other. When the window is too
    // narrow for one row (a small display, larger text), the same buttons
    // take two rows instead of shrinking their labels.
    @ViewBuilder private var toolButtons: some View {
        if !familyStaging && installer.installed && !installer.running && !installer.removing {
            Button("Back up Bede") { installer.snapshot("backup") }
                .disabled(installer.snapshotting)
            Button("Restore from a backup…") { installer.snapshot("restore") }
                .disabled(installer.snapshotting)
        }
        Button(installer.details ? "Hide Mac details" : "Mac details") {
            installer.details.toggle()
        }
        .disabled(installer.running || installer.removing)
        if !installer.prepared && !installer.running && !installer.removing {
            Button("Check again") { installer.refresh() }
        }
        if !installer.running && !installer.removing {
            Button("Clean Up Installer Files") {
                installer.reviewPreviousInstallers()
            }
            .disabled(installer.snapshotting || installer.checkingMac)
        }
        if !installer.running && !installer.removing && !installer.completed {
            Button("Support report") { installer.openSupport() }
        }
    }

    @ViewBuilder private var mainButtons: some View {
        if installer.installed && !installer.running && !installer.removing {
            Button(installer.sameBuild ? "Remove Bede" : "Remove Older Bede", role: .destructive) {
                guard let request = installer.removal else {
                    installer.removalError = "This build is protected or its age could not be verified."
                    return
                }
                installer.refreshBackupStatus()
                reviewed = request
                confirmRemoval = true
            }
                .disabled(installer.snapshotting)
        }
        if installer.removing {
            Text("Removing…").foregroundStyle(softGreen)
        } else if installer.running {
            Button("Stop setup") { installer.stop() }
        } else if installer.completed {
            if installer.browserTrustReady && installer.modelReady == true {
                Button("Open Bede") {
                    NSWorkspace.shared.open(URL(string: "https://localhost")!)
                }
                .buttonStyle(.borderedProminent)
                .tint(green)
            } else if installer.browserTrustReady {
                if !familyStaging {
                    Button("Open Bede") {
                        NSWorkspace.shared.open(URL(string: "https://localhost")!)
                    }
                }
                Button("Check again") { installer.verifyBrowserTrust() }
                    .buttonStyle(.borderedProminent)
                    .tint(green)
            } else {
                Button("Review certificate") { installer.revealCertificate() }
                Button("Check secure access") { installer.verifyBrowserTrust() }
                    .buttonStyle(.borderedProminent)
                    .tint(green)
            }
        } else {
            Button(familyStaging && installer.removal?.previous != nil ? "Update Bede and keep records" : "Install Bede") { installer.begin() }
                .buttonStyle(.borderedProminent)
                .tint(green)
                .disabled(!installer.prepared || installer.removing || installer.checkingMac)
        }
    }

    private var actionsSection: some View {
        ViewThatFits(in: .horizontal) {
            HStack {
                toolButtons
                Spacer()
                mainButtons
            }
            VStack(alignment: .leading, spacing: 10) {
                HStack { toolButtons }
                HStack {
                    Spacer()
                    mainButtons
                }
            }
        }
    }

    var body: some View {
        // The window is resizable and starts at 620 x 700. Below that (a
        // 1280 x 720 display, or a Mac set to larger text) the steps scroll
        // and the buttons stay in view, rather than the bottom of a fixed
        // window falling off the screen.
        VStack(alignment: .leading, spacing: 19) {
            ScrollView {
                VStack(alignment: .leading, spacing: 19) {
                    headerSection
                    contextSection.disabled(installer.removing || installer.checkingInstaller)
                    stagesSection
                    statusSection
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            actionsSection
                .disabled(installer.checkingInstaller)
        }
        .padding(28)
        .foregroundStyle(green)
        .background(cream)
        .preferredColorScheme(.light)
        .frame(minWidth: 520, idealWidth: 620, maxWidth: .infinity,
               minHeight: 440, idealHeight: 700, maxHeight: .infinity)
        .onAppear {
            installer.reconcileInstallationState()
            installer.refreshBackupStatus()
        }
        .onChange(of: scenePhase) { _, newPhase in
            if newPhase == .active {
                installer.reconcileInstallationState()
                installer.refreshBackupStatus()
            }
        }
        .alert(reviewed?.previous != nil ? "Remove the older Bede program?" : reviewed?.family == true ? "Remove Bede services?" : "Permanently remove Bede?", isPresented: $confirmRemoval) {
            Button("Cancel", role: .cancel) { }
            Button(reviewed?.previous != nil ? "Remove older version and keep records" : reviewed?.family == true ? "Remove services and keep records" : "Remove Bede and its data", role: .destructive) { if let reviewed { installer.removeInstallation(reviewed) } }
        } message: {
            Text(reviewed?.previous != nil
                ? "Bede checks the build first. This stops the older services and removes their program files and unused Bede images. Your records, backups, settings and keys stay here. Billing will continue."
                : reviewed?.family == true
                ? (installer.backupStatus.isEmpty ? "No backup could be verified." : installer.backupStatus) + "\n\nLocal records, settings and certificates stay on this Mac. Deleting Docker data or the Bede folder can destroy records. Choose Back up Bede first for a separate copy. Billing status is unavailable here. Removal does not cancel renewal. Manage billing separately through your billing portal."
                : "This permanently removes the selected Bede installation, its local learning records, containers, and certificates associated with this installation. Other Docker apps and your separately stored installer and license are preserved. To keep the records, cancel and choose Back up Bede first.")
        }
    }
}

@main
struct BedeInstallerApp: App {
    var body: some Scene {
        WindowGroup(Text(familyStaging ? "Bede Staging" : "Bede Installer")) { InstallerView() }
            .defaultSize(width: 620, height: 700)
            .windowResizability(.contentMinSize)
    }
}
