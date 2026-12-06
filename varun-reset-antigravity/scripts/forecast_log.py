#!/usr/bin/env python3
"""Append-only local ledger for Antigravity reset findings, announcements, and forecasts.

Stores user-local state outside the Skill bundle:
  ${XDG_STATE_HOME:-~/.local/state}/varun-reset-antigravity/
    - findings.jsonl
    - announcements.jsonl
    - forecasts.jsonl

Zero external dependencies (Python 3.9+ stdlib only).
Read commands never create files or directories on an empty ledger.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import sys
from typing import Any
import uuid

CLOSING_SOON_HOURS = 12
SECRET_PATTERNS = (
    re.compile(r"\bBearer\s+[A-Za-z0-9._-]{16,}", re.I),
    re.compile(r"\bsk-[A-Za-z0-9]{16,}"),
    re.compile(r"\b(?:auth_token|ct0)\s*[:=]\s*['\"]?[A-Za-z0-9_-]{16,}", re.I),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"),
)
VALID_MODEL_SCOPES = {"gemini_only", "gemini_and_argon", "all_models", "unspecified"}
VALID_USER_SCOPES = {"all_users", "paid_plans", "unspecified"}
VALID_CONFIDENCES = {"low", "medium", "high"}
VALID_OUTCOMES = {"hit", "miss_early", "miss_late", "unknown", "confirmed_unscored"}


class LedgerError(ValueError):
    """Explicit ledger validation or corruption error."""


def default_state_dir() -> Path:
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "state"
    return base / "varun-reset-antigravity"


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def fmt_utc(dt_obj: datetime) -> str:
    return dt_obj.astimezone(timezone.utc).isoformat()


def parse_utc(value: Any, label: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise LedgerError(f"{label} must be a non-empty ISO-8601 timestamp")
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise LedgerError(f"{label} invalid ISO-8601 timestamp: {value!r}") from exc
    if parsed.tzinfo is None:
        raise LedgerError(f"{label} must include timezone offset")
    return parsed.astimezone(timezone.utc)


def check_no_secrets(obj: Any, path: str = "root") -> None:
    if isinstance(obj, str):
        for pat in SECRET_PATTERNS:
            if pat.search(obj):
                raise LedgerError(f"Secret-like token rejected at {path}; never persist credentials in ledger")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            check_no_secrets(item, f"{path}[{idx}]")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in {"auth_token", "ct0", "cookie", "cookies", "authorization", "api_key", "secret"}:
                raise LedgerError(f"Forbidden credential key {k!r} at {path}")
            check_no_secrets(v, f"{path}.{k}")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise LedgerError(f"Corrupted JSONL in {path.name} line {lineno}: {exc}") from exc
            if not isinstance(obj, dict) or not isinstance(obj.get("id"), str):
                raise LedgerError(f"Malformed record in {path.name} line {lineno}")
            rows.append(obj)
    return rows


def append_jsonl(state_dir: Path, filename: str, record: dict[str, Any]) -> dict[str, Any]:
    check_no_secrets(record)
    state_dir.mkdir(parents=True, exist_ok=True)
    lock_path = state_dir / ".ledger.lock"
    target = state_dir / filename
    with lock_path.open("a+", encoding="utf-8") as lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        try:
            # Verify existing file integrity before appending.
            read_jsonl(target)
            fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                os.chmod(str(target), 0o600)
            except OSError:
                pass
            with os.fdopen(fd, "w", encoding="utf-8") as out_fh:
                out_fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
                out_fh.flush()
                os.fsync(out_fh.fileno())
        finally:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
    return {
        "id": record["id"],
        "record_type": record["record_type"],
        "recorded_at": record["recorded_at"],
        "journal": filename,
        "append_status": "ok",
    }


def resolve_record_id(rows: list[dict[str, Any]], prefix: str, label: str) -> str:
    if not isinstance(prefix, str) or not prefix.strip():
        raise LedgerError(f"{label} must be a non-empty ID")
    matches = [r["id"] for r in rows if r["id"] == prefix or r["id"].startswith(prefix)]
    if not matches:
        raise LedgerError(f"{label} {prefix!r} not found")
    if len(matches) > 1:
        raise LedgerError(f"{label} {prefix!r} is ambiguous ({len(matches)} matches)")
    return matches[0]


def cmd_finding(state_dir: Path, payload: dict[str, Any], full: bool) -> dict[str, Any]:
    invocation = payload.get("invocation")
    query = payload.get("query")
    endpoints = payload.get("endpoints")
    readings = payload.get("readings")
    notes = payload.get("notes", [])
    invalidates = payload.get("invalidates")

    if not isinstance(invocation, str) or not invocation.strip():
        raise LedgerError("finding.invocation must be a non-empty string")
    if not isinstance(query, str) or not query.strip():
        raise LedgerError("finding.query must be a non-empty string")
    if not isinstance(endpoints, list) or not all(isinstance(x, str) for x in endpoints):
        raise LedgerError("finding.endpoints must be a list of strings")
    if not isinstance(readings, dict):
        raise LedgerError("finding.readings must be an object")
    if not isinstance(notes, list) or not all(isinstance(x, str) for x in notes):
        raise LedgerError("finding.notes must be a list of strings")

    resolved_invalidates: list[str] = []
    if invalidates is not None:
        if not isinstance(invalidates, list):
            raise LedgerError("finding.invalidates must be a list of finding IDs")
        existing = read_jsonl(state_dir / "findings.jsonl")
        for ref in invalidates:
            resolved_invalidates.append(resolve_record_id(existing, ref, "invalidates"))

    record = {
        "schema_version": 1,
        "id": str(uuid.uuid4()),
        "record_type": "finding",
        "recorded_at": fmt_utc(now_utc()),
        "invocation": invocation.strip(),
        "query": query.strip(),
        "endpoints": endpoints,
        "readings": readings,
        "notes": notes,
    }
    if resolved_invalidates:
        record["invalidates"] = resolved_invalidates

    receipt = append_jsonl(state_dir, "findings.jsonl", record)
    return record if full else receipt


def cmd_announce(state_dir: Path, payload: dict[str, Any], full: bool) -> dict[str, Any]:
    event_kind = payload.get("event_kind")
    if event_kind not in {"reset_completed", "reset_teaser"}:
        raise LedgerError("announce.event_kind must be 'reset_completed' or 'reset_teaser'")
    model_scope = payload.get("model_scope", "unspecified")
    if model_scope not in VALID_MODEL_SCOPES:
        raise LedgerError(f"announce.model_scope must be one of {sorted(VALID_MODEL_SCOPES)}")
    user_scope = payload.get("user_scope", "unspecified")
    if user_scope not in VALID_USER_SCOPES:
        raise LedgerError(f"announce.user_scope must be one of {sorted(VALID_USER_SCOPES)}")
    published_at = parse_utc(payload.get("published_at_utc"), "announce.published_at_utc")
    source_url = payload.get("source_url")
    if not isinstance(source_url, str) or not source_url.startswith("https://"):
        raise LedgerError("announce.source_url must be an https:// URL")
    summary = payload.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise LedgerError("announce.summary must be a non-empty string")
    refs = payload.get("evidence_refs", [])
    if not isinstance(refs, list) or not all(isinstance(r, str) and r.strip() for r in refs):
        raise LedgerError("announce.evidence_refs must be a list of non-empty strings")

    record = {
        "schema_version": 1,
        "id": str(uuid.uuid4()),
        "record_type": "official_announcement",
        "recorded_at": fmt_utc(now_utc()),
        "event_kind": event_kind,
        "model_scope": model_scope,
        "user_scope": user_scope,
        "published_at_utc": fmt_utc(published_at),
        "source_url": source_url.strip(),
        "summary": summary.strip(),
        "evidence_refs": refs,
    }
    receipt = append_jsonl(state_dir, "announcements.jsonl", record)
    return record if full else receipt


def cmd_record_forecast(state_dir: Path, payload: dict[str, Any], full: bool) -> dict[str, Any]:
    current = now_utc()
    start = parse_utc(payload.get("window_start_utc"), "forecast.window_start_utc")
    end = parse_utc(payload.get("window_end_utc"), "forecast.window_end_utc")
    if end <= start:
        raise LedgerError("forecast.window_end_utc must be after window_start_utc")
    if end <= current:
        raise LedgerError("new forecast window must end in the future")
    model_scope = payload.get("model_scope", "gemini_only")
    if model_scope not in VALID_MODEL_SCOPES:
        raise LedgerError(f"forecast.model_scope must be one of {sorted(VALID_MODEL_SCOPES)}")
    confidence = payload.get("confidence")
    if confidence not in VALID_CONFIDENCES:
        raise LedgerError(f"forecast.confidence must be one of {sorted(VALID_CONFIDENCES)}")
    catalyst = payload.get("catalyst_expected")
    if not isinstance(catalyst, str) or not catalyst.strip():
        raise LedgerError("forecast.catalyst_expected must be a non-empty string")
    revision_trigger = payload.get("revision_trigger")
    if not isinstance(revision_trigger, str) or not revision_trigger.strip():
        raise LedgerError("forecast.revision_trigger must be a non-empty string")
    refs = payload.get("evidence_refs", [])
    if not isinstance(refs, list) or not all(isinstance(r, str) and r.strip() for r in refs):
        raise LedgerError("forecast.evidence_refs must be a list of non-empty strings")

    record = {
        "schema_version": 1,
        "id": str(uuid.uuid4()),
        "record_type": "forecast",
        "recorded_at": fmt_utc(current),
        "window_start_utc": fmt_utc(start),
        "window_end_utc": fmt_utc(end),
        "model_scope": model_scope,
        "confidence": confidence,
        "catalyst_expected": catalyst.strip(),
        "revision_trigger": revision_trigger.strip(),
        "evidence_refs": refs,
    }
    receipt = append_jsonl(state_dir, "forecasts.jsonl", record)
    return record if full else receipt


def cmd_review_forecast(state_dir: Path, payload: dict[str, Any], full: bool) -> dict[str, Any]:
    existing = read_jsonl(state_dir / "forecasts.jsonl")
    forecasts = [r for r in existing if r.get("record_type") == "forecast"]
    fid = resolve_record_id(forecasts, payload.get("forecast_id", ""), "review.forecast_id")
    outcome = payload.get("outcome")
    if outcome not in VALID_OUTCOMES:
        raise LedgerError(f"review.outcome must be one of {sorted(VALID_OUTCOMES)}")
    lesson = payload.get("lesson")
    if not isinstance(lesson, str) or not lesson.strip():
        raise LedgerError("review.lesson must be a non-empty string")
    actual_at = None
    if payload.get("actual_event_at_utc") is not None:
        actual_at = fmt_utc(parse_utc(payload["actual_event_at_utc"], "review.actual_event_at_utc"))
    refs = payload.get("evidence_refs", [])
    if not isinstance(refs, list) or not all(isinstance(r, str) and r.strip() for r in refs):
        raise LedgerError("review.evidence_refs must be a list of non-empty strings")

    record = {
        "schema_version": 1,
        "id": str(uuid.uuid4()),
        "record_type": "review",
        "recorded_at": fmt_utc(now_utc()),
        "forecast_id": fid,
        "outcome": outcome,
        "actual_event_at_utc": actual_at,
        "catalyst_actual": str(payload.get("catalyst_actual") or "").strip() or None,
        "lesson": lesson.strip(),
        "evidence_refs": refs,
    }
    receipt = append_jsonl(state_dir, "forecasts.jsonl", record)
    return record if full else receipt


def latest_handoff(state_dir: Path) -> dict[str, Any] | None:
    rows = read_jsonl(state_dir / "findings.jsonl")
    invalidated: set[str] = set()
    for r in rows:
        for inv in r.get("invalidates") or []:
            invalidated.add(inv)
    for r in reversed(rows):
        if r.get("invocation") == "monitor" and r["id"] not in invalidated:
            return r
    return None


def cmd_summary(state_dir: Path) -> dict[str, Any]:
    current = now_utc()
    f_rows = read_jsonl(state_dir / "forecasts.jsonl")
    a_rows = read_jsonl(state_dir / "announcements.jsonl")
    handoff = latest_handoff(state_dir)

    forecasts = {r["id"]: r for r in f_rows if r.get("record_type") == "forecast"}
    reviews_by_fid: dict[str, dict[str, Any]] = {}
    for r in f_rows:
        if r.get("record_type") == "review" and isinstance(r.get("forecast_id"), str):
            reviews_by_fid[r["forecast_id"]] = r

    pending: list[dict[str, Any]] = []
    due_for_followup: list[dict[str, Any]] = []
    resolved_counts: dict[str, int] = {}

    for fid, f in forecasts.items():
        rev = reviews_by_fid.get(fid)
        if rev is not None:
            oc = rev["outcome"]
            resolved_counts[oc] = resolved_counts.get(oc, 0) + 1
            continue
        end_dt = parse_utc(f["window_end_utc"], "window_end_utc")
        window_elapsed = current >= end_dt
        closing_soon = not window_elapsed and (end_dt - current) <= timedelta(hours=CLOSING_SOON_HOURS)
        item = {
            "id": fid,
            "window_start_utc": f["window_start_utc"],
            "window_end_utc": f["window_end_utc"],
            "model_scope": f["model_scope"],
            "confidence": f["confidence"],
            "window_elapsed": window_elapsed,
            "closing_soon": closing_soon,
        }
        pending.append(item)
        if window_elapsed or closing_soon:
            due_for_followup.append(item)

    return {
        "ok": True,
        "state_dir": str(state_dir),
        "checked_at_utc": fmt_utc(current),
        "forecast_count": len(forecasts),
        "pending_count": len(pending),
        "due_for_followup": due_for_followup,
        "pending": pending,
        "resolved_counts": resolved_counts,
        "recent_announcements": a_rows[-5:],
        "latest_handoff_id": handoff["id"] if handoff else None,
        "latest_handoff_at": handoff["recorded_at"] if handoff else None,
    }


def cmd_show(state_dir: Path, record_id: str) -> dict[str, Any]:
    all_rows: list[dict[str, Any]] = []
    for name in ("findings.jsonl", "announcements.jsonl", "forecasts.jsonl"):
        all_rows.extend(read_jsonl(state_dir / name))
    exact = resolve_record_id(all_rows, record_id, "--id")
    for r in all_rows:
        if r["id"] == exact:
            return r
    raise LedgerError(f"Record {record_id!r} not found")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Local append-only ledger for varun-reset-antigravity.")
    p.add_argument("--state-dir", type=Path, help="Override state directory")
    p.add_argument("--full", action="store_true", help="Return full record JSON on writes instead of compact receipt")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_find = sub.add_parser("finding", help="Append a raw finding or monitor handoff")
    p_find.add_argument("--input", type=Path, required=True, help="JSON input file")

    p_flist = sub.add_parser("findings", help="List recent findings (compact)")
    p_flist.add_argument("--limit", type=int, default=10)

    sub.add_parser("handoff", help="Show latest active monitor handoff (or null)")

    p_ann = sub.add_parser("announce", help="Record verified first-party announcement or teaser")
    p_ann.add_argument("--input", type=Path, required=True)

    p_rec = sub.add_parser("record", help="Record a new falsifiable forecast window")
    p_rec.add_argument("--input", type=Path, required=True)

    p_rev = sub.add_parser("review", help="Resolve an existing forecast")
    p_rev.add_argument("--input", type=Path, required=True)

    sub.add_parser("summary", help="Show pending forecasts, scorecard, and latest handoff pointer")

    p_show = sub.add_parser("show", help="Show full record by ID or unique prefix")
    p_show.add_argument("--id", required=True)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    state_dir = args.state_dir.expanduser() if args.state_dir else default_state_dir()
    try:
        if args.cmd == "finding":
            out = cmd_finding(state_dir, json.loads(args.input.read_text(encoding="utf-8")), args.full)
        elif args.cmd == "findings":
            rows = read_jsonl(state_dir / "findings.jsonl")
            out = [
                {
                    "id": r["id"][:8],
                    "full_id": r["id"],
                    "recorded_at": r["recorded_at"],
                    "invocation": r.get("invocation"),
                    "query": str(r.get("query") or "")[:90],
                    "endpoints": len(r.get("endpoints") or []),
                }
                for r in reversed(rows[-args.limit :])
            ]
        elif args.cmd == "handoff":
            out = latest_handoff(state_dir)
        elif args.cmd == "announce":
            out = cmd_announce(state_dir, json.loads(args.input.read_text(encoding="utf-8")), args.full)
        elif args.cmd == "record":
            out = cmd_record_forecast(state_dir, json.loads(args.input.read_text(encoding="utf-8")), args.full)
        elif args.cmd == "review":
            out = cmd_review_forecast(state_dir, json.loads(args.input.read_text(encoding="utf-8")), args.full)
        elif args.cmd == "summary":
            out = cmd_summary(state_dir)
        elif args.cmd == "show":
            out = cmd_show(state_dir, args.id)
        else:
            raise LedgerError(f"Unknown command: {args.cmd}")

        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    except (LedgerError, OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
