import CNP2kai
import CoreGraphics
import Darwin
import Foundation
import ImageIO
import UniformTypeIdentifiers

/// Local UNIX domain socket server for scripting and AI automation.
///
/// Protocol: one JSON object per line in, one JSON object per line out.
/// Socket path: `~/Library/Application Support/Kyuhachi/control.sock`.
final class ControlServer: @unchecked Sendable {
    static let shared = ControlServer()

    private let socketPath: String
    private var serverFD: Int32 = -1
    private let queue = DispatchQueue(label: "kyuhachi.control", qos: .userInitiated)

    private init() {
        socketPath = URL.applicationSupportDirectory
            .appendingPathComponent("Kyuhachi", isDirectory: true)
            .appendingPathComponent("control.sock").path
    }

    func start() {
        guard serverFD == -1 else { return }
        let parentDir = URL(fileURLWithPath: socketPath).deletingLastPathComponent()
        try? FileManager.default.createDirectory(
            at: parentDir,
            withIntermediateDirectories: true,
            attributes: [.posixPermissions: 0o700]
        )
        try? FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: parentDir.path)
        unlink(socketPath)

        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else {
            NSLog("ControlServer: socket() failed: %d", errno)
            return
        }

        var addr = sockaddr_un()
        addr.sun_family = sa_family_t(AF_UNIX)
        let pathBytes = Array(socketPath.utf8)
        let maxLen = MemoryLayout.size(ofValue: addr.sun_path)
        guard pathBytes.count < maxLen else {
            close(fd)
            NSLog("ControlServer: socket path too long")
            return
        }
        withUnsafeMutableBytes(of: &addr.sun_path) { raw in
            for (i, b) in pathBytes.enumerated() {
                raw[i] = b
            }
            raw[pathBytes.count] = 0
        }

        let bindResult = withUnsafePointer(to: &addr) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sa in
                bind(fd, sa, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
        guard bindResult == 0 else {
            close(fd)
            NSLog("ControlServer: bind() failed: %d", errno)
            return
        }
        chmod(socketPath, 0o600)
        guard listen(fd, 8) == 0 else {
            close(fd)
            unlink(socketPath)
            NSLog("ControlServer: listen() failed: %d", errno)
            return
        }

        serverFD = fd
        queue.async { [self] in acceptLoop() }
    }

    private func acceptLoop() {
        while true {
            let clientFD = accept(serverFD, nil, nil)
            if clientFD < 0 {
                if errno == EINTR { continue }
                break
            }
            DispatchQueue.global(qos: .userInitiated).async { [self] in
                handleClient(clientFD)
            }
        }
    }

    private func handleClient(_ fd: Int32) {
        defer { close(fd) }
        var noSigPipe: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &noSigPipe, socklen_t(MemoryLayout<Int32>.size))

        let maxBufferBytes = 1024 * 1024
        var buffer = Data()
        var chunk = [UInt8](repeating: 0, count: 4096)

        while true {
            let n = recv(fd, &chunk, chunk.count, 0)
            if n <= 0 { break }
            if buffer.count + n > maxBufferBytes {
                let err = "{\"ok\":false,\"error\":\"request_too_large\"}\n"
                _ = err.withCString { send(fd, $0, strlen($0), 0) }
                break
            }
            buffer.append(chunk, count: n)

            while let newline = buffer.firstIndex(of: 0x0a) {
                let line = buffer.prefix(upTo: newline)
                buffer.removeSubrange(buffer.startIndex...newline)
                guard !line.isEmpty else { continue }
                let response = handleLine(Data(line))
                guard var encoded = try? JSONSerialization.data(withJSONObject: response) else {
                    continue
                }
                encoded.append(0x0a)
                var sendFailed = false
                encoded.withUnsafeBytes { raw in
                    guard let base = raw.baseAddress else { return }
                    var sent = 0
                    while sent < encoded.count {
                        let written = send(fd, base.advanced(by: sent), encoded.count - sent, 0)
                        if written < 0 {
                            if errno == EINTR { continue }
                            sendFailed = true
                            return
                        }
                        if written == 0 {
                            sendFailed = true
                            return
                        }
                        sent += written
                    }
                }
                if sendFailed { return }
            }
        }
    }

    private func handleLine(_ data: Data) -> [String: Any] {
        guard let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let cmd = obj["cmd"] as? String
        else {
            return ["ok": false, "error": "invalid_json"]
        }

        switch cmd {
        case "status":
            return handleStatus()
        case "read_mem":
            return handleReadMem(obj)
        case "key":
            return handleKey(obj)
        case "key_tap":
            return handleKeyTap(obj)
        case "mouse":
            return handleMouse(obj)
        case "wait_frames":
            return handleWaitFrames(obj)
        case "set_turbo":
            return handleSetTurbo(obj)
        case "save_state":
            return handleSaveState(obj)
        case "load_state":
            return handleLoadState(obj)
        case "screenshot":
            return handleScreenshot(obj)
        case "reset":
            return handleReset()
        default:
            return ["ok": false, "error": "unknown_cmd", "cmd": cmd]
        }
    }

    private func emulatorStarted() -> Bool {
        let sem = DispatchSemaphore(value: 0)
        nonisolated(unsafe) var started = false
        Task { @MainActor in
            started = Emulator.shared.isStarted
            sem.signal()
        }
        sem.wait()
        return started
    }

    private func waitFramesSync(_ count: UInt64) -> UInt64 {
        let sem = DispatchSemaphore(value: 0)
        CoreRunner.shared.waitFrames(count) { sem.signal() }
        sem.wait()
        return CoreRunner.shared.frameCount
    }

    private func handleStatus() -> [String: Any] {
        let sem = DispatchSemaphore(value: 0)
        nonisolated(unsafe) var gameID: String?
        nonisolated(unsafe) var started = false
        nonisolated(unsafe) var drives: [Any] = []
        Task { @MainActor in
            let emu = Emulator.shared
            started = emu.isStarted
            gameID = emu.currentGameID?.uuidString
            drives = emu.drives.map { $0.map { $0.path as Any } ?? NSNull() }
            sem.signal()
        }
        sem.wait()
        return [
            "ok": true,
            "started": started,
            "game_id": gameID ?? NSNull(),
            "frame": CoreRunner.shared.frameCount,
            "turbo": CoreRunner.shared.isTurbo,
            "mem_size": kyuhachi_mem_size(),
            "drives": drives,
        ]
    }

    private func handleReadMem(_ obj: [String: Any]) -> [String: Any] {
        guard emulatorStarted() else { return ["ok": false, "error": "not_started"] }
        let memSize = Int(kyuhachi_mem_size())
        guard let addr = intValue(obj["addr"]),
              let len = intValue(obj["len"]),
              addr >= 0, addr < memSize,
              len > 0
        else {
            return ["ok": false, "error": "invalid_args"]
        }
        let clampedLen = min(len, 0x10_0000, memSize - addr)
        let data = CoreRunner.shared.readMemory(address: UInt32(addr), length: UInt32(clampedLen))
        let encoding = (obj["encoding"] as? String) ?? "hex"
        if encoding == "base64" {
            return [
                "ok": true,
                "addr": addr,
                "len": data.count,
                "data_b64": data.base64EncodedString(),
                "frame": CoreRunner.shared.frameCount,
            ]
        }
        return [
            "ok": true,
            "addr": addr,
            "len": data.count,
            "data_hex": data.map { String(format: "%02x", $0) }.joined(),
            "frame": CoreRunner.shared.frameCount,
        ]
    }

    private func handleKey(_ obj: [String: Any]) -> [String: Any] {
        guard emulatorStarted() else { return ["ok": false, "error": "not_started"] }
        guard let code = intValue(obj["code"]), let down = obj["down"] as? Bool, code >= 0, code <= 0x7f else {
            return ["ok": false, "error": "invalid_args"]
        }
        let keyCode = UInt8(code)
        CoreRunner.shared.perform {
            if down {
                kyuhachi_key_down(keyCode)
            } else {
                kyuhachi_key_up(keyCode)
            }
        }
        return ["ok": true, "frame": CoreRunner.shared.frameCount]
    }

    private func handleKeyTap(_ obj: [String: Any]) -> [String: Any] {
        guard emulatorStarted() else { return ["ok": false, "error": "not_started"] }
        guard let code = intValue(obj["code"]), code >= 0, code <= 0x7f else {
            return ["ok": false, "error": "invalid_args"]
        }
        let maxFrames = 10_000
        let hold = UInt64(min(maxFrames, max(1, intValue(obj["hold"]) ?? 3)))
        let wait = UInt64(min(maxFrames, max(0, intValue(obj["wait"]) ?? 3)))
        let keyCode = UInt8(code)
        CoreRunner.shared.perform { kyuhachi_key_down(keyCode) }
        _ = waitFramesSync(hold)
        CoreRunner.shared.perform { kyuhachi_key_up(keyCode) }
        let frame = wait > 0 ? waitFramesSync(wait) : CoreRunner.shared.frameCount
        return ["ok": true, "frame": frame]
    }

    private func handleMouse(_ obj: [String: Any]) -> [String: Any] {
        guard emulatorStarted() else { return ["ok": false, "error": "not_started"] }
        if let dx = intValue(obj["dx"]), let dy = intValue(obj["dy"]) {
            CoreRunner.shared.moveMouse(dx: dx, dy: dy)
        }
        let left = obj["left"] as? Bool
        let right = obj["right"] as? Bool
        if left != nil || right != nil {
            CoreRunner.shared.setMouseButton(left: left, right: right)
        }
        return ["ok": true]
    }

    private func handleWaitFrames(_ obj: [String: Any]) -> [String: Any] {
        guard emulatorStarted() else { return ["ok": false, "error": "not_started"] }
        let count = UInt64(min(10_000, max(1, intValue(obj["count"]) ?? 1)))
        let frame = waitFramesSync(count)
        return ["ok": true, "frame": frame]
    }

    private func handleSetTurbo(_ obj: [String: Any]) -> [String: Any] {
        guard let enabled = obj["enabled"] as? Bool else {
            return ["ok": false, "error": "invalid_args"]
        }
        CoreRunner.shared.isTurbo = enabled
        return ["ok": true, "turbo": enabled]
    }

    private func handleSaveState(_ obj: [String: Any]) -> [String: Any] {
        guard emulatorStarted() else { return ["ok": false, "error": "not_started"] }
        guard let path = obj["path"] as? String, !path.isEmpty else {
            return ["ok": false, "error": "invalid_args"]
        }
        let sem = DispatchSemaphore(value: 0)
        nonisolated(unsafe) var ok = false
        CoreRunner.shared.perform {
            ok = kyuhachi_save_state(path) == 1
            sem.signal()
        }
        sem.wait()
        return ["ok": ok, "path": path]
    }

    private func handleLoadState(_ obj: [String: Any]) -> [String: Any] {
        guard emulatorStarted() else { return ["ok": false, "error": "not_started"] }
        guard let path = obj["path"] as? String, !path.isEmpty else {
            return ["ok": false, "error": "invalid_args"]
        }
        let sem = DispatchSemaphore(value: 0)
        nonisolated(unsafe) var ok = false
        nonisolated(unsafe) var floppies: [String?] = [nil, nil]
        nonisolated(unsafe) var hardDisk: String?
        CoreRunner.shared.perform {
            ok = kyuhachi_load_state(path) == 1
            if ok {
                floppies = (0..<2).map { kyuhachi_fdd_path(UInt32($0)).map { String(cString: $0) } }
                hardDisk = kyuhachi_hdd_path(0).map { String(cString: $0) }
            }
            sem.signal()
        }
        sem.wait()
        if ok {
            let syncSem = DispatchSemaphore(value: 0)
            let floppiesCopy = floppies
            let hardDiskCopy = hardDisk
            Task { @MainActor in
                Emulator.shared.updateMountedDrives(floppies: floppiesCopy, hardDisk: hardDiskCopy)
                syncSem.signal()
            }
            syncSem.wait()
        }
        return ["ok": ok, "path": path]
    }

    private func handleScreenshot(_ obj: [String: Any]) -> [String: Any] {
        guard let path = obj["path"] as? String, !path.isEmpty else {
            return ["ok": false, "error": "invalid_args"]
        }
        let sem = DispatchSemaphore(value: 0)
        nonisolated(unsafe) var image: CGImage?
        Task { @MainActor in
            image = Emulator.shared.currentFrame
            sem.signal()
        }
        sem.wait()
        guard let image else {
            return ["ok": false, "error": "no_frame"]
        }
        let url = URL(fileURLWithPath: path)
        guard let dest = CGImageDestinationCreateWithURL(url as CFURL, UTType.png.identifier as CFString, 1, nil) else {
            return ["ok": false, "error": "cannot_create_image"]
        }
        CGImageDestinationAddImage(dest, image, nil)
        guard CGImageDestinationFinalize(dest) else {
            return ["ok": false, "error": "write_failed"]
        }
        return ["ok": true, "path": path, "width": image.width, "height": image.height]
    }

    private func handleReset() -> [String: Any] {
        guard emulatorStarted() else { return ["ok": false, "error": "not_started"] }
        CoreRunner.shared.perform { retro_reset() }
        return ["ok": true]
    }

    private func intValue(_ raw: Any?) -> Int? {
        if let v = raw as? NSNumber {
            guard CFGetTypeID(v) != CFBooleanGetTypeID() else { return nil }
            return v.intValue
        }
        if let v = raw as? Int { return v }
        return nil
    }
}
