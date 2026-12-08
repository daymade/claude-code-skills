---
name: macos-troubleshooting
description: >-
  Troubleshoots macOS 系统故障：黑屏、没声音、外设失灵、输入失灵、睡眠唤醒、应用卡住；按症状恢复并保留工作，电源/负载/权限/磁盘/网络转现有专项 Skill。
---

# macOS Troubleshooting

Restore the user's usable computer while preserving their applications, unsaved
work and ongoing jobs. Start from the symptom; the user need not identify a subsystem.

## Establish the affected surface

1. Identify the Mac, affected device/app, recent trigger and the user's requested
   outcome. Determine what must keep running. Use read-only probes for facts the
   machine can reveal; ask only for missing physical observations or preferences.
2. State a falsifiable acceptance condition before intervention. For a black
   physical screen, it is “the person can see the intended desktop on that screen”,
   together with the requested session/work preservation. A screenshot, online
   flag or command exit code cannot establish light emitted by a panel.
3. An inspection request remains read-only. A repair request permits necessary
   reversible recovery within its stated constraints. Reboots, logout, terminating
   unrelated processes, service restarts, deletion and security-policy changes
   require their applicable explicit authorization; a symptom is not that consent.

## Select one path

| Observed problem | Execution owner |
|---|---|
| Mac stays alive but a physical screen is black, especially after unplugging a dock/KVM | Read [display recovery](references/display-recovery.md) before changing display state |
| Actual reboot/panic, battery drain, thermal or sleep/clamshell problem | Check the host Skill catalog or `skills-search` for an installed macOS power/battery/sleep specialist; otherwise distinguish an actual reboot from a dark display via `uptime` / `pmset` checks in [display recovery](references/display-recovery.md) |
| System-wide slowness, high load, many unrelated apps timing out | Load `macos-load-doctor` |
| Permission denial or stuck OS-consent/Keychain prompt | Load `macos-permissions` |
| Disk full, cache growth or storage reclamation | Load `macos-cleaner`; inspection does not authorize deletion |
| Proxy, tunnel, DNS or connectivity failure | Load `tunnel-doctor` first; application protocol failures may then route to `debugging-network-issues` |
| Repeated launchd job, relaunch or scheduled behavior | Load `macos-watchdog` |
| Remote Mac access, execution location or remote desktop control | Check the host Skill catalog or `skills-search` for an installed remote-machine specialist, then route to the relevant symptom owner |
| UU Remote / ToDesk mobile voice or IME typing fails to land in terminal (e.g. blocked by DoubaoIme `vk=0` HID/Session drop or `markedText` preedit) | Load `macos-remote-ime-guard` to diagnose, install, or verify the native HID + Hammerspoon guard |
| Native app build, signing, updater or implementation defect | Check the host Skill catalog or `skills-search` for an installed macOS app-development specialist (or `developing-ios-apps` for shared Apple code-signing/notarization) |
| Missing audio, peripheral failure, IME/remote typing failure, or one unresponsive app without a specialist match | Use the focused diagnosis below |

Resolve named Skills and capability-slot rows through the host's current catalog,
installed Skill roots, or `skills-search` (allowing any locally installed specialist—public
or private—to take ownership without hardcoding private Skill names), and read the chosen
entry. These are separately maintained dependencies, not files
shipped in this bundle. Do not invent relative paths across packages. If an owner
is missing, preserve that gap, continue safe independent probes, and request only
preparation needed by the selected path; do not install a whole toolset or fall
back to a guessed repair. Preserve explicit host disables.

A handoff is an execution step: carry the target, original symptom, preservation
constraints, observations and unresolved acceptance into it. Continue the user's
original task from the first unmet step; do not stop after naming a Skill.

## Focused diagnosis when no specialist matches

Collect the smallest evidence that can distinguish competing causes. Bound
subprocesses and log queries; preserve failures as unavailable evidence.

- **Audio:** inspect `system_profiler SPAudioDataType` and, through authorized
  native UI, the selected output, mute and volume. Device enumeration does not
  prove the intended speaker produces sound. Correct an observed wrong route or
  mute only within the repair request; test the intended output and let the person
  confirm audibility when software cannot observe it. Do not restart `coreaudiod`
  as a default repair.
- **Peripheral:** identify the exact device and connection; select USB, Thunderbolt
  or Bluetooth inventory as appropriate (`system_profiler SPUSBDataType`,
  `SPThunderboltDataType` or `SPBluetoothDataType`). Compare enumeration with the
  application's access. Avoid broad power cycles or unmounts that interrupt other
  devices. A necessary cable/button action belongs to the person, with an exact
  target and an observable result; resume diagnosis after it.
- **One stuck app:** inspect that app's process, windows and short time-bounded logs.
  Separate a modal dialog, blocked input and remote service failure from a hang.
  Preserve unsaved work; prefer reversible app-native recovery. Force quit,
  relaunch and debugger attachment are not harmless probes.
- **IME / remote desktop text input failure:**
  1. Run the read-only baseline first (`swift scripts/macos_input_baseline.swift`) to inspect the current TIS input source, `IsSecureEventInputEnabled()`, HID modifier flags, stuck virtual keys (`stuck_keys_combined` / `stuck_keys_hid` via `CGEventSourceKeyState`; never query `.privateState`, which hangs on macOS), and active keyboard `CGEventTap`s.
  2. For "worked before, broke today" regressions, separate unchanged baseline configuration (such as long-standing keyboard modifier remappings) from recent deltas and lingering runtime state (unpaired synthetic keys stuck in `CGEventSourceKeyState`, long-lived un-restarted IME processes, or recently updated/launched apps via `stat`/`lsof` timestamps across the input chain). Once a clear dirty state is observed, prefer the lowest-impact reversible recovery (such as releasing stuck virtual keys and restarting the affected IME with user consent) before escalating to binary disassembly; test any suspect TUI's terminal protocol (e.g., Kitty keyboard flags) in an isolated `/tmp` PTY rather than inferring from update dates.
  3. **CJK IME `markedText` preedit & `vk=0` HID interception × remote Unicode injection:** remote-control servers (such as NetEase UU Remote `UURemoteServer` and ToDesk) inject remote IME text via `CGEventCreateKeyboardEvent(nil, 0, true)` + `CGEventKeyboardSetUnicodeString` (`keyCode=0`, keyDown-only). When macOS sits on a CJK IME (e.g., DoubaoIme) and one app tab holds uncommitted `markedText` preedit, that tab silently swallows subsequent `CGEventKeyboardSetUnicodeString` events while sibling tabs keep accepting input; in addition, `DoubaoIme 1.1.2+` `ASRShortcutMonitor` can intermittently drop all `vk=0` events at HID/Session even under `ABC`. For one-off triage, verify via switching the host macOS input source to `com.apple.keylayout.ABC` (`TISSelectInputSource`) or clearing the tab's preedit; for a permanent zero-manual-switching fix that keeps DoubaoIme on both Mac and phone, hand off to `macos-remote-ime-guard`.
  4. **Real-pipeline dynamic tests:** do not trust in-process `NSTextInputContext.handleEvent` (it bypasses WindowServer, global `CGEventTap`s, and real IMK XPC and yields false greens). Diagnose through the real WindowServer pipeline with passive dual-point `CGEventTap` (`kCGHIDEventTap` head + `kCGAnnotatedSessionEventTap` tail) and a real `.regular` `NSWindow`. Every synthetic `CGEvent` probe that posts `keyDown` must emit a paired `keyUp` in cleanup and read back `CGEventSourceKeyState` (`combinedSessionState` and `hidSystemState`) to verify zero newly stuck keys.
- **Unclassified:** test one plausible cause at a time, choosing the lowest-impact
  action that could restore the requested function. Verify uncertain platform
  claims against installed help/current authoritative documentation before acting.

## Recovery and completion

Record original settings before changing them. Restore diagnostic-only changes;
retain a repair setting only when needed for the requested outcome. Do not repeat
an unchanged failed action. After a failed recovery, use new evidence to select
another path; pause only the step whose prerequisite or authorization is missing.

Verify both the function and preservation constraints at the consuming surface.
Software-operable checks are the agent's responsibility; physical light, sound
or buttons may require the person. Stop after the requested usable result is
confirmed. Report what worked and what remains unknown; a successful workaround
does not establish a root cause or authorize a new watchdog.
