# Restore mechanics for session reopen and tab layout

## Current native observation boundary

| Observed path | Observation and scope |
|---|---|
| `ghostty +new-window` CLI action | `+new-window is not supported on this platform` (verified) |
| AppleScript tab dictionary | `select tab` has no single-event atomic compare-and-select operation. Use window and tab IDs, terminal TTYs, tab-level `name override` and `move_tab:<relative-offset>` to verify process bindings, titles and order. The [native adapter](../scripts/ghostty_windows.py) owns target checks. |
| Kimi native AX observation | a later live probe exposed `AXTabGroup`, tab titles and selected `AXRadioButton` values; use these for observation, not as proof of a complete session-to-window map |
| `AXUIElement` / `AXValue` readback & overflowed `AXTabGroup` | Ghostty `SurfaceView` backs `AXValue` with `cachedScreenContents` (`500 ms` TTL); reading `AXValue` within `500 ms` of synthetic or remote input can return stale pre-input text and trigger false-negative retries—wait `>500 ms` (e.g., `650 ms`) or cross-check `/dev/ttys*` `atime`. When native tabs overflow window width, `AXTabGroup` child indices shift as tabs scroll (and the visible button count can be smaller than total tabs); re-bind by tab title, window ID, or TTY/SID rather than reusing a prior round's numeric index. |
| Kimi computer-use side-channel check of a snapshot | window titles carry `<task> | <project>`, matchable against each session's manifest cwd; tab titles carry no session id, so this proves recorded sessions are visibly real, never a per-ID map. Targetable-window listings can omit minimized/other-Space windows that the AX tree still names, and a window leaving the visible list says nothing about process liveness — re-run `check` after observing window changes instead of inferring loss (verified 2026-11-08: a window left the targetable list while every recorded session stayed present) |
| macOS window-state restore (Cmd+T…) | reopens empty shells only, never the sessions |

Keep the batch-helper boundary separate from platform capability. A captured
`windows` block records the observed window/tab/terminal tree. The helper restores
relative order and custom tab titles when the selected sessions map to one
window with one terminal per selected tab. Multi-window placement and split geometry
remain unverified; re-observe the current app and adapter before claiming any
other capability is unavailable.

## The working protocol

Before the first GUI action, inspect the current host's available Kimi tools or
existing `kimi-cu` entry and confirm whether post-restore history observation is
possible. Report a missing observation channel before opening the batch. It does
not block an authorized process-level restore; retain history readiness as
unverified and never substitute a prohibited computer-use channel. The batch
script checks process presence, not Kimi availability or readable history.

1. Apply the entry's [foreground authorization](../SKILL.md#ghostty-interaction-channel).
   Tell the user to avoid keyboard and mouse input until reconciliation finishes.
   On Ghostty 1.4+, keep `macos-applescript` enabled and grant the invoking app
   macOS Automation permission for Ghostty. The helper creates each tab with its
   reopen command as startup input in the configured shell and sets
   `initial working directory` when the saved directory exists. The receipt
   identifies the new tab and TTY.
   The next creation checks the same window and the preceding selected tab.
   `new tab in w` inserts to the right of the selected tab, so returning to the
   initiating tab between a pilot and a batch puts the batch before the pilot.
   Chain opens in one invocation or reorder with `move_tab` to keep the pilot first.
   For the legacy keystroke route on older Ghostty versions, check System Events
   Accessibility with
   `osascript -e 'tell application "System Events" to get UI elements enabled'`
   before the legacy Cmd+T, paste and Return sequence. Its timing lives in
   [`ghostty_session.py::_paste_tab`](../scripts/ghostty_session.py).
2. Keep the same [selected archive and IDs](#reconcile-the-current-wanted-set).
   Stop opening tabs when a native creation is uncertain, the window or tab
   changes, or the legacy keystroke call fails. Stop further input on human
   takeover and reconcile read-only. Native process-only restores return to the
   initiating tab after reconciliation if the restore window and last opened tab
   are still selected.
3. In the default active-window route, the helper skips already-live IDs and
   checks new launches in short batches before opening more tabs. Read the
   final `auto-check` against the full wanted
   set. For native creation it also checks that each ID runs on the returned TTY.
   `--reconcile-seconds` sets the polling budget for each checkpoint and the
   final full-set check. An in-flight process inventory has its own deadline
   and can finish after that polling budget expires.
   For many clients sharing one backend, keep launches in small serialized
   batches and wait for each batch to stabilize before adding more. Treat the
   first full-set result as immediate rather than stable. Allow a bounded
   startup-settle interval, then run `check --snapshot <manifest.json> --strict`
   again against the same wanted set before history acceptance. Reconcile late
   exits and retry only still-wanted missing IDs; do not reuse the first count
   as the second observation.
   Treat `TAB OPENED (session unverified)` on the native route and
   `SENT (unverified)` on the legacy route as delivery receipts.
   If a batch remains incomplete, inspect its reported tab ID, TTY and processes
   before retrying. A created tab may contain a Shell or a startup error. Keep
   that tab available for inspection, and retry only IDs that are still wanted
   and absent after a fresh read. Exit 1 includes the applicable manual reopen
   commands. For a recorded layout, the retry invocation keeps the original
   selection so previously opened tabs also receive their order and titles.
   The retry skips their launches. A process-only retry selects the outstanding
   IDs.
4. Codex may drop sessions whose rollout left the default tree (`no-artifact`):
   the reopen command is still `codex resume <id>`; treat as best effort.
5. A host denial of Ghostty UI automation is a boundary, not a transport fault.
   Prepare the manifest and a user-run command; after the user runs it, reconcile
   read-only. Do not use osascript as an alternative to a denied UI tool.
6. The batch helper defaults to opening missing sessions as tabs in the active window.
   Apply the recorded-layout procedure below when the manifest supports it;
   otherwise retain session-list order and report that layout writes are skipped.
   Multi-window placement and split geometry remain outside this helper. Tell the
   user this boundary before a large restore. A separate switch workflow's
   explicit layout selection remains governed by that workflow.

### Choose the recovery archive after an interruption

For a crash or reboot, compare saved snapshot timestamps with the interruption
time and inspect the coverage of the intended pre-interruption archive. On macOS,
`sysctl -n kern.boottime` gives the current boot time for a reboot comparison.
The observer can advance `latest.json` as soon as it saves a changed inventory
after startup. Use the selected timestamped archive as an explicit `--snapshot`
through preview, restore and verification. When the latest archive predates a
crash or forced reboot by hours, inspect `watcher/cycles.jsonl` before assuming
coverage stopped at the archive timestamp: consecutive `state: "unchanged"`
rounds with `error: null` and `window_capture: "unavailable"` indicate that
AppleScript/window capture timed out during a GUI freeze while CLI process
inventory kept confirming the saved session set stayed unchanged through
`last_successful_observation_at`. When `latest.json` is a manual
`--scope all-cli` snapshot whose `unresolved` list includes live Ghostty tabs
(for example, `ambiguous Antigravity conversation claim` caused by a
`non-ghostty` process holding a handle to the same conversation) or whose
`sessions` include `terminal_owner: non-ghostty` entries (which `restore --all`
selects without filtering by terminal owner), compare its captured `windows`
tab tree (`terminal_id`, `title_override`) and shared `restore_cmd` outputs
against the nearest clean Ghostty-only `snapshot-auto-*.json` archive
(`error: null`, `unresolved: 0`). When the Ghostty tabs and shared restore
commands match and the Ghostty-only archive resolves the collided tab cleanly,
prefer that explicit Ghostty-only archive (or pass `--exclude` for unintended
`non-ghostty` IDs) and report the excluded `non-ghostty` and ordinary-terminal
records separately. When the archive is missing or
incomplete, follow [candidate selection](session_liveness.md#select-recovery-candidates-by-a-time-window)
before filling gaps with verified IDs.

Distinguish three non-advancing watcher outcomes in `watcher/cycles.jsonl` (and
status files derived from it) before choosing an archive. `state: "stand-down"`
(`coverage: "Ghostty absent"`) means `ghostty_processes == 0` — no Ghostty
process root was observed. A fast `state: "failure"` row (typically ~0.1s,
`counters: null`, `coverage: "unknown"`) whose `error` contains
`coverage unknown: no identified Ghostty sessions; prior backup retained`
means a Ghostty process root still existed while zero terminal surfaces were
identified (for example, every window was closed before quit); it does **not**
prove the archived sessions were still open at that timestamp. The
`unchanged` + `window_capture: "unavailable"` rows above instead mean a GUI
capture freeze with CLI inventory still intact. Never conclude Ghostty itself
is absent from an empty `pgrep` result alone: on macOS `/usr/bin/pgrep` can omit
a running `ghostty` main process that `ps -axo pid,command` and
`capture_window_structure()` still observe. Cross-check with `ps` or the native
window capture before declaring the app closed.

### Backtrack exited tabs across snapshots

When a user exits an interactive CLI (such as `agy` or `claude`) to free memory
while keeping its named Ghostty tab open as an empty shell, the latest snapshot
still preserves the tab's `index`, `title_override`, `cwd`, `terminal_id`, and
`tty` under `windows` with `session: null` (`unmapped_tab_ttys`).

Because Ghostty preserves a terminal surface's `terminal_id` (and `tty`) across
a foreground TUI exit back to the shell within the same boot cycle, trace each
empty tab backwards through earlier `snapshots/snapshot-*.json` archives by
exact `terminal_id` (corroborated by matching `tty`, never by `tty` or title
alone across reboots) to recover its pre-exit `tool`, `sid`, `cwd`, and
`restore_command`. Enrich unnamed tabs through the owning read-only history
reader (`read-claude-code-history` for `agy`/`claude`, `read-codex-history` for
`codex`).

When the user chooses to reopen those exited sessions alongside the live set in
the original tab order and custom titles, build a **new** recovery manifest
(never modifying `latest.json` or historical archives) by merging the traced
session records into `sessions`, populating `term["session"]` on the matching
tabs, and retaining `window_tab_mapping: "known"`, `windows.captured: true`,
and each tab's `title_override`. Verify every `cwd` exists and every `sid` is
unique, then preview with `restore --snapshot <new-manifest.json> --all --new-window --dry-run`
before opening.

### Identify an accidentally closed tab

When the user asks which tab was just closed in a live window and what Session
ID it held, do **not** diff live Ghostty state only against `latest.json`. If a
scheduled watcher round fired between the accidental close and the user's
question, `latest.json` already reflects the post-close state and `latest.json -> live`
reports zero removals.

1. Inspect recent `watcher/cycles.jsonl` timestamps alongside the last several
   chronological `snapshots/snapshot-auto-*.json` archives.
2. Diff `terminal_id` sets scoped by `window.id` across **both**
   `latest.json -> live` (`capture_window_structure` + `join_windows_to_sessions`)
   **and** consecutive recent snapshot transitions (`prev_snapshot -> next_snapshot`).
3. Report the closed tab's `window.id`, prior `index` and neighboring tabs,
   `title_override`/`title`, `tool`, `sid`, `cwd`, and verbatim resume command
   (resolving conversation title from the owning read-only history reader when
   the tab had no custom title). Keep the lookup read-only until the user asks
   to reopen it.

### Diagnose empty-shell tabs after new-window restore

When `restore --new-window` confirms tab creation (`tab_id`, `tty`) but
`auto-check` or `check --strict` reports `NOT OBSERVED` for one or more IDs,
inspect `ps -t <tty>` and re-read `capture_window_structure(running_only=True)`
before retrying:

1. **Tab absent from the recovery window** (especially if observed present in
   an earlier check): treat as a possible user closure under
   [wanted-set reconciliation](#reconcile-the-current-wanted-set) and do not
   reopen automatically.
2. **Tab still open at an idle shell** (e.g., bare `-/bin/zsh`) with no live
   copy of that `sid` elsewhere: for an authorized in-place retry without
   stealing focus, switching tabs, or touching the clipboard, bind the exact
   live `(terminal_id, tty, pid)` and send the recorded resume command with
   `ghostty_windows.send_terminal_command(..., submit_presses=1, expected_tty=..., expected_pid=...)`,
   then reconcile against `expected_ttys`.
3. **Deterministic immediate exit back to the shell**: capture actual bootstrap
   stderr in a short bounded PTY probe rather than relying only on provider log
   databases; use step 4 for Codex `-32603`. For other immediate exits that
   repeat within seconds, stop retrying. For Codex, a `paginated` fork lineage refusal
   (`invalid paginated history lineage ... missing source rollout (code -32600)`)
   aborts TUI bootstrap while writing zero rows to `logs_*.sqlite`; keep
   `~/.codex/sessions` untouched and route continuation through
   `read-codex-history` / `continue-codex-work`.
4. **Potentially transient Codex routing timeout**: before applying step 3's
   deterministic-exit stop, classify actual stderr containing
   `account/read failed: workspace routing discovery timed out (code -32603)`
   separately. Through the owning shell, run `codex app-server daemon version`
   and record the CLI, selected managed and running versions plus control-plane
   readback. Success proves only that the control plane responded, not that
   model requests or every client route are healthy. Without an independent
   restart trigger, leave the shared daemon unchanged and follow `local-codex`'s
   [workspace routing discovery timeout recovery](https://github.com/daymade/claude-code-skills/blob/main/daymade-codex/local-codex/references/shared-daemon-maintenance.md#fault-recovery-workspace-routing-discovery-timeout).
   Serialize authorized in-place retries using step 2, one target at a time.
   Require continuous process presence for a chosen bounded stability window
   before proceeding; 45 seconds was effective in one live recovery but is an
   example, not a default or proof of readable history. Rerun the full wanted-set
   check after settling. Stop on repeated identical errors or control-plane
   failure and diagnose through `local-codex`; do not restart the daemon merely
   to see whether the error disappears.

### Verify Codex reconnect in an open tab

Keep the original tabs, editable input and recorded conversations. Use
[local-codex's connection diagnosis](https://github.com/daymade/claude-code-skills/blob/main/daymade-codex/local-codex/references/shared-daemon-maintenance.md#classify-reconnect-failures-at-the-local-boundary)
for the daemon and model route. Report three separately observed outcomes:

1. The original Unix socket accepts the App Server handshake.
2. The same endpoint delivers a complete model reply and successful turn end.
3. The identified original tab shows the intended session and usable
   continuation. Independently bind the terminal surface, current TTY and
   recorded SID using the [existing identity checks](#locate-already-open-recovered-tabs).
   Observe the intended tab through the authorized [Ghostty protocol](#the-working-protocol).
   When continuity is requested, verify a new result on that original session.

A probe or a newly started test tab can establish the first two outcomes.
Record the third as unverified until the original tab is observed. If the host
denies desktop access, apply the existing [host-denial boundary](#the-working-protocol),
preserve the live tabs and report the safe backend evidence with the blocked
observation. Verification belongs to the operator using authorized tools.

### Restore into one new window

Use the exact archive chosen for recovery. Run the first command to inspect the
selection, then omit only `--dry-run` to open it.

```bash
python3 <skill-dir>/scripts/ghostty_session.py restore --snapshot <archive.json> --all --new-window --include-shells --dry-run
```

`--new-window` uses the native adapter to create a distinct window. Include
ordinary shells only if the manifest contains a captured, single-window layout
that maps every selected session, with the shell directories still present.
A carried-forward layout cannot qualify. The script uses the recorded directory
and titles to open each eligible empty shell. For session tabs alone, omit
`--include-shells`. Saved raw commands are evidence only.

The preflight stops on already-live selected IDs or unresolved live IDs of a
selected tool. This prevents opening a second copy before identity can be checked.
A dry run never opens the app. The helper reconciles the confirmed TTY bindings
after the window's creation loop.

When `--new-window` is launched from an agent TUI running inside Ghostty whose
own live process cannot be bound to a captured terminal identity (for example
a fresh post-reboot initiating session in a new window), preflight exits `2`
with `resolve live session identities before creating a new window: <tool> on ??`.
Do not close or kill unrelated TUIs to force `--new-window` through. When the
initiating session is not part of the archive's selected IDs, run default
active-window `restore` into the current Ghostty window instead: unrelated live
sessions (including the initiating tab) are preserved, and relative order,
custom titles, and selection return are still verified by `layout check` (see
[Restore recorded tab order and titles](#restore-recorded-tab-order-and-titles)).

After partial or unconfirmed creation, stop automated retry. Re-read the
original archive with `check --snapshot <archive.json> --strict` and locate
the recovery window with Kimi. Match attempted sessions to their current
terminal TTYs, including unresolved live sessions of the selected tools.
An absent creation receipt is still an uncertain outcome. When the window
or any attempted session cannot be bound, keep the current tabs available
for inspection. Account for every attempted launch and select only wanted
IDs verified absent. Immediately before an existing-window retry,
[bring the recovery window forward and verify it with Kimi](#locate-already-open-recovered-tabs).
Confirm it is frontmost and that the selected tab is the intended target.
Stop if either binding is uncertain.

Use the current window ID returned by Kimi to observe the recovery window.
Verify [readable history](#verify-history-readiness-after-process-reconciliation)
after process reconciliation.

## Restore recorded tab order and titles

When `window_tab_mapping=known`, project the recorded tree onto the selected
session IDs. If the mapped targets belong to one window and each target has
one terminal in its own tab, the ordinary `restore` command also restores their
relative order and custom titles. Windows with zero selected sessions can stay
open. Selected targets spanning windows, splits, ambiguous mappings and unknown
capture provenance use the process-only route.

1. Derive pending-session order from the selected window's tab indexes. Use
   manifest session order for sessions absent from the recorded tree and place
   them after the mapped sessions.
   Existing selected tabs are moved by SID through native `move_tab` actions;
   unrelated live tabs are never direct movement targets and are never closed
   merely to reproduce an absolute index.
2. Record the initiating front tab ID before opening the first tab. If capture
   cannot identify it, stop before opening any tabs. After process reconciliation,
   join the current tree's TTYs to the selected session IDs and check that they
   still map to one window. A selected ID with multiple live processes makes
   the layout ambiguous. Apply saved custom titles to the **tab-level**
   `name override` property that determines the displayed tab title.
3. Read the tree back independently. Compare the selected sessions' relative
   order, every custom title and the count of unrelated sessions preserved.
   `layout check` reports these separately from process presence. A title write,
   capture or order mismatch returns nonzero even when every process is present;
   rerunning the same manifest skips live IDs and retries only the layout work.
4. Return to the initiating tab only when a fresh selection capture still
   identifies the last pending session. If the user or another actor selected a
   different tab, leave that selection untouched; if selection cannot be captured,
   report a layout failure. After a native `select tab`, read selection back
   before releasing the keyboard/mouse handoff.

Absolute positions can differ when additional live tabs exist; the contract is
recorded relative order plus preservation of unrelated work. The helper does not
infer readable conversation history from a matching title or process.

## Verify history readiness after process reconciliation

The executing agent checks the same selected IDs at two distinct levels:

- **Process presence:** `auto-check` / strict `check` observes the requested live
  session IDs. `SENT (unverified)` alone does not establish this level.
- **Readable conversation:** use Kimi computer use to observe the intended tabs
  after loading. A title restored from history corroborates the observed identity;
  readable prior turns and the normal input surface establish that the inspected
  conversation loaded. `Resuming session…`, an empty shell, a login gate or an error
  screen does not. Titles alone do not prove every selected tab is ready. Working,
  compaction, quota or stalled indicators and historical error turns can coexist with
  readable history; distinguish them from an error screen that prevents loading.

Report process presence, readable-history coverage and business-task continuation
separately. A complete process count does not prove either of the latter; an
open-only restore does not authorize sending a new prompt to continue old work.

Inspect remaining loading/uncertain tabs within a bounded wait. Bind observations
to the current tab and the process/manifest identity; a generic title or cwd is
insufficient. Report observed-ready, still-loading and unverified coverage separately
when the whole set cannot be checked. Reuse already verified tabs and retry only
still-wanted missing IDs; never reopen an existing process merely because history
is loading. This procedure adds native observation, not a new script readiness check.
Do not send prompts, resume the old business task or make model requests just to
test an open-only restoration.

If the requested layout is one session per Tab, match each session to a distinct
native Ghostty Tab in the requested window. Read back the Tab group and its
terminal TTYs. With an authorized input surface, test wheel scrolling in each
affected window and each distinct terminal setup, such as a direct TUI and a
tmux-backed fullscreen TUI. Start at the live end of an idle conversation with
enough history to scroll. Scroll up and back down over the conversation body.
Check that an earlier part of the transcript comes into view, the composer text
stays the same, and the view returns to its starting position. If the wheel
cycles earlier inputs, leaves the transcript still, or cannot be tested, report
the interaction failure or gap before declaring the restore ready to use.

For a complete no-foreground GUI pass, keep this acceptance separate from tab
creation and run a bounded traversal:

1. Freeze the selected manifest as the coverage ledger and observe the initiating
   tab. Before sending any tab-navigation keystroke, check whether `restore`
   reported `selection=left-unchanged-after-external-selection` or a read-only
   `get_app_state` shows the user already switched to another tab in that window
   (for example, starting or continuing work elsewhere): `press_key` with
   `activate:false` avoids foregrounding the window, but `next_tab` /
   `previous_tab` still switches tabs out from under an active user. If human
   takeover is already present, stop input and yield immediately rather than
   traversing tabs, and report process presence separately with readable-history
   coverage marked unverified. Otherwise read current `next_tab`, `previous_tab`
   and `goto_tab` bindings with `ghostty +list-keybinds`; do not assume default
   keys. Use `press_key` with `activate:false`. If AXPress or any other route is
   observed to foreground the window, stop that route; omitting `activate` does
   not prove no foregrounding.
2. Move one tab at a time, then independently re-observe with `get_app_state`.
   When the current response supports it, use `mode=ax,
   ax_filter=AXRadioButton` to obtain both the selected tab and current
   `document_text`; if either is absent or ambiguous, obtain a fresh complete or
   bounded observation instead. Require readable prior turns and the normal
   input/work surface for each ready row. Delivery `ok:true` is not this evidence.
3. Account for every requested ID independently of AX indexes. If a tab disappears
   or order changes, re-read the actual selected title/body and reconcile against
   the manifest; retain an ambiguous binding as unverified. Mark a requested ID
   missing with cause unknown rather than assigning its neighbor a pass or
   reopening it merely to restore a count. Complete the pass only when every
   requested ID is `ready`, still `loading`, `missing` or `unreadable`; then follow
   the return-to-initiating-conversation check below.
4. Bind each step's verification and the final return to `tab_id` plus terminal
   TTY, not to full tab-title strings or a single `AXRadioButton` value alone.
   `AXRadioButton` `value === 'true'` can lag behind the actual selected tab when
   stepping quickly, and Claude titles carry rotating spinner glyphs (`◐`, `◑`,
   `✳`) that break full-string equality. For an exact per-tab check or jump, use
   `ghostty_windows.select_tab(tab_id, expected_window_id=<window.id>)` followed
   by a fresh `capture_window_structure()`, confirming that target `tab_id` has
   `selected is True` (or matches the expected `terminals[].tty`) in
   `windows[].tabs[]`. On repeated `getState` reads also pass `disable_diff: true`
   and `emit: false` so an unchanged tree does not return the no-change stub and
   multi-tab loops do not overflow stdout. When `document_text` arrives capped
   (~100,000 chars ending in `…`, or shorter when an outer reader truncates
   `AXValue`), `doc.slice(-N)` is the end of the truncated prefix, not the screen
   bottom: verify the bottom composer and status bar for those tabs with a window
   pixel capture by `CGWindowID` (`screencapture -x -o -l <CGWindowID>`). See
   [kimi-use desktop automation](../../kimi-use/references/kimi-cu-desktop-automation.md)
   for the Kimi-side parameters, truncation details, and `CGWindowID` lookup.

After switching a tab, a Kimi action can report delivery while its automatic
post-capture fails because the bound renderer/window identity changed. Re-observe
the app with `get_app_state`, read the actual selected tab, and use the fresh
snapshot/window identity for the next action. Do not repeat a delivered click
from an unverified capture alone. A host denial remains binding.

When observation confirms completion and no user takeover or competing input was
seen, return to the initiating conversation, read back its selection and release
the keyboard/mouse handoff. If takeover occurs, stop input and yield instead of
restoring an old focus.

Judge "returned to the initiating conversation" by the recorded initiating
`tab_id` (via `select_tab` plus a fresh `capture_window_structure()` showing that
`tab_id` `selected: true`, corroborated by its TTY), not by string equality with
its title captured before traversal — a running Claude spinner frame change
(`◑` vs `◐`) otherwise reports `returned: false` even when the initiating tab is
correctly selected.

## Attach live terminal sessions

On the Mac hosting the sessions, use the provider's roster to identify the live
targets. For UU Remote, use `uuyc-cli lterm list --json` and report the names
from a successful response. Check the installed CLI and service if the call
fails. For a roster-only request, finish here. When the user asks to view the
sessions in Ghostty, check its current tabs and reuse verified connections.

For each requested session that still needs a tab:

1. Open a new Ghostty tab with the [authorized interaction channel](../SKILL.md#ghostty-interaction-channel).
   Refresh the window and tab list after creation, since the window ID can
   change. Match the current window by its established tabs, then confirm the
   fresh tab is selected and has a shell prompt. If a post-action observation
   times out, refresh the window and tab list. Continue in the new tab once its
   shell is ready. Retry creation only after confirming the first action did
   not create a tab.
2. Run the provider's attach command in that shell. For UU Remote, use
   `uuyc-cli lterm attach 'SESSION_NAME'` with the exact displayed session name.
   When pasting, verify that the command is in the selected shell before
   submitting it. If the session is gone, use the entry's recovery route for
   missing terminals.
3. Match the current Ghostty tab and terminal content to the intended session.
   For UU Remote, verify the live connection with `list-clients` on the running
   `uuyc-mux` socket. Read the socket path from the running server's `-S` argument
   and use the `uuyc-mux` binary bundled in the installed UU Remote app. Use
   `list-windows` on that socket to map tmux session names to display names.
   Match the [Ghostty terminal TTY](#current-native-observation-boundary) to the
   session's `#{client_tty}` from `list-clients` before counting it as verified.
   If the TTY match is unavailable, report the visible tab and the unverified
   connection. The UU roster can still show `detached` with a Ghostty client
   attached. If this Mac has a UU Remote runbook in `~/.claude/references/this-machine.md`,
   follow its socket discovery and readback commands.

Report the session names and where the verified tabs are visible in Ghostty.
Identify any requested session that still lacks a verified tab or connection.

## Move UU sessions to ordinary Ghostty tabs

1. While UU is running, save a UU-only bundle. Take the exact manifest path from
   the command output. The new local directory contains `restore.json` and up to
   1,000 lines of scrollback plus the visible screen per pane. It records current
   UUIDs, cwd, owner and unresolved processes separately. Check the pane count
   against the live roster and keep unresolved rows and ordinary shells in the
   accounting. The pane text is saved evidence. Exact-ID resume uses the original
   local CLI history. When UU has already stopped, use an earlier bundle or the
   appropriate indexed history reader to recover the original IDs.

   ```bash
   python3 <skill-dir>/scripts/ghostty_session.py snapshot-uu
   python3 <skill-dir>/scripts/ghostty_session.py plan-uu-move \
     --snapshot "$uu_manifest" --window-tab "$target_tab"
   ```

2. Set `target_tab` to the exact title of one existing tab that identifies the
   chosen window uniquely across Ghostty. Use `--only` and `--exclude` with exact or unambiguous ID
   prefixes to carry the user's current selection. The planner distinguishes UU
   processes from direct Ghostty sessions. Reuse `in_requested_window` rows and
   report any cwd mismatch. Locate `in_another_window` and
   `ghostty_window_unverified` rows before considering another launch. When
   the scripting dictionary cannot capture the window, confirm the anchor tab
   and current front window through the authorized Ghostty observation channel.
   If either still cannot be confirmed, keep tab placement unverified and
   pause window input. The original source process needs a live UU pane match.
   A terminal can reuse a TTY name after a pane closes.
3. For each `open_in_requested_window` row, rebind to the anchor immediately
   before creating the tab. Check the window again after creation, then check
   the selected tab has a fresh shell prompt. Submit the row's exact command
   into that shell. On a timeout, look for the new tab and process before
   retrying. If Claude asks whether to trust the home folder, read the actual
   path and the scope in the dialog. Select the session-only Yes option only
   when the user's authorization covers that prompt, then confirm that the
   dialog is gone. The suggested Claude command leaves permission mode to the
   installed client's normal configuration. For `command_unavailable`, check the
   saved argv and rebuild an ordinary resume command with the recorded ID and
   cwd. Use the same tab and history checks after opening it.
4. Verify each tab by joining its TTY to the original session UUID and reading
   its current cwd, then check the prior conversation and the normal client
   input prompt on screen. Report missing evidence per session. When the old
   UU process still has work in flight, let it finish. If the user agrees to
   open a direct tab before then, use it to inspect history and choose one
   process to send new input from after the in-flight work has settled. A
   direct resume runs in its Ghostty tab. A separately owned tmux server can
   keep a process running after its client disconnects. Verify process survival
   separately when testing UU exit.

## Locate already-open recovered tabs

When the user cannot find restored sessions, start with a fresh Kimi observation
of the target Ghostty windows and tab groups. Use the existing [TTY and session
binding](#current-native-observation-boundary) when titles are ambiguous. Count
distinct matching tabs in each observed window and label the observation time.
Report the current window title and recognizable tab names so the user can find
each group through Ghostty's Window menu. For a question about the whole set,
reconcile it against the same roster. In the same reply, identify the tabs by
window, name any sessions verified live without an observed Ghostty tab, and
account for the remaining sessions as absent or unverified within the checked
scope. Keep unchecked or ambiguously bound tabs explicit. A saved ID, a live
process or tmux client, and a tab in a particular Ghostty window each need their
own evidence.

For an authorized on-screen handoff, bring the identified window forward with
Kimi and independently verify which window is actually frontmost. If selecting
a representative tab changes Ghostty's window handle, get a fresh observation
before doing anything else. Report a selection only after native readback. A
readable-history or active-work claim still follows the
[corresponding checks](#verify-history-readiness-after-process-reconciliation).
Reopen only the sessions the user wants after
[reconciling the current set](#reconcile-the-current-wanted-set).

## Reconcile the current wanted set

Keep the pre-update manifest as capture evidence. Bind the requested restore set
to the user's latest selection, rather than requiring its count to equal the old
snapshot. After a user-run restore, recheck with the same explicit manifest.
If the user changes the selection, reconcile the updated set before retrying.
`PRESENT` proves a live recorded ID; `MISSING` means not observed running, with
cause unknown. Neither a matching count nor a matching cwd proves the visible
window, tab order or successful model requests.

Exclude an intentionally closed session only when its ID is explicitly identified
or a user-selected manifest supplies that exact set. A general statement that a
few tabs were closed does not identify which missing rows they were. Withdraw an
unsupported retry recommendation instead of diagnosing a crash from absence.
Keep an unidentified selection unknown; do not reopen it to satisfy a total.

```bash
# Apply the same explicitly identified exclusions to verification and restore:
python3 <skill-dir>/scripts/ghostty_session.py check --snapshot <manifest.json> --strict --exclude <closed-id>
python3 <skill-dir>/scripts/ghostty_session.py restore --snapshot <manifest.json> --all --exclude <closed-id> --dry-run
# After confirming the preview and foreground prerequisites, omit --dry-run.
```

`--exclude` accepts full IDs or unique prefixes. Unknown or ambiguous prefixes
fail before GUI input. Exclusions are invocation-local and never modify the
saved snapshot. Exit 1 from strict verification means a requested ID is not
observed, not that the user must restore it. Exit 0 covers only the selected AI
set; report captured ordinary terminals and unresolved TUIs separately. Their
recorded cwd and raw process evidence are not automatically replayed.

## Rotate an Antigravity (`agy`) tab after an account or quota switch

A running `agy` TUI pins both the Google account credentials and the `agy` binary
version that were active when that process launched. Signing into a different
Google account with fresh quota does **not** migrate already-open `agy` tabs:
those tabs keep failing with `Individual quota reached` or `0% remaining` until
restarted in a fresh process.

Never exit or close an active AI tab without authorization, and verify the tab is
idle (not mid-turn and not waiting on user confirmation of an outbound draft)
before rotating it.

1. **Freeze live binding before exiting the old process.**
   Run `ghostty_watch.py probe` joined with `ghostty_windows.capture_window_structure()`
   to record the exact `sid`, `cwd`, `window_id`, `terminal_id`, `tty`, surface
   `pid`, and displayed tab title / `name override` (no manual copy needed).
   Exit the old `agy` process cleanly by sending bound `Ctrl+C` twice via Ghostty
   native AppleScript (`send key "c" modifiers "control" to t`, checked against
   `terminal_id + tty + pid`) so the old process releases its
   `presence/<sid>.lock` flock without closing the tab. Verify with `ps -t <tty>`
   that only the shell remains.
2. **Open a new tab in the target window, restore its title, and resume under the new account.**
   Create a new native Ghostty tab via `ghostty_windows.open_restore_tab(command, cwd=..., window_id=..., selected_tab_id=..., tab_title=...)`
   (note that `window_id` asserts against Ghostty's `front window`, so ensure the
   target window is frontmost under foreground authorization, or omit `window_id`
   when creating in the current front window; `tab_title` sets `name override`).
   Pass `agy --conversation=<sid>` as `command` while preserving the original
   tab's recorded flags (include `--dangerously-skip-permissions` only when
   present in the original `cmdline`, or use the user's configured `agy` resume
   alias / `ghostty_session.restore_cmd` output) so the fresh process picks up
   the currently signed-in Google account and current `agy` binary without
   escalating permissions. Verify via `ps -t <new-tty>` and
   `ghostty_watch.py probe` that the new process owns `<sid>`.
3. **Rewind past the quota error and re-submit (`Escape × 2 → Up → Return → Return`).**
   When the conversation tail stopped on `Individual quota reached` / `0% remaining`,
   press `Escape` twice to open `Rewind Conversation (chat only)`.
   - The picker opens with the cursor on `> (current)` at the bottom. Press `Up`
     once to highlight the failed user prompt immediately above `(current)`, press
     `Return` to rewind chat history and pre-fill that prompt into the composer,
     confirm the pre-filled composer text, and press `Return` once more to submit
     it under the new account.
   - Do **not** send raw ANSI `ESC[A` (`\x1b[A`) to move up inside the picker: its
     leading `ESC` byte cancels the rewind dialog. Use real UI key events (such as
     Kimi computer use `pressKey({ keys: 'escape' / 'up' / 'return', activate: false })`).
   - Verify actual recovery via independent transcript/database readback (new
     steps in `transcript.jsonl` or updated state in `conversation_summaries.db`),
     never from keystroke return codes alone.

## Snapshot schema (output contract)

Use the [manual/reconstruction writer](../scripts/ghostty_session.py)
(`write_snapshot`, `cmd_reconstruct`, `classify`) and
[automatic writer](../scripts/ghostty_watch.py) for current fields, labels and
storage paths. Inspect the selected manifest itself; do not maintain a parallel
JSON schema excerpt or aggregate field catalogue in this SOP.

Users may hand-edit a snapshot (drop rows, edit cwd) before restore — it is
user data, not a locked contract.

New manifests keep source rows, not duplicate canonical lists or aggregate
counts. The writers and reader above own the format: terminal and retained
counts, ordinary-terminal subsets, automatic coverage/unobserved-liveness views
and change-comparison views are computed when needed. Legacy manifests remain
readable; the automatic reader checks legacy
canonical copies when present, and new writes omit them. Unique legacy
ordinary-terminal evidence without an inventory is preserved on reconstruction.
Frozen reopen commands remain capture evidence because their profile environment
may differ from the current mutable profile map.
Manual per-session liveness results remain historical measurements: collection
is not a simultaneous clock snapshot. Do not treat those results as current
process presence or readable-history acceptance.

Prefer invocation-local `--only`/`--exclude` for a changed restore selection so
the original evidence survives. `--expected-tabs <N>` adds `expected_tab_count`
from the user's observation; it is not a derived TTY/session count or proof of
window mapping. Unresolved TUIs and ordinary terminals are persisted even when
`sessions` is empty. Failed or empty process observations do not replace a useful backup.
Older manifests without these additive fields remain readable; their omitted
capture scope and ordinary-terminal coverage remain unknown. Reconstruction
preserves supplied capture metadata without treating it as newly observed.

Old snapshots need no migration. Reconstruction writes a separate new file,
leaving the latest pre-reboot snapshot intact; use `restore --snapshot <file> --all`
to open the full chosen set, rather than letting active-only selection omit
waiting/quota/dead/stale records. See the ordinary reconstruction route in SKILL.md
for dependency resolution and candidate-selection commands.
