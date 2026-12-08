import AppKit
import Carbon
import CoreGraphics
import Darwin
import Foundation

// MARK: - Constants & Config

let kPreferredASCIIInputSources = [
    "com.apple.keylayout.ABC",
    "com.apple.keylayout.US",
]
let kDoubaoBypassUserData: Int64 = 0x4853545854535643 // "HSTXTSVC"
let kRemotePathTokens = ["UURemote", "ToDesk"]
let kMaxLogBytes: UInt64 = 2 * 1024 * 1024

let myPID = getpid()
var parentPID: pid_t = getppid()
var extraTargetPIDs = Set<pid_t>() // Optional --extra-pid <pid> for isolated self-testing
var preferredASCIIOverride: String? = nil
var statusPath = FileManager.default.homeDirectoryForCurrentUser
    .appendingPathComponent(".hammerspoon/remote-ime-guard.status").path
var logPath = FileManager.default.homeDirectoryForCurrentUser
    .appendingPathComponent("Library/Logs/remote-ime-guard.log").path
var verboseLog = false

func parseArgs() {
    let args = CommandLine.arguments
    var i = 1
    while i < args.count {
        switch args[i] {
        case "--parent-pid":
            if i + 1 < args.count, let p = Int32(args[i + 1]) { parentPID = p; i += 1 }
        case "--extra-pid":
            if i + 1 < args.count, let p = Int32(args[i + 1]) { extraTargetPIDs.insert(p); i += 1 }
        case "--ascii-source":
            if i + 1 < args.count { preferredASCIIOverride = args[i + 1]; i += 1 }
        case "--status-file":
            if i + 1 < args.count { statusPath = args[i + 1]; i += 1 }
        case "--log-file":
            if i + 1 < args.count { logPath = args[i + 1]; i += 1 }
        case "--verbose":
            verboseLog = true
        default:
            break
        }
        i += 1
    }
}

// MARK: - Logging & Status

let isoFormatter: DateFormatter = {
    let f = DateFormatter()
    f.dateFormat = "yyyy-MM-dd HH:mm:ss.SSS"
    return f
}()

func rotateLogIfNeeded() {
    let fm = FileManager.default
    let dir = (logPath as NSString).deletingLastPathComponent
    if !dir.isEmpty {
        try? fm.createDirectory(atPath: dir, withIntermediateDirectories: true)
    }
    guard let attrs = try? fm.attributesOfItem(atPath: logPath),
          let size = attrs[.size] as? UInt64,
          size > kMaxLogBytes else {
        return
    }
    let backup = logPath + ".1"
    try? fm.removeItem(atPath: backup)
    try? fm.moveItem(atPath: logPath, toPath: backup)
}

func logLine(_ msg: String) {
    let line = "[\(isoFormatter.string(from: Date()))] [pid=\(myPID)] \(msg)\n"
    if let data = line.data(using: .utf8) {
        if !FileManager.default.fileExists(atPath: logPath) {
            FileManager.default.createFile(atPath: logPath, contents: data)
        } else if let fh = FileHandle(forWritingAtPath: logPath) {
            fh.seekToEndOfFile()
            fh.write(data)
            try? fh.close()
        }
    }
    if verboseLog {
        fputs(line, stderr)
    }
}

// MARK: - Process Identification

func processPath(for pid: pid_t) -> String? {
    guard pid > 0 else { return nil }
    var buf = [CChar](repeating: 0, count: 4096) // PROC_PIDPATHINFO_MAXSIZE
    let ret = proc_pidpath(pid, &buf, UInt32(buf.count))
    if ret <= 0 { return nil }
    return String(cString: buf)
}

func isRemotePath(_ path: String) -> Bool {
    for tok in kRemotePathTokens {
        if path.contains(tok) { return true }
    }
    return false
}

func scanRemotePIDs() -> Set<pid_t> {
    var result = extraTargetPIDs
    // Note: proc_listallpids returns the COUNT of pids (not bytes), while its 2nd argument is buffer size in BYTES.
    let estimatedCount = Int(proc_listallpids(nil, 0))
    guard estimatedCount > 0 else { return result }
    let capacity = estimatedCount + 256
    var pids = [pid_t](repeating: 0, count: capacity)
    let actualCount = Int(proc_listallpids(&pids, Int32(capacity * MemoryLayout<pid_t>.size)))
    guard actualCount > 0 else { return result }
    let limit = min(actualCount, capacity)
    for i in 0..<limit {
        let p = pids[i]
        if p <= 0 || p == myPID { continue }
        if let path = processPath(for: p), isRemotePath(path) {
            result.insert(p)
        }
    }
    return result
}

// MARK: - TIS Helpers

func inputSourceID(of src: TISInputSource) -> String {
    guard let ptr = TISGetInputSourceProperty(src, kTISPropertyInputSourceID) else { return "" }
    return Unmanaged<CFString>.fromOpaque(ptr).takeUnretainedValue() as String
}

func currentInputSourceID() -> String {
    guard let src = TISCopyCurrentKeyboardInputSource()?.takeRetainedValue() else { return "" }
    return inputSourceID(of: src)
}

func findInputSource(_ id: String) -> TISInputSource? {
    let filter = [kTISPropertyInputSourceID: id] as CFDictionary
    guard let list = TISCreateInputSourceList(filter, false)?.takeRetainedValue() as? [TISInputSource] else {
        return nil
    }
    return list.first
}

func resolveASCIIInputSourceID() -> String {
    if let overrideID = preferredASCIIOverride, findInputSource(overrideID) != nil {
        return overrideID
    }
    for candidate in kPreferredASCIIInputSources {
        if findInputSource(candidate) != nil {
            return candidate
        }
    }
    if let fallback = TISCopyCurrentASCIICapableKeyboardInputSource()?.takeRetainedValue() {
        let id = inputSourceID(of: fallback)
        if !id.isEmpty { return id }
    }
    return "com.apple.keylayout.ABC"
}

func selectInputSource(_ id: String) -> Bool {
    guard let target = findInputSource(id) else { return false }
    return TISSelectInputSource(target) == noErr
}

// MARK: - Guard State (Main-thread / RunLoop confined)

final class RemoteIMEGuard {
    let asciiInputSourceID: String
    var remotePIDs = Set<pid_t>()
    var nonRemotePIDs = Set<pid_t>() // negative cache, cleared on periodic refresh
    var currentTIS = ""
    var savedTIS: String? = nil
    var ignoreNextTISNotificationUntil: CFAbsoluteTime = 0
    var lastRemoteEventTime: CFAbsoluteTime = 0

    // Burst buffer while switching from non-ASCII -> ASCII
    var switchingToASCII = false
    var switchStartTime: CFAbsoluteTime = 0
    var bufferedChunks: [[UniChar]] = []
    var flushTimer: Timer? = nil

    // Counters for status & diagnostics
    var bypassCount: UInt64 = 0
    var bufferedReplayCount: UInt64 = 0
    var autoSwitchCount: UInt64 = 0
    var autoRestoreCount: UInt64 = 0
    var tapReenableCount: UInt64 = 0

    var keyDownTap: CFMachPort? = nil
    var mouseListenTap: CFMachPort? = nil

    init(asciiInputSourceID: String) {
        self.asciiInputSourceID = asciiInputSourceID
    }

    func refreshRemotePIDs() {
        remotePIDs = scanRemotePIDs()
        nonRemotePIDs.removeAll(keepingCapacity: true)
    }

    func isRemotePID(_ pid: pid_t) -> Bool {
        if pid <= 0 || pid == myPID { return false }
        if remotePIDs.contains(pid) { return true }
        if nonRemotePIDs.contains(pid) { return false }
        if let path = processPath(for: pid), isRemotePath(path) {
            remotePIDs.insert(pid)
            logLine("discovered remote pid=\(pid) path=\(path)")
            return true
        }
        nonRemotePIDs.insert(pid)
        return false
    }

    func writeStatus() {
        let dir = (statusPath as NSString).deletingLastPathComponent
        if !dir.isEmpty {
            try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        }
        let kdEnabled = keyDownTap.map { CGEvent.tapIsEnabled(tap: $0) } ?? false
        let mlEnabled = mouseListenTap.map { CGEvent.tapIsEnabled(tap: $0) } ?? false
        let pidsStr = remotePIDs.sorted().map(String.init).joined(separator: ",")
        let text = """
        updated=\(isoFormatter.string(from: Date()))
        pid=\(myPID)
        parent_pid=\(parentPID)
        keydown_hid_tap_enabled=\(kdEnabled)
        mouse_listen_tap_enabled=\(mlEnabled)
        ascii_target_tis=\(asciiInputSourceID)
        current_tis=\(currentTIS)
        saved_tis=\(savedTIS ?? "none")
        remote_pids=\(pidsStr)
        bypass_count=\(bypassCount)
        buffered_replay_count=\(bufferedReplayCount)
        auto_switch_count=\(autoSwitchCount)
        auto_restore_count=\(autoRestoreCount)
        tap_reenable_count=\(tapReenableCount)
        """ + "\n"
        try? text.write(toFile: statusPath, atomically: true, encoding: .utf8)
    }

    func onTISChangedNotification() {
        let now = CFAbsoluteTimeGetCurrent()
        let latest = currentInputSourceID()
        if latest != currentTIS {
            let prev = currentTIS
            currentTIS = latest
            // If user manually switched IME outside our own switch window, respect user's choice
            if now > ignoreNextTISNotificationUntil && !switchingToASCII {
                if savedTIS != nil && latest != asciiInputSourceID {
                    logLine("user manually switched TIS \(prev) -> \(latest); clearing savedTIS")
                    savedTIS = nil
                }
            }
            writeStatus()
        }
    }

    func switchToASCIIIfNeeded() -> Bool {
        let actual = currentInputSourceID()
        currentTIS = actual
        if actual == asciiInputSourceID {
            return true
        }
        if savedTIS == nil && !actual.isEmpty {
            savedTIS = actual
        }
        ignoreNextTISNotificationUntil = CFAbsoluteTimeGetCurrent() + 0.5
        let ok = selectInputSource(asciiInputSourceID)
        if ok {
            autoSwitchCount += 1
            currentTIS = currentInputSourceID()
            logLine("auto-switched TIS \(savedTIS ?? "?") -> \(asciiInputSourceID) (now=\(currentTIS))")
            writeStatus()
        } else {
            logLine("WARN: failed to select \(asciiInputSourceID)")
        }
        return ok
    }

    func restoreSavedTISIfNeeded(reason: String) {
        guard let target = savedTIS else { return }
        // Don't restore right in the middle of an active remote burst
        let now = CFAbsoluteTimeGetCurrent()
        if switchingToASCII || (now - lastRemoteEventTime) < 0.25 {
            return
        }
        savedTIS = nil
        let actual = currentInputSourceID()
        if actual == target {
            currentTIS = actual
            writeStatus()
            return
        }
        ignoreNextTISNotificationUntil = now + 0.5
        let ok = selectInputSource(target)
        currentTIS = currentInputSourceID()
        if ok {
            autoRestoreCount += 1
        }
        logLine("auto-restored TIS \(actual) -> \(target) reason=\(reason) ok=\(ok) now=\(currentTIS)")
        writeStatus()
    }

    func scheduleFlush() {
        flushTimer?.invalidate()
        let elapsed = CFAbsoluteTimeGetCurrent() - switchStartTime
        let remaining = 0.12 - elapsed
        if remaining <= 0 {
            flushBufferedChunks()
            return
        }
        // Wait briefly for TSM/AppKit to finish switching to ASCII & flushing any preedit,
        // coalescing chars from the same burst while enforcing a strict 120ms hard cap.
        let delay = min(0.055, remaining)
        flushTimer = Timer.scheduledTimer(withTimeInterval: delay, repeats: false) { [weak self] _ in
            self?.flushBufferedChunks()
        }
    }

    func flushBufferedChunks() {
        flushTimer?.invalidate()
        flushTimer = nil

        let actual = currentInputSourceID()
        currentTIS = actual
        let elapsed = CFAbsoluteTimeGetCurrent() - switchStartTime
        if actual != asciiInputSourceID && elapsed < 0.20 {
            // TIS switch still settling; retry shortly
            flushTimer = Timer.scheduledTimer(withTimeInterval: 0.02, repeats: false) { [weak self] _ in
                self?.flushBufferedChunks()
            }
            return
        }

        let chunks = bufferedChunks
        bufferedChunks.removeAll(keepingCapacity: true)
        switchingToASCII = false

        guard !chunks.isEmpty else { return }
        for u16 in chunks {
            guard let ev = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: true) else { continue }
            ev.keyboardSetUnicodeString(stringLength: u16.count, unicodeString: u16)
            ev.setIntegerValueField(.eventSourceUserData, value: kDoubaoBypassUserData)
            ev.post(tap: .cghidEventTap)
            bufferedReplayCount += 1
        }
        logLine("replayed \(chunks.count) buffered remote chars under TIS=\(currentTIS)")
        writeStatus()
    }

    func handleKeyDown(type: CGEventType, event: CGEvent) -> Unmanaged<CGEvent>? {
        if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
            if let tap = keyDownTap {
                CGEvent.tapEnable(tap: tap, enable: true)
                tapReenableCount += 1
                logLine("re-enabled keyDown HID tap after \(type.rawValue)")
                writeStatus()
            }
            return Unmanaged.passUnretained(event)
        }
        guard type == .keyDown else {
            return Unmanaged.passUnretained(event)
        }

        let pid = pid_t(event.getIntegerValueField(.eventSourceUnixProcessID))
        if pid == myPID {
            return Unmanaged.passUnretained(event)
        }

        if pid == 0 {
            // Physical Mac keyboard press -> restore saved IME if we had auto-switched to ASCII
            if savedTIS != nil {
                restoreSavedTISIfNeeded(reason: "physical_keyDown")
            }
            return Unmanaged.passUnretained(event)
        }

        guard isRemotePID(pid) else {
            return Unmanaged.passUnretained(event)
        }

        let vk = event.getIntegerValueField(.keyboardEventKeycode)
        var ulen = 0
        var buf = [UniChar](repeating: 0, count: 32)
        event.keyboardGetUnicodeString(maxStringLength: 32, actualStringLength: &ulen, unicodeString: &buf)

        let now = CFAbsoluteTimeGetCurrent()
        let isNewBurst = (now - lastRemoteEventTime) > 0.15
        lastRemoteEventTime = now

        // Match remote desktop Unicode text injection (UURemoteServer / ToDesk: vk == 0 + Unicode payload,
        // excluding Shift/Cmd/Ctrl/Opt so shifted/shortcut keys like Shift+A or Cmd+A never lose modifiers
        // or trigger CJK->ASCII buffering). Note: macOS also populates ulen=1 ("a") for unshifted raw vk=0.
        let hasModifier = !event.flags.intersection([.maskCommand, .maskControl, .maskAlternate, .maskShift]).isEmpty
        if vk == 0 && ulen > 0 && !hasModifier {
            let slice = Array(buf.prefix(ulen))

            // On the start of a new burst, verify live TIS directly so we never trust a stale cache
            if !switchingToASCII && isNewBurst {
                onTISChangedNotification()
            }

            // Fast path: already in ASCII and not mid-switch -> stamp Doubao bypass marker & pass with 0ms delay
            if !switchingToASCII && currentTIS == asciiInputSourceID {
                event.setIntegerValueField(.eventSourceUserData, value: kDoubaoBypassUserData)
                bypassCount += 1
                return Unmanaged.passUnretained(event)
            }

            // First burst while Mac was on DoubaoIme (or other non-ASCII):
            // Switch to ASCII, buffer the burst during the ~60ms TIS settle window, then replay cleanly
            if !switchingToASCII {
                switchingToASCII = true
                switchStartTime = now
                _ = switchToASCIIIfNeeded()
            }
            bufferedChunks.append(slice)
            scheduleFlush()
            return nil
        }

        // Also rescue modified or empty-payload vk == 0 remote keys (e.g. Cmd+A / Ctrl+A / Shift+A)
        // from DoubaoIme's vk=0 drop while preserving exact modifier flags and current IME.
        if vk == 0 {
            event.setIntegerValueField(.eventSourceUserData, value: kDoubaoBypassUserData)
            bypassCount += 1
            return Unmanaged.passUnretained(event)
        }

        return Unmanaged.passUnretained(event)
    }

    func handleMouseListen(type: CGEventType, event: CGEvent) {
        if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
            if let tap = mouseListenTap {
                CGEvent.tapEnable(tap: tap, enable: true)
                tapReenableCount += 1
                logLine("re-enabled mouse listenOnly tap after \(type.rawValue)")
                writeStatus()
            }
            return
        }
        guard type == .leftMouseDown else { return }
        let pid = pid_t(event.getIntegerValueField(.eventSourceUnixProcessID))
        if pid == 0 && savedTIS != nil {
            // User physically clicked on Mac trackpad/mouse -> restore saved IME
            restoreSavedTISIfNeeded(reason: "physical_mouseDown")
        }
    }
}

// MARK: - Single-Instance Lock

var lockFD: Int32 = -1

func acquireSingleInstanceLock() -> Bool {
    let lockDir = NSTemporaryDirectory()
    let lockFile = (lockDir as NSString).appendingPathComponent("remote-ime-guard.\(getuid()).lock")
    lockFD = open(lockFile, O_CREAT | O_RDWR | O_NOFOLLOW, 0o600)
    guard lockFD >= 0 else { return false }
    var locked = false
    for _ in 0..<25 {
        if flock(lockFD, LOCK_EX | LOCK_NB) == 0 {
            locked = true
            break
        }
        usleep(20_000) // 20ms grace for previous instance exiting on hs.reload()
    }
    if !locked {
        close(lockFD)
        lockFD = -1
        return false
    }
    _ = ftruncate(lockFD, 0)
    let pidStr = "\(myPID)\n"
    _ = pidStr.withCString { write(lockFD, $0, strlen($0)) }
    return true
}

// MARK: - Main

parseArgs()
rotateLogIfNeeded()

// When --extra-pid is specified (self-test mode), skip global singleton lock so we can test alongside live guard
if extraTargetPIDs.isEmpty {
    if !acquireSingleInstanceLock() {
        logLine("another remote-ime-guard instance holds lock; exiting")
        exit(0)
    }
}

let asciiTarget = resolveASCIIInputSourceID()
let guardObj = RemoteIMEGuard(asciiInputSourceID: asciiTarget)
guardObj.currentTIS = currentInputSourceID()
guardObj.refreshRemotePIDs()

let guardPtr = Unmanaged.passUnretained(guardObj).toOpaque()

// Tap 1: HID headInsert active tap, keyDown-ONLY (bit 10, NO flagsChanged bit 12)
// Proven via OimeCommon.ShortcutEventTapPriorityMonitor disassembly + live test:
// DoubaoIme ignores active HID taps without flagsChanged -> 0 tap-fighting!
let keyDownMask = CGEventMask(1 << CGEventType.keyDown.rawValue)
guard let kdTap = CGEvent.tapCreate(
    tap: .cghidEventTap,
    place: .headInsertEventTap,
    options: .defaultTap,
    eventsOfInterest: keyDownMask,
    callback: { _, type, event, ui in
        guard let ui = ui else { return Unmanaged.passUnretained(event) }
        let g = Unmanaged<RemoteIMEGuard>.fromOpaque(ui).takeUnretainedValue()
        return g.handleKeyDown(type: type, event: event)
    },
    userInfo: guardPtr
) else {
    logLine("FATAL: CGEvent.tapCreate(cghidEventTap, keyDown) failed — missing Accessibility permission?")
    guardObj.writeStatus()
    exit(1)
}
guardObj.keyDownTap = kdTap
let kdSrc = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, kdTap, 0)
CFRunLoopAddSource(CFRunLoopGetMain(), kdSrc, .commonModes)
CGEvent.tapEnable(tap: kdTap, enable: true)

// Tap 2: Passive listenOnly tap on leftMouseDown (restores saved IME when user returns to physical Mac)
let mouseMask = CGEventMask(1 << CGEventType.leftMouseDown.rawValue)
if let mlTap = CGEvent.tapCreate(
    tap: .cghidEventTap,
    place: .tailAppendEventTap,
    options: .listenOnly,
    eventsOfInterest: mouseMask,
    callback: { _, type, event, ui in
        if let ui = ui {
            let g = Unmanaged<RemoteIMEGuard>.fromOpaque(ui).takeUnretainedValue()
            g.handleMouseListen(type: type, event: event)
        }
        return Unmanaged.passUnretained(event)
    },
    userInfo: guardPtr
) {
    guardObj.mouseListenTap = mlTap
    let mlSrc = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, mlTap, 0)
    CFRunLoopAddSource(CFRunLoopGetMain(), mlSrc, .commonModes)
    CGEvent.tapEnable(tap: mlTap, enable: true)
}

// Subscribe to macOS TIS input source changes
CFNotificationCenterAddObserver(
    CFNotificationCenterGetDistributedCenter(),
    guardPtr,
    { _, observer, _, _, _ in
        guard let observer = observer else { return }
        let g = Unmanaged<RemoteIMEGuard>.fromOpaque(observer).takeUnretainedValue()
        DispatchQueue.main.async {
            g.onTISChangedNotification()
        }
    },
    kTISNotifySelectedKeyboardInputSourceChanged,
    nil,
    .deliverImmediately
)

// Periodic PID refresh + parent liveness watchdog (exits cleanly if Hammerspoon dies)
let watchdogTimer = Timer.scheduledTimer(withTimeInterval: 2.0, repeats: true) { _ in
    if parentPID > 1 && kill(parentPID, 0) != 0 {
        logLine("parent pid=\(parentPID) exited; shutting down cleanly")
        CFRunLoopStop(CFRunLoopGetMain())
        return
    }
    guardObj.refreshRemotePIDs()
    guardObj.onTISChangedNotification()
    if let tap = guardObj.keyDownTap, !CGEvent.tapIsEnabled(tap: tap) {
        CGEvent.tapEnable(tap: tap, enable: true)
        guardObj.tapReenableCount += 1
        logLine("watchdog re-enabled keyDown HID tap")
    }
    if let tap = guardObj.mouseListenTap, !CGEvent.tapIsEnabled(tap: tap) {
        CGEvent.tapEnable(tap: tap, enable: true)
        guardObj.tapReenableCount += 1
        logLine("watchdog re-enabled mouse listenOnly tap")
    }
    guardObj.writeStatus()
}
RunLoop.main.add(watchdogTimer, forMode: .common)

// Clean SIGTERM / SIGINT handling
signal(SIGTERM, SIG_IGN)
signal(SIGINT, SIG_IGN)
let termSrc = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
termSrc.setEventHandler {
    logLine("received SIGTERM; shutting down")
    CFRunLoopStop(CFRunLoopGetMain())
}
termSrc.resume()
let intSrc = DispatchSource.makeSignalSource(signal: SIGINT, queue: .main)
intSrc.setEventHandler {
    logLine("received SIGINT; shutting down")
    CFRunLoopStop(CFRunLoopGetMain())
}
intSrc.resume()

logLine("started remote-ime-guard parent=\(parentPID) ascii=\(asciiTarget) tis=\(guardObj.currentTIS) remotePIDs=\(guardObj.remotePIDs.sorted())")
guardObj.writeStatus()

CFRunLoopRun()

// Shutdown cleanup
if let tap = guardObj.keyDownTap { CGEvent.tapEnable(tap: tap, enable: false) }
if let tap = guardObj.mouseListenTap { CGEvent.tapEnable(tap: tap, enable: false) }
if lockFD >= 0 { close(lockFD) }
logLine("stopped cleanly")
