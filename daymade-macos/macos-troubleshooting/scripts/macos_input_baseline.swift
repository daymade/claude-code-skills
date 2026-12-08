#!/usr/bin/env swift
// Read-only macOS input-pipeline baseline probe for macos-troubleshooting.
// Prints current TIS keyboard input source, SecureEventInput state, HID modifier flags,
// stuck virtual keys (CGEventSourceKeyState on combined/hid), and active keyboard-related
// CGEventTaps without mutating system or app state.

import AppKit
import Carbon
import CoreGraphics
import Foundation

func currentInputSourceInfo() -> [String: Any] {
    var info: [String: Any] = [:]
    if let src = TISCopyCurrentKeyboardInputSource()?.takeRetainedValue() {
        if let idPtr = TISGetInputSourceProperty(src, kTISPropertyInputSourceID) {
            info["id"] = Unmanaged<CFString>.fromOpaque(idPtr).takeUnretainedValue() as String
        }
        if let namePtr = TISGetInputSourceProperty(src, kTISPropertyLocalizedName) {
            info["localized_name"] = Unmanaged<CFString>.fromOpaque(namePtr).takeUnretainedValue() as String
        }
        if let typePtr = TISGetInputSourceProperty(src, kTISPropertyInputSourceType) {
            info["type"] = Unmanaged<CFString>.fromOpaque(typePtr).takeUnretainedValue() as String
        }
    }
    return info
}

func activeKeyboardTaps() -> [[String: Any]] {
    var count: UInt32 = 0
    guard CGGetEventTapList(0, nil, &count) == .success, count > 0 else {
        return []
    }
    var taps = Array(repeating: CGEventTapInformation(), count: Int(count))
    guard CGGetEventTapList(count, &taps, &count) == .success else {
        return []
    }
    let keyMask: CGEventMask =
        (1 << CGEventType.keyDown.rawValue)
        | (1 << CGEventType.keyUp.rawValue)
        | (1 << CGEventType.flagsChanged.rawValue)

    var result: [[String: Any]] = []
    for tap in taps.prefix(Int(count)) {
        if (tap.eventsOfInterest & keyMask) == 0 {
            continue
        }
        let pid = tap.tappingProcess
        let app = NSRunningApplication(processIdentifier: pid)
        let procName = app?.localizedName ?? app?.bundleIdentifier ?? "pid:\(pid)"
        let tapPoint: String
        switch tap.tapPoint {
        case .cghidEventTap: tapPoint = "HID"
        case .cgSessionEventTap: tapPoint = "Session"
        case .cgAnnotatedSessionEventTap: tapPoint = "AnnotatedSession"
        @unknown default: tapPoint = "raw(\(tap.tapPoint.rawValue))"
        }
        result.append([
            "tap_id": tap.eventTapID,
            "tapping_pid": pid,
            "process": procName,
            "tap_point": tapPoint,
            "options": tap.options == .defaultTap ? "active" : "listenOnly",
            "enabled": tap.enabled,
            "events_mask": String(format: "0x%llx", tap.eventsOfInterest),
        ])
    }
    return result
}

func stuckVirtualKeys(_ stateID: CGEventSourceStateID) -> [Int] {
    // Only query combinedSessionState / hidSystemState; privateState hangs on macOS.
    var pressed: [Int] = []
    for kc in 0..<128 {
        if CGEventSource.keyState(stateID, key: CGKeyCode(kc)) {
            pressed.append(kc)
        }
    }
    return pressed
}

let hidFlags = CGEventSource.flagsState(.hidSystemState)
let payload: [String: Any] = [
    "input_source": currentInputSourceInfo(),
    "secure_event_input_enabled": IsSecureEventInputEnabled(),
    "hid_modifier_flags_hex": String(format: "0x%llx", hidFlags.rawValue),
    "stuck_keys_combined": stuckVirtualKeys(.combinedSessionState),
    "stuck_keys_hid": stuckVirtualKeys(.hidSystemState),
    "frontmost_app": NSWorkspace.shared.frontmostApplication?.bundleIdentifier ?? "none",
    "keyboard_event_taps": activeKeyboardTaps(),
]

let data = try JSONSerialization.data(withJSONObject: payload, options: [.prettyPrinted, .sortedKeys])
if let text = String(data: data, encoding: .utf8) {
    print(text)
}
