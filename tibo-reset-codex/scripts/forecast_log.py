#!/usr/bin/env python3
"""Keep an append-only local forecast/outcome journal (Python 3.10+, macOS/Linux).

No network, account access, reset redemption, or background process. Classification
uses supplied evidence; the caller must verify its scope and event identity.
"""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid


KINDS = ("global_reset", "banked_reset")
CONFIDENCES = ("low", "medium", "high")
# Catalyst labels make "which signal actually preceded the event" machine-checkable
# across reviews instead of buried in free-text rationale.
CATALYSTS = ("milestone", "outage_compensation", "quality_release", "none", "other")
# A pending forecast whose window is this close to closing needs its discriminator
# readied now: verifying only after the window has long closed stretches the
# observed interval past the window edge and forfeits a would-be hit (measured
# 2026-09-24: a banked forecast checked 26h late could only be scored unknown).
CLOSING_SOON_HOURS = 24


def optional_catalyst(data, key):
    value = data.get(key)
    if value is None:
        return None
    if value not in CATALYSTS:
        raise ValueError(f"{key} must be one of {', '.join(CATALYSTS)} or null")
    return value


def instant(value):
    if not isinstance(value, str):
        raise ValueError("timestamp must be an ISO string with timezone")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("timestamp requires a timezone")
    return result.astimezone(timezone.utc)


def required_text(data, key):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} must be nonempty text")
    return value.strip()


def evidence(data):
    values = data.get("evidence_urls")
    if not isinstance(values, list) or not values or any(
            not isinstance(u, str) or not u.startswith("https://") for u in values):
        raise ValueError("evidence_urls requires at least one https URL")
    return values


def evidence_refs(data, findings_path):
    """Resolve evidence_refs to existing finding ids; an absent key adds nothing.

    A verdict must link to the raw readings it was actually made from, so every
    reference is checked against findings.jsonl up front — a dangling link would
    rot into an unfalsifiable claim. The full id is canonical; a prefix is
    accepted only when it resolves to exactly one finding.
    """
    refs = data.get("evidence_refs")
    if refs is None:
        return {}
    if not isinstance(refs, list) or any(
            not isinstance(r, str) or not r.strip() for r in refs):
        raise ValueError("evidence_refs must be a list of finding id strings")
    if not findings_path.exists():
        if refs:
            raise ValueError("evidence_refs given but the findings journal does not exist")
        return {"evidence_refs": []}
    with findings_path.open(encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_SH)
        rows = read_rows(stream, kinds=("finding",))
    resolved = []
    for ref in refs:
        exact = [row["id"] for row in rows if row["id"] == ref]
        if exact:
            resolved.append(ref)
            continue
        prefixes = [row["id"] for row in rows if row["id"].startswith(ref)]
        if len(prefixes) == 1:
            resolved.append(prefixes[0])
        elif len(prefixes) > 1:
            raise ValueError(f"evidence_refs {ref!r} matches multiple findings; use the full id")
        else:
            raise ValueError(f"evidence_refs {ref!r} matches no finding")
    return {"evidence_refs": resolved}


def read_rows(stream, kinds=("forecast", "review")):
    rows = []
    for number, line in enumerate(stream, 1):
        try:
            if not line.endswith("\n"):
                raise ValueError()
            row = json.loads(line)
            if not isinstance(row, dict) or row.get("record_type") not in kinds:
                raise ValueError()
            if row.get("schema_version") != 1 or not row.get("id"):
                raise ValueError()
            rows.append(row)
        except (ValueError, TypeError):
            raise ValueError(f"journal invalid at line {number}; original retained") from None
    return rows


@contextmanager
def locked_journal(path, kinds=("forecast", "review")):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a+", encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.seek(0)
        yield stream, read_rows(stream, kinds)


def make_forecast(data):
    kind = data.get("kind")
    confidence = data.get("confidence")
    if kind not in KINDS or confidence not in CONFIDENCES:
        raise ValueError("invalid kind or confidence")
    start, end = instant(data.get("window_start")), instant(data.get("window_end"))
    if end <= start:
        raise ValueError("forecast window must end after start")
    anchor = data.get("anchor_event_url")
    if anchor is not None and (not isinstance(anchor, str) or not anchor.startswith("https://")):
        raise ValueError("anchor_event_url must be https or null")
    return {"kind": kind, "confidence": confidence,
            "window_start": start.isoformat(), "window_end": end.isoformat(),
            "anchor_event_url": anchor, "evidence_urls": evidence(data),
            "catalyst_expected": optional_catalyst(data, "catalyst_expected"),
            **{key: required_text(data, key) for key in
               ("rationale", "revision_trigger", "feedback_applied")}}


def make_announcement(data, now):
    """Store an official point ETA without inventing a forecast window."""
    if data.get("kind") not in KINDS:
        raise ValueError("invalid kind")
    announced = instant(data.get("announced_at"))
    eta = instant(data.get("eta_at"))
    if announced > now or eta < announced:
        raise ValueError("announcement must be published and ETA cannot precede it")
    source = required_text(data, "source_url")
    urls = evidence(data)
    if source not in urls:
        raise ValueError("source_url must appear in evidence_urls")
    alternative = data.get("alternative_eta_at")
    if alternative is not None:
        alternative = instant(alternative)
        if alternative < announced or alternative == eta:
            raise ValueError("alternative ETA must be distinct and follow announcement")
    anchor = data.get("anchor_event_url")
    if anchor is not None and (not isinstance(anchor, str) or not anchor.startswith("https://")):
        raise ValueError("anchor_event_url must be https or null")
    return {"entry_type": "official_announcement", "kind": data["kind"],
            "announced_at": announced.isoformat(), "eta_at": eta.isoformat(),
            "alternative_eta_at": alternative.isoformat() if alternative else None,
            "source_url": source, "source_text": required_text(data, "source_text"),
            "interpretation": required_text(data, "interpretation"),
            "revision_trigger": required_text(data, "revision_trigger"),
            "anchor_event_url": anchor, "evidence_urls": urls}


def target_bounds(item):
    if item.get("entry_type") == "official_announcement":
        eta = instant(item["eta_at"])
        return eta, eta
    return instant(item["window_start"]), instant(item["window_end"])


def issuance_at(item):
    # A point announcement may be archived after it was completed. Its source
    # publication time, not our later append time, bounds its confirmation.
    return instant(item["announced_at"] if item.get("entry_type") == "official_announcement"
                   else item["recorded_at"])


def event_confirmed(review):
    if not review:
        return False
    if "event_status" in review:
        return review["event_status"] == "confirmed"
    # Old evidence-bearing reviews already distinguish a completed event from
    # an unavailable observation. Infer only that event layer, never its score.
    return (review.get("time_basis") in ("occurrence", "observed_interval", "confirmation_only")
            and bool(review.get("evidence_urls")) and bool(review.get("event_start"))
            and bool(review.get("event_end")))


def review_delivery(data, now):
    result = {}
    if "account_status" not in data:
        if "account_ref" in data or "account_checked_at" in data:
            raise ValueError("account fields require account_status")
        return result
    status = data["account_status"]
    if status not in ("unknown", "delivered", "not_delivered"):
        raise ValueError("invalid account_status")
    result["account_status"] = status
    if status != "unknown" or "account_ref" in data or "account_checked_at" in data:
        ref = required_text(data, "account_ref")
        if not re.fullmatch(r"[0-9a-f]{8}", ref):
            raise ValueError("account_ref must be the local eight-character account hash")
        checked = instant(data.get("account_checked_at"))
        if checked > now:
            raise ValueError("account_checked_at cannot be in the future")
        result.update(account_ref=ref, account_checked_at=checked.isoformat())
        evidence(data)
    return result


def make_review(data, forecasts, now):
    fid = required_text(data, "forecast_id")
    if fid not in forecasts:
        raise ValueError("forecast_id not found")
    forecast = forecasts[fid]
    score_update = data.get("score_update")
    if "score_update" in data and not isinstance(score_update, bool):
        raise ValueError("score_update must be a boolean")
    if score_update is None:
        score_update = not (data.get("time_basis") == "confirmation_only" or
                            (data.get("unknown") is True and
                             ("account_status" in data or "event_status" in data)))
    result = {"forecast_id": fid, "reason": required_text(data, "reason"),
              "lesson": required_text(data, "lesson"), "outcome": "unknown",
              "score_update": score_update,
              "catalyst_actual": optional_catalyst(data, "catalyst_actual")}
    result.update(review_delivery(data, now))
    status = data.get("event_status", "unknown")
    if status not in ("unknown", "confirmed"):
        raise ValueError("invalid event_status")
    if data.get("unknown") is True:
        if "event_status" in data:
            result["event_status"] = status
        if status == "confirmed":
            if data.get("kind") is None:
                raise ValueError("review input missing required 'kind' field (must match forecast kind)")
            if data.get("kind") != forecast["kind"]:
                raise ValueError("event kind does not match the forecast")
            confirmed = instant(data.get("confirmed_at"))
            if confirmed > now or confirmed <= issuance_at(forecast):
                raise ValueError("confirmed_at must follow issuance and precede review")
            result.update(kind=data["kind"], confirmed_at=confirmed.isoformat(), evidence_urls=evidence(data))
        elif "account_status" in result and (result.get("account_ref") or result["account_status"] != "unknown"):
            result["evidence_urls"] = evidence(data)
        return result
    if data.get("kind") is None:
        raise ValueError("review input missing required 'kind' field (must match forecast kind)")
    if data.get("kind") != forecast["kind"]:
        raise ValueError("event kind does not match the forecast")
    start, end = instant(data.get("event_start")), instant(data.get("event_end"))
    if start > end or end > now or start <= issuance_at(forecast):
        raise ValueError("event interval must follow forecast issuance and precede review")
    basis = data.get("time_basis")
    if basis not in ("occurrence", "observed_interval", "confirmation_only"):
        raise ValueError("invalid time_basis")
    result.update(kind=data["kind"], event_start=start.isoformat(), event_end=end.isoformat(),
                  time_basis=basis, first_event_verified=data.get("first_event_verified") is True,
                  evidence_urls=evidence(data), event_status=data.get("event_status", "confirmed"))
    if (not score_update or result["event_status"] == "unknown"
            or forecast.get("entry_type") == "official_announcement"):
        return result  # Official ETAs are not judged forecasts or hit-rate samples.
    # A completion post alone gives an upper bound, not an exact reset instant.
    if basis == "confirmation_only" or not result["first_event_verified"]:
        return result
    low, high = instant(forecast["window_start"]), instant(forecast["window_end"])
    if end < low:
        result["outcome"] = "early"
    elif start > high:
        result["outcome"] = "late"
    elif start >= low and end <= high:
        result["outcome"] = "hit"
    # A bound crossing an edge cannot decide which side the event actually fell on.
    return result


def make_withdrawal(data, forecasts):
    """Retire an unsupported forecast without erasing its issued record."""
    fid = required_text(data, "forecast_id")
    if fid not in forecasts:
        raise ValueError("forecast_id not found")
    return {"forecast_id": fid, "reason": required_text(data, "reason"),
            "lesson": required_text(data, "lesson")}


def read_withdrawals(path):
    """Keep new withdrawal records outside legacy forecast/review journals."""
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_SH)
        return read_rows(stream, kinds=("withdrawal",))


def read_announcements(path):
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_SH)
        return read_rows(stream, kinds=("forecast",))


def finding_invalidates(data, rows):
    """Resolve prior findings retired by this append-only correction.

    Raw rows stay byte-for-byte immutable. A correction names the earlier
    finding ids it invalidates; full ids are canonical and short prefixes must
    be unique, matching evidence_refs semantics.
    """
    if "invalidates" not in data:
        return {}
    refs = data["invalidates"]
    if not isinstance(refs, list) or any(
            not isinstance(ref, str) or not ref.strip() for ref in refs):
        raise ValueError("invalidates must be a list of prior finding id strings")
    resolved = []
    for ref in refs:
        exact = [row["id"] for row in rows if row["id"] == ref]
        if exact:
            resolved.append(ref)
            continue
        prefixes = [row["id"] for row in rows if row["id"].startswith(ref)]
        if len(prefixes) == 1:
            resolved.append(prefixes[0])
        elif len(prefixes) > 1:
            raise ValueError(f"invalidates {ref!r} matches multiple findings; use the full id")
        else:
            raise ValueError(f"invalidates {ref!r} matches no prior finding")
    return {"invalidates": resolved}


def make_finding(data):
    body = {"invocation": required_text(data, "invocation"),
            "query": required_text(data, "query"),
            "endpoints": data.get("endpoints"), "readings": data.get("readings")}
    if not isinstance(body["endpoints"], list) or any(
            not isinstance(url, str) or not url.strip() for url in body["endpoints"]):
        raise ValueError("endpoints must be a list of strings (possibly empty)")
    if not isinstance(body["readings"], dict):
        raise ValueError("readings must be an object mapping source names to verbatim values")
    notes = data.get("notes")
    if notes is not None:
        if not isinstance(notes, list) or any(
                not isinstance(n, str) or not n.strip() for n in notes):
            raise ValueError("notes must be a list of strings")
        body["notes"] = notes
    if data.get("session_ref") is not None:
        body["session_ref"] = required_text(data, "session_ref")
    return body


def append_finding(path, data, now=None):
    """Append one raw-reading finding; an identical retry returns the original row.

    Findings are the immutable raw-readings layer: verdicts live in the forecast
    journal and point back here through evidence_refs, so a reading is never
    edited to match a later conclusion.
    """
    if not isinstance(data, dict):
        raise ValueError("input must be a JSON object")
    now = now or datetime.now(timezone.utc)
    body = make_finding(data)
    with locked_journal(path, kinds=("finding",)) as (stream, rows):
        body = {**body, **finding_invalidates(data, rows)}
        for old in rows:
            same_optional_presence = all((key in old) == (key in body)
                                         for key in ("notes", "session_ref", "invalidates"))
            if same_optional_presence and all(old.get(k) == v for k, v in body.items()):
                return old
        row = {"schema_version": 1, "id": str(uuid.uuid4()), "record_type": "finding",
               "recorded_at": now.isoformat(), **body}
        stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
        return row


def list_findings(path, limit=20):
    """Compact newest-first view for looking back at what was actually read."""
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_SH)
        rows = read_rows(stream, kinds=("finding",))
    recent = rows[-limit:] if limit > 0 else []
    listed = [{"id": row["id"][:8], "recorded_at": row["recorded_at"],
               "invocation": row["invocation"], "query": row["query"][:80],
               "endpoints": len(row["endpoints"])} for row in recent]
    return listed[::-1]


def latest_monitor_handoff(path):
    """Read the effective latest monitor handoff, honoring append-only invalidation.

    If the newest monitor row itself was later invalidated and no corrected
    monitor handoff replaced it, return None rather than silently reviving an
    older, unrelated handoff. The caller must then write the corrected state.
    """
    if not path.exists():
        return None
    with path.open(encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_SH)
        rows = read_rows(stream, kinds=("finding",))
    return monitor_handoff(rows)


def monitor_handoff(rows):
    """Select the effective handoff from already locked rows."""
    latest = next((row for row in reversed(rows) if row.get("invocation") == "monitor"), None)
    if latest is None:
        return None
    invalidated = {target for row in rows for target in row.get("invalidates", [])}
    return None if latest["id"] in invalidated else latest


def correct_handoff(path, data, now=None):
    """Replace exactly one complete note while carrying all other state forward.

    The expected full id is a compare-and-swap guard, not a semantic completeness
    detector. An identical retry succeeds only while its result is still current.
    """
    if not isinstance(data, dict):
        raise ValueError("input must be a JSON object")
    if set(data) != {"expected_handoff_id", "old_note", "new_note", "reason"}:
        raise ValueError("requires only expected_handoff_id, old_note, new_note and reason")
    for key in data:
        required_text(data, key)
    if data["old_note"] == data["new_note"]:
        raise ValueError("old_note and new_note must differ")
    now = now or datetime.now(timezone.utc)
    with locked_journal(path, kinds=("finding",)) as (stream, rows):
        current = monitor_handoff(rows)
        if current and current.get("handoff_correction") == data:
            return current
        if current is None or current["id"] != data["expected_handoff_id"]:
            raise ValueError("handoff_changed: reread the current handoff before correcting")
        notes = current.get("notes")
        if (not isinstance(notes, list) or not notes or any(
                not isinstance(note, str) or not note.strip() for note in notes)):
            raise ValueError("current handoff needs nonempty notes; original retained")
        if notes.count(data["old_note"]) != 1:
            raise ValueError("old_note must match exactly one complete current note")
        body = {key: value for key, value in current.items()
                if key not in ("id", "recorded_at", "handoff_correction")}
        body["notes"] = [data["new_note"] if note == data["old_note"] else note for note in notes]
        body["invalidates"] = list(dict.fromkeys([*current.get("invalidates", []), current["id"]]))
        row = {**body, "id": str(uuid.uuid4()), "recorded_at": now.isoformat(),
               "handoff_correction": dict(data)}
        stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
        return row


def append_record(path, command, data, now=None):
    if not isinstance(data, dict):
        raise ValueError("input must be a JSON object")
    now = now or datetime.now(timezone.utc)
    if command == "announce":
        path = path.parent / "announcements.jsonl"
    with locked_journal(path) as (stream, rows):
        announcement_rows = (read_announcements(path.parent / "announcements.jsonl")
                             if command != "announce" else [])
        forecasts = {r["id"]: r for r in rows + announcement_rows if r["record_type"] == "forecast"}
        withdrawals_path = path.parent / "withdrawals.jsonl"
        withdrawals = {r["forecast_id"]: r for r in read_withdrawals(withdrawals_path)}
        # Resolved before the idempotency check so a retry that names the same
        # findings matches the original record instead of silently dropping them.
        refs = evidence_refs(data, path.parent / "findings.jsonl")
        if command in ("record", "announce"):
            body = {**(make_announcement(data, now) if command == "announce"
                       else make_forecast(data)), **refs}
            for old in forecasts.values():
                if all(old.get(k) == v for k, v in body.items()):
                    return old  # Retrying an identical request preserves the issued forecast.
            if command == "record" and instant(body["window_start"]) <= now:
                raise ValueError("new forecast window must start in the future")
            same_cycle = [r for r in forecasts.values() if body["anchor_event_url"] and
                          r["kind"] == body["kind"] and
                          r.get("entry_type") == body.get("entry_type") and
                          r["anchor_event_url"] == body["anchor_event_url"]]
            body["revision_of"] = same_cycle[0]["id"] if same_cycle else None
            record_type = "forecast"
        elif command == "review":
            if data.get("forecast_id") in withdrawals:
                raise ValueError("withdrawn forecast cannot be reviewed")
            body = {**make_review(data, forecasts, now), **refs}
            previous = [r for r in rows if r["record_type"] == "review" and
                        r["forecast_id"] == body["forecast_id"]]
            if not body["score_update"]:
                prior_score = next((r for r in reversed(previous) if r.get("score_update") is not False), None)
                body["outcome"] = prior_score["outcome"] if prior_score else "unknown"
            if previous and all(previous[-1].get(k) == v for k, v in body.items()):
                return previous[-1]
            body["supersedes_review"] = previous[-1]["id"] if previous else None
            record_type = "review"
        elif command == "withdraw":
            body = {**make_withdrawal(data, forecasts), **refs}
            previous = withdrawals.get(body["forecast_id"])
            if previous:
                if all(previous.get(k) == v for k, v in body.items()):
                    return previous
                raise ValueError("forecast already withdrawn")
            if any(r["record_type"] == "review" and
                   r["forecast_id"] == body["forecast_id"] and
                   r["outcome"] != "unknown" for r in rows):
                raise ValueError("resolved forecast cannot be withdrawn")
            row = {"schema_version": 1, "id": str(uuid.uuid4()),
                   "record_type": "withdrawal", "recorded_at": now.isoformat(), **body}
            with locked_journal(withdrawals_path, kinds=("withdrawal",)) as (withdraw_stream, _):
                withdraw_stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
                withdraw_stream.flush()
                os.fsync(withdraw_stream.fileno())
            return row
        else:
            raise ValueError(f"unknown journal command: {command}")
        row = {"schema_version": 1, "id": str(uuid.uuid4()), "record_type": record_type,
               "recorded_at": now.isoformat(), **body}
        stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
        return row


def read_account_followups(path):
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_SH)
        rows = read_rows(stream, kinds=("account_followup",))
    for row in rows:
        if (row.get("status") not in ("open", "closed")
                or not isinstance(row.get("account_ref"), str)
                or not re.fullmatch(r"[0-9a-f]{8}", row["account_ref"])):
            raise ValueError("invalid account followup; original retained")
        required_text(row, "forecast_id")
        required_text(row, "reason")
    return rows


def append_account_followup(path, data, now=None):
    """Change the work queue without rewriting an account's arrival evidence."""
    now = now or datetime.now(timezone.utc)
    fid, account = required_text(data, "forecast_id"), required_text(data, "account_ref")
    if not re.fullmatch(r"[0-9a-f]{8}", account):
        raise ValueError("account_ref must be the local eight-character account hash")
    if data.get("status") not in ("open", "closed"):
        raise ValueError("status must be open or closed")
    reason = required_text(data, "reason")
    refs = evidence_refs(data, path.parent / "findings.jsonl")
    if not refs.get("evidence_refs"):
        raise ValueError("account followup requires nonempty evidence_refs")
    if not path.exists():
        raise ValueError("account followup target not found")
    with path.open(encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_SH)
        rows = read_rows(stream)
    forecasts = rows + read_announcements(path.parent / "announcements.jsonl")
    if (not any(r["record_type"] == "forecast" and r["id"] == fid for r in forecasts)
            or not any(r["record_type"] == "review" and r["forecast_id"] == fid
                       and r.get("account_ref") == account and r.get("account_checked_at")
                       for r in rows)):
        raise ValueError("account followup target not found")
    body = {"forecast_id": fid, "account_ref": account, "status": data["status"],
            "reason": reason, **refs}
    target = path.parent / "account_followups.jsonl"
    with locked_journal(target, kinds=("account_followup",)) as (stream, rows):
        previous = next((r for r in reversed(rows) if r["forecast_id"] == fid
                         and r["account_ref"] == account), None)
        if previous and all(previous.get(key) == value for key, value in body.items()):
            return previous
        row = {"schema_version": 1, "id": str(uuid.uuid4()),
               "record_type": "account_followup", "recorded_at": now.isoformat(), **body}
        stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
        return row


def summarize(path, kind=None, now=None):
    now = now or datetime.now(timezone.utc)
    if not path.exists():
        rows = []
        withdrawal_rows = read_withdrawals(path.parent / "withdrawals.jsonl")
    else:
        with path.open(encoding="utf-8") as stream:
            fcntl.flock(stream, fcntl.LOCK_SH)
            rows = read_rows(stream)
            withdrawal_rows = read_withdrawals(path.parent / "withdrawals.jsonl")
    rows += read_announcements(path.parent / "announcements.jsonl")
    latest = {r["forecast_id"]: r for r in rows if r["record_type"] == "review"}
    latest_event, latest_account, latest_score = {}, {}, {}
    for row in rows:
        if row["record_type"] != "review":
            continue
        if "event_status" in row or event_confirmed(row):
            latest_event[row["forecast_id"]] = row
        if "account_status" in row:
            latest_account[(row["forecast_id"], row.get("account_ref"))] = row
        if row.get("score_update") is not False:
            latest_score[row["forecast_id"]] = row
    withdrawals = {r["forecast_id"]: r for r in withdrawal_rows}
    review_order = {r["forecast_id"]: i for i, r in enumerate(rows)
                    if r["record_type"] == "review"}
    withdrawal_order = {r["forecast_id"]: i for i, r in enumerate(withdrawal_rows)}
    forecasts = [r for r in rows if r["record_type"] == "forecast" and
                 (kind is None or r["kind"] == kind)]
    pending, resolved, withdrawn, conflicts, counts = [], [], [], [], {}
    followup_states = {(r["forecast_id"], r["account_ref"]): r
                       for r in read_account_followups(path.parent / "account_followups.jsonl")}
    confirmed_unscored, account_followup, closed_account_followups = [], [], []
    for forecast in forecasts:
        review = latest.get(forecast["id"])
        score_review = latest_score.get(forecast["id"])
        event_review = latest_event.get(forecast["id"])
        account_reviews = [r for (fid, _), r in latest_account.items() if fid == forecast["id"]]
        account_review = account_reviews[0] if len(account_reviews) == 1 else None
        withdrawal = withdrawals.get(forecast["id"])
        outcome = ("withdrawn" if withdrawal else
                   score_review["outcome"] if score_review else
                   "unknown" if review else "unreviewed")
        shown_review = None
        if review is not None:
            shown_review = {**review,
                            "evidence_refs_count": len(review.get("evidence_refs", []))}
        low, high = target_bounds(forecast)
        item = {**forecast, "latest_review": shown_review,
                "evidence_refs_count": len(forecast.get("evidence_refs", [])),
                "window_elapsed": now > high,
                "window_hours": (high - low).total_seconds() / 3600,
                "event_status": "confirmed" if event_confirmed(event_review) else "unknown",
                "account_status": (account_review or {}).get("account_status", "unknown"),
                "event_review_id": (event_review or {}).get("id"),
                "account_review_id": (account_review or {}).get("id"),
                "score_review_id": (score_review or {}).get("id"),
                "score_outcome": outcome,
                "account_observations": [{"review_id": r["id"],
                                          **{k: r[k] for k in ("account_ref", "account_status", "account_checked_at")
                                             if k in r}} for r in account_reviews]}
        for account_row in account_reviews:
            decision = followup_states.get((forecast["id"], account_row.get("account_ref")))
            if decision and decision["status"] == "closed":
                closed_account_followups.append({"id": forecast["id"], "kind": forecast["kind"],
                    "account_ref": account_row["account_ref"],
                    "account_status": account_row["account_status"],
                    "followup_id": decision["id"], "reason": decision["reason"],
                    "evidence_refs": decision["evidence_refs"]})
                continue
            if (not withdrawal and account_row.get("account_ref")
                    and account_row.get("account_status") in ("unknown", "not_delivered")
                    and account_row.get("account_checked_at")):
                account_followup.append({"id": forecast["id"], "kind": forecast["kind"],
                                         **{k: account_row[k] for k in
                                            ("account_ref", "account_status", "account_checked_at")}})
        if withdrawal:
            item["latest_withdrawal"] = {**withdrawal,
                                         "evidence_refs_count": len(withdrawal.get("evidence_refs", []))}
            withdrawn.append(item)
            for scored_review in rows:
                if (scored_review["record_type"] == "review" and
                        scored_review["forecast_id"] == forecast["id"] and
                        scored_review["outcome"] != "unknown"):
                    conflicts.append({"forecast_id": forecast["id"],
                                      "withdrawal_id": withdrawal["id"],
                                      "review_id": scored_review["id"],
                                      "review_outcome": scored_review["outcome"]})
        elif outcome == "unknown" and event_confirmed(event_review):
            confirmed_unscored.append(item)
        elif outcome in ("unreviewed", "unknown"):
            pending.append(item)
        else:
            resolved.append(item)
        # One original forecast per verified anchor/type; revisions remain visible below.
        if (forecast.get("entry_type") != "official_announcement"
                and not forecast.get("revision_of") and forecast.get("anchor_event_url")):
            bucket = counts.setdefault(forecast["kind"], {k: 0 for k in
                                       ("hit", "early", "late", "unknown", "unreviewed", "withdrawn")})
            bucket[outcome] += 1
    resolved.sort(key=lambda item: review_order[item["id"]])
    withdrawn.sort(key=lambda item: withdrawal_order[item["id"]])
    # pending 不能靠 JSONL 的追加顺序：它现在恰好等于「最新在后」，但那是隐式保证
    # ——任何按 id/kind 重写、合并或过滤台账的命令都会打乱它，而 summary 的读者
    # （含下个 session 的 agent）恰恰依赖「最后一条是当前有效预测」来读到最新核验，
    # 不是读到一条已被 revision_of 取代的旧论据。显式按发出时间排，与 resolved 的
    # 「最新核验优先」对齐；同刻追加时保持文件顺序（stable sort）。
    pending.sort(key=lambda item: instant(item["recorded_at"]))
    # Surface which pending windows need a verification pass right now, so a bare
    # invocation sees them before reading any rationale text. Overdue entries come
    # first, most overdue first; closing_soon entries follow, soonest first.
    due = []
    for item in pending:
        _, end = target_bounds(item)
        outcome = item["latest_review"]["outcome"] if item["latest_review"] else "unreviewed"
        if now > end:
            due.append({"id": item["id"], "kind": item["kind"],
                        "entry_type": item.get("entry_type", "forecast"),
                        "window_end": end.isoformat(), "urgency": "overdue",
                        "hours_overdue": round((now - end).total_seconds() / 3600, 1),
                        "latest_outcome": outcome})
        elif (end - now).total_seconds() <= CLOSING_SOON_HOURS * 3600:
            due.append({"id": item["id"], "kind": item["kind"],
                        "entry_type": item.get("entry_type", "forecast"),
                        "window_end": end.isoformat(), "urgency": "closing_soon",
                        "hours_until_close": round((end - now).total_seconds() / 3600, 1),
                        "latest_outcome": outcome})
    due.sort(key=lambda d: (-(d["urgency"] == "overdue"),
                            -d.get("hours_overdue", 0), d.get("hours_until_close", 0)))
    return {"journal": str(path), "checked_at": now.isoformat(),
            "forecast_count": sum(f.get("entry_type") != "official_announcement" for f in forecasts),
            "announcement_count": sum(f.get("entry_type") == "official_announcement" for f in forecasts),
            "cycle_counts": counts,
            "due_for_followup": due,
            "confirmed_unscored": confirmed_unscored, "account_followup": account_followup,
            **({"closed_account_followups": closed_account_followups} if closed_account_followups else {}),
            "pending": pending, "recent_resolved": resolved[-10:],
            "recent_withdrawn": withdrawn[-10:],
            "withdrawal_conflicts": conflicts,
            "note": "Counts use first forecasts per anchor/type, not calibrated probabilities. "
                    "Elapsed windows and missing announcements alone do not prove a miss. "
                    "Withdrawals remain visible but leave pending follow-up. "
                    "A scored review written after withdrawal requires reconciliation. "
                    "Review evidence is supplied by the caller, not independently verified here."}


_FORECAST_NARRATIVE_FIELDS = frozenset(("rationale", "feedback_applied"))
_REVIEW_NARRATIVE_FIELDS = frozenset(("reason", "lesson"))
_SUMMARY_ITEM_COLLECTIONS = (
    "pending", "recent_resolved", "recent_withdrawn", "confirmed_unscored")


def compact_summary(summary):
    """Project one full summary without recomputing any business state.

    Routine rounds keep every identifier, status, window, evidence reference and
    future field by default. Only known long-form narrative leaves are omitted;
    use the full summary when auditing or learning from those narratives.
    """
    projected = dict(summary)
    for collection in _SUMMARY_ITEM_COLLECTIONS:
        items = []
        for item in summary[collection]:
            compact_item = {key: value for key, value in item.items()
                            if key not in _FORECAST_NARRATIVE_FIELDS}
            for review_key in ("latest_review", "latest_withdrawal"):
                review = compact_item.get(review_key)
                if isinstance(review, dict):
                    compact_item[review_key] = {
                        key: value for key, value in review.items()
                        if key not in _REVIEW_NARRATIVE_FIELDS}
            items.append(compact_item)
        projected[collection] = items
    return projected


def show_record(state, record_id):
    """Read one exact/unique-prefix record across the supported journals."""
    required_text({"id": record_id}, "id")
    matches = []
    for filename in JOURNALS:
        path = state / filename
        if not path.exists():
            continue
        with path.open(encoding="utf-8") as stream:
            fcntl.flock(stream, fcntl.LOCK_SH)
            rows = read_rows(stream, kinds=("forecast", "review", "finding", "withdrawal", "account_followup"))
        matches.extend(row for row in rows if row["id"].startswith(record_id))
    exact = [row for row in matches if row["id"] == record_id]
    matches = exact or matches
    if len(matches) != 1:
        raise ValueError("id must match exactly one record; use its full id")
    return matches[0]


def activity_view(summary, handoff, *, cursor=0, limit=10, max_bytes=16000, expect_view=None):
    """Page decision fields and complete handoff notes under a real byte budget.

    Original records are never shortened. Every collection has a count and all
    activity entries are reachable by cursor; long individual entries fail
    explicitly so the caller can read their original with show --id.
    """
    if type(cursor) is not int or cursor < 0 or not 1 <= limit <= 100 or max_bytes < 2048:
        raise ValueError("cursor >= 0, limit 1..100 and max-output-bytes >= 2048 required")
    keys = ("id", "forecast_id", "kind", "entry_type", "confidence", "recorded_at",
            "window_start", "window_end", "eta_at", "alternative_eta_at", "urgency",
            "hours_overdue", "hours_until_close", "latest_outcome", "window_elapsed",
            "event_status", "account_status", "account_ref", "account_checked_at",
            "event_review_id", "account_review_id", "score_review_id", "score_outcome",
            "followup_id", "withdrawal_id", "review_id", "review_outcome", "revision_trigger",
            "account_observations")
    entries, totals = [], {}
    for collection in ("due_for_followup", "pending", "confirmed_unscored", "account_followup",
                       "withdrawal_conflicts", "closed_account_followups", "recent_resolved", "recent_withdrawn"):
        values = summary.get(collection, [])
        totals[collection] = len(values)
        for item in values:
            entry = {"collection": collection, **{key: item[key] for key in keys if key in item}}
            # Feedback is deliberately located, not silently cut to an excerpt.
            for field in ("latest_review", "latest_withdrawal"):
                if isinstance(item.get(field), dict):
                    entry[field + "_id"] = item[field]["id"]
                    if collection in ("recent_resolved", "recent_withdrawn") and "lesson" in item[field]:
                        entry[field + "_lesson"] = item[field]["lesson"]
            entries.append(entry)
    notes = handoff.get("notes", []) if handoff else []
    totals["handoff_notes"] = len(notes)
    entries.extend({"collection": "handoff_notes", "id": handoff["id"],
                    "note_index": index, "note": note} for index, note in enumerate(notes))
    identity = {"entries": entries, "cycle_counts": summary["cycle_counts"],
                "handoff_id": handoff["id"] if handoff else None}
    view_id = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if expect_view is not None and expect_view != view_id:
        raise ValueError("activity_changed: restart at cursor 0; do not stitch different views")
    if cursor > len(entries):
        raise ValueError("cursor exceeds activity entry count")
    result = {"view_id": view_id, "checked_at": summary["checked_at"], "cursor": cursor,
              "total_entries": len(entries), "totals": totals, "entries": [], "next_cursor": None,
              "forecast_count": summary["forecast_count"], "announcement_count": summary["announcement_count"],
              "cycle_counts": summary["cycle_counts"], "snapshot": summary.get("snapshot"),
              "handoff_id": handoff["id"] if handoff else None,
              "originals": {"state_dir": str(Path(summary["journal"]).parent.resolve()),
                            "command": "show --id <full-record-id>",
                            "handoff": "handoff (complete readings and notes)"},
              "read_policy": "Read every next_cursor page with --expect-view before declaring the activity read complete. "
                             "Recent feedback lessons are complete; read review/withdrawal originals for their reasons and source readings on demand."}
    def size():
        return len((json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode())
    if size() > max_bytes:
        raise ValueError("activity metadata exceeds max-output-bytes; increase the explicit budget")
    for entry in entries[cursor:cursor + limit]:
        result["entries"].append(entry)
        result["next_cursor"] = cursor + len(result["entries"]) if cursor + len(result["entries"]) < len(entries) else None
        if size() > max_bytes:
            result["entries"].pop()
            if not result["entries"]:
                raise ValueError("activity entry exceeds max-output-bytes; read show --id " + entry.get("id", entry.get("forecast_id", "unknown")) +
                                 " or increase the explicit budget")
            break
    end = cursor + len(result["entries"])
    result["next_cursor"] = end if end < len(entries) else None
    return result


def followup_plan(path, now=None):
    """Produce the next read-only evidence tasks; do not fetch or schedule them."""
    summary = summarize(path, now=now)
    tasks = []
    for item in summary["due_for_followup"]:
        overdue = item["urgency"] == "overdue"
        tasks.append({**item, "questions": ["Has the official promise changed or completed?",
                     "Has the same account changed before its natural reset?"],
                     "required_sources": ["fresh_account_usage", "official_main_posts",
                                          "candidate_reply_chain"] +
                     (["bounded_reply_discovery", "authorized_community_increment"] if overdue else []),
                     "unavailable_source_policy": "Record unknown and its next retry condition; do not infer absence."})
    return {"checked_at": summary["checked_at"], "event_tasks": tasks,
            "account_tasks": summary["account_followup"],
            **({"closed_account_tasks": summary["closed_account_followups"]}
               if summary.get("closed_account_followups") else {}),
            "confirmed_unscored_count": len(summary["confirmed_unscored"]),
            "handoff": latest_monitor_handoff(path.parent / "findings.jsonl"),
            "background_monitoring": False}


def _snapshot_context(state_dir):
    """Read Git control-file identities without changing or removing any lock."""
    git_dir = state_dir / ".git"
    if git_dir.is_file():
        value = git_dir.read_text().strip()
        if not value.startswith("gitdir: "):
            raise ValueError("unrecognized .git file")
        git_dir = (state_dir / value[8:]).resolve()
    lock = git_dir / "index.lock"
    digest = hashlib.sha256()
    for name in ("HEAD", "index", "config", "hooks/pre-commit", "index.lock"):
        path = git_dir / name
        digest.update(name.encode())
        try:
            stat = path.stat()
            digest.update(str((stat.st_ino, stat.st_size, stat.st_mtime_ns)).encode())
        except FileNotFoundError:
            digest.update(b"missing")
    return digest.hexdigest(), {"present": lock.exists(), "path": str(lock),
                               "owner": "unknown", "removed": False}


def _snapshot_failures(state_dir):
    path = state_dir / ".snapshot-status.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or data.get("schema") != 1 \
            or not isinstance(data.get("failures"), dict):
        raise ValueError("invalid snapshot status; inspect it before retrying")
    return data["failures"]


def _save_snapshot_failures(state_dir, failures):
    path = state_dir / ".snapshot-status.json"
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump({"schema": 1, "failures": failures}, stream, ensure_ascii=False)
        stream.write("\n")
    os.replace(temporary, path)


def snapshot(state_dir, filename, record_type, enabled=True, retry=False, timeout=60):
    """Attempt a bounded Git snapshot independently of the successful append.

    The journals are the only durable record of past readings, so a local
    Keep hooks enabled. Cache an unchanged failure until Git control state changes
    or the operator explicitly retries. Never remove locks or terminate a process
    discovered on the machine. The timeout applies only to the Git child we start.
    """
    if not enabled:
        return {"status": "disabled"}

    state_dir = Path(state_dir)
    result = None
    run_lock = None

    def run(*argv):
        return subprocess.run(["git", "-C", str(state_dir), *argv], capture_output=True,
                              text=True, timeout=timeout, check=True)

    try:
        lock_fd = os.open(state_dir / ".snapshot-run.lock",
                          os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        os.fchmod(lock_fd, 0o600)
        run_lock = os.fdopen(lock_fd, "a+")
        try:
            fcntl.flock(run_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"status": "deferred", "reason": "snapshot_in_progress"}
        fingerprint, lock = _snapshot_context(state_dir)
        failures = _snapshot_failures(state_dir)
        if lock["present"]:
            return {"status": "blocked", "reason": "index_locked", "lock": lock,
                    "next_action": "Inspect the lock owner read-only; retry after it is released."}
        previous = failures.get(filename)
        if not retry and previous and previous.get("fingerprint") == fingerprint:
            return {"status": "deferred", "reason": "unchanged_failure",
                    "last_failure": previous,
                    "next_action": "Correct the cause, then run snapshot-retry."}
        if not (state_dir / ".git").exists():
            os.chmod(state_dir, 0o700)
            run("init")
        if not run("status", "--porcelain", "--", filename).stdout.strip():
            result = {"status": "clean"}
        else:
            run("add", "--", filename)
            # Preserve unrelated staged paths when state-dir is an existing repo.
            run("commit", "-m", f"tibo-reset-codex: append {record_type}", "--", filename)
            result = {"status": "committed"}
        if filename in failures:
            failures.pop(filename)
            _save_snapshot_failures(state_dir, failures)
        return result
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        detail = str(error).splitlines()[0] if str(error) else type(error).__name__
        stderr = getattr(error, "stderr", None)
        if isinstance(stderr, str):
            # A commit rejected by a pre-commit hook says why only on stderr; the
            # exception text alone is just "exit status 1".
            # A hook may echo the matched text; the note must not carry an email
            # into logs when the journal contract forbids one.
            tail = [re.sub(r"\S*@\S*", "<email>",
                           re.sub(r"\x1b\[[0-9;]*m", "", line)).strip()
                    for line in stderr.splitlines() if line.strip()][-3:]
            if tail:
                detail += " | " + " | ".join(tail)[:300]
        print(json.dumps({"note": f"git snapshot skipped: {detail}"}, ensure_ascii=False),
              file=sys.stderr)
        failure = {"status": "failed", "detail": detail,
                   "checked_at": datetime.now(timezone.utc).isoformat()}
        try:
            fingerprint, lock = _snapshot_context(state_dir)
            failure.update(fingerprint=fingerprint, lock=lock)
            failures = _snapshot_failures(state_dir)
            failures[filename] = failure
            _save_snapshot_failures(state_dir, failures)
        except (OSError, ValueError):
            failure["status_persisted"] = False
        return failure
    finally:
        if run_lock is not None:
            run_lock.close()


JOURNALS = ("forecasts.jsonl", "announcements.jsonl", "findings.jsonl", "withdrawals.jsonl",
            "account_followups.jsonl")


def snapshot_health(state_dir, enabled=True):
    """Report whether the best-effort git snapshots are keeping up. Read-only.

    A failed snapshot prints one stderr note and never blocks the append, so a
    journal can go on lagging with no append failure. Read paths expose snapshot
    health separately so a successful append cannot imply a completed snapshot.
    """
    if not enabled:
        return {"status": "disabled"}
    if not (state_dir / ".git").exists():
        return {"status": "no_repo"}
    present = [name for name in JOURNALS if (state_dir / name).exists()]
    if not present:
        # An empty pathspec would make `git status` cover the whole repo.
        return {"status": "ok"}
    try:
        # --ignored: a journal that .gitignore hides has never been in a snapshot.
        out = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(state_dir), "status", "--porcelain",
             "--ignored", "--", *present], capture_output=True, text=True, timeout=15,
            check=True).stdout
    except (OSError, subprocess.SubprocessError) as error:
        detail = str(error).splitlines()[0] if str(error) else type(error).__name__
        return {"status": "unknown", "detail": detail}
    behind = sorted({line[3:] for line in out.splitlines() if line.strip()})
    if not behind:
        return {"status": "ok"}
    return {"status": "lagging", "uncommitted": behind,
            "hint": "These journals have content the local git snapshot does not. Run "
                    "snapshot-status for the recorded failure and read-only lock diagnosis. "
                    "Unchanged failures are deferred; after resolving the cause, run "
                    "snapshot-retry for the affected journal."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    root = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    parser.add_argument("--state-dir", type=Path, default=root / "tibo-reset-codex")
    parser.add_argument("--no-git", action="store_true",
                        help="skip the best-effort local git snapshot of the journals")
    parser.add_argument("--full", action="store_true",
                        help="echo the full appended record (default: compact receipt)")
    sub = parser.add_subparsers(dest="command", required=True)
    summary = sub.add_parser("summary", help="Read pending forecasts, outcomes and lessons")
    summary.add_argument("--kind", choices=KINDS)
    summary.add_argument("--compact", action="store_true",
                         help="omit long narrative fields while preserving decision fields")
    for command in ("record", "announce", "review", "withdraw", "finding", "account-followup", "correct-handoff"):
        p = sub.add_parser(command)
        p.add_argument("--input", type=Path, required=True, help="UTF-8 JSON object file")
    listing = sub.add_parser("findings", help="List recent raw data findings")
    listing.add_argument("--limit", type=int, default=20)
    sub.add_parser("handoff", help="Read the complete latest monitor handoff")
    activity = sub.add_parser("activity", help="Read byte-bounded pages of monitoring activity; follow every next_cursor")
    activity.add_argument("--kind", choices=KINDS)
    activity.add_argument("--cursor", type=int, default=0)
    activity.add_argument("--limit", type=int, default=10)
    activity.add_argument("--max-output-bytes", type=int, default=16000)
    activity.add_argument("--expect-view", help="Require the first page's view_id for subsequent pages")
    showing = sub.add_parser("show", help="Read one complete original record")
    showing.add_argument("--id", required=True)
    sub.add_parser("followup", help="List evidence tasks for due promises and account arrival")
    sub.add_parser("snapshot-status", help="Read journal snapshot health and lock diagnostics")
    retry_parser = sub.add_parser("snapshot-retry", help="Explicitly retry snapshots without appending records")
    retry_parser.add_argument("--journal", choices=JOURNALS)
    args = parser.parse_args()
    state = args.state_dir.expanduser()
    path = state / "forecasts.jsonl"
    try:
        if args.command == "summary":
            result = summarize(path, args.kind)
            if args.compact:
                result = compact_summary(result)
            result["snapshot"] = snapshot_health(state, enabled=not args.no_git)
        elif args.command == "activity":
            summary_result = summarize(path, args.kind)
            summary_result["snapshot"] = snapshot_health(state, enabled=not args.no_git)
            result = activity_view(summary_result, latest_monitor_handoff(state / "findings.jsonl"),
                                   cursor=args.cursor, limit=args.limit, max_bytes=args.max_output_bytes,
                                   expect_view=args.expect_view)
        elif args.command == "show":
            result = show_record(state, args.id)
        elif args.command == "findings":
            result = list_findings(state / "findings.jsonl", max(args.limit, 0))
        elif args.command == "handoff":
            result = latest_monitor_handoff(state / "findings.jsonl")
        elif args.command == "followup":
            result = followup_plan(path)
        elif args.command == "snapshot-status":
            result = {"snapshot": snapshot_health(state, enabled=not args.no_git)}
            if state.exists():
                _, lock = _snapshot_context(state)
                result.update(lock=lock, failures=_snapshot_failures(state))
        elif args.command == "snapshot-retry":
            names = [args.journal] if args.journal else [n for n in JOURNALS if (state / n).exists()]
            result = {"snapshots": {n: snapshot(state, n, "retry", enabled=not args.no_git,
                                                retry=True) for n in names}}
        elif args.command == "account-followup":
            target = state / "account_followups.jsonl"
            result = append_account_followup(path, json.loads(args.input.read_text(encoding="utf-8")))
            snap = snapshot(state, target.name, "account_followup", enabled=not args.no_git)
            if not args.full:
                result = append_receipt(result, target, snap)
        elif args.command in ("finding", "correct-handoff"):
            target = state / "findings.jsonl"
            writer = correct_handoff if args.command == "correct-handoff" else append_finding
            result = writer(target, json.loads(args.input.read_text(encoding="utf-8")))
            snap = snapshot(state, target.name, "finding", enabled=not args.no_git)
            if not args.full:
                result = append_receipt(result, target, snap)
        else:
            result = append_record(path, args.command, json.loads(args.input.read_text(encoding="utf-8")))
            filename = ("withdrawals.jsonl" if args.command == "withdraw" else
                        "announcements.jsonl" if args.command == "announce" else path.name)
            snap = snapshot(state, filename, {"record": "forecast", "announce": "announcement", "review": "review",
                                       "withdraw": "withdrawal"}[args.command],
                     enabled=not args.no_git)
            if not args.full:
                result = append_receipt(result, state / filename, snap)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"status": "error", "error": str(error)}, ensure_ascii=False))
        return 1
    return 0


def append_receipt(row, path, snap):
    """Keep raw readings unchanged in the journal, not in the terminal response."""
    return {"id": row["id"], "record_type": row["record_type"],
            "recorded_at": row["recorded_at"], "append_status": "stored",
            "journal": str(path.resolve()), "snapshot": snap,
            "full_record": "Read the matching id from the journal, or invoke the append with --full."}


if __name__ == "__main__":
    sys.exit(main())
