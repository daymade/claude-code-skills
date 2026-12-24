# Alert Discipline for Watchdogs

When a watchdog *should* notify, and at what rate. Grounded in SRE alerting practice; scaled down to a single machine.

## Tier zero: the failure signal must exist before it can be throttled

Rate and content decisions only matter after a failure can surface at all. Four independent same-night cases (2026-10-21, one multi-machine automation fleet): a history-publishing pipeline stopped for ~16 days unnoticed — eventually even its error log went quiet, because the scheduler itself had been rewritten into a differently-shaped job that was healthy but doing other work; a retention feature printed `blocked` only into an install stdout nobody reads (`removed` stayed empty across many silent installs); a 45-second sync job wrote failures only to a local `last-failure.json` with no reader; a weekly-clean draft logged total retry failure with no notification exit. "The process is running" never proves "the work is succeeding" — a launchd label can even be repurposed under the same name.

Design rule: every periodic pipeline gets a designed failure exit — a state file plus a machine-readable event channel (ledger/error_events), escalating to one notification only per the two-tier rule — and something must actually read the exit. Acceptance question for any new or audited pipeline: "if this job starts failing tonight, what observable thing changes, and who or what reads it?" If the answer is "nothing", treat the pipeline as already failing silently; the only unknown is since when.

## Observation-failure timing

Before selecting a failure count, record the check interval, last successful observation and maximum acceptable observation gap for the user's task. A scheduled start or a failed request does not advance the successful-observation time. Failed collection means the business condition is unknown; it is not evidence that the watched event has not happened.

Choose the failure notification deadline separately from any disruptive repair delay. A low-frequency publication check can require notification on its first failure when waiting another interval would exceed the agreed gap. A fast repair watchdog may still wait through its measured self-recovery window. Do not turn either example into a universal failure-count default; respect the user's explicit timing and use an observable, reversible default when timing is unspecified.

The failure message identifies the affected task, what could not be checked, the last successful observation and a known reason or an explicit unknown. Deduplicate the incident and reconcile uncertain sends through the delivery rules below. Test a failed check followed by recovery, as well as an ordinary successful check with no watched event; the latter must not send an outage alert. A separate scheduler or reader is required to detect a job that never starts; an alert inside the job's own exception handler does not establish that coverage.

When the observer exports time-series gauges (Prometheus textfile / remote-write), enforce these anti-self-deception invariants:

- **Suppress stale cached value gauges on probe failure and decouple failure-retry backoff from healthy refresh intervals.** When a periodic or expensive probe fails, never re-emit the previous cached healthy value alongside `probe_ok=0` (otherwise dashboards stay green indefinitely instead of showing unknown), and persist `last_attempt_at` on failure so retries do not hammer bandwidth or latency budgets every tick. However, when a fail-closed stale deadline (`max_stale_seconds`) applies, do not blindly sleep a full healthy steady-state refresh interval (e.g. `300s`) after a failure if `2–3 × refresh_interval` reaches `max_stale_seconds` (turning two transient blips into a false critical page): keep the full refresh interval for healthy steady-state runs, use bounded escalating failure-retry backoff (e.g. `30s -> 60s -> 120s`, plus an optional short wall-bounded in-call retry) strictly inside the stale window, never advance `last_success_at` or extend `max_stale_seconds` on failed attempts, and still fail closed (`probe_ok=0`, omitting stale gauges) once genuine failures exceed `max_stale_seconds`.
- **Gate passive-observer counters on upstream freshness.** When an exporter derives windowed failure counts from an upstream observer's database or `last-run.json`, a stale or missing upstream file must mark `probe_ok=0` and omit the windowed counters rather than emitting `0` failures with `probe_ok=1` (a dead observer otherwise looks like zero incidents).
- **Do not let an unconditional exporter heartbeat mask failing probes — and exclude roaming endpoints from always-on P1 rules.** If `exporter_last_success_timestamp` advances whenever the scrape wrapper completes even though individual probes emit `probe_ok=0`, alert rules must explicitly evaluate `probe_ok == 0` and upstream source age rather than watching only the exporter timestamp. Keep always-on P1 LAN-availability rules scoped to stationary infrastructure targets; pinging a sleeping or roaming laptop from sibling hosts manufactures predictable false pages.

## The two-tier rule

| Tier | Meaning | Watchdog equivalent |
|---|---|---|
| **Page** | Immediate human action required | Send a notification |
| **Ticket** | Action needed but not now | Open a durable responsibility record with an owner or supervision path — not a log line only |

A personal watchdog almost never has a true page. Default everything to ticket (a durable responsibility record, not a bare log line). For a repairing watchdog, page only when *all* of these hold; a business observer uses the observation-gap deadline above rather than waiting for an inapplicable repair ladder:

1. The failure **persists** beyond the self-recovery window (patient mode already filtered blips), and
2. The watchdog's **full remediation ladder failed** — the human is genuinely the next rung, and
3. This is the **first** time this failure sequence pages (cool-down suppresses repeats).

## Delivery stages, cooldown, and recovery

A ticket for a deferred actionable background failure is a **durable responsibility record** plus a consumable owner or an independent supervision path — not necessarily an urgent human page. Transient or log-only diagnostics remain allowed when no action is owed.

Distinguish delivery stages separately: **attempted** → **API or transport accepted** → **recipient consumed**. Recipient consumption needs its own receipt; an API acceptance does not establish that anyone saw or processed the message.

- **Failed attempts do not consume the successful-delivery cooldown** — the cool-down protects the channel after a delivered message; suppressing the retry because delivery failed turns a working watchdog into a silent one. Neither advance the incident fingerprint nor overwrite `last_notified_at` when delivery fails, and test stateful notifiers across multi-tick sequences (including reading back initial `null` timestamps after a healthy first run) so tick-2 deserialization bugs cannot hide behind a passing single-run test.
- **Unknown sends retain their identity and must not auto-replay** — an unacknowledged send is reconciled explicitly, not blindly re-sent, or one transport hiccup multiplies into repeat pages.
- **Recovery pairs to the prior accepted failure** — old or unknown successes do not clear a current incident; a recovery notice means nothing unless the failure notice it answers actually reached the channel.

### Adaptive cadences, quiet windows, and startup delays

When a watched job uses adaptive backoff, quiet hours, or a delayed first run after restart, checking only downstream work-ledger timestamps guarantees false stall alerts (or, if widened naively, hides a dead scheduler for a full day).

- **Use dual-layer liveness.** Make the primary check verify scheduler heartbeats (idle, quiet-window, skipped, completed, and startup `started` lines) within a short window (e.g. `2.5×` the base heartbeat interval), and widen the downstream work-ledger idle floor to cover worst-case backoff plus the quiet window whenever the scheduler heartbeat is confirmed healthy.
- **Include startup heartbeats.** If the scheduler intentionally delays its first round by one full interval after container or process restart, include the startup event in the heartbeat pattern so deployments do not trigger a false missing-heartbeat page during the first interval.
- **Suppress during known standdown states.** Suppress missing-heartbeat and stall alerts when the job is intentionally paused or legitimately stopped by an expected daily budget cap.

### Primary-channel blackout and probe blindness

A watchdog whose primary notification transport or remote probe fails silently becomes indistinguishable from a healthy system.

- **Never swallow delivery failures silently — and decouple health persistence from alert state.** When sending an alert or recovery notice fails (e.g., proxy/TLS EOF or messaging relay outage), still persist the fresh `health.json` snapshot so observers and dashboards reflect live check results, while leaving alert dedup/cooldown `state.json` untouched so the failed alert retries next cycle. Guard secondary JSONL receipt appends against `OSError`, strip interactive proxy variables from unattended notifier subprocesses when direct API access is expected, write a clear diagnostic line to `stderr` (never exit `0` with an empty error log), and, when authorized on the host, emit a bounded local fallback notification so outages in a remote messaging relay do not create a silent blackout.
- **Alert on consecutive probe blindness.** Persist a consecutive `unreachable_streak` counter across runs whenever a remote target (SSH/HTTP) cannot be reached; reset it on the next healthy probe, and raise an explicit unreachable alert once the streak crosses the configured threshold instead of silently skipping target log checks.

## Notification throttling

The measurable harm is fatigue, not the notification itself: teams receiving >120 alerts/day showed 46% slower response and 23% lower resolution accuracy; an alert-to-actionable ratio below ~20% means you have a noise problem, and noise trains the human to ignore the channel that matters.

Rate pattern for repeated identical failures (from the published dynamic rate-limiting algorithm):

- **Critical**: notify immediately, then exponential backoff per identical failure — 5 min → capped at 30 min.
- **Lower severity**: initial 15-min delay, backoff capped at 2 h.
- **Entering cool-down**: exactly one notification saying "standing down for X, will retry then, silence until then" — this single message is what makes the silence trustworthy rather than indistinguishable from a dead watchdog.

### Channel isolation and fingerprint stability

Common causes of alert fatigue still occur even when a cooldown or renotify timer exists:

- **Isolate ops alerts from shared business channels.** Infrastructure and scheduler health alerts do not belong in a shared collaboration or document-update group where periodic cards drown out team updates. Route single-operator alerts to a dedicated **bot 1:1 direct message** where the messaging transport supports bot DMs (or a dedicated ops-only channel/webhook or local surface otherwise), and route multi-operator or shared-on-call alerts to a dedicated ops channel rather than one person's DM. Prefer an app/bot identity over a personal user OAuth token for unattended senders (avoids periodic user-token refresh outages and separates alert threads from personal chat), and pin the resolved destination ID in config so misrouted sends fail closed. After switching destinations, confirm **recipient-side delivery** per `## Delivery stages, cooldown, and recovery` when a read-only recipient probe exists: verify the new target displays the delivered card, and after at least one post-reload alert-emitting cycle confirm the retired group has zero new ops alerts after cutover.
- **Keep incident fingerprints stable across volatile counters and in-progress worker snapshots.** Incident fingerprints must capture the actionable failure class, never counters or totals that jitter across runs (such as round counts, elapsed hours, or fluctuating per-source completion tallies). When a watched periodic worker overwrites its health file at cycle start with a fresh in-progress status that omits terminal fields, prefer fixing the producer first so terminal fields remain sticky across heartbeats (`references/quiet-watchdog-patterns.md` Pattern 9). When you cannot modify the producer, guard the consumer state machine across **every** transition path while an in-progress snapshot is fresh (within its stuck-running timeout):
  1. **Change transitions:** suppress same-severity change alerts caused only by omitted terminal fields, while still alerting immediately when a brand-new orthogonal failure cause or severity escalation appears.
  2. **Recovery transitions:** suppress recovery notices until a completed non-in-progress cycle confirms the fault cleared.
  3. **Scheduled renotify and baseline persistence:** keep scheduled renotify and stuck-running alerts active, and preserve the last emitted terminal fingerprint and issue set when renotifying during an in-progress snapshot — overwriting the baseline with the transient in-progress shape causes a spurious change alert on the very next terminal poll.
- **Preserve cooldown per independent incident.** Replay two active incidents, A and B. If an incomplete check omits A, keep it active and send no recovery. When a later check confirms A's recovery, pair it with A's accepted notice. B keeps its last successful-send time and next reminder remains due on its original schedule. A shared message can group eligible incidents while keeping their delivery states independent.
- **Stage scheduled business alerts privately and gate on context freshness.** Before routing a new or newly modified periodic status or escalation card to a shared team group, deliver it to a private self-DM or dedicated test channel first until real output is verified. Gate every dispatch on a fresh, completed upstream observation cycle — reject `running`, `failed`, stale timestamps, or failed required sources rather than publishing outdated "blocked" or "overdue" items to a team channel.
- **Separate required-source health from non-blocking historical or observational ad-hoc backlog.** In a multi-source periodic observer, track required-source health (such as `required_observation_grade`, consecutive required-source partial rounds, and last required-source success timestamp) independently from non-blocking historical or observational ad-hoc entries, and provide a reversible archive path (`--dry-run`, exclusive `0600` pre-change backup, and lossless archive JSON) to retire settled backlog. Otherwise an immortalized historical ad-hoc entry inflates global partial-round streaks into permanent alert fatigue and masks real required-source failures. Keep the isolation strictly fail-closed: worker non-zero exits, unverified downstream sync, an empty required-source list, unlisted broken sources, unknown/error-class ad-hoc failures, and stale explicit timestamps must still alert; validate integer streak counters with strict `type(v) is int` (never `isinstance(v, int)` in Python, which accepts JSON booleans `True`/`False`).

## Queue throughput and issue cardinality

A notifier has a measurable drain rate. Before enabling per-issue notifications, compare the number of distinct active issues with `backlog_horizon / send_interval`. In a hypothetical 42-issue burst with a 6-second send interval and a 180-second horizon, only 30 messages can leave the queue; 12 remain. With continued arrivals, the oldest still-pending item will exceed the threshold even when every send succeeds.

When active issue cardinality exceeds drain capacity:

- aggregate issues that share one operator action or root cause into one message;
- keep per-issue detail in the durable state/event log, not the chat channel;
- treat a notification-backlog signal as a ticket about the notification system, not another page that re-enters the same unthrottled queue;
- suppress or coalesce the backlog alert itself until the queue is below the measured capacity.

**War story.** A capture inspector exposed more distinct active issues than the notifier could drain inside its backlog horizon. The queue therefore declared backlog even while sends were succeeding, and that alert became another queued message that amplified the condition it described.

## Message content

- State is read live when composing the message, never frozen at watchdog-authoring time (see `quiet-watchdog-patterns.md` Pattern 1 — a fixed "still broken" template kept lying for 2h after the system healed).
- Include the environment fingerprint that lets a human correlate later: for network watchdogs, gateway + local IP (SSIDs are unreadable on modern macOS); for thermal ones, the top process at that moment.
- End with the one action the human can take, or say explicitly "no action needed — auto-retry at HH:MM."
- For local `osascript` notifications, pass dynamic title and body as `argv` (`osascript -e 'on run argv' -e 'display notification (item 2 of argv) with title (item 1 of argv)' -e 'end run' -- "$title" "$body"`) after collapsing newlines rather than interpolating into an AppleScript string literal (multi-line stderr or quotes break string interpolation with `-2741`), and inspect a delivered card in Notification Center on the target Mac. Distinct watchdogs can appear under `Script Editor`; an `osascript` exit code does not establish the user-visible app name.
- When the displayed app name is generic, put the watcher or monitored service in the notification title so the reader can identify its log without opening the card.

## Local notifications are not visible

Use this path when a job emitted a notification but the user reports no banner or card.
Start with the installed job and the target Mac's notification UI; further code checks
do not resolve missing display evidence. Keep the original test's title and time so
an older card cannot be mistaken for the new result.

1. **Identify the sender.** Inspect an existing matching card or the application's
   notification settings. An `osascript` notification can appear under Script Editor;
   verify the actual sender before changing an application's permissions.
2. **Check the application's display options.** In System Settings → Notifications,
   inspect Allow Notifications, Desktop and the banner/alert style, and Notification
   Center. Match the requested surface: a card in Notification Center does not prove
   that a desktop banner appeared. Labels vary by macOS version.
3. **Check the active Focus.** Inspect whether the sender is allowed or silenced.
   Within the task's authorization, prefer the specific application's exception;
   do not disable Focus globally merely to make one job visible.
4. **Check sharing suppression.** Inspect “when mirroring or sharing the display”
   in Notifications, and whether sharing/mirroring is active. A virtual display's
   presence alone does not establish that suppression caused the failure. Changing
   this setting affects other applications too: explain that scope and obtain
   authorization if it is not already covered, then retain the original value for
   recovery. See [Apple's Notifications settings](https://support.apple.com/guide/mac-help/mchl205da693/mac).
5. **Read back the active setting.** Prefer the native settings UI. A successful
   preference-file write or a notification database entry is supporting evidence,
   not proof that the active setting changed or that a banner rendered. If the UI
   remains unchanged, keep the change unverified; do not use historical preference
   paths or guessed private APIs as a replacement for that observation. Respect
   host input/foreground refusals and do not restart shared notification services.
6. **Test the installed path once after a relevant change.** Use a safe event from
   the actual installed sender, then inspect a matching new banner or card on the
   target Mac. A standalone probe of another sender cannot accept the job. When
   only human observation can settle visibility, request that observation and keep
   the result pending; do not repeatedly send uncertain tests or report restoration
   from command success. Actual reading by the user remains separate from rendering.

Stop when the requested surface is observed, or state the exact remaining display
or host-permission gap and its next action. Preserve the original job's state and
notification deduplication; this diagnosis does not authorize re-running its
business action or changing delivery channels.

### Append-only log readers and non-zero degraded exits

Recurring observer patterns generate false critical pages even when cooldown and deduplication are in place:

- **Scope append-only log parsing to the latest run block.** Never test for historical failure tokens (e.g. a past timeout or broken-runtime abort) across the entire tail of an append-only `StandardErrorPath` or daily log; one earlier incident will permanently mask subsequent healthy or partially degraded runs. Split from the latest run header first, and still fail closed to `fault` if any crash or timeout signature appears *after* the expected degraded marker in that latest block.
- **Extract timeout and host-pressure signals before truncating summaries.** When formatting failure snippets to a display length cap (e.g. 160 characters), detect timeout signatures and pressure-correlation flags on the full untruncated error text first — long command arguments otherwise push `timed out after Ns` past the cap and hide load-storm correlation.
- **Model expected non-zero degraded exits explicitly.** When a periodic job exits non-zero (e.g. `rc=1`) during an intentional quiet/cooldown deferral because it also reports a known degraded sub-state (such as pending acknowledgements or quarantined backlog), returning `"healthy"` from the evidence reader causes an outer non-zero exit guard to reject the explanation and escalate it to a false critical fault. Classify that combination explicitly as `degraded`, subject to freshness bounds and a trailing-crash check.
- **Evaluate explicit structured receipt outcomes before `rc == 0` and append-only logs.** When a scheduled job still exits `0` on lock contention, premise-unavailable skips, or an explicit failure/degraded receipt, the health observer must classify those explicit receipt fields before falling through to `rc == 0`, advance `last_success_at` only on verified terminal success (never copy a failed or skipped run's `completed_at` into `last_success_at`), and run any fallback tail scan of an append-only `StandardErrorPath` only *after* explicit structured outcomes so stale log lines cannot mask a newer explicit failure class or recovery.
- **Fail closed on top-level `error` or `"unknown"` status in upstream consumer receipts.** Do not fall through to `ok` merely because `status != "error"`. Explicitly flag upstream receipts carrying a non-empty top-level `error`, `status="unknown"`, or `source_registry="unknown"` so broken or uninitialized consumer states never appear fake-green.

## Anti-patterns

- **Notify on every cycle** — the "all failed" message re-sent every interval. This is the single most common way a watchdog burns its channel.
- **Notify on recovery only after having never notified the failure** — noise without information; recovery notices only pair with a prior failure notice.
- **Health-OK notifications** — a green cycle is the default state and produces log lines, never messages.
