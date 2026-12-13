# TCC Mechanics

The general-purpose reference behind `../SKILL.md`. Load when you need the full service catalog,
the database schema, grant-value semantics, `tccutil`, or the SIP/Full-Disk-Access bootstrap.
This is mechanism; `uv-fda-trap.md` records an applied case.

## What TCC is

TCC is macOS's per-app, per-resource privacy layer. When a process touches contacts, the screen,
the mic, keystrokes to another app, or protected files, the request goes through TCC, which either
(1) finds an existing grant and silently allows/denies, or (2) has no grant and shows a system
prompt, recording the answer. A recorded grant persists across reboots until revoked in System
Settings or reset with `tccutil`.

The **silent denial** is the diagnostic trap: an app that used to work stops, the user never saw a
prompt, and the API just returns "not permitted". The app says "feature unavailable" with no clue
that TCC is why.

## Database locations

```
~/Library/Application Support/com.apple.TCC/TCC.db    per-user grants
/Library/Application Support/com.apple.TCC/TCC.db     system-wide grants (needs sudo)
```

Both are SQLite. Both are protected — the reading process itself needs Full Disk Access (see SIP
below). To grant FDA to your terminal: System Settings → Privacy & Security → Full Disk Access →
`+` → add `/Applications/Utilities/Terminal.app` (or Ghostty/iTerm), then verify the protected
read. If macOS requires a relaunch, preserve open work and follow the
[request lifecycle](../SKILL.md#after-a-grant-or-reset); do not quit a shared terminal blindly.
For a Full Disk Access check, use the **system** database; the tested Mac's `uv` grant was there.
The user-database examples below do not establish FDA state.

## Service catalog

Every grant is a `(service, client)` pair. Service strings start with `kTCCService`. Full catalog:

| Service string | Gates | System Settings pane |
|---|---|---|
| `kTCCServiceScreenCapture` | Screen recording, `screencapture` | Screen Recording |
| `kTCCServiceMicrophone` | Audio input | Microphone |
| `kTCCServiceCamera` | Video input | Camera |
| `kTCCServiceAccessibility` | Synthetic input, control other apps | Accessibility |
| `kTCCServicePostEvent` | Synthetic input events | (part of Accessibility) |
| `kTCCServiceListenEvent` | Listen to global input events | Input Monitoring |
| `kTCCServiceAppleEvents` | Control another app via AppleScript | Automation |
| `kTCCServiceSystemPolicyAllFiles` | Read all files (backup, Time Machine) | Full Disk Access |
| `kTCCServiceDeveloperTool` | Run unsigned / not-yet-notarized binaries | Developer Tools |
| `kTCCServiceSystemPolicyDesktopFolder` | Desktop | Files & Folders → Desktop |
| `kTCCServiceSystemPolicyDocumentsFolder` | Documents | Files & Folders → Documents |
| `kTCCServiceSystemPolicyDownloadsFolder` | Downloads | Files & Folders → Downloads |
| `kTCCServiceSystemPolicyRemovableVolumes` | External volumes | Files & Folders → Removable Volumes |
| `kTCCServiceSystemPolicyNetworkVolumes` | Network mounts | Files & Folders → Network Volumes |
| `kTCCServiceFileProviderDomain` | File-provider extensions | (none — system) |
| `kTCCServiceUbiquity` | iCloud Drive sync | (managed by iCloud) |
| `kTCCServicePhotos` / `ContactsFull` / `ContactsLimited` | Photos / all / limited contacts | respective panes |
| `kTCCServiceCalendar` / `Reminders` | Calendar / Reminders | respective panes |
| `kTCCServiceMediaLibrary` | Apple Music library | Media & Apple Music |
| `kTCCServiceSpeechRecognition` | On-device speech recognition | Speech Recognition |
| `kTCCServiceMotion` | Motion / fitness data | Motion & Fitness |
| `kTCCServiceLocation` | Geolocation | Location Services (separate UI) |

`kTCCServiceDeveloperTool` matters for the unsigned-binary family: an unsigned executable that
macOS has never run before can be unblocked by a one-time Developer Tools grant (System Settings →
Privacy & Security → Developer Tools), which is sometimes a cleaner fix than Full Disk Access.

## Removable-volume denial fingerprint

A removable-volume TCC wall reads differently from a per-file or per-app wall, and the
fingerprint decides the fix before any System Settings click (2026-12-06, Ghostty/WD4T incident):

- **Fingerprint**: path lookup still works (an explicit `stat` of a named path succeeds) while
  readdir, write and even `xattr -l` all fail `Operation not permitted` — and **every external
  volume denies at once** while the volume itself mounts clean (APFS, `noowners`, not read-only).
  Rule out the host sandbox first by comparing sandboxed vs unsandboxed probes: identical EPERM
  under both means system TCC, not the agent host's sandbox.
- **Cheap attribution**: walk the ancestor chain with `ps -o pid=,ppid=,comm=` from `$$` up to
  launchd — the GUI app at the top is the grant subject. Prefer this over TCC log queries:
  `log show` with a TCC predicate can return zero hits without proving absence (instrument
  limitation; the "0 hits" rule in SKILL.md applies).
- **Fix**: System Settings → Privacy & Security → Files & Folders → <hosting app> → Removable
  Volumes (or Full Disk Access). A stuck record resets by toggling off→on.
- **Side effect at the grant-flip moment**: sessions racing the flip leave zero-byte residue
  files in tool tmp dirs (e.g. git-lfs `tmp/`); safe to delete after confirming no git-lfs
  process is in flight.

### Unlinked running CLI executable (`Code=5` Attribution Chain failure)

A self-updating CLI binary can trigger simultaneous `Operation not permitted` failures across
long-lived sessions on `/Volumes/<ExternalVolume>` (or other TCC-protected paths) while a
brand-new tab in the exact same terminal works normally. This is often misdiagnosed as an
external-volume remount or an application sandbox.

- **Root mechanism**: When an in-place auto-updater renames the running executable to
  `<bin>.<timestamp>.old` and subsequently calls `unlink()`/`os.Remove()` (either immediately or on
  the next update check) while existing sessions are still running that inode, `lsof -p <pid>`
  shows the process's `txt` path pointing to a deleted `.old` file. Whenever macOS flushes the
  kernel TCC cache (`[com.apple.TCC:cache] CLEAR: kTCCServiceSystemPolicyAllFiles` — triggered by
  any `TCC.db` edit or cache expiry), `tccd` cannot resolve the accessing binary on disk and fails
  with `Code=2 "missing 'auth_value' in reply message"` / `Code=5 "server error: Failed to create
  Attribution Chain from message."` — **even when the hosting terminal app already holds Full Disk
  Access (`auth_value = 2`)**. A fresh terminal tab or an intact on-disk child process (`zsh`,
  `python3`) still succeeds because both the accessing binary and the responsible terminal exist on
  disk.
- **Discrimination probes (rule out false causes first)**:
  - Use `/usr/bin/log show` (in `zsh`, bare `log` is a shell builtin that fails with `too many arguments`).
  - Rule out a disk remount via `diskarbitrationd` logs and `lsof /Volumes/<ExternalVolume>` (long-lived open FDs prove the volume never unmounted).
  - Rule out an app sandbox via `sandbox_check(pid, None, 0)` (returns `0` when unsandboxed).
  - Confirm unlinked binaries via `lsof -c <cli> | awk '$4=="txt"'` and check whether the mapped path still exists on disk.
- **Immediate hemostasis without killing live sessions**:
  - Grant Team-ID-pinned Full Disk Access (`kTCCServiceSystemPolicyAllFiles`) to every active
    terminal host. When macOS prompts `"<App> will not have full disk access until it is quit."`,
    click **`Later`** (never `Quit & Reopen`) so running sessions survive.
  - Because `TCC.db` edits broadcast `[com.apple.TCC:cache] CLEAR`, run an intact on-disk child
    subprocess (e.g. `ls` / `python3`) touching `/Volumes/<ExternalVolume>` under that terminal so
    the intact child satisfies TCC; legacy unlinked CLI sessions become fully immune once they
    naturally finish and reopen onto an on-disk binary.
- **Permanent prevention without disabling auto-updates**:
  - If the CLI resolves its update target via `os.Executable()` and skips self-update when
    `filepath.Dir(os.Executable())` is read-only, place a lightweight versioned launcher ahead of
    the canonical binary in `PATH`: APFS zero-copy clone (`cp -c`, preserving code signature and
    using zero extra blocks) the canonical binary into an immutable `0555` version directory
    (`<store>/versions/<ver>/<cli>`) and `exec` it, while keeping the canonical binary writable and
    forwarding background update checks / explicit `update` commands to the canonical binary. Every
    running session stays backed by an intact on-disk signed executable across future upgrades.

### Non-interactive launchd removable-volume hang

Unlike an interactive terminal (which returns `EPERM` immediately when its hosting app lacks
Removable Volumes access), a non-interactive `launchd` service that calls `open()` on a file under
`/Volumes/<ExternalVolume>` — often unexpectedly through a home-directory symlink — can block
silently in kernel `__open` waiting on a TCC authorization path that no user session answers,
hanging until the parent service kills it on timeout (`SIGKILL`).

- **Fingerprint**: the exact same command succeeds in milliseconds from an interactive terminal
  (whose hosting app already holds Removable Volumes or FDA), while the `launchd` consumer
  repeatedly hits timeout with near-zero CPU time. Confirm by running `sample <pid> 1` while the
  child is hung (leaf syscall frame stuck in `__open` with no active child subprocess) and checking
  symlink targets on the accessed paths.
- **Preferred fix (avoid external-volume opens in read-only daemons)**: before granting broad
  Full Disk Access to a background service or interpreter, check whether the daemon actually needs
  files on `/Volumes/*`. For read-only health aggregators or status readers, reject external-volume
  targets up front by walking path components with `os.path.islink()` and `os.readlink()` (with a
  bounded hop limit) **without calling `open()`, `stat()`, or `realpath()` on `/Volumes/*`**, and
  fall back to equivalent boot-volume local logs or receipts. Grant Removable Volumes / FDA only
  when the daemon genuinely owns external-volume data.

## Schema (stable core of the `access` table)

```sql
service      TEXT    -- kTCCService* string
client       TEXT    -- bundle ID, or absolute path for unsigned binaries
client_type  INTEGER -- 0 = bundle ID, 1 = absolute path
auth_value   INTEGER -- 0=deny, 1=unknown, 2=allow, 3=limited
auth_reason  INTEGER -- why it was set (see below)
csreq        BLOB    -- code-signature requirement
last_modified INTEGER -- unix epoch
-- newer macOS adds columns; the above is the stable core
```

`client_type` identifies the client representation: `1` is a path and `0` is a bundle ID.
It does not prove update continuity. Also inspect the recorded `csreq` when readable:
a replacement at the same path and bundle ID may no longer satisfy that code requirement.

`auth_reason` values:
- `0` = not set
- `1` = error (something went wrong, default-deny)
- `2` = user denied at prompt
- `3` = user consent (granted at a prompt)
- `4` = system set
- `5` = **service policy** — the decision came from a policy, not a user choice. Identify the
  effective requester and launch context before choosing a repair; the observed `uv`
  LaunchAgent worked after an FDA grant to `uv` (see `uv-fda-trap.md`).
- `6` = MDM policy — forced by a configuration profile, not user-revocable without removing it.

## auth_value semantics

| Value | Meaning |
|---|---|
| `0` | **Denied** for the queried service/client decision; does not establish the cause of another operation's failure. |
| `1` | Unknown / not yet asked. Next request triggers a prompt. |
| `2` | **Allowed** for the queried service/client in that database; the actual operation still needs readback. |
| `3` | Limited (partial Photos/album access and similar). |

## Correlate preflight and grant evidence

The executing agent interprets these signals against the named operation before choosing a
permission repair:

- Match the request identifier when available, exact client and attribution chain, service,
  and time window to the failing operation. Nearby log lines or another client's grant do
  not establish that operation's decision.
- Treat `preflight=yes` as a permission check, not proof that the protected operation was
  attempted and denied. An AllFiles preflight with `authValue=0` reports no authorization
  for that check; it does not establish a Network Volumes denial or a need for FDA.
- Keep per-user and system database results separate. An allowed Network Volumes row in
  the per-user database neither establishes an AllFiles grant in the system database nor
  proves a network-file read succeeded. Record which database and service each row describes.
- Use the original operation's readback, actual requester, execution context and expected
  content. An empty result where content was expected, or a timeout, is not success. Collect
  only missing requester/context, terminal-result or correlated TCC evidence; a new read is
  warranted only if it can fill that gap, with a bounded deadline. Once the exact correlated
  read remains unexplained, retain **cause unknown**, stop the permission-repair branch and
  test a different cause. Do not add FDA, change permissions or repeat an unchanged read
  from the preflight or grant row alone.

**Illustrative counterexample:** `com.example.reader` has a per-user Network Volumes allow
row, an AllFiles preflight reports `authValue=0`, and reading a known nonempty file at
`/Volumes/ExampleShare/sample.txt` times out. Neither "FDA denied the read" nor "access
works" follows. Reuse that attempt's result and TCC records; the next discriminating probe
collects only missing request/client/service/time or terminal-result evidence. If that exact
read is already correlated and remains unexplained, keep the cause unknown and investigate
another cause without repeating the same timeout or changing permissions.

## Reading TCC.db

```bash
# Allowed entries in the per-user database
sqlite3 "$HOME/Library/Application Support/com.apple.TCC/TCC.db" \
  "SELECT service, client, datetime(last_modified,'unixepoch') FROM access WHERE auth_value = 2"

# Denied entries in the per-user database
sqlite3 "$HOME/Library/Application Support/com.apple.TCC/TCC.db" \
  "SELECT service, client, datetime(last_modified,'unixepoch') FROM access WHERE auth_value = 0"

# A specific app's grants
sqlite3 "$HOME/Library/Application Support/com.apple.TCC/TCC.db" \
  "SELECT service, auth_value FROM access WHERE client = 'com.example.app'"

# Full Disk Access for an exact binary path (replace the path with the real TCC client)
sudo -n sqlite3 '/Library/Application Support/com.apple.TCC/TCC.db' \
  "SELECT client, auth_value FROM access WHERE service='kTCCServiceSystemPolicyAllFiles' AND client='/absolute/path/to/bin';"
```

The system DB needs `sudo`; both databases need the reading process to hold FDA. If the query
cannot read the database, grant state is unknown and the job's protected read remains decisive.

## Signed-app replacement with an enabled but ineffective grant

Use this branch when a rebuilt/re-signed app still fails its original protected
operation although its permission row is enabled. Do not infer this cause from
the switch alone or apply it to a request that now succeeds.

1. Bind the running requester to its PID, installed bundle/executable path and
   bundle ID; distinguish an old running instance or helper from the replacement.
   Inspect the installed signature with `codesign -dv --verbose=4 <exact-app-path>`
   and its designated requirement with `codesign -dr - <exact-app-path>`.
2. Correlate the failing operation with the affected service/client. If already
   readable, inspect that exact TCC row including `client_type`, `auth_value` and
   `csreq`; decode the requirement through a permitted read-only tool if needed.
   Compare what the stored requirement accepts with the installed code, not just
   two differently printed strings. Apple's [code-signing requirements](https://developer.apple.com/documentation/Technotes/tn3127-inside-code-signing-requirements)
   explain why development and distribution signing can produce different requirements.
   If the database or requirement cannot be read, retain that uncertainty; do not
   add FDA merely to obtain this optional diagnostic or call the mismatch proven.
3. When evidence establishes a stale requirement for this exact app/service,
   preserve the application's work, then use the permitted System Settings UI to
   remove only that stale row and add the exact installed `.app` again. On a
   current system, inspect the actual pane and controls rather than relying on
   an older Accessibility label. Apple's [Accessibility permission guide](https://support.apple.com/guide/mac-help/allow-accessibility-apps-to-access-your-mac-mh43185/mac)
   documents adding the selected app. If a toggle leaves the operation failing
   and the old requirement unchanged, stop repeating it. Read back the
   removal/re-addition independently: the visible list can itself be stale.
4. If the host refuses control of an authentication service, leave only that
   protected action to the user through the trusted system prompt; never request
   or persist their password in chat. Resume with fresh state after they return.
   Do not switch input channels to bypass the refusal.
5. Repeat the original protected operation through the verified requester and
   follow [the request lifecycle](../SKILL.md#after-a-grant-or-reset) if a relaunch
   is necessary. Stop on that operation's success; the new row or enabled switch
   is supporting evidence only. Preserve other apps' grants; do not write TCC.db
   or perform a global reset for this repair.

Observed boundary: replacing a Developer ID build with an ad hoc local build at
the same bundle ID/path left an Accessibility switch on and an old signer-bound
`csreq` in place. Removing and adding the installed bundle
restored actual window control. This does not imply every update needs reauthorization.

## Resetting grants — `tccutil`

`tccutil` sets a `(service, client)` pair back to Unknown (`1`), so the next request prompts again.
This is the correct fix for "Slack lost Screen Recording after an update":

```bash
tccutil reset ScreenCapture com.tinyspeck.slackmacgap   # by service + bundle ID
tccutil reset All com.tinyspeck.slackmacgap             # all services for one app (rare)
tccutil reset ScreenCapture                             # nuclear: all apps for one service
```

`tccutil` uses a service-name shorthand that strips the `kTCCService` prefix:

| Full service string | tccutil shorthand |
|---|---|
| `kTCCServiceScreenCapture` | `ScreenCapture` |
| `kTCCServiceMicrophone` | `Microphone` |
| `kTCCServiceCamera` | `Camera` |
| `kTCCServiceAccessibility` | `Accessibility` |
| `kTCCServiceAppleEvents` | `AppleEvents` |
| `kTCCServiceSystemPolicyAllFiles` | `SystemPolicyAllFiles` |

After `reset`, trigger a new request for the affected resource. If the application needs
a relaunch to make that request, follow the [request lifecycle](../SKILL.md#after-a-grant-or-reset)
and its process-ownership boundary before restarting it.

## SIP and the FDA bootstrap

The system TCC.db is **read-only under SIP**: `sqlite3 ... "insert ..."` fails with
`attempt to write a readonly database`. You **cannot grant or edit a permission from the command
line** — authorization goes through the GUI (System Settings) only. `tccutil reset` is the only
sanctioned way to clear a grant from the shell. TCC.db is for *reading* state.

Check SIP status: `csrutil status` (expect "enabled"). **Do not disable SIP** on a production Mac
just to edit TCC.db.

There is a bootstrap problem: reading TCC.db (to diagnose a permission) itself needs Full Disk
Access for the reading process. Grant FDA to your terminal first, then it can read both DBs.

## Common failure modes

- **"App can't record my screen" after a macOS update**: the grant drifted to Unknown/Denied.
  Fix: toggle the app OFF then ON in Screen Recording, or `tccutil reset ScreenCapture <bundle-id>`
  then verify capture; follow the [request lifecycle](../SKILL.md#after-a-grant-or-reset)
  if the application requires a relaunch.
- **Automation grant won't stick**: `kTCCServiceAppleEvents` needs a grant on **both** the
  controller AND the target app. Granting only the controller is the classic miss. Separately, a
  Hardened-Runtime binary missing the `com.apple.security.automation.apple-events` entitlement
  blocks Apple Events from its whole child tree — a code-signing issue, not a TCC grant.
- **Terminal can't read TCC.db**: the terminal lacks FDA — see the bootstrap above.
- **A prompt that reappears every run / every update**: the grant may be keyed to a path that changed.
  See `uv-fda-trap.md` for the observed launchd + unsigned-binary case.
- **An uninstalled app still appears in Privacy & Security**: the TCC entry persists after removal.
  Click `-` in the System Settings list, or `tccutil reset` on its bundle ID.
- **`tccutil reset` doesn't reprompt**: reset sets Unknown but the app must re-request the
  affected resource; relaunch only if needed, under the request lifecycle above.
- **MDM-managed grants**: `auth_reason = 6` means forced by a configuration profile, not
  user-revocable without removing the profile.
