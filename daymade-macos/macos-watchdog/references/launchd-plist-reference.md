# launchd plist Reference (macOS, verified Ventura+)

Field-level reference for watchdog plists. Scope: what a periodic or event-driven self-healing job needs — not the full launchd surface (sockets, MachServices).

## Domains and placement

| Kind | plist dir | Domain target | Context |
|---|---|---|---|
| LaunchAgent | `~/Library/LaunchAgents/` | `gui/$(id -u)` | User GUI session: can `open` apps/URL schemes, show notifications, read user TCC grants |
| LaunchDaemon | `/Library/LaunchDaemons/` | `system` (sudo) | Root (or `UserName`/`GroupName` override); no GUI session, no per-user TCC |

Label convention: reverse-DNS (`com.example.thermal-watch`). The label is the job's only handle — every `launchctl` verb targets it.

## Core keys

```xml
<key>Label</key>                <string>com.example.my-watch</string>
<key>ProgramArguments</key>     <array><string>/bin/bash</string><string>/ABS/path/to/script.sh</string><string>heal</string></array>
<key>RunAtLoad</key>            <false/>                 <!-- default: wait for trigger; set true only for KeepAlive daemons or bounded boot-recovery checks -->
```

Select a trigger through [the event workflow](event-driven-observers.md).
For an event-triggered job, omit the timer:

```xml
<key>WatchPaths</key><array><string>/ABS/PATH/TO/watched-dir</string></array>
```

For a justified periodic observer, use a timer instead:

```xml
<key>StartInterval</key><integer>300</integer>
```

Treat `WatchPaths` as a lossy launch hint; it supplies no event payload or
exactly-once queue. Apply the [event workflow's deployment and acceptance](event-driven-observers.md)
before relying on it. Do not infer quiet scheduling from `RunAtLoad` alone:
`KeepAlive` can also cause an initial launch.

- `ProgramArguments` element 0: absolute path to the executable (or `/bin/bash` + script path as element 1). PATH inheritance is not available — Homebrew binaries need their absolute path or an explicit `EnvironmentVariables/PATH`.
- Scripts need a shebang AND the execute bit; a missing `+x` fails silently (see Logging).
- ⚠️ **`plutil -replace ProgramArguments.0 -string X` does not replace index 0 — it APPENDS an element.** Measured: an existing `[daemon.sh]` became `[recorder.sh, daemon.sh]`, silently turning the original script into an *argument* of the new one (it kept working only because the wrapper ignored its args). To repoint a job, rewrite the whole array with `python3` + `plistlib` (or `plutil -remove` then `-insert`), then read it back with `plutil -p` before reloading.

### KeepAlive (respawn policy) — usually NOT what a periodic watchdog wants

`KeepAlive` turns a one-shot into a supervised service. For a StartInterval watchdog (runs, exits 0, sleeps), omit it entirely.

| Form | Effect |
|---|---|
| `KeepAlive: true` | Restart whenever the process exits, for any reason |
| `KeepAlive: { SuccessfulExit: false }` | Restart after non-zero exit; can also cause an initial launch |
| `KeepAlive: { NetworkState: true }` | Do not use as a reconnect signal: current `man launchd.plist` says it is no longer implemented |

### ThrottleInterval (respawn rate limit)

Minimum seconds between respawn attempts after an exit. Default 10.

- Guards against crash-loop storms: a `ThrottleInterval` of 1 with a crashing job produced 37 MB of identical error logs and, in another real incident, 30+ zombie processes because the port wasn't released before the respawn.
- **It is a fixed delay with no backoff**, and it only throttles *process respawn* — a job that runs, spams, and exits 0 is completely outside its reach. Escalating silence must be implemented in the script (see `quiet-watchdog-patterns.md` § auto-cooldown).

### AbandonProcessGroup (detached child survival across `bootout`)

Defaults to `false`. Unless explicitly set to `true`, `launchd` tracks every descendant process in the job's process group — even detached workers reparented to `PPID=1` after a wrapper exits `0` — and sends `SIGTERM`/`SIGKILL` to all of them on `launchctl bootout`.

- Do not assume `active count = 0` in `launchctl print` means `bootout` is safe for a launcher that spawns detached background workers. Inspect `ps` and the worker's own active/queue state, and cut over at natural idle (see `event-driven-observers.md` § Deployment SOP).
- Set `AbandonProcessGroup: true` only when detached child survival is an explicit, supervised design; leaving unsupervised orphans behind defeats process-group cleanup.

## Calendar deadlines and recovery

Apply this READ-DO check only to an already-authorized persistent calendar job with delivery deadlines. The task's operator and existing runner own recovery; reuse its due-time, acknowledgement and stop records rather than adding another scheduler or requiring a new state file per task.

Check the current host's `man launchd.plist`: `StartCalendarInterval` coalesces intervals missed during sleep into one wake event; this is not a guarantee of punctual execution while powered off or logged out. `RunAtLoad` launches once when loaded, defaults to false, and the manual discourages speculative startup work. Use it here only for a bounded due-state check at bootstrap/login, not an unconditional send or full historical replay.

1. Read the task's current authorization, STOP/cancel condition, next due time, last actual-output ACK and any pending/unknown delivery outcome. Compare `date +%s` with the due time converted to the same epoch using the task's declared timezone. Stop on cancellation; do not resend an ACKed round or one with unknown prior delivery. If not yet due, exit without sending. Missing state stays unknown.
2. If overdue, coalesce missed rounds into one catch-up decision under the existing task policy. Do not create a new schedule for an expired deadline or send one message per missed interval. A startup invocation only proves that the check ran.
3. Before the authorized catch-up, verify the currently available documented channel and exact intended target through their owning tool. An old successful canary does not establish current reachability. If the documented endpoint is unavailable, retain an explicit failure/unknown result; do not guess another socket, restart a shared service or blindly resend an unconfirmed attempt.
4. Separate the following evidence. Do not promote a lower layer into a higher one:

   | Layer | Required observation |
   |---|---|
   | Native job | Expected configuration readback, plus the completed native run's exit/failure evidence; registration or a process alone is insufficient |
   | Dispatch and consumption | The specific attempt's acceptance receipt **and** evidence that the exact target actually consumed it; a transport ACK alone is insufficient |
   | User result | The requested output actually delivered to the user; for a periodic report, the real report and its timestamp, not the reminder or canary |

5. Record the task's completion ACK only after the required user result, with its actual evidence and time. A later catch-up does not erase a missed deadline. To claim recovery, observe an authorized overdue bootstrap/login path through its required layers; when only configuration or startup passed, report those limits and the remaining delivery failure.

The native readback helper checks configuration only; it cannot enforce due/ACK policy or inspect user reports. The operator must inspect the owning task's records and actual output. Missing consumer evidence leaves that layer unverified.
Apply its [supported readback boundary](native-job-readback.md) before using a helper result as calendar-configuration evidence.

## Window collision check before adding a periodic job

Before scheduling a NEW periodic job, build the window table of existing jobs — not just start times, but *durations*, including jobs whose duration is unmeasured. Measured 2026-10-21: a weekly uv cache clean (123 G / millions of files; issue #9790 carries a '270 GB took hours' sample, local duration unmeasured = unknown) and a Docker prune were both first drafted into the same Sunday early-morning window — a heavy-IO collision caught only in review. Verify every assumed schedule against the live plist, not memory or folklore: the same review (adversarial VG#7) measured that one product's runtime backup actually runs *daily* 03:17, not "Sundays only" as assumed — a window table built from guessed schedules is worse than none. Stagger new heavy-IO jobs off existing windows and off the hour/half-hour marks; record each existing job's expected duration next to its start time, and write `unknown` where it has never been measured.

## Logging

```xml
<key>StandardOutPath</key>  <string>/ABS/PATH/TO/logs/my-watch.out.log</string>
<key>StandardErrorPath</key><string>/ABS/PATH/TO/logs/my-watch.err.log</string>
```

Without these, a failing job leaves no trace anywhere. launchd does not capture output by default. The script should additionally self-rotate its own application log (cap ~1 MB, keep 1 backup) — `Standard*Path` files only grow.

Inspect what launchd itself did with the job:

```bash
log show --predicate 'process == "launchd"' --last 15m | grep <label>
```

## Resource and environment control

| Key | Use |
|---|---|
| `Nice` (1-20) | Lower CPU priority for truly deferrable scans; avoid on monitors or deadline-bound jobs (high `Nice` delays startup under host load) |
| `LowPriorityIO: true` | Lower I/O priority for background scans; omit on central monitors, alert watchers, and interactive workbenches |
| `ProcessType` | Choose by responsiveness need: `Interactive` for local UI/workbench servers; `Standard` for central monitors, alert watchers, and core ops jobs; `Background` only for deferrable low-priority work (under heavy host load, `Background` + `LowPriorityIO` starves startup and triggers spurious timeouts) |
| `EnvironmentVariables` | Explicit env; launchd jobs do NOT inherit the user's shell env (a watchdog that reads proxy vars from ~/.zprofile works interactively and fails under launchd) |
| `WorkingDirectory` | Pin cwd if the script uses relative paths |
| `UserName`/`GroupName` | (LaunchDaemon only) run as a non-root user |

### Fail-closed alert guards and child-CLI starvation under Background QoS

`ProcessType: Background` (`PRI=4`) combined with `Nice` (e.g., `10`) and `LowPriorityIO: true` is inherited by every child subprocess spawned by the LaunchAgent (cloud CLIs, HTTP probes, log parsers). When host load spikes well above core count (`load1 >> cores`), `PRI=4` processes can receive only ~0.01s of CPU time across a 20s wall window — causing sub-second interactive CLI probes to hit `TimeoutExpired` and CPU-bound log parsing (such as `strptime` over thousands of lines) to stall past staleness thresholds, manufacturing false fail-closed outages at the exact moment host pressure peaks.

For fail-closed monitors, runaway/load guards, SLA alert watchers, and scheduled jobs invoking large Go or native CLIs (tens of megabytes):

- Set `ProcessType: Standard` and omit `Nice` and `LowPriorityIO`. Even on an unloaded host without `Nice` or `LowPriorityIO`, `ProcessType: Background` (`PRIO_DARWIN_BG` I/O and dyld throttling) can stall large native/Go binaries inside `dyld4::prepare` image loading past 60s child timeouts while the exact same command finishes in under 2s interactively.
- When a child CLI hangs only under `launchd`, take `sample <child-pid> 1` before raising timeouts to check whether the main thread is parked in `dyld4::prepare` under Background QoS.
- Optimize hot-path log parsing (use cheap prefix prefiltering plus `datetime.fromisoformat` instead of repeated `strptime` calls).
- Verify live scheduling priority and real execution after reload with `ps -o pid,pri,ni,stat -p <pid>` (expect normal `PRI >= 20` — e.g., `PRI=20`–`31` — and `NI=0`, rather than `PRI=4`), `sysctl -n vm.loadavg`, and a native `launchctl kickstart` run; do not rely on `plutil -p` or an interactive shell run alone.

### External-volume preflight under Background QoS

When a LaunchAgent uses `ProcessType: Background`, `LowPriorityIO: true`, and a positive `Nice` value alongside an external-volume metadata check (such as `diskutil info -plist <mount>`), even a mounted warm drive responds several times slower than in an interactive shell, and HDD spin-up or disk contention routinely exceeds short 5–10s timeouts. Keep every fail-closed volume identity check unchanged (UUID, mount point, internal-disk rejection, writability, device ID), raise the metadata probe timeout (for example, 25s) with at most one bounded retry strictly on timeout (non-timeout failures remain fail-fast), and verify timing under equivalent throttling (`nice -n 10 taskpolicy -b`) or a real `launchctl kickstart` rather than interactive shell latency.

### Headless Mac domains (`Bootstrap failed: 125`)

On a remote headless Mac without an active graphical console login, `launchctl bootstrap gui/<uid>` exits with `125: Domain does not support specified action`. Inspect the active domain first (`launchctl print user/<uid>/<label>`); when no `gui/<uid>` domain exists, load into `user/<uid>` (or `launchctl load -w <plist>` where supported by the host), then verify the job's real listener or output rather than treating exit status alone as proof.

### Dedicated SSH port-forwarding LaunchAgents

Always pass `-o ControlMaster=no -o ControlPath=none` in `ProgramArguments` for a LaunchAgent that owns an `-L` port forward. Without it, the launched `ssh` process can attach its forward to an existing shared SSH ControlMaster socket and exit `0`, stripping PID ownership from launchd. To reclaim a misattached forward without terminating the shared ControlMaster or other sessions riding it, cancel only that forward (`ssh -S <control-socket> -O cancel -L <bind:port:host:port> <target>`), then reload the hardened plist and verify listener PID ownership.

## TCC / permissions under launchd

When a LaunchAgent can read protected files interactively but fails under launchd, inspect the
actual TCC requester and any existing grant through `daymade-macos:macos-permissions`.
Its automated Full Disk Access route owns the repair and background readback; its `uv`
attribution reference records the observed case. Do not infer the
requester from the dialog title or assume every unsigned binary behaves like that case.

## launchctl lifecycle

Follow [Deploy](../SKILL.md#deploy-mechanics-that-bite) for loading, reloading
and requesting an owned idle run; follow
[Stop semantics](../SKILL.md#stop-semantics-the-deprecated-trap) for removing or
persistently disabling a job. Those procedures own the authorization and
active-work checks.

For a system daemon, bootstrap in the system domain:
`sudo launchctl bootstrap system <plist>`.

## Verification commands

Before declaring a plist edit active, run `scripts/inspect_native_job.py` with
the exact expected plist and follow `native-job-readback.md`. Require explicit
job ENV and configured argv/path matches; do not use a first-match regex over
the whole `launchctl print` output. Apply the scheduling checks in
[native readback](native-job-readback.md), including absent expected keys.
Verify completed work separately.

```bash
plutil -lint <plist>                        # syntax
plutil -p <plist>                           # effective contents (catches type errors)
launchctl list | grep <label>               # loaded + last exit status
stat -f '%SB' <plist>                       # plist birth time (when this watchdog was installed)
log show --predicate 'process == "launchd"' --last 15m | grep <label>
```
