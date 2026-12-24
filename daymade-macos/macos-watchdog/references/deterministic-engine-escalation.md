---
name: deterministic-engine-escalation
description: >-
  Architecture, per-object SQLite ledger and candidate cache, pure-API vs.
  decoupled browser/UI tail lane, health/ledger schemas, canonical sorted
  signature escalation state machine, and env -i verification matrix for
  running recurring macOS operational workflows in launchd with exception-only
  agent or operator escalation.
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

## Per-object SQLite control ledger and candidate cache

A single global watermark (`last_processed_cursor`) couples every record into
one all-or-nothing transaction: when one malformed or rate-limited item fails,
freezing the cursor stalls all subsequent healthy records, while advancing it
silently drops the failed record. Separate **discovery progress** from
**per-item execution state**:

- **Global ingest cursor (discovery only):** advances atomically as soon as
  newly discovered work items are durably recorded in the local ledger.
- **WAL-mode SQLite control ledger (per-object lifecycle):** open the engine's
  control database with `PRAGMA journal_mode=WAL;`, `PRAGMA busy_timeout=5000;`,
  and `PRAGMA synchronous=NORMAL;`, wrapping state mutations in
  `BEGIN IMMEDIATE` transactions. Track each record independently by its stable
  idempotency key (`object_id`):
  - Core columns: `object_id` (`PRIMARY KEY`), `state` (`pending`,
    `in_progress`, `succeeded`, `retry_wait`, `quarantined`, `dead_letter`),
    `attempt_count`, `next_retry_at` (UTC ISO-8601), `input_hash`,
    `prompt_version`, `last_error`, `updated_at`, and `completed_at`.
  - One poisoned record transitions to `retry_wait` (exponential backoff) or
    `quarantined` / `dead_letter` without blocking healthy sibling records from
    completing in the same cycle.
  - Keep read-only observers strictly read-only (`?mode=ro` URI or
    `PRAGMA query_only=ON` without creating WAL/SHM side effects in daemon
    storage; see
    [Pattern 11](quiet-watchdog-patterns.md#pattern-11-read-only-cli-checks-must-never-mutate-shared-privileged-daemon-state)).
- **Content-hashed candidate cache (`sha256(canonical_inputs + prompt_version)`):**
  when stage 3 includes a pure-function structured LLM step, persist its
  validated structured output in a `candidate_cache` table keyed by:
  ```python
  cache_key = hashlib.sha256(
      json.dumps(
          {"inputs": canonical_inputs, "prompt_version": prompt_version},
          sort_keys=True,
          separators=(",", ":"),
      ).encode("utf-8")
  ).hexdigest()
  ```
  - **Zero duplicate model calls on transient retries:** when a downstream API
    write, lock contention, or timeout forces a retry on the next cycle, the
    engine reuses the cached candidate rather than paying for another inference
    call. Changing inputs or bumping `prompt_version` naturally produces a new
    hash and invalidates the old entry.
  - **Mandatory re-validation on every apply:** a cache hit skips *generation*
    only, never *validation*. Deterministic safety gates, schema validators,
    policy rules, and post-write readback checks MUST re-run on every cached
    apply attempt so tightened safety gates immediately catch stale cached
    candidates instead of executing them blindly.

## Pure-API core lane vs. decoupled browser/UI tail lane

High-frequency `launchd` main loops degrade quickly when coupled to browser DOM
selectors, modal dialogs, or GUI focus state. Split API-capable work from
unavoidable browser/UI post-processing into two failure domains:

- **Core pure-API lane (high-frequency `launchd` loop):** strictly browser-free
  and headless (HTTP APIs, CLIs, local SQLite/file I/O). Runs ingest,
  validation, safety gates, API mutations, readback, and ledger commits at full
  cadence with predictable wall time and zero GUI interference. When an item
  requires an unavoidable browser or GUI follow-up step, the core lane enqueues
  a durable tail-lane record (`tail_state = 'queued'`) in the per-object SQLite
  ledger and finishes its core cycle cleanly.
- **Decoupled browser/UI tail lane (isolated worker or phase):** runs on a
  separate lower-frequency LaunchAgent or bounded post-core drain phase with an
  explicit tab/space and focus-safety budget
  ([SKILL.md § Deploy](../SKILL.md#deploy-mechanics-that-bite) item 8) and
  batch throttling
  ([Pattern 6](quiet-watchdog-patterns.md#pattern-6-batch-loops-throttle-by-default)):
  1. **Per-object exponential backoff:** failed UI items increment
     `tail_attempt_count` and set
     `tail_next_retry_at = now + min(max_backoff, base_backoff * 2**(attempts - 1))`
     (for example, 5 min → 10 min → 20 min → 40 min → capped), skipping
     ineligible rows cleanly until due.
  2. **Bounded attempts → dead-letter / quarantine:** after `max_tail_attempts`
     (for example, `5`), transition the item to `dead_letter` / `quarantined`
     and include its ID in `health.json` (`quarantine_pending` /
     `quarantine_ids`) rather than retrying forever.
  3. **Cycle circuit breaker:** track consecutive browser/UI errors within a
     single cycle (`consecutive_ui_errors >= circuit_breaker_threshold`, e.g.,
     `3`). Once tripped, **abort the remaining tail queue for the current cycle
     immediately** so an expired web session, changed DOM selector, or browser
     crash never burns through every queued item's retry budget in one pass.
     Persist partial progress and publish `tail_lane.circuit_open: true` in
     `health.json` independently from core API status so operators immediately
     see that core ingestion stayed healthy while the UI tail tripped.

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

### Canonical sorted `signature` escalation state machine

A stateless probe that exits `0` on every polling tick while a fault or
quarantine item stays open turns an hourly or 15-minute scheduler into a
repeat-wake storm. Layer a **canonical sorted `signature` state machine** on
top of the read-only health check while preserving daemon state isolation:

1. **Canonical sorted `escalation_signature`:** before hashing, canonicalize
   all active fault classes, `active_faults`, `quarantine_ids`, and
   `safety_fuse_ids` with deterministic sorting and deduplication
   (`sorted(set(...))`), excluding volatile per-tick fields (`age_seconds`,
   timestamps, run IDs, and raw failure-count increments past threshold; see
   [alert-discipline.md § Channel isolation and fingerprint stability](alert-discipline.md#channel-isolation-and-fingerprint-stability)).
   Reordered lists (e.g., `["item-b", "item-a"]` vs. `["item-a", "item-b"]`)
   hash to the exact same SHA-256 `escalation_signature`, while adding a new
   fault class or quarantined item yields a brand-new signature.
2. **Probe-owned `escalation_state.json` (isolated from daemon state):** store
   escalation dedup state in a separate probe-owned file updated via sibling
   temp file + `fsync` + `os.replace()`. Never mutate the engine's
   `health.json`, watermarks, SQLite ledger, or daemon cooldown files
   ([Pattern 11](quiet-watchdog-patterns.md#pattern-11-read-only-cli-checks-must-never-mutate-shared-privileged-daemon-state)).
   Omit `--state-file` (or pass `--dry-run`) for strictly stateless inspection.
   When downstream alert/wake delivery can fail transiently, evaluate with
   `--dry-run` first and commit `escalation_state.json` only after delivery
   acceptance so failed sends never consume the reminder SLA
   ([alert-discipline.md § Delivery stages, cooldown, and recovery](alert-discipline.md#delivery-stages-cooldown-and-recovery)).
   Schema:
   ```json
   {
     "schema_version": 1,
     "last_notified_signature": null,
     "last_notified_at": null,
     "last_acked_signature": null,
     "last_acked_at": null
   }
   ```
3. **Exit code and transition matrix:**

| Condition | State file mutation | Output contract | Exit code |
|---|---|---|---|
| **Healthy** (zero faults, zero quarantine, zero safety fuses, fresh valid receipt) | Reset all 4 fields to `null` if previously active/corrupt; leave clean file untouched | Silent by default (`transition: "healthy"` or `"recovery_reset"` with `--json`) | `1` |
| **Safety fuse tripped** (`safety_fuses_tripped > 0`, non-empty `safety_fuse_ids`, or malformed safety-fuse field) | Update `last_notified_signature` + `last_notified_at` (NEVER suppressed, even if unchanged or acked!) | JSON with `"escalate": true`, `"transition": "safety_fuse"`, `"suppressed_unchanged": false` | `0` |
| **New or worsened `signature`** (first onset, signature changed, or corrupt `escalation_state.json`) | Record `last_notified_signature` + `last_notified_at`; clear stale `last_acked_*` | JSON with `"escalate": true`, `"transition": "onset"` or `"new_or_worsened"`, `"suppressed_unchanged": false` | `0` |
| **Unchanged `signature` within reminder SLA** (e.g., `< 6h` / `21600s` in active window since `max(last_notified_at, last_acked_at)` for matching ack) | No write (preserve existing notify/ack timestamps) | JSON with `"escalate": false`, `"transition": "suppressed_unchanged"`, `"suppressed_unchanged": true` | `1` |
| **Unchanged `signature` past reminder SLA** (`>= reminder_sla_seconds` elapsed) | Update `last_notified_at` to `now` (keep signature and ack fields) | JSON with `"escalate": true`, `"transition": "reminder_sla"`, `"suppressed_unchanged": false` | `0` |

### Reference probe skeleton (Python 3.9+ stdlib)

This runnable Python 3.9+ stdlib reference implements both stateless mode (no
`--state-file`) and the canonical sorted-`signature` state machine
(`--state-file`). The repository's own hermetic test suite
(`tests/test_deterministic_engine_probe.py`) extracts and executes this exact
block under `/usr/bin/env -i` across every transition in the matrix below.

```python
#!/usr/bin/env python3
"""Escalation-check probe with canonical sorted signature dedup.

Exit codes:
  1 = silent/healthy or suppressed unchanged within reminder SLA
  0 = escalate (onset, new/worsened signature, reminder SLA, safety fuse, or fail-closed error)
"""

import argparse
import hashlib
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

STATE_FIELDS = (
    "last_notified_signature",
    "last_notified_at",
    "last_acked_signature",
    "last_acked_at",
)


def _is_nonneg_int(value):
    return type(value) is int and value >= 0


def _is_pos_int(value):
    return type(value) is int and value > 0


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


def _format_utc(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate_str_list(raw, field_name):
    if raw is None:
        return [], None
    if not isinstance(raw, list) or any(
        not isinstance(item, str) or not item for item in raw
    ):
        return [], "invalid_" + field_name
    return sorted(set(raw)), None


def _empty_state():
    return {
        "schema_version": 1,
        "last_notified_signature": None,
        "last_notified_at": None,
        "last_acked_signature": None,
        "last_acked_at": None,
    }


def _atomic_write_json(path, payload):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(target.parent), prefix=".escalation-state-", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, sort_keys=True, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, str(target))
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _load_state(state_path):
    target = Path(state_path)
    if not target.exists():
        return _empty_state(), False, False
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return _empty_state(), True, True
    if not isinstance(raw, dict):
        return _empty_state(), True, True
    state = _empty_state()
    for key in STATE_FIELDS:
        val = raw.get(key)
        if val is not None and (not isinstance(val, str) or not val):
            return _empty_state(), True, True
        if key.endswith("_at") and val is not None and _parse_utc(val) is None:
            return _empty_state(), True, True
        state[key] = val
    return state, True, False


def compute_escalation_signature(
    fault_classes,
    quarantine_ids=(),
    safety_fuse_ids=(),
    quarantine_pending=0,
    safety_fuses_tripped=0,
):
    canonical = {
        "fault_classes": sorted(set(fault_classes)),
        "quarantine_ids": sorted(set(quarantine_ids)),
        "safety_fuse_ids": sorted(set(safety_fuse_ids)),
    }
    if quarantine_pending > 0:
        canonical["quarantine_pending"] = quarantine_pending
    if safety_fuses_tripped > 0:
        canonical["safety_fuses_tripped"] = safety_fuses_tripped
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def check_health(health_path, failure_threshold, default_sla_seconds, now=None):
    """Return structured health evaluation without mutating daemon state."""
    now = now or datetime.now(timezone.utc)
    try:
        data = json.loads(Path(health_path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        fault = "unreadable_health_receipt:" + type(exc).__name__
        return {
            "should_escalate": True,
            "reasons": [fault],
            "safety_fuse_tripped": False,
            "escalation_signature": compute_escalation_signature([fault]),
        }

    if not isinstance(data, dict):
        fault = "malformed_health_receipt:not_object"
        return {
            "should_escalate": True,
            "reasons": [fault],
            "safety_fuse_tripped": False,
            "escalation_signature": compute_escalation_signature([fault]),
        }

    reasons = []
    fault_classes = []
    safety_fuse_active = False

    checked_at = _parse_utc(data.get("checked_at"))
    sla = data.get("active_window_sla_seconds", default_sla_seconds)
    if not _is_pos_int(sla):
        reasons.append("invalid_active_window_sla")
        fault_classes.append("invalid_active_window_sla")
    elif checked_at is None:
        reasons.append("invalid_checked_at")
        fault_classes.append("invalid_checked_at")
    else:
        age_seconds = (now - checked_at).total_seconds()
        if age_seconds > sla:
            reasons.append("stale_heartbeat:%ds>%ds" % (int(age_seconds), sla))
            fault_classes.append("stale_heartbeat")

    failures = data.get("consecutive_failures")
    quarantine = data.get("quarantine_pending")
    fuses = data.get("safety_fuses_tripped")

    if not _is_nonneg_int(failures):
        reasons.append("invalid_consecutive_failures")
        fault_classes.append("invalid_consecutive_failures")
    elif failures >= failure_threshold:
        reasons.append("failure_streak:%d>=%d" % (failures, failure_threshold))
        fault_classes.append("failure_streak")

    quarantine_count = 0
    if not _is_nonneg_int(quarantine):
        reasons.append("invalid_quarantine_pending")
        fault_classes.append("invalid_quarantine_pending")
    else:
        quarantine_count = quarantine
        if quarantine > 0:
            reasons.append("quarantine_pending:%d" % quarantine)
            fault_classes.append("quarantine_pending")

    fuses_count = 0
    if not _is_nonneg_int(fuses):
        safety_fuse_active = True
        reasons.append("invalid_safety_fuses_tripped")
        fault_classes.append("invalid_safety_fuses_tripped")
    else:
        fuses_count = fuses
        if fuses > 0:
            safety_fuse_active = True
            reasons.append("safety_fuses_tripped:%d" % fuses)
            fault_classes.append("safety_fuses_tripped")

    active_faults, err = _validate_str_list(data.get("active_faults"), "active_faults")
    if err:
        reasons.append(err)
        fault_classes.append(err)
    else:
        for item in active_faults:
            reasons.append("active_fault:" + item)
            fault_classes.append("active_fault:" + item)

    quarantine_ids, err = _validate_str_list(data.get("quarantine_ids"), "quarantine_ids")
    if err:
        reasons.append(err)
        fault_classes.append(err)
    elif quarantine_ids and "quarantine_pending" not in fault_classes:
        reasons.append("quarantine_ids:%d" % len(quarantine_ids))
        fault_classes.append("quarantine_pending")

    safety_fuse_ids, err = _validate_str_list(data.get("safety_fuse_ids"), "safety_fuse_ids")
    if err:
        safety_fuse_active = True
        reasons.append(err)
        fault_classes.append(err)
    elif safety_fuse_ids:
        safety_fuse_active = True
        if "safety_fuses_tripped" not in fault_classes:
            reasons.append("safety_fuse_ids:%d" % len(safety_fuse_ids))
            fault_classes.append("safety_fuses_tripped")

    tail_lane = data.get("tail_lane")
    if tail_lane is not None:
        if not isinstance(tail_lane, dict):
            reasons.append("invalid_tail_lane")
            fault_classes.append("invalid_tail_lane")
        else:
            circuit_open = tail_lane.get("circuit_open", False)
            if type(circuit_open) is not bool:
                reasons.append("invalid_tail_lane_circuit_open")
                fault_classes.append("invalid_tail_lane_circuit_open")
            elif circuit_open:
                reasons.append("tail_lane_circuit_open")
                fault_classes.append("tail_lane_circuit_open")

    sig = None
    if reasons:
        sig = compute_escalation_signature(
            fault_classes,
            quarantine_ids=quarantine_ids,
            safety_fuse_ids=safety_fuse_ids,
            quarantine_pending=quarantine_count,
            safety_fuses_tripped=fuses_count,
        )
    return {
        "should_escalate": bool(reasons),
        "reasons": reasons,
        "safety_fuse_tripped": safety_fuse_active,
        "escalation_signature": sig,
    }


def evaluate_escalation(
    health_path,
    failure_threshold,
    default_sla_seconds,
    state_path=None,
    reminder_sla_seconds=21600,
    now=None,
    dry_run=False,
):
    """Evaluate health receipt through the canonical signature state machine."""
    now = now or datetime.now(timezone.utc)
    if not (
        _is_pos_int(failure_threshold)
        and _is_pos_int(default_sla_seconds)
        and _is_pos_int(reminder_sla_seconds)
    ):
        return {
            "exit_code": 0,
            "escalate": True,
            "transition": "invalid_probe_config",
            "suppressed_unchanged": False,
            "escalation_signature": None,
            "reasons": ["invalid_probe_config"],
        }

    health = check_health(health_path, failure_threshold, default_sla_seconds, now=now)
    sig = health["escalation_signature"]

    if state_path is None:
        if not health["should_escalate"]:
            return {
                "exit_code": 1,
                "escalate": False,
                "transition": "healthy",
                "suppressed_unchanged": False,
                "escalation_signature": None,
                "reasons": [],
            }
        transition = "safety_fuse" if health["safety_fuse_tripped"] else "onset"
        return {
            "exit_code": 0,
            "escalate": True,
            "transition": transition,
            "suppressed_unchanged": False,
            "escalation_signature": sig,
            "reasons": health["reasons"],
        }

    state, _, was_corrupt = _load_state(state_path)
    now_iso = _format_utc(now)

    if not health["should_escalate"]:
        had_active = was_corrupt or any(state.get(k) is not None for k in STATE_FIELDS)
        if had_active and not dry_run:
            _atomic_write_json(state_path, _empty_state())
        return {
            "exit_code": 1,
            "escalate": False,
            "transition": "recovery_reset" if had_active else "healthy",
            "suppressed_unchanged": False,
            "escalation_signature": None,
            "reasons": [],
        }

    if health["safety_fuse_tripped"]:
        new_state = dict(state)
        new_state["last_notified_signature"] = sig
        new_state["last_notified_at"] = now_iso
        if new_state.get("last_acked_signature") != sig:
            new_state["last_acked_signature"] = None
            new_state["last_acked_at"] = None
        if not dry_run:
            _atomic_write_json(state_path, new_state)
        return {
            "exit_code": 0,
            "escalate": True,
            "transition": "safety_fuse",
            "suppressed_unchanged": False,
            "escalation_signature": sig,
            "reasons": health["reasons"],
        }

    last_sig = state.get("last_notified_signature")
    last_notified_dt = _parse_utc(state.get("last_notified_at"))
    if was_corrupt or last_sig is None or last_notified_dt is None or sig != last_sig:
        transition = "onset" if (was_corrupt or last_sig is None) else "new_or_worsened"
        new_state = _empty_state()
        new_state["last_notified_signature"] = sig
        new_state["last_notified_at"] = now_iso
        if not dry_run:
            _atomic_write_json(state_path, new_state)
        return {
            "exit_code": 0,
            "escalate": True,
            "transition": transition,
            "suppressed_unchanged": False,
            "escalation_signature": sig,
            "reasons": health["reasons"],
        }

    anchor_dt = last_notified_dt
    if state.get("last_acked_signature") == sig:
        acked_dt = _parse_utc(state.get("last_acked_at"))
        if acked_dt is not None and acked_dt > anchor_dt:
            anchor_dt = acked_dt

    elapsed = (now - anchor_dt).total_seconds()
    if elapsed < reminder_sla_seconds:
        return {
            "exit_code": 1,
            "escalate": False,
            "transition": "suppressed_unchanged",
            "suppressed_unchanged": True,
            "escalation_signature": sig,
            "reasons": health["reasons"],
        }

    new_state = dict(state)
    new_state["last_notified_at"] = now_iso
    if not dry_run:
        _atomic_write_json(state_path, new_state)
    return {
        "exit_code": 0,
        "escalate": True,
        "transition": "reminder_sla",
        "suppressed_unchanged": False,
        "escalation_signature": sig,
        "reasons": health["reasons"],
    }


def record_ack(state_path, signature, now=None):
    """Record operator or agent acknowledgement for an active escalation signature."""
    now = now or datetime.now(timezone.utc)
    state, _, _ = _load_state(state_path)
    state["last_acked_signature"] = signature
    state["last_acked_at"] = _format_utc(now)
    _atomic_write_json(state_path, state)
    return state


def build_parser():
    parser = argparse.ArgumentParser(
        description="Read-only daemon health probe with canonical signature escalation dedup."
    )
    parser.add_argument("health_path", nargs="?", help="Path to daemon health.json receipt.")
    parser.add_argument("failure_threshold", nargs="?", type=int, default=3, help="Consecutive failure threshold.")
    parser.add_argument("default_sla_seconds", nargs="?", type=int, default=3600, help="Fallback heartbeat SLA seconds.")
    parser.add_argument("--state-file", default=None, help="Probe-owned escalation_state.json path.")
    parser.add_argument("--reminder-sla", type=int, default=21600, help="Reminder SLA seconds for unchanged faults.")
    parser.add_argument("--now", default=None, help="Override UTC ISO-8601 timestamp for deterministic tests.")
    parser.add_argument("--ack", default=None, help="Record acknowledgement for this signature in --state-file.")
    parser.add_argument("--dry-run", action="store_true", help="Evaluate without writing --state-file.")
    parser.add_argument("--json", action="store_true", dest="emit_json", help="Emit JSON even when silent/healthy.")
    return parser


def main(argv):
    parser = build_parser()
    args = parser.parse_args(argv[1:])
    now = datetime.now(timezone.utc)
    if args.now is not None:
        now = _parse_utc(args.now)
        if now is None:
            print(json.dumps({"escalate": True, "transition": "invalid_now_timestamp"}, sort_keys=True))
            return 0
    if args.ack is not None:
        if not args.state_file:
            print(json.dumps({"escalate": True, "transition": "missing_state_file_for_ack"}, sort_keys=True))
            return 0
        state = record_ack(args.state_file, args.ack, now=now)
        print(json.dumps(state, sort_keys=True))
        return 0
    if not args.health_path:
        print(json.dumps({"escalate": True, "transition": "missing_health_path"}, sort_keys=True))
        return 0
    decision = evaluate_escalation(
        args.health_path,
        args.failure_threshold,
        args.default_sla_seconds,
        state_path=args.state_file,
        reminder_sla_seconds=args.reminder_sla,
        now=now,
        dry_run=args.dry_run,
    )
    if decision["escalate"] or decision["suppressed_unchanged"] or args.emit_json:
        output = {k: v for k, v in decision.items() if k != "exit_code"}
        print(json.dumps(output, sort_keys=True))
    return decision["exit_code"]


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except SystemExit:
        raise
    except Exception as exc:  # fail closed: never let an unhandled crash exit 1
        print(
            json.dumps(
                {
                    "escalate": True,
                    "transition": "probe_internal_error",
                    "suppressed_unchanged": False,
                    "reasons": ["probe_internal_error:" + type(exc).__name__],
                },
                sort_keys=True,
            )
        )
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
  "quarantine_ids": [],
  "safety_fuses_tripped": 0,
  "safety_fuse_ids": [],
  "active_faults": [],
  "tail_lane": {
    "queued": 0,
    "dead_letter": 0,
    "circuit_open": false
  },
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
  "$SCRATCH_STATE_DIR/health.json" 3 3600 \
  --state-file "$SCRATCH_STATE_DIR/escalation_state.json" \
  --reminder-sla 21600
rc=$?
[ "$rc" -eq 1 ] || { echo "FAIL: expected silent/healthy exit 1, got $rc" >&2; exit 1; }
```

### Required bidirectional transition matrix

Before deploying or blessing a plist change, verify every transition below under
`/usr/bin/env -i` with `/usr/bin/python3` against isolated scratch fixtures
(implemented for the reference probe in `tests/test_deterministic_engine_probe.py`):

| Case | Fixture state | Expected exit | Additional assertion |
|---|---|---|---|
| Healthy control | Fresh `health.json` within SLA; `consecutive_failures < threshold`; `quarantine_pending == 0`; `safety_fuses_tripped == 0`; `tail_lane.circuit_open == false` | `1` (silent) | Zero stdout/stderr noise; `health.json` and clean state directory mtimes remain unchanged |
| Onset (first fault) | New failure streak, stale heartbeat, tail circuit breaker, or `quarantine_ids: ["item-b", "item-a"]` with empty `escalation_state.json` | `0` (escalate) | `transition: "onset"`, `suppressed_unchanged: false`; `last_notified_signature` and `last_notified_at` persisted |
| Unchanged repeat within reminder SLA | Same fault/quarantine state re-polled `< reminder_sla_seconds` later (e.g. `+30m < 6h`) | `1` (suppressed) | `transition: "suppressed_unchanged"`, `suppressed_unchanged: true`; `last_notified_at` remains unchanged |
| Reordered-list identical signature | Same fault/quarantine items in reversed order (`["item-a", "item-b"]`) or volatile counter drift (`stale_heartbeat` age or `consecutive_failures` incrementing above threshold) within reminder SLA | `1` (suppressed) | `escalation_signature` matches onset byte-for-byte; `suppressed_unchanged: true` |
| New or worsened fault | Additional quarantine item (`["item-a", "item-b", "item-c"]`) or additional fault class (`stale_heartbeat` + `quarantine_pending`) within reminder SLA | `0` (escalate) | New `escalation_signature != last_notified_signature`; `transition: "new_or_worsened"`; stale `last_acked_*` cleared |
| Reminder SLA expiry | Unchanged `signature` re-polled `>= reminder_sla_seconds` (e.g. `+6h`) after `last_notified_at` (or `max(last_notified_at, last_acked_at)` when acked for same signature) | `0` (escalate) | `transition: "reminder_sla"`, `suppressed_unchanged: false`; `last_notified_at` refreshed so the next tick inside SLA suppresses again (`1`) |
| Safety-fuse trip (never suppressed) | `safety_fuses_tripped > 0` or non-empty `safety_fuse_ids` (even with unchanged signature, inside reminder SLA, or previously acked) | `0` (escalate) | `transition: "safety_fuse"`, `suppressed_unchanged: false` on every tick until cleared |
| Unreadable / malformed receipt or corrupt state | Missing/truncated `health.json`, naive timestamp, boolean `"quarantine_pending": true`, malformed `quarantine_ids`, or corrupt `escalation_state.json` | `0` (escalate) | Fails closed; never falls through to `exit 1` |
| Recovery reset | Faulted state (`exit 0`) followed by one verified clean healthy receipt | `0` → `1` | `escalation_state.json` atomically resets all 4 notify/ack fields to `null` without manual state edits |
| Recurrence after recovery | Exact same fault/quarantine `signature` recurs after recovery reset (even minutes later) | `0` (escalate) | `transition: "onset"` (NOT suppressed because recovery cleared prior notify state) |
| Runner minimal-env cycle | Runner executed under `env -i` into scratch state dir | `0` (runner) | Valid atomic `health.json` plus one new `ledger.jsonl` line with `status`, `elapsed_ms`, `quarantined_count`, `safety_fuses_tripped`, and `scratch_script_lines_written == 0` |
