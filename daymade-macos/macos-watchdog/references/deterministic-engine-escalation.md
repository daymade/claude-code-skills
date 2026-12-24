---
name: deterministic-engine-escalation
description: >-
  Architecture, health/ledger schemas, read-only escalation-check probe contract,
  and env -i verification matrix for running recurring macOS operational workflows
  in launchd with exception-only agent or operator escalation.
---

# Deterministic `launchd` Engine + Exception-Only Escalation

Use this pattern for recurring macOS operational tasks running `>= daily`
(syncs, ingestion pipelines, reconcilers, archival loops, or scheduled audits)
instead of waking an LLM coding agent on a cron schedule. Running the repeatable
control loop inside `launchd` eliminates steady-state token spend, prevents
cycle-to-cycle behavioral drift, and turns silent failures into explicit,
machine-verifiable escalation triggers.

## Execution architecture

Split the workflow into two strictly separated components:

1. **Deterministic `launchd` engine (writer):** owns the scheduled execution
   loop, state mutations, watermarks, and structured receipts.
2. **Thin read-only `escalation-check` probe (reader):** inspects the engine's
   receipts and tells an external scheduler, coding-agent wake hook, or alert
   monitor whether human or agent intervention is actually needed.

### Six-stage deterministic engine loop

Run every scheduled cycle through these six stages in order:

1. **Ingest:** discover incremental work since the persisted watermark using
   bounded deterministic reads (avoid unbounded history scans; see
   [probe-cost.md](probe-cost.md)).
2. **Validate and safety-gate:** verify input schemas, idempotency keys,
   volume/rate caps, and domain safety fuses before any mutating step. Divert
   ambiguous, malformed, or out-of-policy records into a durable quarantine queue
   rather than guessing or crashing unrelated valid records.
3. **Execute:** apply deterministic business actions. Keep LLMs out of the
   control loop (never put an LLM in charge of scheduling, retries, shell
   orchestration, or watermark advancement). When semantic classification or
   extraction is genuinely required, confine LLM usage strictly to a
   **pure-function structured judgment step** with strict schema validation,
   an explicit confidence threshold, and deterministic quarantine fallback on
   low confidence, parse failure, or API error.
4. **Readback:** independently verify the intended downstream state change
   before marking a work unit completed.
5. **Atomic watermark:** persist watermark advancement strictly via
   write-temp + `fsync` + atomic rename (`os.replace()`) **only after** readback
   succeeds, so crashes or timeouts never silently skip unprocessed work.
6. **Quiet-success receipts (`health.json` + `ledger.jsonl`):** atomically
   replace `health.json` and append one JSONL record to `ledger.jsonl`.
   Preserve sticky error context across in-progress heartbeats
   ([Pattern 9](quiet-watchdog-patterns.md#pattern-9-terminal-phase-is-sticky-across-heartbeats))
   and advance `last_success_at` only on verified terminal completion
   ([alert-discipline.md](alert-discipline.md#append-only-log-readers-and-non-zero-degraded-exits)).
   Healthy cycles emit zero notifications
   ([alert-discipline.md](alert-discipline.md#tier-zero-the-failure-signal-must-exist-before-it-can-be-throttled)).

Pair the engine plist with the standard `launchd` runtime hygiene:

- Set explicit minimal `EnvironmentVariables` (`HOME`, deterministic `PATH`,
  and required non-secret absolute paths — see
  [launchd-plist-reference.md](launchd-plist-reference.md#resource-and-environment-control)
  and [SKILL.md § Deploy](../SKILL.md#deploy-mechanics-that-bite) item 2).
- Use `ProcessType: Standard` without `Nice` or `LowPriorityIO` for SLA-bound
  engines and probes
  ([launchd-plist-reference.md](launchd-plist-reference.md#fail-closed-alert-guards-and-child-cli-starvation-under-background-qos)).
- Reserve a bounded finalize window inside any hard outer timeout so receipts
  always flush before `SIGTERM`
  ([Pattern 14](quiet-watchdog-patterns.md#pattern-14-reserve-finalize-budget-and-cap-child-timeouts-inside-hard-timed-workers)).

## Read-only `escalation-check` probe contract

An external scheduler, agent wake hook, or alert monitor invokes
`escalation-check` on a cheap cadence (for example, `if escalation-check; then wake_handler; fi`).
The probe must be strictly read-only — it must never write or advance daemon
cooldowns, locks, circuit breakers, or watermarks
([Pattern 11](quiet-watchdog-patterns.md#pattern-11-read-only-cli-checks-must-never-mutate-shared-privileged-daemon-state)).

| Exit code | Meaning | Exact condition |
|---|---|---|
| `1` | **Silent / healthy** (do NOT escalate) | `health.json` is readable, valid JSON matching the schema, fresh within the active-window SLA, `consecutive_failures < failure_threshold`, `quarantine_pending == 0`, and `safety_fuses_tripped == 0` |
| `0` | **Escalate** (wake agent/operator) | **ONLY** when at least one trigger fires: failure streak (`consecutive_failures >= failure_threshold`), stale heartbeat (exceeds active-window SLA), unreadable/missing/malformed `health.json`, safety-fuse trip (`safety_fuses_tripped > 0`), or non-empty quarantine backlog (`quarantine_pending > 0`) |

### Fail-closed guardrails for `escalation-check`

- **Strict type validation:** validate integer counters with strict
  `type(v) is int` (never `isinstance(v, int)` in Python, which treats JSON
  booleans `True`/`False` as integers) and reject negative numbers or naive
  (timezone-less) timestamps as malformed (`exit 0`).
- **Active-window SLA vs. quiet hours:** evaluate heartbeat freshness against
  the active-window SLA (and quiet-window / adaptive-cadence boundaries per
  [alert-discipline.md](alert-discipline.md#adaptive-cadences-quiet-windows-and-startup-delays))
  so expected off-window sleep stays silent while a dead active-window job
  escalates promptly.
- **Prevent Python crash collision with `exit 1`:** Python exits `1` on an
  unhandled exception, which collides with "silent/healthy"
  ([Pattern 13](quiet-watchdog-patterns.md#pattern-13-fail-closed-shell-gates-must-use-a-distinct-non-error-exit-sentinel)).
  Wrap `escalation-check`'s `main()` in a top-level exception handler that logs
  a structured `probe_internal_error` reason and exits `0` (escalate). In any
  outer shell wrapper, treat only explicit `rc == 1` as healthy and escalate on
  any other code (`0`, `126`, `127`, or signal exits `>= 128`).
- **System Python 3.9 compatibility:** when invoking macOS `/usr/bin/python3`,
  keep pure-stdlib Python 3.9 syntax (normalize trailing `"Z"` to `"+00:00"`
  before `datetime.fromisoformat()`; see
  [Pattern 16](quiet-watchdog-patterns.md#pattern-16-validate-usrbinpython3-compatibility-and-bypass-plist-https_proxy-for-direct-probes)).

### Reference probe skeleton (Python 3.9+ stdlib)

```python
#!/usr/bin/env python3
"""Read-only escalation-check probe: exit 1 = silent/healthy, exit 0 = escalate."""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path


def _is_nonneg_int(value):
    return type(value) is int and value >= 0


def _parse_utc(raw):
    if not isinstance(raw, str) or not raw:
        return None
    normalized = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc)


def check_health(health_path, failure_threshold, default_sla_seconds, now=None):
    """Return (should_escalate, reasons)."""
    now = now or datetime.now(timezone.utc)
    try:
        data = json.loads(Path(health_path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return True, ["unreadable_health_receipt:" + type(exc).__name__]

    if not isinstance(data, dict):
        return True, ["malformed_health_receipt:not_object"]

    reasons = []
    checked_at = _parse_utc(data.get("checked_at"))
    sla = data.get("active_window_sla_seconds", default_sla_seconds)
    if not (type(sla) is int and sla > 0):
        reasons.append("invalid_active_window_sla")
    elif checked_at is None:
        reasons.append("invalid_checked_at")
    else:
        age_seconds = (now - checked_at).total_seconds()
        if age_seconds > sla:
            reasons.append("stale_heartbeat:%ds>%ds" % (int(age_seconds), sla))

    failures = data.get("consecutive_failures")
    quarantine = data.get("quarantine_pending")
    fuses = data.get("safety_fuses_tripped")

    if not _is_nonneg_int(failures):
        reasons.append("invalid_consecutive_failures")
    elif failures >= failure_threshold:
        reasons.append("failure_streak:%d>=%d" % (failures, failure_threshold))

    if not _is_nonneg_int(quarantine):
        reasons.append("invalid_quarantine_pending")
    elif quarantine > 0:
        reasons.append("quarantine_pending:%d" % quarantine)

    if not _is_nonneg_int(fuses):
        reasons.append("invalid_safety_fuses_tripped")
    elif fuses > 0:
        reasons.append("safety_fuses_tripped:%d" % fuses)

    return bool(reasons), reasons


def main(argv):
    if len(argv) < 2:
        print("escalate:missing_health_path")
        return 0
    health_path = argv[1]
    threshold = int(argv[2]) if len(argv) > 2 else 3
    default_sla = int(argv[3]) if len(argv) > 3 else 3600
    should_escalate, reasons = check_health(health_path, threshold, default_sla)
    if should_escalate:
        print("escalate:" + ",".join(reasons))
        return 0
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Exception as exc:  # fail closed: never let an unhandled crash exit 1
        print("escalate:probe_internal_error:" + type(exc).__name__)
        sys.exit(0)
```

## Quiet-success receipts and anti-drift runtime metric

Store both files in a durable user-owned state directory (for example,
`~/Library/Application Support/example-engine/`).

### `health.json` (atomically replaced each cycle)

Write to a sibling temporary file, flush/`fsync`, and replace with
`os.replace()` so readers never observe a half-written JSON file:

```json
{
  "schema_version": 1,
  "job_label": "com.example.sync-engine",
  "status": "ok",
  "checked_at": "2026-01-15T08:00:05Z",
  "last_success_at": "2026-01-15T08:00:05Z",
  "consecutive_failures": 0,
  "quarantine_pending": 0,
  "safety_fuses_tripped": 0,
  "active_window_sla_seconds": 3600,
  "last_error": null
}
```

### `ledger.jsonl` (one structured record appended per cycle)

Emit one compact JSON object per cycle (rotate or cap alongside engine logs):

```json
{"ts":"2026-01-15T08:00:05Z","run_id":"20260115T080000Z","status":"ok","elapsed_ms":412,"items_processed":18,"quarantined_count":0,"safety_fuses_tripped":0,"scratch_script_lines_written":0}
```

Required fields on every cycle record:

- `status`: terminal cycle verdict (`"ok"`, `"degraded"`, `"failed"`, or `"skipped_premise"`).
- `elapsed_ms`: strict non-negative integer duration of the cycle in milliseconds.
- `quarantined_count`: strict non-negative integer count of items diverted to quarantine in this cycle.
- `safety_fuses_tripped`: strict non-negative integer count of safety fuses triggered in this cycle.
- `scratch_script_lines_written`: strict non-negative integer count of ad-hoc runtime glue-script lines written or executed to complete this cycle (**target `0`**).

### Anti-drift runtime metric (`scratch_script_lines_written`)

`scratch_script_lines_written` measures architectural drift. Its steady-state
target is strictly `0`:

- A value of `0` confirms the cycle ran purely through versioned engine code.
- Any value `> 0` flags that a supposedly automated workflow is still leaning on
  ad-hoc runtime glue code (for example, dynamically generated shell/Python
  snippets or manual patch-ups) to finish its job.
- Treat recurring non-zero values as a refactoring trigger: promote the missing
  deterministic behavior into versioned, tested engine code rather than hiding
  or removing the counter.

## Pre-deployment verification under `env -i`

The implementing engineer or deploying operator executes these checks in the
workflow's own test suite and directly before `launchctl bootstrap` /
`kickstart` (`macos-watchdog` defines this contract; each workflow owns its
runner and `escalation-check` binary).

Run both binaries under `/usr/bin/env -i` supplying **only** the exact
`EnvironmentVariables` declared in the plist (never inherit an interactive
shell profile or `PATH`; see [SKILL.md § Deploy](../SKILL.md#deploy-mechanics-that-bite)
items 2 and 11):

```bash
# 1. Exercise the deterministic runner in launchd's minimal environment
/usr/bin/env -i \
  HOME="$HOME" \
  PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin" \
  /usr/bin/python3 /ABS/PATH/TO/engine.py --state-dir "$SCRATCH_STATE_DIR" --once

# 2. Exercise escalation-check on the resulting healthy health.json (expect rc=1)
/usr/bin/env -i \
  HOME="$HOME" \
  PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin" \
  /usr/bin/python3 /ABS/PATH/TO/escalation_check.py \
  "$SCRATCH_STATE_DIR/health.json" 3 3600
rc=$?
[ "$rc" -eq 1 ] || { echo "FAIL: expected silent/healthy exit 1, got $rc" >&2; exit 1; }
```

### Required bidirectional transition matrix

Before deploying or blessing a plist change, verify every transition below under
`env -i` against isolated scratch fixtures:

| Case | Fixture state | Expected exit | Additional assertion |
|---|---|---|---|
| Healthy control | Fresh `health.json` within SLA; `consecutive_failures < threshold`; `quarantine_pending == 0`; `safety_fuses_tripped == 0` | `1` (silent) | Zero stdout/stderr noise; state directory files and mtimes remain completely unchanged |
| Failure streak | `consecutive_failures == threshold` | `0` (escalate) | Diagnostic names failure streak |
| Stale heartbeat | `checked_at` older than `active_window_sla_seconds` | `0` (escalate) | Diagnostic names stale heartbeat |
| Unreadable / malformed receipt | Missing file, truncated JSON, naive timestamp, or boolean `"quarantine_pending": true` | `0` (escalate) | Fails closed; never falls through to `exit 1` |
| Safety-fuse trip | `safety_fuses_tripped > 0` (even with `status: "ok"` and fresh `checked_at`) | `0` (escalate) | Diagnostic names safety fuse |
| Quarantine backlog | `quarantine_pending > 0` (even with `consecutive_failures == 0`) | `0` (escalate) | Diagnostic names quarantine backlog |
| Recovery transition | Faulted state (`exit 0`) followed by one verified clean runner cycle | `0` → `1` | Cleared receipt returns to silent without manual state edits |
| Runner minimal-env cycle | Runner executed under `env -i` into scratch state dir | `0` (runner) | Valid atomic `health.json` plus one new `ledger.jsonl` line with `status`, `elapsed_ms`, `quarantined_count`, `safety_fuses_tripped`, and `scratch_script_lines_written == 0` |
