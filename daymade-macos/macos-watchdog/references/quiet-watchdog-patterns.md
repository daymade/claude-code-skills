# Quiet-Watchdog Patterns

Design patterns for the contract clauses in SKILL.md, each with the sanitized war story that produced it. Every story is real; identifiers are generalized (the lesson transfers, the names don't).

## Pattern 1: Premise-state self-check

**Pattern.** First lines of every run: test the premise. Not holding → `exit 0` silently. The check must be *state*, not *schedule* — "I was told to run" is not evidence the job is still needed.

**War story.** A watcher existed to detect "config has switched back to main." The switch happened; the watcher kept firing every interval for 2 hours, sending 3 notifications that all asserted the switch had NOT happened — because the notification text was a fixed string written when the watcher was created, and nothing re-read the actual state. Fix: premise check at script start (`=main → self-stop, no notice`); notification text generated from the live state, never from a frozen template. The lifecycle of a monitor binds to its premise state — `launchctl disable` from a human is symptom relief, not the mechanism.

## Pattern 2: Patient mode

**Pattern.** Split *detection* from *disruption*. Detection runs honestly every cycle. The disruptive action (reconnect, restart, force-refresh) fires only after the dead state persists across N consecutive cycles, counted in a state file with a staleness window (a counter from before a sleep/wake gap doesn't count).

**Why.** The failure mode that trains people to ignore a watchdog is the false-positive *action*, not the false-positive *log line*. One measured chain oscillated: bad phases self-recovered in ≤3 minutes, and force-reconnect was never what fixed it — the chain recovered even right after the watchdog logged "all levels exhausted." Disruptive heal on a self-limiting blip is net-harmful: it force-drops connections that would have cleared themselves.

**Calibration.** Measure your system's self-recovery window first (run a passive sampler for a few hours — count how long bad phases actually last), then set N so N×interval comfortably exceeds the window. N=2 at 5-min interval for a ≤3-min window.

**Breadth is a second calibration, not a corollary of N.** When the trigger aggregates several independent sources into one verdict, the cross-source agreement fraction needs its own calibration pass — it is not automatically right just because N was calibrated. War story: a 9-source collection-health gate defaulted to requiring all 9 sources failing (the intuitive "obviously broken" bar); the real incident it existed to catch held steady at 6/9 failing on every check, so the all-or-nothing gate silently read "healthy" through the entire episode. Recalibrating against that same real incident data (not a hypothetical) to a ≥60%-of-sources-failing threshold caught it; three synthetic fixtures at 0%, 11%, and 100% failing then confirmed the new threshold still tolerated one lone flaky source without alerting.

## Pattern 3: Escalating auto-cooldown

**Pattern.** When the full remediation ladder fails, record an exhausted round and stand down for an escalating tier (e.g. 30 min → 2 h → 6 h). During cool-down: no probes, no remediation, no notifications, entry logged. On expiry: one retry round. Success clears the counter; failure advances the tier.

**Cleanup is not a future round.** Auto cool-down may suppress the next probe/remediation, but must not suppress restoration promised by the round that just failed. Save the exact target identity and original state before the first disruptive action; restore only a service that was originally connected and that this round interrupted. Manual pause, user quit and later user intent still prohibit action. An originally disconnected service must stay disconnected. Independently read back restoration instead of treating the cleanup command's return as proof.

**War story.** A proxy-repair watchdog's ladder ended with `notify "all failed, needs human"` and **did not reset its dead counter**. Next cycle the counter still exceeded the patient threshold → full ladder again → notify again. On an unfixable network (real-IP reachable, domain path hijacked — a captive portal the watchdog cannot fix), this re-ran the entire ladder plus a chat notification every 5 minutes forever, each round re-launching the proxy app to the foreground. The user's report: "it keeps opening the app; I quit it and it comes back." `ThrottleInterval` cannot fix this — the job exits 0 every time; the spam is application-level, so the silence must be too.

**Implementation.** `scripts/watchdog-cooldown.sh` — source and wire these call sites: gate at entry (`paused_any`), record on ladder exhaustion (`record_exhausted`), clear on real heal (`clear_exhausted`). Manual `pause`/`resume` subcommands included as the human override.

## Pattern 4: Never resurrect a user-quit app

**Pattern.** Any remediation that invokes a GUI app (URL scheme, `open -a`, AppleScript activate) goes through a gate:

```bash
sr_open() {  # name yours after the target
    paused_any && return 1
    pgrep -x "$TARGET_PROCESS" >/dev/null 2>&1 || return 1   # user quit: do NOT relaunch
    open -g "$1"                                             # -g: never steal foreground
}
```

**Why both halves.** `open <url-scheme>` launches the app when it isn't running — the watchdog becomes the resurrector the user fights. And `open` without `-g` foregrounds the app even when it was already running, so every remediation cycle pops a window. Cleanup traps (`trap … EXIT`) that "ensure connected on abort" must pass the same gate — the trap fires exactly when the user may have just quit the app to make the loop stop.

## Pattern 5: Health checks certify only the plane they probe

**Pattern.** Enumerate the traffic planes your watchdog's service carries (proxied vs direct, read vs write, control vs data) and probe each one. "Healthy" must name the plane: `proxy-plane=ok direct-plane=dead`.

**Return and notification semantics are part of the probe.** A helper that verifies a second plane must return an explicit result to its caller; a failed DIRECT heal cannot fall through to an unqualified `healthy`, `recovered`, or `failure state cleared` message. If the failed heal just recreated an exhausted/cool-down state, the same round must report that state rather than claiming it was cleared. Cover both the ordinary healthy path and the automatic-recovery path with a `proxy OK + DIRECT fail` fixture.

**War story.** A proxy watchdog probed only `google.com/generate_204` through the tunnel. The tunnel's domestic-direct forwarding plane broke for 2+ hours while the proxied plane stayed healthy — domestic domains all failed TLS while overseas traffic flowed. The watchdog logged "Proxy already healthy" through the entire outage. Second story, same shape: the chain intermittently *dropped* ~40-50% of connections instead of dying, so a single probe passed ~60% of the time during a real outage — fixed by N=8 samples requiring ≥6 successes per cycle. A green check certifies the path it probed, at the rate it probed, nothing more.

## Pattern 6: Batch loops throttle by default

**Pattern.** Any watchdog that spawns work in a loop (replays, fuzzing, batch scans, batch API calls) takes batch-size / interval / concurrency caps as first-class parameters with conservative defaults. Ask when writing the loop: "how many new processes/requests/files per second × how long will this run?"

**War story.** A perfectly correct hook-replay test ran with no throttle: fork 1,041/sec for 7 minutes, die temperature 83.1 °C, and a system policy daemon became the day's top CPU consumer from the fallout. The test logic was right; to the machine, an unthrottled loop and a fork bomb are the same thing. The inverse diagnostic habit too: when a machine runs hot, ask "is some test/batch running unthrottled?" before hunting runaway processes.

## Pattern 7: A green success log is not a health signal

**Pattern.** A job that prints its success line *only after every step succeeded* (the `set -e` shape) leaves no trace at all on a failed pass. So the freshness of its success log says nothing about the last pass — only that *some* pass succeeded recently. The health judgement has to come from the failure path: does an err.log / failure-state file / last-exit status exist, and does anything read it? `launchctl list` gives only the **last** exit code and a run count, never an exit-code history — that history lives in the log.

**War story.** A 300-second marketplace-sync daemon showed five simultaneous green signals — 4204 lines of `source-sync verified` at that moment, out.log mtime one minute old, `LastExitStatus=0`, plist on disk, job registered in `launchctl print` — while `source-sync.err.log` held 137 tracebacks from five distinct root causes. The failing passes wrote nothing whatsoever, so every freshness signal stayed green. What exposed it was counting the tracebacks, not reading the success log. (The log keeps growing on its 300-second beat, so read that count as a snapshot, not a constant.)

## Pattern 8: A stale failure signal is history, not current state

**Pattern.** `launchctl`'s LastExitStatus is the *most recent* exit, not the current one. An err.log whose last line predates the current instance's start is the previous incarnation's tail — typically `ThrottleInterval` retry noise — not a live failure. Judge health by *relative* freshness: err.log mtime frozen in the past while `ps -o etime` keeps growing = healthy; only err.log lines newer than the current instance's start warrant diagnosis. Before calling a port/listener a conflict, verify the holder's identity: compare the remote listener's process start with the local client's start — if they align to the second, the "squatter" is the job's own live session. When logs cross machines, convert timezones first (m6-0 logs at -0700, 15 h behind).

**War story.** 2026-10-21, during a 100%-full disk emergency, two relays showed `last-exit 255` plus old err.log tracebacks and were one `kickstart` away from being "repaired". Recheck showed the 18084 listener was the relay's own current session (remote sshd-session started 01:12:21, local relay 01:12:20, second-aligned); the err.log's last line was written 60 s before the current instance started, then silent for 19 h 46 m. m6-0 was isomorphic (failure log frozen at the MacBook offline window; current instance stable 20 h+). Disposition: report, do not act — a kickstart would have cut two forwards that had been stable for 19-21 hours and manufactured a real second incident inside the emergency. Pattern 7 covers success-side silence (green log ≠ health); this pattern is its mirror: a stale *failure* signal is not a current fault.

## Pattern 9: Terminal phase is sticky across heartbeats

**Pattern.** A periodic worker must not publish a transient healthy phase at the start of a cycle. Set `observing`/`healthy` only after the whole cycle completes successfully. Heartbeats may refresh `observed_unix`, but they must not clear the previous terminal error or phase. Consumers likewise require a new completed successful cycle before writing `recovered`; a fresh timestamp alone is not recovery.

**Why.** A producer that resets phase before preflight/copy/scan work creates a synthetic healthy window. If its heartbeat publishes that window, a downstream sampler can alternate incident/recovered even though the underlying fault never changed. This is sampling aliasing, not self-recovery.

**War story.** An archive worker reset `phase=observing` at cycle start, then failed minutes later on a capacity guard. Its 5-second heartbeat published the transient phase. The inspector sampled at roughly the same cadence as the 30-second cycle and produced hundreds of archive incident/recovered transitions over four days, including a one-hour burst. The disk stayed just above its protection line throughout; no recovery had occurred.

**Acceptance.** Replay a bad cycle followed by one or more heartbeats and assert the published phase/error stay degraded. Then replay a complete good cycle and assert it is the first state allowed to clear the incident. Cover a slow cycle whose heartbeat lands between start and terminal failure.

## Pattern 10: An empty cold-start baseline is conditional, not disabled protection

**Pattern.** A crash/panic guard may start with an empty baseline only when its
current matching-report inventory is also empty. Validate the configured report
directory, cutoff and exact report-name shape first; fail closed on unreadable
or invalid input. Record the startup inventory and admit a run only if it
matches the declared baseline.

After startup, enumerate the matching reports again before any guarded action.
Any path absent from the baseline fails, even if its mtime predates the cutoff.
A previously known path whose mtime changes also fails. An empty list therefore
means "no reports existed at this reviewed start," not "ignore future panic
reports." Keep boot/session identity and other guards independent; establishing
a cold-start baseline never bypasses them.

**Acceptance.** Use these inputs: an empty current inventory with an empty
baseline passes; the first newly appearing matching report fails; a changed
known report fails; and a known unchanged report passes. Add a separate
boot-session mismatch control and an unreadable-directory control. Each must
fail before the guarded interface operation. Later runs continue to fail for as
long as the new report remains outside the baseline; only an explicit review
and re-baseline admits it.

## Pattern 11: Read-only CLI checks must never mutate shared privileged daemon state

**Pattern.** When a script serves both a privileged `launchd` daemon and an interactive CLI inspection subcommand (`status`, `check`, `doctor`), running the inspection path from an unprivileged or non-TCC shell must **never** write or advance persistent circuit-breaker, failure-counter, or TCC-cooldown state files owned by the daemon. Pass an explicit read-only guard (such as `*_READONLY=1` or `--readonly`) from inspection subcommands into every shared helper so permission-denied reads report failure cleanly without mutating daemon state.

**War story.** A network watchdog shared a helper that read a TCC-protected app container and recorded a 6-hour TCC-denied cooldown file whenever reads failed, preventing the LaunchAgent from hammering a denied permission. An operator ran `<watchdog> status` from an interactive agent shell that lacked TCC; the shared helper tripped on `Operation not permitted` and wrote the daemon's cooldown file, threatening to blind the TCC-authorized LaunchAgent for 6 hours even though the daemon itself had intact access. Fix: pass `*_READONLY=1` on `status` and inspection paths so non-daemon callers report the probe error without creating or refreshing shared cooldown/backoff state.

**Acceptance.** Run the read-only CLI subcommand against an unreadable protected path while pointing at a scratch state directory and assert that exit output reports the failure while no cooldown, failure-counter, or circuit-breaker state file is created or modified; then run the normal daemon path against the same unreadable fixture and assert the cooldown state file IS written as expected.

## Pattern 12: Bound every child invoked from a persistent `KeepAlive` loop (do not assume GNU `timeout`)

**Pattern.** When a persistent `KeepAlive: true` shell daemon invokes a child script synchronously inside its loop (for example, running a metrics exporter or probe after each tick), always wrap the child with a wall-clock timeout that works under launchd's minimal `PATH` (`/usr/bin:/bin:/usr/sbin:/sbin`). macOS does not ship `/usr/bin/timeout`, and `/opt/homebrew/bin/timeout` is absent from default launchd `PATH`; use `/usr/bin/perl -e 'alarm shift; exec @ARGV' <seconds> <cmd> ...` (exits `142` on `SIGALRM`) or an equivalent built-in watchdog.

**Why.** If a synchronous child hangs (an XPC stall across sleep/wake, a wedged subprocess, or disk/SQLite stall), the parent shell blocks forever while remaining alive, so `launchd` `KeepAlive` never restarts it and every downstream sample stops silently.

**Acceptance.** Point the child hook at a stub that sleeps longer than the configured timeout under `PATH=/usr/bin:/bin:/usr/sbin:/sbin`, run one loop iteration, and assert the child is terminated within the bound (`rc=142`), a warning is logged, and the loop advances cleanly to the next tick.

## Pattern 13: Fail-closed shell gates must use a distinct non-error exit sentinel

**Pattern.** In a shell guard written as `if is_busy; then defer`, returning a child interpreter's raw exit status (`0` = busy, `1` = safe) fails **open** whenever the child fails to execute (`126`/`127`), is killed by a signal (`>128`), or raises an unhandled exception before `try:` (e.g., an import or stale-interpreter error exiting `1`, which collides with "safe"). Wrap all imports inside `try:`, exit with a distinct non-error sentinel (such as `sys.exit(10)`) **only** when the scan explicitly confirms no active work, and map exit codes explicitly in shell (`[ "$rc" -eq 10 ] && return 1; return 0`).

**War story.** A transfer-avoidance guard ran an embedded Python SQLite check before reloading a network tunnel. Because `if check_active; then` treated only exit `0` as busy, a stale `uv`-managed interpreter path or pre-`try` import failure returned non-zero and silently fell through as "safe to reload" while the app was running. Moving imports inside `try:` and requiring an explicit sentinel exit code (`10`) closed the gap.

**Acceptance.** Exercise the guard with an unreadable/corrupt database fixture and with a broken/non-executable interpreter override (`PYTHON_BIN=/nonexistent`); assert both return `0` (defer/busy) while the clean idle fixture returns `1` (safe).

## Pattern 14: Reserve finalize budget and cap child timeouts inside hard-timed workers

**Pattern.** When a periodic worker runs under an outer hard wall-clock timeout (such as `timeout` or `gtimeout` sending `SIGTERM` and exiting `124`), reserve a bounded finalize window at cycle start (for example, `min(120s, max(30s, remaining * 0.15))`) and cap every child tool or shell command's timeout to at most `max(1s, deadline - now - finalize_reserve)`. Stop spawning new discovery commands once `remaining <= finalize_reserve` so the worker always has wall time left to synthesize its final summary, persist state files, and exit cleanly.

**War story.** A scheduled multi-step worker ran inside a 900-second outer timeout with only a 10-second wrap-up window while individual child commands could run up to 240 seconds. Whenever a slow external fetch started late in the cycle, it crossed the 900-second wall and the outer supervisor killed the worker with `rc=124` before any final summary or state file could be written — turning a mostly complete cycle into a total round failure. Widening the finalize reserve to `min(120s, max(30s, remaining * 0.15))` and clamping child-command timeouts below the remaining finalize reserve eliminated `rc=124` terminations while preserving partial findings.

**Acceptance.** Run the worker under a short simulated deadline with a child command whose requested timeout exceeds `deadline - now - finalize_reserve`; assert the effective child timeout is clamped below the reserve, no new child tool calls launch once `remaining <= finalize_reserve`, and the worker exits `0` with a valid terminal state file rather than being killed with `rc=124`.

## Pattern 15: Preserve persisted state and busy guards across transient probe outages

**Pattern.** In a periodic LaunchAgent state machine that tracks dispatched jobs (`state.json` with `pending`, `dispatch_unknown`, `failed`, or `awaiting_approval` for a target revision or batch), evaluate persisted same-target terminal and in-flight states **before** handling `probe is None` (`unavailable`). When a live health/version probe transiently returns `None`, never overwrite `run_id`, `submitted_at`, or terminal `outcome` with `unavailable`, and keep returning `busy=True` while a `pending` or in-window `dispatch_unknown` entry is active so sibling jobs on the same LaunchAgent cannot race.

**War story.** A periodic release reconciler checked `if live_version is None: save(unavailable); return False` before reading its persisted `state.json`. A single 6-second network timeout to the health endpoint wiped `submitted_at` on a `dispatch_unknown` entry and wiped `awaiting_approval` on a paused migration plan, allowing a sibling job to start concurrently and opening a duplicate-dispatch window once the run aged out of the recent-runs page. Moving `if live_version is None:` below tracked-state handling and preserving `dispatch_unknown` timestamps/busy flags eliminated the clobber.

**Acceptance.** Feed `probe = lambda: None` into unit tests for all four tracked states (`pending` with `run_id`, `dispatch_unknown` inside and outside the dedup window, `failed`, and `awaiting_approval`); assert `state.json` retains each existing outcome/metadata untouched, `busy` remains `True` for `pending` and in-window `dispatch_unknown`, and zero new dispatches fire.

## Pattern 16: Validate `/usr/bin/python3` compatibility and bypass plist `HTTPS_PROXY` for direct probes

**Pattern.** LaunchAgents whose `ProgramArguments` invoke `/usr/bin/python3` run macOS Xcode CLT Python 3.9 rather than Homebrew Python 3.12+, and any `HTTPS_PROXY` set in `EnvironmentVariables` (for example, to reach external cloud APIs) is inherited automatically by `urllib.request.urlopen()`. When a single daemon talks to both a proxied external API and a direct local/regional endpoint, explicitly isolate the direct probe with `urllib.request.build_opener(urllib.request.ProxyHandler({}))`, verify TLS and syntax directly under `/usr/bin/python3` on the target host, and keep response-size-capped HTTP clients (`<= 1 MiB`) calibrated with one live read-only probe against real production payloads rather than small mock fixtures alone.

**Acceptance.** Execute the script's test suite and a one-line direct-probe smoke test with `/usr/bin/python3` while `HTTPS_PROXY` points at a local proxy address; confirm zero Python 3.10+ syntax errors and confirm the direct probe reaches the target endpoint without traversing `HTTPS_PROXY`.
