import AppKit
import Carbon
import CoreGraphics
import Darwin
import Foundation

// Headless, zero-leak end-to-end verification probe for remote-ime-guard.
// Spawns an isolated --extra-pid instance of the compiled guard binary and attaches
// a Session-Tail consumer sink that drops ONLY events emitted by this probe or the
// test guard instance — so zero synthetic events ever reach any user app or Ghostty tab.

var binaryPath = FileManager.default.homeDirectoryForCurrentUser
    .appendingPathComponent(".hammerspoon/remote-ime-guard/remote-ime-guard").path
var preferredCJKSource: String? = nil
var outputPath: String? = nil

let args = CommandLine.arguments
var argIdx = 1
while argIdx < args.count {
    switch args[argIdx] {
    case "--binary":
        if argIdx + 1 < args.count { binaryPath = args[argIdx + 1]; argIdx += 1 }
    case "--cjk-source":
        if argIdx + 1 < args.count { preferredCJKSource = args[argIdx + 1]; argIdx += 1 }
    case "--output":
        if argIdx + 1 < args.count { outputPath = args[argIdx + 1]; argIdx += 1 }
    default:
        break
    }
    argIdx += 1
}

let kDoubaoBypassUserData: Int64 = 0x4853545854535643

func inputSourceID(of src: TISInputSource) -> String {
    guard let ptr = TISGetInputSourceProperty(src, kTISPropertyInputSourceID) else { return "" }
    return Unmanaged<CFString>.fromOpaque(ptr).takeUnretainedValue() as String
}

func currentTIS() -> String {
    guard let src = TISCopyCurrentKeyboardInputSource()?.takeRetainedValue() else { return "" }
    return inputSourceID(of: src)
}

func findTIS(_ id: String) -> TISInputSource? {
    let filter = [kTISPropertyInputSourceID: id] as CFDictionary
    guard let list = TISCreateInputSourceList(filter, false)?.takeRetainedValue() as? [TISInputSource] else {
        return nil
    }
    return list.first
}

func selectTIS(_ id: String) -> Bool {
    guard let target = findTIS(id) else { return false }
    return TISSelectInputSource(target) == noErr
}

func resolveASCIISource() -> String {
    for c in ["com.apple.keylayout.ABC", "com.apple.keylayout.US"] {
        if findTIS(c) != nil { return c }
    }
    if let fallback = TISCopyCurrentASCIICapableKeyboardInputSource()?.takeRetainedValue() {
        let id = inputSourceID(of: fallback)
        if !id.isEmpty { return id }
    }
    return "com.apple.keylayout.ABC"
}

func resolveNonASCIISource(asciiID: String) -> String? {
    if let p = preferredCJKSource, findTIS(p) != nil { return p }
    let preferred = [
        "com.bytedance.inputmethod.doubaoime.pinyin",
        "com.apple.inputmethod.SCIM.ITABC",
        "com.apple.inputmethod.SCIM.Shuangpin",
    ]
    for c in preferred {
        if findTIS(c) != nil { return c }
    }
    guard let all = TISCreateInputSourceList(nil, false)?.takeRetainedValue() as? [TISInputSource] else {
        return nil
    }
    for src in all {
        let id = inputSourceID(of: src)
        if !id.isEmpty && id != asciiID && (id.contains("inputmethod") || id.contains("pinyin")) {
            return id
        }
    }
    return nil
}

struct TapSummary {
    let pid: pid_t
    let point: UInt32
    let opt: UInt32
    let mask: UInt64
    let enabled: Bool
}

func dumpTaps() -> [TapSummary] {
    var count: UInt32 = 0
    CGGetEventTapList(0, nil, &count)
    var list = [CGEventTapInformation](repeating: CGEventTapInformation(), count: Int(count))
    CGGetEventTapList(count, &list, &count)
    return list.prefix(Int(count)).map {
        TapSummary(pid: $0.tappingProcess, point: $0.tapPoint.rawValue, opt: $0.options.rawValue,
                   mask: $0.eventsOfInterest, enabled: $0.enabled)
    }
}

func doubaoTapStats(_ taps: [TapSummary]) -> (running: Bool, total: Int, hidA: Int, sessA: Int) {
    let doubaoPIDs = Set(NSWorkspace.shared.runningApplications
        .filter { $0.bundleIdentifier?.lowercased().contains("doubao") == true }
        .map { $0.processIdentifier })
    var total = 0, hidA = 0, sessA = 0
    for t in taps where doubaoPIDs.contains(t.pid) {
        total += 1
        if t.enabled && t.opt == 0 {
            if t.point == 0 { hidA += 1 }
            if t.point == 1 { sessA += 1 }
        }
    }
    return (!doubaoPIDs.isEmpty, total, hidA, sessA)
}

func scanStuckKeys() -> (combined: [Int], hid: [Int]) {
    // Only query combinedSessionState and hidSystemState; privateState hangs on macOS.
    var combined: [Int] = []
    var hid: [Int] = []
    for kc in 0..<128 {
        let key = CGKeyCode(kc)
        if CGEventSource.keyState(.combinedSessionState, key: key) { combined.append(kc) }
        if CGEventSource.keyState(.hidSystemState, key: key) { hid.append(kc) }
    }
    return (combined, hid)
}

func releaseSyntheticKeysIfStuck(_ keyCodes: [CGKeyCode], baseline: (combined: [Int], hid: [Int])) {
    var posted = false
    for kc in keyCodes {
        let code = Int(kc)
        if baseline.combined.contains(code) || baseline.hid.contains(code) { continue }
        let stuckNow = CGEventSource.keyState(.combinedSessionState, key: kc)
            || CGEventSource.keyState(.hidSystemState, key: kc)
        if stuckNow, let upEv = CGEvent(keyboardEventSource: nil, virtualKey: kc, keyDown: false) {
            upEv.post(tap: .cghidEventTap)
            posted = true
        }
    }
    if posted {
        Thread.sleep(forTimeInterval: 0.08)
    }
}

func emitJSONAndExit(_ obj: [String: Any], code: Int32) -> Never {
    if let data = try? JSONSerialization.data(withJSONObject: obj, options: [.prettyPrinted, .sortedKeys]),
       let str = String(data: data, encoding: .utf8) {
        if let outPath = outputPath {
            let tmp = outPath + ".tmp.\(getpid())"
            try? str.write(toFile: tmp, atomically: true, encoding: .utf8)
            _ = rename(tmp, outPath)
        }
        print(str)
    }
    exit(code)
}

guard FileManager.default.isExecutableFile(atPath: binaryPath) else {
    emitJSONAndExit(["status": "error", "reason": "guard binary not executable: \(binaryPath)"], code: 2)
}

let origTIS = currentTIS()
let asciiID = resolveASCIISource()
let cjkID = resolveNonASCIISource(asciiID: asciiID)
let myPID = getpid()

let tapsBefore = dumpTaps()
let doubaoBefore = doubaoTapStats(tapsBefore)
let keysBefore = scanStuckKeys()

let testStatus = NSTemporaryDirectory() + "remote-ime-guard-selftest-\(myPID).status"
let testLog = NSTemporaryDirectory() + "remote-ime-guard-selftest-\(myPID).log"
try? FileManager.default.removeItem(atPath: testStatus)
try? FileManager.default.removeItem(atPath: testLog)

let proc = Process()
proc.executableURL = URL(fileURLWithPath: binaryPath)
proc.arguments = [
    "--parent-pid", "\(myPID)",
    "--extra-pid", "\(myPID)",
    "--status-file", testStatus,
    "--log-file", testLog,
]

do {
    try proc.run()
} catch {
    emitJSONAndExit(["status": "error", "reason": "failed to launch guard: \(error)"], code: 2)
}

let testGuardPID = proc.processIdentifier

final class Sink {
    let myPID: pid_t
    let guardPID: pid_t
    var chars = ""
    var stampedCount = 0
    var totalCount = 0
    var fromMyPIDCount = 0
    var fromGuardPIDCount = 0
    var cmdAWithMaskStamped = 0
    var shiftAWithMaskStamped = 0
    init(myPID: pid_t, guardPID: pid_t) {
        self.myPID = myPID
        self.guardPID = guardPID
    }
    func reset() {
        chars = ""
        stampedCount = 0
        totalCount = 0
        fromMyPIDCount = 0
        fromGuardPIDCount = 0
        cmdAWithMaskStamped = 0
        shiftAWithMaskStamped = 0
    }
}

let sink = Sink(myPID: myPID, guardPID: testGuardPID)
let sinkPtr = Unmanaged.passUnretained(sink).toOpaque()
guard let sinkTap = CGEvent.tapCreate(
    tap: .cgSessionEventTap,
    place: .tailAppendEventTap,
    options: .defaultTap,
    eventsOfInterest: CGEventMask(1 << CGEventType.keyDown.rawValue),
    callback: { _, type, event, ui in
        guard type == .keyDown, let ui = ui else { return Unmanaged.passUnretained(event) }
        let s = Unmanaged<Sink>.fromOpaque(ui).takeUnretainedValue()
        let pid = pid_t(event.getIntegerValueField(.eventSourceUnixProcessID))
        if pid == s.myPID || pid == s.guardPID {
            s.totalCount += 1
            if pid == s.myPID { s.fromMyPIDCount += 1 }
            if pid == s.guardPID { s.fromGuardPIDCount += 1 }
            let ud = event.getIntegerValueField(.eventSourceUserData)
            let isStamped = (ud == kDoubaoBypassUserData)
            if isStamped { s.stampedCount += 1 }
            let vk = event.getIntegerValueField(.keyboardEventKeycode)
            var ulen = 0
            var buf = [UniChar](repeating: 0, count: 32)
            event.keyboardGetUnicodeString(maxStringLength: 32, actualStringLength: &ulen, unicodeString: &buf)
            if vk == 0 && event.flags.contains(.maskCommand) && isStamped {
                s.cmdAWithMaskStamped += 1
            } else if vk == 0 && event.flags.contains(.maskShift) && isStamped {
                s.shiftAWithMaskStamped += 1
            } else if ulen > 0 {
                s.chars += String(utf16CodeUnits: buf, count: ulen)
            }
            return nil // consume synthetic probe event safely before any app sees it
        }
        return Unmanaged.passUnretained(event)
    },
    userInfo: sinkPtr
) else {
    proc.terminate()
    proc.waitUntilExit()
    _ = selectTIS(origTIS)
    try? FileManager.default.removeItem(atPath: testStatus)
    try? FileManager.default.removeItem(atPath: testLog)
    emitJSONAndExit([
        "status": "error",
        "reason": "CGEvent.tapCreate failed — missing Accessibility permission for self-test runner",
    ], code: 2)
}

let sinkSrc = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, sinkTap, 0)
CFRunLoopAddSource(CFRunLoopGetMain(), sinkSrc, .commonModes)
CGEvent.tapEnable(tap: sinkTap, enable: true)

func cleanup() {
    if proc.isRunning {
        proc.terminate()
        proc.waitUntilExit()
    }
    CGEvent.tapEnable(tap: sinkTap, enable: false)
    CFRunLoopRemoveSource(CFRunLoopGetMain(), sinkSrc, .commonModes)
    releaseSyntheticKeysIfStuck([0], baseline: keysBefore)
    _ = selectTIS(origTIS)
    try? FileManager.default.removeItem(atPath: testStatus)
    try? FileManager.default.removeItem(atPath: testLog)
}

signal(SIGTERM, SIG_IGN)
signal(SIGINT, SIG_IGN)
let termSrc = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
termSrc.setEventHandler { cleanup(); exit(143) }
termSrc.resume()
let intSrc = DispatchSource.makeSignalSource(signal: SIGINT, queue: .main)
intSrc.setEventHandler { cleanup(); exit(130) }
intSrc.resume()

func pump(_ sec: Double) { RunLoop.main.run(until: Date().addingTimeInterval(sec)) }
func postUULike(_ text: String) {
    for ch in text {
        let u16 = Array(String(ch).utf16)
        guard let ev = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: true) else { continue }
        ev.keyboardSetUnicodeString(stringLength: u16.count, unicodeString: u16)
        ev.post(tap: .cghidEventTap)
    }
}

// Wait up to 2.0s for isolated guard child to start and write its status file
var guardReady = false
for _ in 0..<20 {
    if proc.isRunning && FileManager.default.fileExists(atPath: testStatus) {
        guardReady = true
        break
    }
    pump(0.1)
}
guard guardReady else {
    cleanup()
    emitJSONAndExit(["status": "error", "reason": "isolated guard child failed to initialize or write status"], code: 2)
}

// Case A: First burst starting from non-ASCII CJK IME -> must auto-switch to ASCII & replay from guardPID
var caseAStatus = "fail"
var caseAPass = false
var caseAInfo: [String: Any] = [:]
let sampleA = "远程输入法自动切换测试：你好，世界！"
if let cjk = cjkID, selectTIS(cjk) {
    pump(0.25)
    let tisBeforeA = currentTIS()
    if tisBeforeA != asciiID {
        sink.reset()
        postUULike(sampleA)
        pump(0.35)
        let tisAfterA = currentTIS()
        caseAPass = (sink.chars == sampleA)
            && (sink.stampedCount == sampleA.count)
            && (sink.fromGuardPIDCount == sampleA.count)
            && (tisAfterA == asciiID)
        caseAStatus = caseAPass ? "pass" : "fail"
        caseAInfo = [
            "status": caseAStatus,
            "pass": caseAPass,
            "tis_before": tisBeforeA,
            "tis_after": tisAfterA,
            "expected_chars": sampleA.count,
            "actual_chars": sink.chars.count,
            "exact_match": sink.chars == sampleA,
            "stamped": sink.stampedCount,
            "replayed_by_guard": sink.fromGuardPIDCount,
        ]
    } else {
        caseAStatus = "fail"
        caseAInfo = ["status": "fail", "pass": false, "reason": "selectTIS(\(cjk)) did not leave ASCII"]
    }
} else {
    caseAStatus = "skipped_no_cjk_ime"
    caseAPass = true
    caseAInfo = ["status": caseAStatus, "pass": false, "reason": "no enabled CJK input source found on this Mac"]
}

// Case B: Second burst while already in ASCII -> must take zero-buffer fast path (fromMyPID, 0 replayed by guard)
_ = selectTIS(asciiID)
pump(0.2)
let sampleB = "第二句测试：直接零延迟上屏！🚀"
sink.reset()
postUULike(sampleB)
pump(0.25)
let caseBPass = (sink.chars == sampleB)
    && (sink.stampedCount == sampleB.count)
    && (sink.fromMyPIDCount == sampleB.count)
    && (sink.fromGuardPIDCount == 0)
    && (currentTIS() == asciiID)
let caseBInfo: [String: Any] = [
    "status": caseBPass ? "pass" : "fail",
    "pass": caseBPass,
    "tis": currentTIS(),
    "expected_chars": sampleB.count,
    "actual_chars": sink.chars.count,
    "exact_match": sink.chars == sampleB,
    "stamped": sink.stampedCount,
    "direct_fast_path": sink.fromMyPIDCount,
    "buffered_replays": sink.fromGuardPIDCount,
]

// Case C: Cmd+A and Shift+A (vk=0 with modifiers) from CJK IME -> keep modifiers, get stamped, zero buffer, NO IME switch
var caseCStatus = "fail"
var caseCPass = false
var caseCInfo: [String: Any] = [:]
if let cjk = cjkID, selectTIS(cjk) {
    pump(0.2)
    let tisBeforeC = currentTIS()
    if tisBeforeC != asciiID {
        sink.reset()
        if let cmdA = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: true) {
            cmdA.flags = .maskCommand
            cmdA.post(tap: .cghidEventTap)
        }
        if let shiftA = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: true) {
            shiftA.flags = .maskShift
            shiftA.post(tap: .cghidEventTap)
        }
        pump(0.25)
        let tisAfterC = currentTIS()
        caseCPass = (sink.totalCount == 2)
            && (sink.cmdAWithMaskStamped == 1)
            && (sink.shiftAWithMaskStamped == 1)
            && (sink.fromMyPIDCount == 2)
            && (sink.fromGuardPIDCount == 0)
            && (tisAfterC == tisBeforeC)
        caseCStatus = caseCPass ? "pass" : "fail"
        caseCInfo = [
            "status": caseCStatus,
            "pass": caseCPass,
            "tis_before": tisBeforeC,
            "tis_after": tisAfterC,
            "total_events": sink.totalCount,
            "cmd_a_masked_and_stamped": sink.cmdAWithMaskStamped,
            "shift_a_masked_and_stamped": sink.shiftAWithMaskStamped,
            "direct_fast_path": sink.fromMyPIDCount,
            "buffered_replays": sink.fromGuardPIDCount,
        ]
    } else {
        caseCStatus = "fail"
        caseCInfo = ["status": "fail", "pass": false, "reason": "selectTIS(\(cjk)) did not leave ASCII"]
    }
} else {
    caseCStatus = "skipped_no_cjk_ime"
    caseCPass = true
    caseCInfo = ["status": caseCStatus, "pass": false, "reason": "no enabled CJK input source found on this Mac"]
}

// Case D: Verify DoubaoIme PriorityMonitor does NOT grow taps under the SAME input source (origTIS)
_ = selectTIS(origTIS)
pump(0.6)
let doubaoSteady1 = doubaoTapStats(dumpTaps())
pump(1.5)
let doubaoAfter = doubaoTapStats(dumpTaps())
let caseDInfo: [String: Any]
let caseDPass: Bool
if !doubaoBefore.running && !doubaoAfter.running {
    caseDPass = true
    caseDInfo = [
        "status": "skipped_doubao_not_running",
        "pass": false,
        "doubao_running": false,
    ]
} else {
    let deltaTotal = doubaoAfter.total - doubaoBefore.total
    let deltaHidA = doubaoAfter.hidA - doubaoBefore.hidA
    let steadyGrowth = doubaoAfter.total - doubaoSteady1.total
    caseDPass = (deltaTotal <= 0) && (deltaHidA <= 0) && (steadyGrowth <= 0)
    caseDInfo = [
        "status": caseDPass ? "pass" : "fail",
        "pass": caseDPass,
        "doubao_running": true,
        "compared_under_tis": origTIS,
        "doubao_before": ["total": doubaoBefore.total, "hid_active": doubaoBefore.hidA, "sess_active": doubaoBefore.sessA],
        "doubao_steady_1": ["total": doubaoSteady1.total, "hid_active": doubaoSteady1.hidA, "sess_active": doubaoSteady1.sessA],
        "doubao_after": ["total": doubaoAfter.total, "hid_active": doubaoAfter.hidA, "sess_active": doubaoAfter.sessA],
        "delta_total": deltaTotal,
        "delta_hid_active": deltaHidA,
        "steady_growth": steadyGrowth,
    ]
}

let statusDump = (try? String(contentsOfFile: testStatus, encoding: .utf8)) ?? ""
cleanup()

// Case E: Verify synthetic probe keycodes ([0]) left ZERO newly stuck keys in CGEventSourceKeyState
// (ignore unrelated physical keys the user may be holding while self-test runs)
let testedKeyCodes = [0]
let keysAfter = scanStuckKeys()
let newCombined = testedKeyCodes.filter { keysAfter.combined.contains($0) && !keysBefore.combined.contains($0) }
let newHid = testedKeyCodes.filter { keysAfter.hid.contains($0) && !keysBefore.hid.contains($0) }
let caseEPass = newCombined.isEmpty && newHid.isEmpty
let caseEInfo: [String: Any] = [
    "status": caseEPass ? "pass" : "fail",
    "pass": caseEPass,
    "tested_keycodes": testedKeyCodes,
    "combined_before": keysBefore.combined,
    "hid_before": keysBefore.hid,
    "combined_after": keysAfter.combined,
    "hid_after": keysAfter.hid,
    "new_stuck_combined": newCombined,
    "new_stuck_hid": newHid,
]

let allPass = caseAPass && caseBPass && caseCPass && caseDPass && caseEPass
let report: [String: Any] = [
    "status": allPass ? "pass" : "fail",
    "binary": binaryPath,
    "ascii_source": asciiID,
    "cjk_source_tested": cjkID ?? "none",
    "restored_tis": currentTIS(),
    "cases": [
        "case_a_first_burst_auto_switch": caseAInfo,
        "case_b_second_burst_fast_path": caseBInfo,
        "case_c_modified_vk0_preserved": caseCInfo,
        "case_d_zero_doubao_tap_fighting": caseDInfo,
        "case_e_no_new_stuck_keys": caseEInfo,
    ],
    "test_guard_status": statusDump.trimmingCharacters(in: .whitespacesAndNewlines),
]
emitJSONAndExit(report, code: allPass ? 0 : 1)
