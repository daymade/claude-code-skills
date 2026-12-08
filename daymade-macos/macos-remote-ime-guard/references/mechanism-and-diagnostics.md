# Mechanism & Diagnostics Reference

Observed L4 findings on Apple Silicon macOS 15+ (`arm64`) with `UURemote` 4.49.1,
`ToDesk` 5.3.4.0, `DoubaoIme` 1.1.2+, `Ghostty` 1.4.0, and `Hammerspoon`.

## Root Cause Chain (Two Independent Failure Layers)

### Remote injection format (`UURemoteServer` & `ToDesk`)

Disassembly of `/Applications/UURemote.app/Contents/Helpers/UURemoteServer`
(`InputController.swift:postTextEvent(_:)`):
- For strings `<= 1023` characters, splits text **character-by-character** and posts
  `CGEventCreateKeyboardEvent(nil, 0, true)` (`virtualKey = 0` = `kVK_ANSI_A`, `keyDown`
  only, no `keyUp`, no inter-character delay) + `CGEventKeyboardSetUnicodeString` to
  `kCGHIDEventTap`.
- Neither `UURemoteServer` nor `ToDesk` calls `TISSelectInputSource` to switch the host Mac
  input source before injecting Unicode text.
- WindowServer stamps `CGEventField.eventSourceUnixProcessID` (field `41`) with the
  injecting process's exact PID (hardware keyboard/trackpad events have `pid == 0`).

### Layer 1: `DoubaoIme 1.1.2` `ASRShortcutMonitor` intermittent `vk=0` drop

- When `DoubaoIme` has global voice shortcuts enabled (`isGloableASRShortcutEnable = True`,
  e.g. `RightOption` / long-press `Fn`), `ASRShortcutMonitor` maintains active `CGEventTap`s
  at both `kCGHIDEventTap` and `kCGSessionEventTap` (`blockTap`, `handleBlockEventWithDiagnostics`).
- When `DoubaoIme` enters its `blockTap`-active state (`sessActive == 1`), **only `vk == 0`**
  is dropped system-wide at HID and Session (`vk == 1..63` pass 100%)—killing 100% of UU
  Remote text injections *before* they reach WindowServer, `ABC`, or Ghostty.
- Both HID tap and Session `blockTap` explicitly pass events whose
  `CGEventField.eventSourceUserData` (field `42`) equals `0x4853545854535643` (`"HSTXTSVC"`)
  or `0x004442494d415356` (`"DBIMASV"`).

### Layer 2: CJK IME `markedText` preedit swallow in terminals (Ghostty, etc.)

- Even when `vk == 0` events pass `CGEventTap` (or when `DoubaoIme` is not in `blockTap`
  state), if macOS sits on `DoubaoIme` and the active Ghostty tab holds any uncommitted
  `markedText` preedit, `DoubaoImeInputController` silently swallows subsequent
  `CGEventKeyboardSetUnicodeString` events (`0/4` committed in controlled live tests).
- Under `com.apple.keylayout.ABC` (or `com.apple.keylayout.US`), `CGEventKeyboardSetUnicodeString`
  bypasses CJK preedit completely and delivers Chinese, English, punctuation, and emoji
  surrogate pairs cleanly (`33/33`, `15/15`).

## Architectural Constraints (Why Specific Design Choices Are Load-Bearing)

1. **Why Hammerspoon `hs.eventtap` alone cannot fix Layer 1**:
   - Disassembly of `/Applications/Hammerspoon.app/Contents/Frameworks/hs/libeventtap.dylib`
     (`eventtap_start`) confirms `hs.eventtap.new` hardcodes `kCGSessionEventTap` (`1`),
     which executes *after* `DoubaoIme`'s `kCGHIDEventTap` (`0`).
   - Running a compiled Swift binary via `hs.task` inherits Hammerspoon's Accessibility TCC
     grant while letting the binary attach at `kCGHIDEventTap` (`0`, `headInsert`).
2. **Why the HID active tap MUST subscribe ONLY to `keyDown` (no `flagsChanged`)**:
   - Disassembly of `OimeCommon.framework` (`ShortcutEventTapPriorityMonitor`, around
     `0x51b90..0x51ba8`) proves DoubaoIme treats another tap as a competitor—and recreates
     idle runtime/recording taps ahead of it—only when **all** of these hold:
     - `tappingProcess != DoubaoIme.pid`
     - `enabled == true`
     - `tapPoint == kCGHIDEventTap (0)`
     - `options == kCGEventTapOptionDefault (0)`
     - `(eventsOfInterest & (1 << CGEventType.flagsChanged.rawValue)) != 0`
   - Subscribing only to `keyDown` (`1 << 10 = 0x400`) on the active HID tap and using
     `options: .listenOnly` on the mouse tap keeps `DoubaoIme` tap delta at `0`.
3. **Why physical IME restore MUST NOT trigger on `flagsChanged`**:
   - `DoubaoIme` aborts active `Fn` voice dictation on input-source switches
     (`[ASRShortcut][Fn] inputSource changed, stopASRImmediately`).
   - Restoring the saved IME only on physical `keyDown` or `leftMouseDown` (`pid == 0`)
     avoids interrupting Mac-side `Fn` / `RightOption` dictation.
4. **Why `Shift/Cmd/Ctrl/Opt` modifiers MUST bypass burst buffering**:
   - macOS populates `keyboardGetUnicodeString` = `"a"` (`ulen == 1`) even for raw
     `CGEvent(virtualKey: 0, keyDown: true)` with `.maskCommand` (`Cmd+A`) or `.maskShift`
     (`Shift+A`).
   - Checking `event.flags.intersection([.maskCommand, .maskControl, .maskAlternate, .maskShift]).isEmpty`
     before entering the Unicode text-injection branch ensures `Cmd+A` / `Ctrl+A` / `Opt+A` /
     `Shift+A` gets the Layer 1 bypass stamp without stripping modifiers or switching IME.
5. **`libproc` `proc_listallpids` return value pitfall**:
   - `proc_listallpids` returns the **count of `pid_t` entries** (not bytes), while its
     second argument takes buffer size in **bytes**. Dividing the return value by
     `MemoryLayout<pid_t>.size` truncates the PID list and misses older daemons like
     `UURemoteServer`.

## Future Regression Re-Verification Recipe

If a future `DoubaoIme`, `UURemote`, or `ToDesk` update breaks remote typing despite the
guard running:

1. Check live guard counters and tap health:
   ```bash
   python3 "<skill-dir>/scripts/manage_guard.py" status
   ```
   Confirm `keydown_hid_tap_enabled=true`, `remote_pids` includes the active remote server
   PID, and `bypass_count` / `buffered_replay_count` increment when dictating from phone.
2. Run the headless E2E check:
   ```bash
   python3 "<skill-dir>/scripts/manage_guard.py" self-test
   ```
3. If `self-test` drops `vk=0` while `DoubaoIme` is running, inspect whether `DoubaoIme`
   changed its `eventSourceUserData` pass-through constant or `ShortcutEventTapPriorityMonitor`
   predicate:
   ```bash
   lldb -b -o 'target create -a '"$(uname -m)"' "/Library/Input Methods/DoubaoIme.app/Contents/MacOS/DoubaoIme"' \
     -o 'image lookup -rn handleBlockEventWithDiagnostics'
   ```
   Look for the `CGEventGetIntegerValueField(..., 42)` comparisons (`0x2a`) and update
   `kDoubaoBypassUserData` in `scripts/remote-ime-guard.swift`, then re-run `install` and
   `self-test`.
4. If remote processes do not appear in `remote_pids`, inspect active remote desktop binary
   paths (`ps -axo pid,comm,args`) and extend `kRemotePathTokens` if needed.
5. **Synthetic `CGEvent` probe hygiene (load-bearing)**:
   - `DoubaoIme` (`OimeCommon.ASRShortcutRules.isPhysicalKeyPressed` and its tap-cleanup loop)
     queries `CGEventSourceKeyState(kCGEventSourceStateCombinedSessionState, keyCode)` directly.
   - Any ad-hoc bisection or probe script that posts synthetic `CGEvent(..., keyDown: true)`
     events **must** emit matching `keyDown: false` (`keyUp`) events in `defer`/cleanup and read
     back `CGEventSourceKeyState` across `0..<128` on `.combinedSessionState` (`0`) and
     `.hidSystemState` (`1`) to confirm zero newly stuck keys. **Never** query `.privateState`
     (`-1`), which hangs on macOS.
   - To check whether `DoubaoIme` actually started or stopped ASR audio capture without
     disassembling, query macOS unified logs using the full binary path (`/usr/bin/log`,
     because `zsh`'s builtin `log` shadows it):
     ```bash
     /usr/bin/log show --last 30m --style compact \
       --predicate 'process == "DoubaoIme" AND eventMessage CONTAINS[c] "Running"'
     ```
