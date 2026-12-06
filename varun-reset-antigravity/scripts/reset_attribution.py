#!/usr/bin/env python3
"""Mechanical claim gate for Google Antigravity quota reset attribution.

Prevents the four highest-frequency Antigravity attribution errors:
1. Upgrading a Gemini-only reset to All Models / 3P Claude+GPT.
2. Upgrading a single local `agy /usage` jump to a platform-wide global reset.
3. Confusing a natural rolling-window expiration with an extra platform reset.
4. Presenting `reset_time - 7d` (implied rolling-window start) as the exact
   server-side reset timestamp without first-party/server corroboration.

Zero external dependencies (Python 3.9+ stdlib only).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from typing import Any
from urllib.parse import urlsplit

NATURAL_TOLERANCE = timedelta(minutes=10)
JUMP_THRESHOLD = 0.05
SHIFT_THRESHOLD_SECONDS = 600

VALID_POOLS = {"gemini", "3p"}
VALID_WINDOWS = {"5h", "weekly"}
VALID_BUCKET_STATUSES = {"ACTIVE", "UNOPENED", "SOFT_LOCKOUT", "LOCKED"}
VALID_EVENT_KINDS = {
    "official_announcement",
    "official_teaser",
    "community_report",
}
VALID_MODEL_SCOPES = {"gemini_only", "gemini_and_argon", "all_models", "unspecified"}
VALID_USER_SCOPES = {"all_users", "paid_plans", "unspecified"}


class AttributionError(ValueError):
    """Malformed evidence bundle; fail closed instead of allowing claims."""


def parse_utc(value: Any, label: str, *, required: bool = True) -> datetime | None:
    if value is None or value == "":
        if required:
            raise AttributionError(f"{label} is required")
        return None
    if not isinstance(value, str):
        raise AttributionError(f"{label} must be an ISO-8601 string")
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt_obj = datetime.fromisoformat(raw)
        if dt_obj.tzinfo is not None:
            return dt_obj.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise AttributionError(f"{label} invalid ISO-8601 timestamp: {value!r}") from exc
    raise AttributionError(f"{label} must include timezone offset")


def validate_observation(obj: Any, label: str) -> dict[str, Any]:
    if not isinstance(obj, dict):
        raise AttributionError(f"{label} must be an object")
    pool = obj.get("pool")
    if not isinstance(pool, str) or pool not in VALID_POOLS:
        raise AttributionError(f"{label}.pool must be one of {sorted(VALID_POOLS)}")
    window = obj.get("window")
    if not isinstance(window, str) or window not in VALID_WINDOWS:
        raise AttributionError(f"{label}.window must be one of {sorted(VALID_WINDOWS)}")
    status = obj.get("status", "ACTIVE")
    if not isinstance(status, str) or status not in VALID_BUCKET_STATUSES:
        raise AttributionError(f"{label}.status must be one of {sorted(VALID_BUCKET_STATUSES)}")
    rem = obj.get("remaining_fraction")
    if isinstance(rem, bool) or not isinstance(rem, (int, float)) or not 0 <= rem <= 1:
        raise AttributionError(f"{label}.remaining_fraction must be a float in [0, 1]")
    account_id = obj.get("account_id")
    if account_id is not None and (not isinstance(account_id, str) or not account_id.strip()):
        raise AttributionError(f"{label}.account_id must be a non-empty string or null")
    checked_at = parse_utc(obj.get("checked_at_utc"), f"{label}.checked_at_utc", required=True)
    reset_at = parse_utc(obj.get("reset_time_utc"), f"{label}.reset_time_utc", required=(status != "UNOPENED"))
    return {
        "pool": pool,
        "window": window,
        "status": status,
        "account_id": account_id.strip() if account_id is not None else None,
        "remaining_fraction": float(rem),
        "checked_at": checked_at,
        "reset_at": reset_at,
    }


def validate_event(obj: Any, label: str) -> dict[str, Any]:
    if not isinstance(obj, dict):
        raise AttributionError(f"{label} must be an object")
    kind = obj.get("kind")
    if not isinstance(kind, str) or kind not in VALID_EVENT_KINDS:
        raise AttributionError(f"{label}.kind must be one of {sorted(VALID_EVENT_KINDS)}")
    model_scope = obj.get("model_scope", "unspecified")
    if not isinstance(model_scope, str) or model_scope not in VALID_MODEL_SCOPES:
        raise AttributionError(f"{label}.model_scope must be one of {sorted(VALID_MODEL_SCOPES)}")
    user_scope = obj.get("user_scope", "unspecified")
    if not isinstance(user_scope, str) or user_scope not in VALID_USER_SCOPES:
        raise AttributionError(f"{label}.user_scope must be one of {sorted(VALID_USER_SCOPES)}")
    verified = obj.get("verified_full_text", False)
    if not isinstance(verified, bool):
        raise AttributionError(f"{label}.verified_full_text must be boolean")
    published_at = parse_utc(
        obj.get("published_at_utc"), f"{label}.published_at_utc",
        required=verified and kind in ("official_announcement", "official_teaser"),
    )
    independent_source = obj.get("independent_source", False)
    if not isinstance(independent_source, bool):
        raise AttributionError(f"{label}.independent_source must be boolean")
    source_url = obj.get("source_url")
    if source_url is not None and (not isinstance(source_url, str) or not source_url.strip()):
        raise AttributionError(f"{label}.source_url must be a non-empty string or null")
    return {
        "kind": kind,
        "model_scope": model_scope,
        "user_scope": user_scope,
        "verified_full_text": verified,
        "published_at": published_at,
        "independent_source": independent_source,
        "source_url": source_url,
    }


def analyze_transition(before: dict[str, Any] | None, after: dict[str, Any] | None) -> dict[str, Any]:
    if before is None or after is None:
        return {
            "paired": False,
            "pool": (after or before)["pool"] if (after or before) else None,
            "window": (after or before)["window"] if (after or before) else None,
            "shape": "single_or_missing_observation",
            "premature_jump": False,
            "natural_rollover": False,
        }
    if before["pool"] != after["pool"] or before["window"] != after["window"]:
        raise AttributionError("before and after observations must refer to the same pool and window")
    if after["checked_at"] <= before["checked_at"]:
        raise AttributionError("after.checked_at_utc must be strictly after before.checked_at_utc")

    before_account = before.get("account_id")
    after_account = after.get("account_id")
    rem_delta = after["remaining_fraction"] - before["remaining_fraction"]
    natural_passed = (
        before["reset_at"] is not None
        and after["checked_at"] >= before["reset_at"] - NATURAL_TOLERANCE
    )
    shift_seconds = (
        int((after["reset_at"] - before["reset_at"]).total_seconds())
        if before["reset_at"] is not None and after["reset_at"] is not None
        else None
    )
    reset_to_unopened = before["status"] != "UNOPENED" and after["status"] == "UNOPENED"
    upward_jump = rem_delta >= JUMP_THRESHOLD
    forward_shift = shift_seconds is not None and shift_seconds > SHIFT_THRESHOLD_SECONDS
    large_forward_shift = shift_seconds is not None and shift_seconds > 1800

    premature = False
    natural = False
    if not before_account or not after_account:
        shape = "unverified_account_binding"
    elif before_account != after_account:
        shape = "account_mismatch"
    elif (
        reset_to_unopened
        or (upward_jump and (forward_shift or not natural_passed))
        or (large_forward_shift and not natural_passed)
    ):
        if natural_passed:
            shape = "natural_cycle_rollover"
            natural = True
        else:
            shape = "premature_quota_jump"
            premature = True
    elif rem_delta < -0.001:
        shape = "normal_consumption"
    else:
        shape = "no_reset_signal"

    return {
        "paired": True,
        "pool": after["pool"],
        "window": after["window"],
        "remaining_delta_pct": round(rem_delta * 100.0, 2),
        "reset_shift_seconds": shift_seconds,
        "natural_window_passed": natural_passed,
        "shape": shape,
        "premature_jump": premature,
        "natural_rollover": natural,
    }


def is_fulfilled(teaser: dict[str, Any], official_resets: list[dict[str, Any]]) -> bool:
    scope = teaser["model_scope"]
    return any(
        event["published_at"] > teaser["published_at"]
        and (
            event["model_scope"] == "all_models"
            or scope in ("unspecified", event["model_scope"])
            or (scope == "gemini_only" and event["model_scope"] == "gemini_and_argon")
        )
        for event in official_resets
    )


def community_source_key(source_url: str) -> tuple[str, str, str] | None:
    try:
        url = urlsplit(source_url.strip())
        if url.scheme not in ("http", "https") or not url.hostname or url.username is not None:
            return None
    except ValueError:
        return None
    return (url.scheme.lower(), url.netloc.lower(), url.path.rstrip("/"))


def evaluate_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(bundle, dict):
        raise AttributionError("Evidence bundle root must be a JSON object")

    raw_transitions = bundle.get("transitions")
    if raw_transitions is None:
        raw_transitions = []
    if not isinstance(raw_transitions, list):
        raise AttributionError("transitions must be an array")

    analyzed: list[dict[str, Any]] = []
    premature_intervals: list[tuple[datetime, datetime]] = []
    for idx, tr in enumerate(raw_transitions):
        if not isinstance(tr, dict):
            raise AttributionError(f"transitions[{idx}] must be an object")
        before = validate_observation(tr["before"], f"transitions[{idx}].before") if tr.get("before") is not None else None
        after = validate_observation(tr["after"], f"transitions[{idx}].after") if tr.get("after") is not None else None
        transition = analyze_transition(before, after)
        analyzed.append(transition)
        if before is not None and after is not None and transition["premature_jump"]:
            premature_intervals.append((before["checked_at"], after["checked_at"]))

    raw_events = bundle.get("events", [])
    if not isinstance(raw_events, list):
        raise AttributionError("events must be an array")
    events = [validate_event(e, f"events[{i}]") for i, e in enumerate(raw_events)]

    verified_official_resets = [
        e for e in events if e["kind"] == "official_announcement" and e["verified_full_text"]
    ]
    verified_teasers = [
        e for e in events if e["kind"] == "official_teaser" and e["verified_full_text"]
    ]
    unfulfilled_teasers = [t for t in verified_teasers if not is_fulfilled(t, verified_official_resets)]
    independent_community_sources: set[tuple[str, str, str]] = set()
    for event in events:
        published_at = event["published_at"]
        if (
            event["kind"] != "community_report"
            or not event["independent_source"]
            or not event["source_url"]
            or published_at is None
        ):
            continue
        # Equivalent to [before - 1h, after + 24h] without offsetting untrusted timestamps.
        if any(
            before - published_at <= timedelta(hours=1) and published_at - after <= timedelta(hours=24)
            for before, after in premature_intervals
        ):
            source = community_source_key(event["source_url"])
            if source is not None:
                independent_community_sources.add(source)

    gemini_premature = any(t["pool"] == "gemini" and t["premature_jump"] for t in analyzed)
    p3_premature = any(t["pool"] == "3p" and t["premature_jump"] for t in analyzed)
    any_premature = gemini_premature or p3_premature
    any_natural = any(t["natural_rollover"] for t in analyzed)

    has_official_all_models = any(e["model_scope"] == "all_models" for e in verified_official_resets)
    has_official_gemini = any(
        e["model_scope"] in ("gemini_only", "gemini_and_argon", "all_models")
        for e in verified_official_resets
    )
    has_official_global_all_models = any(
        e["model_scope"] == "all_models" and e["user_scope"] in ("all_users", "paid_plans")
        for e in verified_official_resets
    )
    has_official_global_gemini = any(
        e["model_scope"] in ("gemini_only", "gemini_and_argon", "all_models")
        and e["user_scope"] in ("all_users", "paid_plans")
        for e in verified_official_resets
    )
    has_official_global = has_official_global_all_models or has_official_global_gemini
    silent_corroborated = len(independent_community_sources) >= 2

    # Claim gates: default deny ("block") unless exact evidence is present.
    gates = {
        "claim_global_reset": {
            "decision": "allow" if (has_official_global or silent_corroborated) else "block",
            "reason": (
                "One verified first-party announcement specifies both model and global/all-paid scope."
                if has_official_global
                else "Premature local jump corroborated by >=2 distinct, time-correlated community reports."
                if silent_corroborated
                else "Requires one verified announcement specifying both scopes or a premature local jump + >=2 distinct, time-correlated community reports."
            ),
        },
        "claim_all_models_reset": {
            "decision": "allow" if has_official_all_models else "block",
            "reason": (
                "Verified first-party announcement explicitly covers all models."
                if has_official_all_models
                else "Most Antigravity resets cover Gemini models only; do not upgrade to all_models without verified first-party wording."
            ),
        },
        "claim_3p_affected": {
            "decision": "allow" if (has_official_all_models or p3_premature) else "block",
            "reason": (
                "Verified all-models announcement or direct premature 3P bucket jump observed."
                if (has_official_all_models or p3_premature)
                else "3P (Claude/GPT) pool is separate from Gemini; no verified all_models reset or premature 3P jump."
            ),
        },
        "claim_gemini_reset": {
            "decision": "allow" if (has_official_gemini or gemini_premature) else "block",
            "reason": (
                "Verified first-party announcement covering Gemini or direct premature Gemini bucket jump."
                if (has_official_gemini or gemini_premature)
                else "No verified Gemini-covering announcement or premature Gemini bucket jump."
            ),
        },
        "claim_teaser_pending": {
            "decision": "allow" if unfulfilled_teasers else "block",
            "reason": (
                "Verified first-party teaser has no later verified completion covering its model scope."
                if unfulfilled_teasers
                else "No active unfulfilled first-party teaser in bundle."
            ),
        },
        "claim_local_reset_observed": {
            "decision": "allow" if any_premature else "block",
            "reason": (
                "Paired local before/after snapshots show a premature upward quota jump."
                if any_premature
                else "No premature local jump between paired before/after snapshots."
            ),
        },
        "claim_exact_reset_timestamp": {
            "decision": "block",
            "reason": (
                "Antigravity reset_time - window is the rolling-window start (first post-reset request), "
                "and announcement timestamps are publication times; report bounded intervals unless server logs exist."
            ),
        },
    }

    # Surface a pending teaser that is at least as recent as all verified completions.
    latest_unfulfilled = max((t["published_at"] for t in unfulfilled_teasers), default=None)
    if latest_unfulfilled is not None and not any(
        e["published_at"] > latest_unfulfilled for e in verified_official_resets
    ):
        verdict = "teaser_pending"
    elif has_official_global_all_models:
        verdict = "official_global_all_models"
    elif has_official_global_gemini:
        verdict = "official_global_gemini"
    elif verified_official_resets:
        verdict = "official_reset_scope_partial"
    elif silent_corroborated:
        verdict = "silent_reset_observed"
    elif any_premature:
        verdict = "local_premature_jump_unattributed"
    elif any_natural:
        verdict = "natural_cycle_rollover"
    else:
        verdict = "no_reset_evidenced"

    return {
        "ok": True,
        "verdict": verdict,
        "transitions": analyzed,
        "evidence_counts": {
            "verified_official_resets": len(verified_official_resets),
            "verified_teasers": len(verified_teasers),
            "independent_community_reports": len(independent_community_sources),
        },
        "claim_gates": gates,
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Mechanical claim gate for Antigravity quota reset attribution."
    )
    p.add_argument("--input", type=Path, help="Path to JSON evidence bundle (reads stdin if omitted)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        raw = args.input.read_text(encoding="utf-8") if args.input is not None else sys.stdin.read()
        bundle = json.loads(raw)
        report = evaluate_bundle(bundle)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except (AttributionError, OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
