---
name: macos-watchdog
description: >-
  Designs and audits macOS launchd watchdogs: LaunchAgent/LaunchDaemon setup,
  plist edits, scheduled self-healing, repeated notifications, apps reopening after
  quit, crash/repair loops, Script Editor alerts, stop/disable/restart,
  cooldown/backoff, notification throttling, alert decisions, schedule readback,
  WatchPaths/FSEvents event triggers. Supports periodic observers.
  launchd 守护进程、常驻任务、开机自启、后台监控、定时自愈、通知来源排查、事件驱动监控。
---

# macOS Watchdog

## Bind the ordinary entry before choosing a mechanism

Before selecting event/periodic triggers, a transport, or a helper, record these
constraints from the original request in the current task plan; do not create a
separate document for a simple task:

- **Ordinary entry:** where the user will actually start or use the work. When
  its launcher adopts only some invocation or lifecycle forms, derive the
  relevant forms from the current launcher and actual requested use; record
  adopted, bypassed and unverified forms separately, and accept each claimed
  form through its real consumer.
- **Manual activation:** whether the request permits any extra command or setup
  after delivery.
- **Lifecycle:** whether the result covers a session, login, or machine, and
  which owned components must start and stop with it.

When the request is to enable an existing application's automatic updates or
native recovery, inspect and configure that application's own mechanism first.
"Automatic" and acceptance of restart interruptions do not authorize an extra
LaunchAgent, polling script or watchdog. If native support cannot meet the
selected channel or behavior, explain that limit and obtain acceptance of the
specific fallback before adding a recurring job. An explicit request for a new
watchdog or scheduled observer continues through the deployment routes below.

If the request explicitly limits the work to a manually run helper, an opt-in
experiment, or a read-only design, preserve that scope. Otherwise, accept through
the ordinary entry without unrequested manual activation. Reuse the existing
session owner for session-bound components; use launchd for login/machine
persistence rather than turning every automation request into a global watcher.

A completed business round inside a helper alone is component-only evidence:
leave the requested result unmet and continue authorized integration. Keep
unauthorized or unobserved old-session takeover and other lifecycle coverage
unknown; do not stop other tasks or bypass a host refusal to obtain acceptance.

When a safety condition is temporary and automatic work must resume afterward,
exercise its release in the same running instance: first verify no prohibited
action, then remove that condition and require the next eligible event to
complete the business action. A separate fresh-instance success, no-action
result or health flag does not establish this transition; preserve explicit
stop, lost identity and uncertain-delivery boundaries.

Select event or periodic triggers for the problem being observed, then apply the quiet-watchdog contract before remediation.

Bind a watchdog's lifecycle to its premise state. When it cannot repair the
condition (broken WiFi, user quit the target app, prerequisite state gone),
stand down without waiting for a human to disable it.

## Entry decision tree

| The situation is… | Go to |
|---|---|
| Enabling an existing application's native automatic updates or recovery | Its owning application/CLI maintenance procedure; inspect native eligibility before proposing an extra job |
| Installing a NEW watchdog from scratch | Select the trigger through `references/event-driven-observers.md`, then § Deploy and § The quiet-watchdog contract |
| Running a recurring (`>= daily`) operational workflow without waking an LLM agent on a cron loop | § Deterministic engine and exception-only escalation and [Deterministic engine & escalation contract](references/deterministic-engine-escalation.md) |
| A deterministic `launchd` engine repeats wakeups on persistent faults, stalls on one poisoned record, or breaks on a flaky browser/DOM step | § Deterministic engine and exception-only escalation — [per-object SQLite ledger & candidate cache](references/deterministic-engine-escalation.md#per-object-sqlite-control-ledger-and-candidate-cache), [pure-API vs. decoupled UI tail lane](references/deterministic-engine-escalation.md#pure-api-core-lane-vs-decoupled-browserui-tail-lane), and [canonical sorted signature dedup](references/deterministic-engine-escalation.md#canonical-sorted-signature-escalation-state-machine) |
| Installing, upgrading, reusing or starting a persistent Python job | § Persistent Python runtime |
| An evidence observer needs authentication or loses memory-only credentials on restart | § Authenticated evidence observers |
| A batch collector restarts with missing, malformed or stale terminal state | [Interrupted-batch recovery](references/interrupted-batches.md); distinguish a closed writer from a complete capture before releasing or resuming work |
| A panic/crash-guarded collector has no historical reports and cannot start with an empty baseline | [Cold-start baseline contract](references/quiet-watchdog-patterns.md#pattern-10-an-empty-cold-start-baseline-is-conditional-not-disabled-protection); accept only a verified empty inventory, then fail on the first new or changed report |
| A read-only CLI subcommand (`status`/`check`/`doctor`) shares helpers or state files with a privileged LaunchAgent | [Read-only state isolation](references/quiet-watchdog-patterns.md#pattern-11-read-only-cli-checks-must-never-mutate-shared-privileged-daemon-state); pass an explicit read-only guard so unprivileged/non-TCC CLI calls never write daemon cooldown or circuit-breaker state |
| A periodic producer and freshness consumer disagree between normal capture segments | [Producer–consumer cadence contract](references/probe-cost.md#bind-producer-and-consumer-to-one-cadence-contract); derive both budgets from actual segment, schedule and reader timings before changing thresholds |
| An existing watchdog misbehaves (spam, re-launches apps, hammers) | First use the read-only ownership and business-state checks in `references/event-driven-observers.md` § Deployment SOP, then § Troubleshooting quick map and § The quiet-watchdog contract |
| Stopping / disabling / restarting a job | § Stop semantics; before replacement follow `references/event-driven-observers.md` § Wait for an authorized unload before replacement |
| Retiring a job and its tool permanently | § Stop semantics → Decommissioning a job permanently |
| plist key details (KeepAlive forms, domains, logging, resource limits) | `references/launchd-plist-reference.md` |
| Choosing between event-driven and periodic for a source of truth | `references/event-driven-observers.md` § Select event vs periodic |
| Deploying / accepting an event-driven observer (WatchPaths, FSEvents, inotify-style) | `references/event-driven-observers.md` § Deployment SOP and § Acceptance SOP |
| A periodic job follows a release source or succeeds only from the interactive shell | [Periodic deployment replay](references/event-driven-observers.md#periodic-deployment-replay) |
| Checking whether a plist edit is active, or comparing job argv / explicit ENV / configured paths / scheduling keys | Run `scripts/inspect_native_job.py` with the exact expected plist; read `references/native-job-readback.md` for result, scheduling-flag and source-selection rules |
| A running LaunchAgent binds late, misses initial HTTP readiness or stops answering HTTP requests | [Running job with an unresponsive HTTP endpoint](references/native-job-readback.md#running-job-with-an-unresponsive-http-endpoint) |
| Setting up or recovering an already-authorized persistent calendar job with delivery deadlines | `references/launchd-plist-reference.md` § Calendar deadlines and recovery; check overdue work and actual delivery separately |
| Cooldown/backoff/notification-throttle patterns + sanitized war stories | `references/quiet-watchdog-patterns.md` |
| SRE alert layering (page vs ticket, fatigue numbers) | `references/alert-discipline.md` |
| Watchdog alerts spamming a shared team channel, or repeating every poll despite a cooldown/renotify window | `references/alert-discipline.md` § Channel isolation and fingerprint stability |
| Monitoring an adaptive/quiet-hours scheduler or preventing silent channel/probe blackouts | `references/alert-discipline.md` § Adaptive cadences, quiet windows, and startup delays & § Primary-channel blackout and probe blindness |
| An append-only log reader keeps re-firing historical errors or escalating known non-zero degraded runs to critical faults | `references/alert-discipline.md` § Append-only log readers and non-zero degraded exits |
| A watchdog alert appears under Script Editor or its sender is unclear | `references/alert-discipline.md` § Message content; inspect the delivered card |
| A local notification was sent but the user cannot see it | `references/alert-discipline.md` § Local notifications are not visible; verify the requested display surface |

## The quiet-watchdog contract

Before shipping or blessing any watchdog, every clause below must hold. Each clause exists because a real watchdog violated it.

### 1. Premise-state self-check — it knows when it has no job

The script's first act on every run: verify the state that justifies its existence still holds. If not, exit silently — no remediation, no notification, no side effects.

- A proxy-repair watchdog checks the proxy app is running first; user quit it → skip the cycle.
- A "did the config switch back" watcher checks the config state it watches; already switched → self-stop, not another round of misleading notifications. (Real case: a recovery watcher kept firing for 2h after its premise resolved, sending 3 spurious notices, because nothing told it to stop.)

### 2. Separate repair patience from observation failure

Detection stays honest on every cycle, but the *disruptive action* defers until the failure persists across N consecutive cycles (patient mode). Rationale: oscillating chains self-recover in minutes; a force-reconnect on a self-limiting blip is net-harmful. Measure your system's real self-recovery window before choosing N (one chain's 94-min observatory run showed ≤3 min self-recovery → N=2 cycles at 5-min interval).

For a business observer, read [observation-failure timing](references/alert-discipline.md#observation-failure-timing) before choosing an alert threshold. A failed check leaves the business condition unknown. Set its notification deadline from the tolerated gap since the last successful observation and the actual check interval; do not inherit a repair watchdog's fixed failure count or wait for a remediation ladder the observer does not have. Keep incident deduplication and uncertain-delivery reconciliation.

When the trigger aggregates several independent sources into one verdict (not a single health check), the cross-source agreement fraction is a *second, separate* parameter from N — don't default to "all sources must agree." An all-or-nothing gate produces a false negative on exactly the correlated-but-partial incident the watchdog exists to catch, because real failures rarely take every source down at once (real case: a 9-source collection-health gate required 9/9 failing and missed a live incident sitting at 6/9; recalibrating against the actual incident data to a ≥60%-of-sources threshold caught it while fixture testing at 0%/11%/100% confirmed it still tolerated a single-source blip). Calibrate breadth (what fraction must agree) against real historical failure data the same way you calibrate depth (N) — a threshold picked from what "sounds strict enough" is a guess, not a calibration.

Escalation ladder (cheap → disruptive): refresh state → restart connection → remote repair. Each rung verifies before climbing.

### 3. Escalating auto-cooldown — an unfixable environment means silence

When the full repair ladder fails, the environment is unfixable by the watchdog (broken WiFi, captive portal, dead upstream). The naive behavior — re-run the entire ladder + notification every interval forever — is exactly "the watchdog keeps re-launching the app every 10 minutes."

`ThrottleInterval` does **not** fix this: it throttles process respawn, is a fixed delay with no backoff, and does nothing for a job that exits 0 after spamming. Cool-down must live in the application layer:

- Record consecutive exhausted rounds in a state file.
- After each exhausted round, stand down for an escalating tier (e.g. 30 min → 2 h → 6 h, last tier repeats).
- One notification when *entering* cool-down; zero during it. On tier expiry, retry one round; any real heal clears the counter and the cool-down state.
- **Auto cool-down suppresses future new repair rounds, not the current round's restoration.** Before the first disruptive action, save the exact target identity and original state. Cleanup must still restore an originally connected service that this round interrupted; an originally disconnected service stays disconnected. Manual pause, user quit and any later user intent still stand down. Read the restored state back independently.
- A manual `pause [duration]` command with a TTL state file is the fallback — but the auto path must work with no human command at all. A disable mechanism that requires the user to remember a command is not a mechanism.

Reusable implementation: `scripts/watchdog-cooldown.sh` (source it; provides `paused_any`, `record_exhausted`, `clear_exhausted`, `cmd_pause`/`cmd_resume`).

### 4. Never resurrect what the user explicitly quit

On macOS, `open <url-scheme>` **launches the app** when it isn't running, and `open` without `-g` steals foreground. A watchdog whose remediation uses URL schemes (or `open -a`, or restarting a GUI app) will read to the user as "I quit it and it came back."

Gate every such action: check the target process is alive before invoking its scheme, and pass `-g` so a legitimate action never pops a window. If the user quit the app mid-remediation, abort the ladder — cleanup traps must honor the same gate, or the "ensure connected on exit" fallback becomes the resurrector.

## Deterministic engine and exception-only escalation

For recurring operational tasks running `>= daily` (syncs, ingestion, reconciliation, archival, or scheduled audits), run the repeatable loop inside `launchd` instead of waking an LLM coding agent on a cron schedule. Full schemas, fail-closed probe guardrails, and the `env -i` test matrix live in [references/deterministic-engine-escalation.md](references/deterministic-engine-escalation.md).

1. **Keep the control loop deterministic in `launchd`.** Structure each cycle as: `ingest → validate/safety-gate → execute → readback → atomic watermark → quiet-success receipts` (`health.json` + `ledger.jsonl`). Keep LLMs out of scheduling, retries, orchestration, and watermark transitions; when semantic judgment is genuinely required, isolate it to a pure-function structured-output step with strict schema validation and a confidence/quarantine fallback.
2. **Pair with a thin, read-only `escalation-check` probe.** An external scheduler, agent wake hook, or alert monitor invokes `escalation-check` (which must never mutate daemon state; see `references/quiet-watchdog-patterns.md` Pattern 11):
   - **Exit `1` (silent/healthy):** `health.json` is readable and schema-valid, fresh within the active-window SLA, `consecutive_failures` is below threshold, `quarantine_pending == 0`, and `safety_fuses_tripped == 0`.
   - **Exit `0` (escalate!):** **ONLY** on failure streak, stale heartbeat, unreadable/missing/malformed `health.json`, safety-fuse trip, or non-empty quarantine backlog (wrap probe exceptions fail-closed so an unhandled crash never exits `1` as fake healthy).
3. **Emit a quiet-success ledger with an anti-drift runtime metric.** Append one structured JSONL record per cycle to `ledger.jsonl` containing `status`, `elapsed_ms`, `quarantined_count`, `safety_fuses_tripped`, and `scratch_script_lines_written` (target `0` — flags when a supposedly automated workflow still relies on ad-hoc runtime glue code instead of versioned engine code). Healthy cycles produce receipts only, never notifications.
4. **Verify both binaries under `env -i` across healthy and faulted transitions.** Before `launchctl bootstrap` or `kickstart`, run both the deterministic runner and `escalation-check` under `/usr/bin/env -i` with only the plist's declared `EnvironmentVariables` (§ Deploy items 2 and 11), exercising both healthy (`exit 1`) and faulted (`exit 0`, covering failure streak, stale heartbeat, unreadable receipt, safety fuse, quarantine backlog, and recovery back to `exit 1`) transitions. The implementing engineer or deploying operator runs these checks in the workflow's own test suite and pre-deploy verification; this Skill defines the contract rather than shipping a target-specific engine.
5. **Isolate per-object state and cache semantic candidates.** Separate per-item lifecycle in a WAL-mode SQLite control ledger from global ingest watermarks so one poisoned record never stalls healthy items, and cache pure-function structured candidates by `sha256(canonical_inputs + prompt_version)` so retries consume zero duplicate model calls while deterministic safety gates still re-run on every apply ([Per-object SQLite control ledger and candidate cache](references/deterministic-engine-escalation.md#per-object-sqlite-control-ledger-and-candidate-cache)).
6. **Keep the `launchd` main loop pure API and decouple browser/UI steps into a tail lane.** Never run brittle DOM/GUI automation inside the high-frequency core loop; enqueue unavoidable UI post-processing into an isolated tail lane with per-object exponential backoff, bounded attempts → dead-letter/quarantine, and a cycle circuit breaker ([Pure-API core lane vs. decoupled browser/UI tail lane](references/deterministic-engine-escalation.md#pure-api-core-lane-vs-decoupled-browserui-tail-lane)).
7. **Deduplicate escalation wakeups via a canonical sorted `signature` state machine.** Sort all active fault and quarantine lists before hashing into `escalation_signature`, track notify/ack timestamps in a probe-owned `escalation_state.json` (never mutating daemon state), suppress unchanged repeats inside the reminder SLA (`exit 1`, `suppressed_unchanged: true`), re-wake past the reminder SLA (`exit 0`, `transition: "reminder_sla"`), always wake on safety fuses (`exit 0`), and auto-reset on recovery so recurrences wake immediately ([Canonical sorted signature escalation state machine](references/deterministic-engine-escalation.md#canonical-sorted-signature-escalation-state-machine)).

## Deploy (mechanics that bite)

Before deploying or integrating an existing periodic observer, apply
`references/probe-cost.md`. Require bounded observation work and a completed native
launchd round; importing an existing script does not certify its cost or verdict.

Before declaring configuration active, use the native readback helper through
`references/native-job-readback.md`. Read explicit ENV from the job's own block;
do not take the first matching key from default or inherited environment sections.
Verify the completed business round separately from registration or process state.

1. **Location**: user agent → `~/Library/LaunchAgents/` (GUI session context: can `open` apps, show notifications); system daemon → `/Library/LaunchDaemons/` (root, no GUI access). Choose by whether the job needs the user's GUI session, not by habit.
2. **plist**: for periodic jobs start from `assets/launchagent.template.plist`; for event jobs follow `references/event-driven-observers.md` and its plist reference. Validate with `plutil -lint`. `ProgramArguments` element 0 = absolute path; never rely on shell PATH inheritance, and **never snapshot `os.environ["PATH"]` verbatim** from an installer shell into `EnvironmentVariables.PATH` (interactive shells carry ephemeral tool temp directories that go stale while missing required CLIs). Construct a minimal explicit `PATH` from resolved binary parent directories plus standard system directories (`/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin`). When the job invokes a Node-backed CLI (`#!/usr/bin/env node`, e.g. `lark-cli`), explicitly include the resolved absolute `node` bin directory—if the installer runs under a minimal `PATH` where `which node` is empty, probe and resolve a concrete absolute version directory under `$HOME/.nvm/versions/node/*/bin` rather than writing literal `~` or `*` into the plist (launchd does not expand globs or tilde)—otherwise runtime calls fail with `rc=127` (`env: node: No such file or directory`).
   - **Git-hook path dependencies are job environment too.** Inventory required non-secret path variables read by pre-commit, pre-push and their helper scripts (for example `<PROJECT>_HOOK_SCRIPTS`); keep secrets out of plist `EnvironmentVariables`. The installer must inject each required path value as a stable absolute path in `EnvironmentVariables`, preflight its existence and required read/execute permission, and read the exact ENV back from the loaded job. Do not rely on an interactive shell, `~/.agents` defaults, `~`, globs, relative paths, or `/tmp`; launchd does not expand them and temporary paths disappear.
   - **0-Token health monitoring & alerting**: keep alerting outside LLM or heavy worker loops in a small read-only stdlib observer. Alert only on state/fingerprint transitions (`ok → alert`, changed error fingerprint, `alert → ok`, or a bounded renotify interval) after independently verifying delivery readback, and let quiet-hours suppression defer non-critical alerts while passing critical alerts (such as low disk space) immediately. Verify **business-receipt freshness**—such as a publisher's `last-run.json` timestamp, absence of trailing `round_failure` entries in its log, and calibrated timeouts on local status endpoints—rather than treating a live `launchctl` PID as proof of health.
   - **Deployed runtime parity after refactors or target cutovers**: when a LaunchAgent runs a copied script outside the source checkout (e.g. `~/.local/share/<tool>/`), verify byte parity (`cmp`) against the repository source and confirm `launchctl` `last exit code = 0` after each update or target migration, so retired endpoints or alert channels do not stay live silently.
3. **Load/reload**: before replacing or stopping an existing job, apply the ownership, active-work and pending-intent checks in `references/event-driven-observers.md` § Deployment SOP. Before batch-reloading or upgrading a set of existing LaunchAgents, inspect persistent disabled overrides with `launchctl print-disabled gui/$(id -u)` as well as loaded state (`launchctl print`), and preserve intentionally disabled legacy or superseded jobs instead of re-enabling them during a bulk deploy. For an authorized idle job, load with `launchctl bootstrap gui/$(id -u) <plist>`; after a plist edit, `bootout` then `bootstrap`. Request one run of an idle owned job with `launchctl kickstart gui/$(id -u)/<label>`; `-k` terminates an existing instance and is not a routine test. **`kickstart -k` on an instantly-exiting job is a throttle trap, not a latency probe**: the kill+respawn collides with the 10 s `ThrottleInterval`, producing `spawn failed, error=89 (ECANCELED)` and respawns on 10.01–10.03 s beats, so the call blocks ~11–20 s. Measured 2026-10-20: 108/110 gaps at 10.01–10.03 s while plain `kickstart` returned sub-second. Do not read that blocking as launchd congestion.
4. **Logs**: `StandardOutPath`/`StandardErrorPath` are non-negotiable (without them failures vanish), plus in-script log rotation (cap ~1 MB).
5. **Idempotency guard**: re-running your deploy must not double-install. For periodic jobs only, use `scripts/new-launchagent.sh <label> <script> <interval>` after the replacement checks above; it can boot out a loaded job. For event jobs use the event SOP. In both cases, verify loaded configuration through the native helper and completed work separately. When atomically flipping a `current` directory symlink on macOS during deployment, use `os.replace()` or BSD `mv -fh` (not plain `mv -f`, which moves the new symlink inside the existing target directory, and not `ln -sfn`, which unlinks before recreating and leaves a transient `ENOENT` window).
6. **TCC / Full Disk Access**: a LaunchAgent reading protected files or external volumes needs a working grant for its effective permission subject. Use `macos-permissions` to inspect TCC attribution and verify a protected read from the actual job; the shell's interpreter path alone does not decide this. When a job does not need interactive shell profiles, invoke the verified interpreter directly in `ProgramArguments` instead of wrapping it in `/bin/zsh -lc "exec /usr/bin/python3 ..."` — an unnecessary login-shell/system-Python hop changes the effective TCC subject and can trigger `PermissionError` on protected directories or removable volumes even when direct execution succeeds.
7. **Batch throttling by default**: any watchdog loop that spawns work (replays, fuzz, batch scans, parallel API calls) needs an explicit rate cap as a default parameter, not a later optimization. To the machine, an unthrottled loop and a runaway process are indistinguishable (real case: an unthrottled test replay forked 1,041 processes/sec for 7 minutes and pushed the die to 83 °C).
8. **Browser side-effect acceptance**: a successful data fetch alone does not prove a browser-backed watchdog is ready. The deploying operator must declare a budget for task-owned spaces and pages, then independently inventory them across multiple rounds, including injected initialization and cleanup failures. Counts must stay within that lifecycle budget; protect user-owned and unknown-origin pages throughout. If the task requires no focus stealing, independently observe the foreground app and visible windows during those rounds; CDP success is not focus evidence. For ego lite lifecycle, locking, ownership conflicts and cleanup readback, load the named Skill `ego-lite-use` when installed. Otherwise use the owning browser tool's documented lifecycle while meeting the same budget and readback requirements. Missing resource observations, or missing focus observations when no focus stealing is required, leave acceptance incomplete.
9. **Sub-minute `StartInterval` is a BTM transition tax — prefer a `KeepAlive` loop or native event triggers.** Every periodic firing enters running and then exited; `backgroundtaskmanagementd` converts each into a store write plus a 250 ms-coalesced distributed `userDataDidChange` broadcast that drives LoginItems.appex full monitor rebuilds — the amplifier behind the 2026-10-06/10-17 watchdog panics. A persistent job running an in-process loop (period = max(interval, runtime+1s)) keeps the cadence with zero steady-state transitions. Measured effect of converting the three biggest offenders: BTM-triggering monitor updates 0.45/s → ~0.20/s. Two companion zero-polling / low-fork patterns cut idle overhead further:
   - **Removable-volume sync jobs:** replace periodic polling with launchd's native `StartOnMount = true` so idle machines perform zero wakeups while the volume is absent.
   - **Co-located system probes:** consolidate multiple shell-driven observers that read overlapping OS state (process lists, thermal/power telemetry, or mount status) into one persistent process that shares a single periodic snapshot (native APIs plus one shared `/bin/ps` pass) instead of spawning parallel short-lived subprocess trees on every interval.
10. **macOS zeroes `XPC_SERVICE_NAME` for spawned children — identity guards break when you wrap the probe.** A launchd job process reads its own label, but every child it spawns (bash/sh/python) reads `XPC_SERVICE_NAME=0`, and `export` does not survive `exec` (measured on 27.0.1 with a dedicated probe job). A script whose guard is `[ "$XPC_SERVICE_NAME" = <label> ]` passes only when the script IS the job process. Wrap it in a loop/driver and the probe becomes a grandchild: the guard rejects 100% of iterations while `launchctl` shows `state=running` — one collector produced zero rows for 75 minutes. Pass identity through a different variable the driver sets (e.g. `<PROJECT>_CALLER_LABEL` via argv) and have the guard accept it as an alternative; direct execution stays refused because neither variable is set in a human shell.
11. **Replay the original failure in launchd's actual environment, then verify the fix before `kickstart`.** Before editing or reloading a job whose check fails only under launchd, execute that same check with the old loaded job's domain/uid, exact `ProgramArguments`, explicit `EnvironmentVariables`, `WorkingDirectory` and permission subject; capture its exit code, stderr and failure signature. After the installer injects the required environment and native readback matches, rerun the same check with the repaired job's exact execution context and capture its exit code and stderr; require the declared expected result, not a repeat of the old failure. Use the job's existing preflight/check entry in each context or an installer-owned one-shot equivalent; do not source an interactive shell profile or inherit the operator's environment. Only then trigger a single real run on an idle owned job (plain `launchctl kickstart` without `-k` per Deploy item 3, or observe the initial run when `RunAtLoad = true` fires on `bootstrap`), anchor evidence to the new run's start/PID, and verify its exit/error evidence and intended business output. If either real job context cannot be exercised, acceptance stays unknown.
12. **Temporary publication branches created by scheduled PR-publisher jobs have a lifecycle.** While the PR is `OPEN`, retaining its temporary local and remote branch is normal; do not treat it as leftover or delete it. Only after observing the PR as `MERGED` may an authorized cleanup pass (or the next scheduled publisher run under existing cleanup authority) retire it. Re-read PR state, exact head SHA, and merge commit; verify the content landed; confirm the remote and local refs still match the exact merged tip before deletion; delete the remote branch or confirm provider auto-deletion; then prove exact remote-ref absence (`git ls-remote --exit-code origin refs/heads/<branch>`: 0 present, 2 absent, any other code unknown). Delete the local branch only after no open PR or unique/unpushed work remains, returning the runtime checkout to its declared expected ref (for example its frozen detached `HEAD` or configured maintained branch; if the temporary branch is checked out, detach or switch off it before deleting that local ref). Read back the remote ref, local ref, symbolic `HEAD`, resolved `HEAD` SHA, and runtime status separately. A non-merged or unknown PR state, a moved branch tip, or any failed readback keeps the branch and reports cleanup pending.
13. **Schedule sibling `StartCalendarInterval` jobs past shared-lock worst-case finish windows, not start times.** Before choosing or adjusting a calendar trigger for a job that contends on a shared lock file with another scheduled LaunchAgent, measure the lock holder's **observed worst-case run duration** (from historical logs/status receipts, not nominal start time or typical duration) and schedule the sibling job after that worst-case completion window with safety margin. Staggering only by start time produces silent repeated lock-contention deferrals (e.g. `EX_TEMPFAIL` / exit 75) whenever the upstream job runs long.

### Persistent Python runtime

For a persistent Python job, separate dependency preparation from normal startup:

- **Install/upgrade:** use the owning installer's explicit prepare action to
  create a persistent environment outside uv's cache from retained locked inputs.
  Bind the selected Python series, complete frozen distribution set and base
  interpreter to that installation. Pin the venv's `bin/python*` symlinks to the
  resolved immutable patch executable (`readlink -f`, e.g.,
  `cpython-3.12.13-.../bin/python3.12`) and `pyvenv.cfg` `home` to that
  executable's parent `bin` directory (`cpython-3.12.13-.../bin`), instead of a
  mutable minor-series alias (`cpython-3.12-...`): an in-place toolchain upgrade
  that repoints the mutable alias silently changes the executable's CDHash/code
  signature under bootstrapped LaunchAgents, breaking Keychain ACLs or
  triggering immediate `OS_REASON_CODESIGNING` kills (`launchctl list` status
  `-9` / `"LastExitStatus" = 9` `SIGKILL`, empty stderr). Keep dependency
  changes in this phase.
- **Reuse:** execute the environment's actual Python to compare its series and
  complete installed distribution names/versions with those frozen inputs, verify
  its resolved base Python still exists and runs, and flag (or reject under
  strict pinning) any venv whose `bin/python` or `pyvenv.cfg` `home` still
  traverses a mutable minor-series alias. A ready marker or a matching Python
  series alone does not validate the environment. Reject an empty, mismatched or
  broken environment; resume the authorized prepare action rather than silently
  accepting it.
- **Run:** register the absolute environment Python path in `ProgramArguments`
  and invoke the service entry directly. Fail visibly when that runtime is missing
  or invalid; do not silently fall back to `uv run`, another interpreter, or an
  install during startup. Check inherited variables and startup hooks when they
  could redirect the selected runtime. Finite maintenance scripts may still use
  their declared `uv run` workflow.

Before switching an existing job, retain the ownership, active-work and pending
intent checks from § Deploy. Preserve its canonical configuration and rollback
target; compare the live configuration with the inspected version immediately
before replacing it, and stop on drift. Use the existing native readback and
completed business-round acceptance through the actual consumer; a marker, PID
or HTTP health response does not replace that result. The deploying operator
owns these checks; this Skill does not supply a generic environment installer.

Keep permission attribution separate from Python environment selection. When a
native executable needs an already authorized launcher's FDA identity, follow
`macos-permissions` and its
[measured uv attribution case](../macos-permissions/references/uv-fda-trap.md).
If the real protected read proves that exact `uv` launcher is required, retain
the verified responsibility chain. For a persistent native executable, prefer a
service-owned, non-default `UV_CACHE_DIR` with
`uv run --no-project --offline -- <absolute-binary> ...`: it avoids the shared
main cache lock and does not create a new system temporary directory on every
start. Keep that directory private and stable, then verify the job holds only
`<private-cache>/.lock`, survives a restart without cache growth, and still
passes the real protected read. The owning installer must generate the cache
environment; do not hand-edit the plist into a second installation path.
`--no-cache` is acceptable for a bounded one-shot, but it uses a per-invocation
temporary cache; normal exit cleans it, while `SIGKILL`, panic or power loss can
leave the temporary directory behind. Do not generalize either exception to
Python dependency startup.

When comparing direct execution with a uv launcher, give both alternatives the
same maximum launchd retry windows and judge them with the same domain canary.
Stopping a direct binary after two failed attempts while observing a uv wrapper
succeed on its third is not a comparable A/B result. Process state, a listening
port or HTTP 200 alone does not prove the protected database or business read
works. If the user explicitly chooses to reuse one uv binary's existing
permission subject to avoid repeated authorization, record that as an accepted
exception rather than a pending migration; its scope remains the same absolute
uv path and the same TCC service.

Consult [uv's environment-use guidance](https://docs.astral.sh/uv/guides/integration/docker/#using-the-environment)
for direct environment execution and its
[cache documentation](https://docs.astral.sh/uv/concepts/cache/) for `--no-cache`.

### Authenticated evidence observers

Treat process startup, credential readiness and a fresh successful observation as
separate checks. `KeepAlive` can relaunch a process; it cannot reconstruct a
password/token that existed only in its old memory. A live PID or recent error
log does not establish renewed access to the target.

Before promising unattended recovery, bind the existing credential owner and its
authorized delivery mechanism in the actual service context. Keep secrets out of
argv, plist, state and logs; use environment injection only within its existing
credential contract. Do not invent a plaintext fallback or create new credential
storage merely to make a restart look successful. When memory-only injection is
the authorized design, expose credential-unready status and its precise recovery
action until reinjection and a new successful sample are observed.

Choose the domain from the actual host state through the
[plist reference](references/launchd-plist-reference.md). An SSH login does not
prove `gui/<uid>` exists. A system daemon also does not inherit GUI consent or a
user's unlocked Keychain; verify the selected identity, permissions and credential
access rather than assuming a domain change fixes them. Reuse the existing
authorized deployment/recovery owner and preserve unrelated jobs.

Accept the ordinary start, a failed/expired credential delivery, and an authorized
restart separately: the selected target must produce new valid evidence after
authentication, or report the specific dependent gap. Keep independent collection
planes running when one loses access. Retain the configured end time, resource
bounds and terminal reason across recovery; restarting a job must not silently
extend an expired experiment. For network incident collectors, follow the
[network collection SOP](https://github.com/daymade/claude-code-skills/blob/main/debugging-network-issues/references/intermittent-evidence-collection.md)
for capture-content and child-pipe shutdown checks in addition to service health.

## Stop semantics (the deprecated trap)

Before stopping or replacing a job, apply the ownership and active-work checks
in § Deploy and the current task's authorization boundary.

| Intent | Command |
|---|---|
| Stop now, allow re-bootstrap later | `launchctl bootout gui/$(id -u)/<label>` (daemon: `sudo launchctl bootout system/<label>`) |
| Prevent later loads across login (stop a loaded job separately) | `launchctl disable <exact-domain>/<label>` using the inspected service's domain (reverse: `enable`) |
| Edit then reload | `bootout` → bounded exact-service unload observation through the Deployment SOP → edit plist → `bootstrap` |

Use `bootstrap`/`bootout` instead of deprecated `load`/`unload`. When a job
must remain disabled across later loads, apply `disable`; stopping an instance
alone does not establish that persistent override. Read back the exact domain's
disabled override, service registration and owned process/task state separately.
`disable` does not unload a job or prove its current work stopped; `bootout`
does not establish the persistent override. Use the Deployment SOP's bounded
unload observation; an unrecognized error is unknown, not absence.

A temporary job that stays loaded keeps paying the § Deploy-9 transition tax
(its every firing still feeds BTM broadcasts). When the task it served is
done, prevent future loads with `disable` and, after the ownership and active-work
checks, unload a remaining job with `bootout`. Verify both states before claiming
the scheduled work has stopped. These transitions are reversible (`enable` +
`bootstrap`), and the plist can stay on disk as the re-enable path. One-off
task or session-progress timers must also carry a bounded self-retirement gate
(e.g., consecutive target `not_loaded` count plus elapsed time writing a `STOP`
marker and marking `canceled=True`) and expose inspectable deadlock hints (such
as repeated `permissions_too_broad` or unresolved `pending unknown` outcomes)
rather than spinning indefinitely or stalling silently.

### Decommissioning a job permanently

Retiring a job's whole line (job + plist + tool) is a different operation from
stopping one, and it is safe to be thorough: every step except the last is
recoverable.

1. **Stop and capture.** After the ownership and active-work checks, `bootout`
   a loaded job and observe its unload. Call a job already stopped only after
   checking registration absence, no remaining owned PID and no in-flight business
   work; a disabled flag or missing PID alone is insufficient. Read the plist once
   (`plutil -p`) and keep its content
   in the session record — it names the tool path, log paths, and schedule you
   are about to remove.
2. **Remove the plist** from `~/Library/LaunchAgents/`. A leftover
   `launchctl disable` override for the label is inert once the plist is gone;
   do not chase it.
3. **Prove zero references before deleting the tool**: grep the owning repo
   for the label and the tool name. Hits confined to the tool's own directory
   mean nothing imports, schedules, or documents it.
4. **Delete the tool through the repo's normal PR flow** — git history is the
   backup. After the merge lands, remove regenerable residue (`__pycache__`)
   from the checkout.
5. **Keep the data/log directory by default** (wherever the plist pointed,
   e.g. `~/.local/share/<tool>/`): it is small, it holds the config a revival
   would need, and deleting it is the only irreversible step — offer it
   explicitly instead of cleaning silently.

Measured 2026-10-20 (wechat-print retirement): an every-minute
`StartCalendarInterval` job kept incurring § Deploy-9 BTM tax while emitting
nothing but failure logs for six days.

## Troubleshooting quick map

| Symptom | First check |
|---|---|
| App 一打开就高速开关，或频率高于所有 watchdog 周期 | 将每个候选 watchdog **实际发出** connect/disconnect/relaunch 的日志与时间戳，对齐同一时间窗的系统状态转换；注册、进程存在和“有能力”都不等于正在执行。若 `neagent`/PlugInKit 同时反复报 `Failed to start extension` / `could not acquire startup assertion`，按 `tunnel-doctor` 查 Network Extension 生命周期，不重启全部 watchdog |
| "It re-launches the app I quit" | URL-scheme/`open` calls missing the process-alive gate (clause 4) |
| "It spams the same repair every few minutes" | No exhausted-round cool-down (clause 3); also check the ladder's failure path doesn't reset its dead-counter |
| "Alerts flood a shared group or bypass the renotify timer every poll" | Move ops alerts off shared business channels and stabilize fingerprints across volatile counters and fresh in-progress worker snapshots (`references/alert-discipline.md` § Channel isolation and fingerprint stability; producer fix in `references/quiet-watchdog-patterns.md` Pattern 9) |
| "It reports healthy through a real outage" | Health check certifies only the path it probes — one green probe ≠ all planes healthy (add the second plane's probe). 同一命令若声称覆盖 DIRECT+proxy，两面都通过才可报整体 healthy/recovered；DIRECT 失败并重新写入失败状态后，不得再宣称 `failure state cleared`（Pattern 5） |
| "bootout didn't stick / it came back" | Confirm the exact domain/service target and who bootstrapped it again; for a persistent stop follow § Stop semantics |
| Silent no-runs | `StandardErrorPath` missing → failures invisible; then `log show --predicate 'process == "launchd"' --last 15m` |
| "log mtime is fresh" but the job is actually failing | out.log all-green is **not** health — a failed pass may write nothing (`set -e` + prints-verified-only-on-success), so the last-success timestamp stays fresh forever. Judge the **failure** path (err.log / last-exit status), not success-side freshness (Pattern 7) |
| After `bootout`+`bootstrap`, "the data file has a recent row" is not proof the new job works | The OLD job's final row can land inside your freshness window (real case 2026-10-20: a probe conversion passed a 75 s freshness check while the new job's every iteration was rejected by its identity guard for 75 min). Anchor verification to the NEW job: rows timestamped after the new PID's start, or per-iteration status rows; `state=running` never proves the collector writes |
| A periodic job stays `running` past its normal runtime and its completion timestamp stops advancing | Resolve the loaded service PID and its children. Before restarting, take `sample` snapshots of the parent and any blocked child in the same window. If a parent is writing a pipe while the child is writing a different pipe back to it, check how the two streams are drained before attributing the stall to the scheduler. Verify recovery with a fresh completed run under the loaded service. |
| A running job binds late or its HTTP endpoint times out | [Running job with an unresponsive HTTP endpoint](references/native-job-readback.md#running-job-with-an-unresponsive-http-endpoint) |
| Works interactively, fails under launchd | TCC/FDA on the wrong interpreter; PATH or git-hook path env assumptions in `ProgramArguments`/`EnvironmentVariables` (Deploy items 2 and 11) |
| Running CLI `status`/`check` from an unprivileged or non-TCC shell blinds the privileged LaunchAgent | Shared helper wrote a TCC-denied or circuit-breaker cooldown file on the read-only path — gate persistent state writes behind a read-only flag (`references/quiet-watchdog-patterns.md` Pattern 11) |
| Runs once cleanly, then crashes on tick 2 (`AttributeError` / `TypeError` on `null` state) | A first healthy pass often persists `null` timestamps (`last_notified_at: null`); `dict.get("k", "")` returns `None` when the key exists. Guard non-string inputs and test stateful watchdogs across 2–3 consecutive simulated ticks (initial `null` write → drift → failed send → cooldown → recovery) |
| Local `osascript` alert fails with syntax error `-2741` on multi-line or quoted errors | Never interpolate dynamic text into an AppleScript string literal; pass title and body via `osascript -e 'on run argv' -e 'display notification (item 2 of argv) with title (item 1 of argv)' -e 'end run' -- "$title" "$body"` after collapsing newlines |
| LaunchAgent exits immediately with `launchctl list` status `-9` (`"LastExitStatus" = 9`, `SIGKILL`) and empty stderr | Inspect `last exit reason` in `launchctl print gui/$(id -u)/<label>`, check `log show --predicate 'eventMessage CONTAINS "CODESIGNING" OR process == "amfid"' --last 15m`, verify the signature with `codesign --verify --verbose=2 "$(readlink -f <env>/bin/python)"`, and inspect `CDHash` with `codesign -dv --verbose=4 "$(readlink -f <env>/bin/python)"`. If the venv traverses a mutable minor-series alias (e.g., `cpython-3.12-...`) updated by a toolchain upgrade, repin `bin/python*` to a verified immutable patch executable (`cpython-3.12.X-.../bin/python3.12`) and `pyvenv.cfg` `home` to its parent directory (`cpython-3.12.X-.../bin`), then reload via `bootout` → `bootstrap` |
| Keychain read fails or prompts repeatedly after a `uv` / toolchain upgrade | Check whether `readlink -f <env>/bin/python` shifted to a newer patch binary and compare `CDHash` via `codesign -dv --verbose=4 "$(readlink -f <env>/bin/python)"`. Pin `bin/python*` to the immutable patch executable (and `pyvenv.cfg` `home` to its parent `bin` directory) whose `CDHash` holds the Keychain ACL, or intentionally re-grant ACLs for the newly pinned patch binary |
| Observation becomes slower as history grows | Audit cold, warm and delta work using `references/probe-cost.md`; caching bytes does not bound parsing or queries |
| Wi-Fi collector stays `running` but target coverage is missing after auto-rejoin, or every channel call returns `-3903` | Follow [network listener-state recovery](https://github.com/daymade/claude-code-skills/blob/main/debugging-network-issues/references/packet-capture-recipes.md#re-establish-listener-state-for-every-capture-unit); re-establish and verify the listener per unit instead of retrying a stale preparation flag |
| Producer is healthy but its consumer alternates `stale`/`unknown` between normal segments | Apply the [producer–consumer cadence contract](references/probe-cost.md#bind-producer-and-consumer-to-one-cadence-contract); verify segment-plus-schedule budgets and a real anomaly control before changing either side |
| A persistent `KeepAlive` shell loop deadlocks forever when a child exporter/probe hangs | Bound every synchronous child with a built-in wall-clock timeout that works under minimal launchd `PATH` (`/usr/bin/perl -e 'alarm shift; exec @ARGV' <sec> ...`, not Homebrew `timeout`; `references/quiet-watchdog-patterns.md` Pattern 12) |
| A fail-closed shell guard (`if is_busy; then defer`) proceeds anyway when Python/CLI fails | Raw exit `1`/`126`/`127` collides with shell "safe" (`return 1`); require a distinct non-error sentinel exit code after explicit verification (`references/quiet-watchdog-patterns.md` Pattern 13) |
| Periodic worker dies to outer timeout (`rc=124`) before writing final state | Reserve a bounded finalize window (`min(120s, max(30s, remaining * 0.15))`) and clamp every child command's timeout below `deadline - now - finalize_reserve` (`references/quiet-watchdog-patterns.md` Pattern 14) |
| Multi-source watchdog stays permanently `partial` from old ad-hoc backlog or posts stale alerts to a team group | Stage scheduled business alerts in a private self-DM/test channel gated on fresh completed context, and isolate required-source health from non-blocking historical/observational ad-hoc entries with reversible `0600`-backed archiving (`references/alert-discipline.md` § Channel isolation and fingerprint stability) |
| `launchctl bootout` kills a detached `PPID=1` worker even though `launchctl print` shows `active count = 0` | Without `AbandonProcessGroup: true`, `bootout` kills the entire job process group; inspect `ps` and the worker's own queue/active state and cut over at natural idle (`references/event-driven-observers.md` § Deployment SOP, `references/launchd-plist-reference.md` § AbandonProcessGroup) |
| Monitor shows stale `health.json` after alert-send errors or fake-green `[ok]` on upstream `"unknown"`/`error` receipts | Persist fresh `health.json` even when alert delivery fails while leaving `state.json` untouched for retry, and fail closed on top-level `error`, `status="unknown"`, or `source_registry="unknown"` (`references/alert-discipline.md`) |
| A brief probe timeout causes a periodic LaunchAgent reconciler to re-dispatch a failed/awaiting-approval run or drop its busy guard | Handle tracked same-revision terminal (`failed`, awaiting-approval) and in-flight (`pending`, `dispatch_unknown`) states **before** handling `probe is None`, and keep the busy lock active across transient probe blips (`references/quiet-watchdog-patterns.md` Pattern 15) |
| A LaunchAgent script using `/usr/bin/python3` fails on modern syntax or stalls probing a direct/LAN health URL under `HTTPS_PROXY` | Test directly under macOS `/usr/bin/python3` (Xcode CLT Python 3.9, not Homebrew Python 3.12+) before rollout, and use `urllib.request.build_opener(urllib.request.ProxyHandler({}))` for direct/local probes when the plist sets `HTTPS_PROXY` (`references/quiet-watchdog-patterns.md` Pattern 16) |
| Loaded LaunchAgent looks orphaned because `~/Library/LaunchAgents/<Label>.plist` is missing | Resolve the real `path = ...` via `launchctl print gui/$(id -u)/<Label>` (or reverse-lookup `<key>Label</key>` across `~/Library/LaunchAgents/*.plist`) before declaring `plist=no`, unloading, or deleting ([Verify plist path by Label](references/native-job-readback.md#verify-plist-path-by-label-before-declaring-a-job-orphaned)) |
| A watchdog or its child CLI hits `TimeoutExpired` under launchd (during host load spikes or even on an unloaded host for large Go/native CLIs) while the same command succeeds sub-second interactively | Check `sysctl -n vm.loadavg`, `ps -o pid,pri,ni,stat -p <pid>`, and `sample <child-pid> 1`: `ProcessType=Background` (`PRI=4`, `PRIO_DARWIN_BG`) starves child CLIs under load and can stall large binaries in `dyld4::prepare` past 60s even when idle; switch to `ProcessType=Standard` without `Nice`/`LowPriorityIO`, decouple failure-retry backoff from healthy refresh intervals, and verify via native `launchctl kickstart` (`references/launchd-plist-reference.md`, `references/alert-discipline.md`) |
| A recurring (`>= daily`) LLM-agent cron burns tokens on healthy cycles, writes ad-hoc glue code each run, or hides silent stalls | Move the execution loop into a deterministic `launchd` engine (`health.json` + `ledger.jsonl` tracking `scratch_script_lines_written = 0`) and wake the agent/operator only through a read-only `escalation-check` probe (`exit 1` silent/healthy, `exit 0` escalate), verified under `env -i` ([Deterministic engine & escalation contract](references/deterministic-engine-escalation.md)) |
| A deterministic `launchd` engine causes repeat wake storms on persistent faults/quarantine, stalls healthy records behind one bad item, burns repeat model retries, or breaks on flaky browser/DOM steps | Deduplicate wakeups with a canonical sorted `escalation_signature` state machine (`escalation_state.json`, reminder SLA, safety-fuse bypass, recovery reset), isolate per-item state in a WAL SQLite control ledger with a content-hashed candidate cache, and move browser/UI work into a decoupled tail lane with exponential backoff and a cycle circuit breaker ([Deterministic engine & escalation contract](references/deterministic-engine-escalation.md)) |

Details and the sanitized war stories behind each clause: `references/quiet-watchdog-patterns.md`.
