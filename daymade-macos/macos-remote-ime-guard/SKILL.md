---
name: macos-remote-ime-guard
description: >-
  Installs, upgrades, verifies, and troubleshoots a native Swift + Hammerspoon HID guard
  for NetEase UU Remote (网易 UU 远程) / ToDesk + DoubaoIme (豆包输入法) on macOS. Use for
  远程打字上不了屏, 手机语音直输终端, 豆包 vk=0 拦截 / markedText 吞字, or remote-ime-guard setup.
  Not for general macOS triage (macos-troubleshooting) or general Hammerspoon hotkey/window setup.
---

# macOS Remote IME Guard

Keep **DoubaoIme (豆包输入法)** (or any CJK IME) active on both Mac and phone while making
mobile voice/IME text over **NetEase UU Remote (`UURemoteServer`)** and **ToDesk** land
directly in Ghostty and other macOS apps—without manual copy-paste or manual input-source
switching.

## When to read what

| Task | Action |
|---|---|
| Diagnose why remote typing/voice fails before changing anything | Run `python3 scripts/manage_guard.py diagnose`; read [mechanism & diagnostics](references/mechanism-and-diagnostics.md) if behavior differs from the two verified failure layers |
| Install or upgrade the guard on this Mac | Check prerequisites first, then run `python3 scripts/manage_guard.py install` and `self-test` |
| Check live runtime counters or confirm zero tap-fighting | Run `python3 scripts/manage_guard.py status` (reads live PID, taps, and `~/.hammerspoon/remote-ime-guard.status`) |
| Temporarily pause, resume, or cleanly roll back | Run `python3 scripts/manage_guard.py stop`, `start`, or `uninstall` |

Read [mechanism & diagnostics](references/mechanism-and-diagnostics.md) when investigating
new DoubaoIme / UU Remote / ToDesk version regressions, tap-priority conflicts, or
`vk=0` vs `markedText` attribution.

## Prerequisites & permission boundaries

Before installing or mutating `~/.hammerspoon/`:

1. **Authorization**: Inspection (`diagnose`, `status`) is read-only. Installing, upgrading,
   stopping, or uninstalling modifies `~/.hammerspoon/init.lua` (backed up first) and starts
   or stops a Hammerspoon-managed child process; confirm user intent before mutating.
2. **Required local tools**:
   - `swiftc` (Xcode Command Line Tools) to compile `scripts/remote-ime-guard.swift` natively
     for the target Mac's architecture.
   - **Hammerspoon** installed, running, with **Accessibility** permission granted and
     `require("hs.ipc")` enabled in `~/.hammerspoon/init.lua` so the `hs` CLI works (if
     Hammerspoon setup or IPC needs repair, check the host Skill catalog or `skills-search`
     for an installed Hammerspoon specialist, or grant Accessibility and reload Hammerspoon
     directly).
   - **Why Hammerspoon hosts the native Swift binary**: Hammerspoon's own `hs.eventtap`
     attaches at `kCGSessionEventTap`, which sits *behind* DoubaoIme's `kCGHIDEventTap`.
     Spawning the compiled Swift guard via `hs.task` inherits Hammerspoon's Accessibility
     TCC grant automatically (zero extra System Settings prompts) while allowing a
     `kCGHIDEventTap` `headInsert` filter.
3. **Never touch user sessions or IME config**: Do not kill `DoubaoIme`, `UURemoteServer`,
   `ToDesk`, or inject synthetic test text into live Ghostty tabs.

## Core workflow

Resolve `<skill-dir>` from this loaded bundle's base directory. All commands below work
under minimal GUI `PATH` as well as interactive shells.

### 1. Diagnose (read-only)

```bash
python3 "<skill-dir>/scripts/manage_guard.py" diagnose
```

Inspect the JSON report:
- `tools.swiftc`, `tools.hs`, `hammerspoon.running`, `hammerspoon.accessibility`
- `remote_processes`: active `UURemote*` / `ToDesk*` PIDs
- `input_source.current` and `input_source.ascii_target` (`com.apple.keylayout.ABC` preferred, fallback to ASCII-capable layout)
- `stuck_keys`: non-empty `combined` / `hid` arrays indicate virtual keycodes stuck down in `CGEventSourceKeyState` (for example from an unpaired synthetic `keyDown` probe)
- `doubao_taps`: active/listen `CGEventTap` summary for running `DoubaoIme` PIDs
- `guard`: whether `remote-ime-guard` is installed, running, and enabled

If `hammerspoon.accessibility` is `false` or `hs` IPC is unavailable, stop and resolve that
prerequisite first (grant Accessibility to Hammerspoon in System Settings, ensure
`require("hs.ipc")` is loaded in `~/.hammerspoon/init.lua`, or delegate to an installed
Hammerspoon specialist if present in the host Skill catalog / `skills-search`) before
installing.

### 2. Install or upgrade

```bash
python3 "<skill-dir>/scripts/manage_guard.py" install
```

What `install` performs atomically and idempotently:
1. Backs up `<configdir>/init.lua` to a timestamped sibling file before the first edit.
2. Copies `scripts/remote-ime-guard.swift` into `<configdir>/remote-ime-guard/` and compiles
   it natively with `swiftc -O -warnings-as-errors`.
3. Copies `assets/remote-ime-guard.lua` into `<configdir>/remote-ime-guard.lua`.
4. Inserts or updates a single fenced loader block (`-- >>> macos-remote-ime-guard >>>` ...
   `-- <<< macos-remote-ime-guard <<<`) at the end of `<configdir>/init.lua`, preserving all
   existing user bindings, hotkeys, and event taps.
5. Reloads Hammerspoon (`hs -t 5 -c 'hs.reload()'`), polls within its bounded startup
   window (`scripts/manage_guard.py`) for single-instance startup, and independently reads
   back matching PID across process table, Hammerspoon supervisor, and fresh
   `remote-ime-guard.status` (verifying a new PID on upgrade and both
   `keydown_hid_tap_enabled=true` and `mouse_listen_tap_enabled=true`).

If `hs.reload()` resets the IPC port mid-reply (normal Hammerspoon behavior), `install`
reconnects on fresh CLI calls until the new guard PID and fresh status file verify. When
staging into a non-live `--config-dir`, pass `--no-reload` (otherwise `install`/`uninstall`
refuse to mutate the live Hammerspoon session).

### 3. Verify end-to-end (headless, zero leak to user apps)

```bash
python3 "<skill-dir>/scripts/manage_guard.py" self-test
```

This compiles `scripts/test_guard_e2e.swift` (`-O -warnings-as-errors`) and runs it against
the **installed** `remote-ime-guard` binary—delegating through Hammerspoon `hs.task` when
Hammerspoon IPC + Accessibility are available (so the probe inherits Hammerspoon's
Accessibility grant without requiring Accessibility on the calling terminal; pass `--direct`
to run in-shell when testing without Hammerspoon). An isolated `--extra-pid` guard instance
and a `Session-Tail` sink consume only synthetic test events (no popup window, zero events
ever reach Ghostty or any active app):
- **Case A (first burst from CJK IME)**: injects a multi-character UU-identical `vk=0 + Unicode`
  burst (`scripts/test_guard_e2e.swift`) while Mac sits on DoubaoIme (or another enabled CJK
  IME; marks `skipped_no_cjk_ime` if none exists) → verifies automatic switch to ASCII
  (`ABC`/`US`), exact character-for-character match, bypass-stamped, and replayed by the
  guard PID.
- **Case B (second burst fast path)**: injects mixed CJK + emoji surrogate pair (`🚀`) under
  ASCII → verifies exact match + stamped directly from probe PID (`buffered_replays == 0`).
- **Case C (`Cmd+A` & `Shift+A` modifier preservation)**: injects `vk=0 + .maskCommand` and
  `vk=0 + .maskShift` from CJK IME → verifies modifiers survive intact, bypass marker is
  stamped with zero buffering, and IME is **not** switched.
- **Case D (zero tap-fighting)**: compares `DoubaoIme` `CGEventTap` counts under the same
  input source before and after (`delta_total <= 0`, `delta_hid_active <= 0`,
  `steady_growth <= 0`; marks `skipped_doubao_not_running` if DoubaoIme is absent).
- **Case E (no new stuck virtual keys)**: cleanup emits a paired `keyUp` if `vk=0` remained
  pressed and verifies zero newly stuck keycodes in `CGEventSourceKeyState` (`combined` and
  `hid`) relative to the pre-test snapshot.
- Restores the original Mac input source before exiting (including on `SIGINT`/`SIGTERM`).

After automated `self-test` passes, ask the user for a **1-sentence real-device check**
(dictate directly from phone over UU Remote / ToDesk into Ghostty) and confirm live counters
increment (`bypass_count` / `buffered_replay_count`) via `status`.

### 4. Inspect status, pause, resume, or uninstall

```bash
python3 "<skill-dir>/scripts/manage_guard.py" status
python3 "<skill-dir>/scripts/manage_guard.py" stop
python3 "<skill-dir>/scripts/manage_guard.py" start
python3 "<skill-dir>/scripts/manage_guard.py" uninstall
```

- `status`: verifies live `remote-ime-guard` single-instance PID matches Hammerspoon and a
  fresh `remote-ime-guard.status`, checks both tap-enabled flags, and prints live counters
  (`bypass_count`, `buffered_replay_count`, `auto_switch_count`, `auto_restore_count`,
  `tap_reenable_count`) plus recent log lines.
- `stop`: pauses the guard through Hammerspoon's supervisor without modifying `init.lua`
  (fails closed with `supervisor_unreachable` if Hammerspoon is running without reachable
  IPC so a bare `pkill` cannot silently respawn).
- `start`: resumes the installed guard via `remoteImeGuard.start()` and verifies health.
- `uninstall`: stops the running guard, removes only the fenced block from `init.lua`
  (leaving a timestamped backup), removes installed guard files under `<configdir>`, reloads
  Hammerspoon, and verifies zero `remote-ime-guard` processes remain.

## Guard behavior & invariants

- **Layer 1 bypass (`DoubaoIme 1.1.2+` `vk=0` HID/Session drop)**: registers an active
  `kCGHIDEventTap` (`headInsert`) on **`keyDown` only (no `flagsChanged`)**.
  Stamps `kDoubaoBypassUserData` (defined in `scripts/remote-ime-guard.swift`; exact constant
  and reverse-engineering evidence in [mechanism & diagnostics](references/mechanism-and-diagnostics.md))
  on `vk == 0` events from `UURemote*` / `ToDesk*` PIDs so they pass both HID and Session
  `blockTap` untouched without triggering `OimeCommon.ShortcutEventTapPriorityMonitor` tap
  recreation.
- **Layer 2 bypass (CJK `markedText` preedit swallow)**: on unmodified (`!Shift/Cmd/Ctrl/Opt`)
  `vk == 0` + Unicode payloads from remote PIDs:
  - If already on ASCII (`ABC`/`US`), passes with zero buffering delay.
  - If on a CJK IME, saves that input source, switches to ASCII, buffers up to the hard
    settle cap defined in `scripts/remote-ime-guard.swift`, and replays the exact UTF-16
    payloads in order.
  - Modified `vk == 0` keys (`Cmd+A`, `Ctrl+A`, `Opt+A`, `Shift+A`) take the Layer-1-only
    pass-through path so modifiers are never stripped and IME is not switched.
- **Physical return restore**: restores the saved CJK IME on physical Mac `keyDown` or
  `leftMouseDown` (`eventSourceUnixProcessID == 0`). Never restores on `flagsChanged` so
  Mac global voice shortcuts (`Fn` / `RightOption`) are never interrupted. Respects manual
  user IME switches across both distributed notifications and the periodic TIS watchdog.
- **Single-instance, bounded restarts, zero orphans**: per-user `$TMPDIR` `flock` lock
  (`O_NOFOLLOW`) plus parent-PID watchdog exits automatically if Hammerspoon quits; the Lua
  supervisor retries rapid failures with exponential backoff and stops auto-restarting once
  `maxRapidFailures` (defined in `assets/remote-ime-guard.lua`) is reached instead of looping
  infinitely.

## Failure exits & troubleshooting

- **Remote typing works, but local Mac `DoubaoIme` voice shortcut (`RightOption` / `fn`) fails or passes through (e.g., showing an `Option` crosshair cursor in Ghostty)**: `remote-ime-guard` only taps `keyDown` (`0x400`) and does not intercept `flagsChanged` (`0x1000`). Run `python3 "<skill-dir>/scripts/manage_guard.py" diagnose` first to check `stuck_keys` and `doubao_taps` (and `DoubaoIme` process uptime). Because `DoubaoIme` queries `CGEventSourceKeyState` directly, unpaired synthetic `keyDown` events from prior diagnostic probes can leave virtual keys stuck down and degrade `DoubaoIme`'s Event Taps even after the probe exits. After user confirmation, post paired `keyUp` events for only the stuck keycodes, verify `stuck_keys.combined` and `stuck_keys.hid` return `[]`, and cleanly restart `DoubaoIme` before escalating to deeper disassembly.
- **`self-test` shows `vk=0` still dropped after DoubaoIme upgrade**: DoubaoIme may have
  changed its internal bypass token or tap priority predicate; follow the live bisection &
  disassembly recipe in [mechanism & diagnostics](references/mechanism-and-diagnostics.md).
- **`self-test` fails with missing Accessibility when run with `--direct`**: either omit
  `--direct` so `manage_guard.py` runs the probe via Hammerspoon `hs.task`, or grant
  Accessibility to the calling terminal.
- **`remote_pids` empty while UU Remote / ToDesk is running**: verify the process path
  contains `UURemote` or `ToDesk` (`ps -axo pid,comm,args`); if a new helper binary uses a
  different path token, update `kRemotePathTokens` in `scripts/remote-ime-guard.swift`,
  re-run `install`, and re-run `self-test`.
- **`keydown_hid_tap_enabled=false` or `FATAL: CGEvent.tapCreate failed`**: Hammerspoon lacks
  Accessibility permission (or TCC entry became stale after a Hammerspoon update). Re-grant
  Accessibility to Hammerspoon (see `macos-permissions`), then run `install` again.
