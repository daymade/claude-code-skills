#!/usr/bin/env python3
"""Read and diff live Google Antigravity quota via `agy -p /usage --output-format json`.

Strictly read-only against Antigravity (zero model inference, zero tokens).
Optional `--record` appends a normalized snapshot to user-local state outside
the skill bundle (`${XDG_STATE_HOME:-~/.local/state}/varun-reset-antigravity/`).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any

BEIJING_TZ = timezone(timedelta(hours=8))
UNOPENED_RESET_MAX = datetime(1970, 1, 1, 0, 0, 1, tzinfo=timezone.utc)
SOFT_LOCKOUT_THRESHOLD = 0.01  # Antigravity enforces a 1% pre-reservation floor.
CANDIDATE_JUMP_DELTA = 0.05  # >= 5 percentage-point upward remaining jump.
NATURAL_ROLLOVER_TOLERANCE = timedelta(minutes=10)
SLIDING_UNTOUCHED_TOLERANCE = timedelta(minutes=2)
WINDOW_DURATIONS = {
    "5h": timedelta(hours=5),
    "weekly": timedelta(days=7),
}
# Identity gate: `agy /usage` exposes no account identity, so snapshot pairing
# binds on opaque fingerprints of account-bound local identity signals.
# `agy_login_status_fp` (hashed principal from `agy login --status`, added in
# agy 1.6.x) is primary and survives OAuth token refresh; `keychain_cred_fp`
# remains the fallback for legacy snapshots and older agy versions. Only keys
# listed here may verify a pair; labels like `--account-id` never do.
IDENTITY_ENV_OVERRIDE = "VARUN_AGY_IDENTITY_JSON"
KEYCHAIN_IDENTITY_SERVICE = "gemini"
KEYCHAIN_IDENTITY_ACCOUNTS = ("antigravity-unified", "antigravity")
KEYCHAIN_IDENTITY_ACCOUNT = KEYCHAIN_IDENTITY_ACCOUNTS[0]
PRIMARY_ACCOUNT_IDENTITY_KEY = "agy_login_status_fp"
FALLBACK_ACCOUNT_IDENTITY_KEYS = ("keychain_cred_fp",)
ACCOUNT_BOUND_IDENTITY_KEYS = (PRIMARY_ACCOUNT_IDENTITY_KEY, *FALLBACK_ACCOUNT_IDENTITY_KEYS)
LOGIN_STATUS_LINE_RE = re.compile(r"(?im)^\s*signed\s+in\s+as\s+(.+?)\s*$")
LOGIN_STATUS_TRAILING_PAREN_RE = re.compile(r"(?:\s*\([^()]*\))+\.?\s*$")
LOGIN_STATUS_ANGLE_ADDR_RE = re.compile(r"<([^<>\s]+)>")
CREDENTIAL_SCOPE_CANDIDATE_PATHS = (
    "Library/Application Support/Antigravity/credential-user-scope",
    "Library/Application Support/antigravity/credential-user-scope",
)
IDENTITY_FINGERPRINT_CHARS = 8


class UsageQueryError(RuntimeError):
    """Explicit read or parse failure; never fabricate healthy quota."""


def parse_utc(value: Any, label: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise UsageQueryError(f"{label} must be a non-empty ISO-8601 timestamp string")
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
        if parsed.tzinfo is not None:
            return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise UsageQueryError(f"{label} is not a valid ISO-8601 timestamp: {value!r}") from exc
    raise UsageQueryError(f"{label} must include timezone offset: {value!r}")


def fmt_utc(dt_obj: datetime | None) -> str | None:
    if dt_obj is None:
        return None
    return dt_obj.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fmt_bj(dt_obj: datetime | None) -> str | None:
    if dt_obj is None:
        return None
    return dt_obj.astimezone(BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S CST")


def default_state_dir() -> Path:
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "state"
    return base / "varun-reset-antigravity"


def classify_pool(group_name: str, bucket_id: str) -> str:
    combined = f"{group_name} {bucket_id}".lower()
    if "gemini" in combined:
        return "gemini"
    if "3p" in combined or "claude" in combined or "gpt" in combined:
        return "3p"
    return "other"


def classify_bucket_status(
    remaining_fraction: float,
    reset_dt: datetime | None,
    *,
    disabled: bool = False,
) -> str:
    if disabled:
        return "DISABLED"
    if reset_dt is None:
        return "UNOPENED"
    if remaining_fraction <= 0.0:
        return "LOCKED"
    if remaining_fraction < SOFT_LOCKOUT_THRESHOLD:
        return "SOFT_LOCKOUT"
    return "ACTIVE"


def _fingerprint(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:IDENTITY_FINGERPRINT_CHARS]


def _resolve_agy_bin(agy_bin: str) -> str | None:
    resolved = shutil.which(agy_bin) if "/" not in agy_bin else agy_bin
    if not resolved or not Path(resolved).exists():
        return None
    return resolved


def _parse_login_status_principal(stdout: str) -> str | None:
    """Extract and normalize the signed-in principal from `agy login --status`."""
    for match in LOGIN_STATUS_LINE_RE.finditer(stdout or ""):
        raw = match.group(1).strip()
        raw = LOGIN_STATUS_TRAILING_PAREN_RE.sub("", raw).strip().rstrip(".").strip()
        angle = LOGIN_STATUS_ANGLE_ADDR_RE.search(raw)
        principal = angle.group(1).strip() if angle else raw
        if principal and not any(ch.isspace() for ch in principal):
            return principal.lower()
    return None


def _read_agy_login_status_fingerprint(agy_bin: str, timeout: float) -> dict[str, Any]:
    """Fingerprint the signed-in account from `agy login --status`; emit hash only, never email."""
    resolved = _resolve_agy_bin(agy_bin)
    if not resolved:
        return {"status": "unavailable", "reason": "agy binary not found"}
    try:
        proc = subprocess.run(
            [resolved, "login", "--status"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "status": "unavailable",
            "reason": f"agy login --status unavailable: {type(exc).__name__}",
        }
    if proc.returncode != 0:
        return {
            "status": "unavailable",
            "reason": f"agy login --status exited {proc.returncode} (signed out or unsupported)",
        }
    principal = _parse_login_status_principal(proc.stdout)
    if not principal:
        return {
            "status": "unavailable",
            "reason": "agy login --status output did not contain a parseable signed-in principal",
        }
    return {"status": "ok", "fp": _fingerprint(principal)}


def _read_keychain_credential_fingerprint(timeout: float) -> dict[str, Any]:
    """Fingerprint the agy login credential; emit the hash only, never the secret."""
    last_rc: int | None = None
    for account in KEYCHAIN_IDENTITY_ACCOUNTS:
        try:
            proc = subprocess.run(
                [
                    "security",
                    "find-generic-password",
                    "-s",
                    KEYCHAIN_IDENTITY_SERVICE,
                    "-a",
                    account,
                    "-w",
                ],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"status": "unavailable", "reason": f"security unavailable: {type(exc).__name__}"}
        secret = proc.stdout.strip()
        if proc.returncode == 0 and secret:
            return {"status": "ok", "fp": _fingerprint(secret), "slot": account}
        last_rc = proc.returncode
    return {
        "status": "unavailable",
        "reason": (
            f"security exited {last_rc} (checked {', '.join(KEYCHAIN_IDENTITY_ACCOUNTS)}; "
            "item missing or access denied)"
        ),
    }


def _read_credential_scope_file() -> dict[str, Any]:
    home = Path.home()
    for relative in CREDENTIAL_SCOPE_CANDIDATE_PATHS:
        path = home / relative
        try:
            data = path.read_bytes()
            mtime = int(path.stat().st_mtime)
        except OSError:
            continue
        return {
            "status": "ok",
            "fp": hashlib.sha256(data).hexdigest()[:IDENTITY_FINGERPRINT_CHARS],
            "mtime_epoch": mtime,
        }
    return {"status": "unavailable", "reason": "credential-user-scope not found"}


def collect_identity_signals(timeout: float, agy_bin: str = "agy") -> dict[str, Any]:
    """Collect local login-identity fingerprints for snapshot pairing.

    Emits opaque fingerprint hashes only — never credential material or an
    account email. `VARUN_AGY_IDENTITY_JSON` (an object with a `signals` object)
    overrides live collection for offline replay and calibration; malformed
    override JSON fails closed.
    """
    override = os.environ.get(IDENTITY_ENV_OVERRIDE, "").strip()
    collected_at = fmt_utc(datetime.now(timezone.utc))
    if override:
        try:
            parsed = json.loads(override)
        except json.JSONDecodeError as exc:
            raise UsageQueryError(f"{IDENTITY_ENV_OVERRIDE} is not valid JSON: {exc}") from exc
        if not isinstance(parsed, dict) or not isinstance(parsed.get("signals"), dict):
            raise UsageQueryError(f"{IDENTITY_ENV_OVERRIDE} must decode to an object with a signals object")
        return {"source": "env-override", "collected_at_utc": collected_at, "signals": parsed["signals"]}
    return {
        "source": "live",
        "collected_at_utc": collected_at,
        "account_bound_keys": list(ACCOUNT_BOUND_IDENTITY_KEYS),
        "signals": {
            "agy_login_status_fp": _read_agy_login_status_fingerprint(agy_bin, timeout),
            "keychain_cred_fp": _read_keychain_credential_fingerprint(timeout),
            "cred_scope_file": _read_credential_scope_file(),
        },
        "identity_note": (
            "Opaque account fingerprints (`agy_login_status_fp` primary, `keychain_cred_fp` "
            "fallback) bind readings across snapshots; labels like --account-id are "
            "display-only and never prove binding."
        ),
    }


def _account_bound_fingerprints(identity: Any) -> dict[str, str]:
    if not isinstance(identity, dict) or not isinstance(identity.get("signals"), dict):
        return {}
    fingerprints: dict[str, str] = {}
    for key in ACCOUNT_BOUND_IDENTITY_KEYS:
        entry = identity["signals"].get(key)
        if (
            isinstance(entry, dict)
            and entry.get("status") == "ok"
            and isinstance(entry.get("fp"), str)
            and entry["fp"].strip()
        ):
            fingerprints[key] = entry["fp"].strip()
    return fingerprints


def identity_binding_between(previous: dict[str, Any], current: dict[str, Any]) -> str:
    """Compare account-bound identity fingerprints across a snapshot pair.

    `agy_login_status_fp` (refresh-stable hashed principal) is authoritative
    whenever ok on both snapshots, preventing false mismatches from OAuth token
    refresh in Keychain. Otherwise falls back to `keychain_cred_fp` when ok on
    both snapshots for legacy compatibility. Local labels never contribute.
    """
    prev_fp = _account_bound_fingerprints(previous.get("identity"))
    curr_fp = _account_bound_fingerprints(current.get("identity"))
    if PRIMARY_ACCOUNT_IDENTITY_KEY in prev_fp and PRIMARY_ACCOUNT_IDENTITY_KEY in curr_fp:
        return (
            "verified"
            if prev_fp[PRIMARY_ACCOUNT_IDENTITY_KEY] == curr_fp[PRIMARY_ACCOUNT_IDENTITY_KEY]
            else "mismatch"
        )
    shared = [key for key in FALLBACK_ACCOUNT_IDENTITY_KEYS if key in prev_fp and key in curr_fp]
    if not shared:
        return "unverified"
    if any(prev_fp[key] != curr_fp[key] for key in shared):
        return "mismatch"
    return "verified"


def _is_untouched_sliding_bucket(bucket: dict[str, Any], observed_at: datetime) -> bool:
    """Detect an untouched 100% bucket whose reset_time slides with wall clock (agy 1.6.x)."""
    if bucket.get("status") != "ACTIVE":
        return False
    rem = bucket.get("remaining_fraction")
    if isinstance(rem, bool) or not isinstance(rem, (int, float)) or rem < 1.0 - 1e-6:
        return False
    duration = WINDOW_DURATIONS.get(str(bucket.get("window") or ""))
    reset_raw = bucket.get("reset_time_utc")
    if duration is None or not reset_raw:
        return False
    reset_dt = parse_utc(reset_raw, "bucket.reset_time_utc")
    implied_start = reset_dt - duration
    return abs(implied_start - observed_at) <= SLIDING_UNTOUCHED_TOLERANCE


def normalize_usage_payload(
    payload: dict[str, Any], observed_at: datetime, account_id: str | None = None
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise UsageQueryError("agy output root must be a JSON object")
    status = payload.get("status")
    if status != "SUCCESS":
        raise UsageQueryError(f"agy /usage did not succeed (status={status!r})")
    command = payload.get("command")
    if not isinstance(command, dict) or command.get("name") != "usage":
        raise UsageQueryError("agy output missing command.name == 'usage'")
    data = command.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("groups"), list):
        raise UsageQueryError("agy output missing command.data.groups array")

    buckets: list[dict[str, Any]] = []
    pools_summary: dict[str, dict[str, Any]] = {}

    for g_idx, group in enumerate(data["groups"]):
        if not isinstance(group, dict):
            raise UsageQueryError(f"groups[{g_idx}] must be an object")
        group_name = str(group.get("name") or f"group-{g_idx}")
        group_desc = str(group.get("description") or "")
        raw_buckets = group.get("buckets")
        if not isinstance(raw_buckets, list):
            raise UsageQueryError(f"groups[{g_idx}].buckets must be an array")

        for b_idx, raw_bucket in enumerate(raw_buckets):
            if not isinstance(raw_bucket, dict):
                raise UsageQueryError(f"groups[{g_idx}].buckets[{b_idx}] must be an object")
            bucket_id = str(raw_bucket.get("id") or f"{group_name}-{b_idx}")
            window = str(raw_bucket.get("window") or "unknown")
            rem = raw_bucket.get("remaining_fraction")
            if isinstance(rem, bool) or not isinstance(rem, (int, float)) or not 0 <= rem <= 1:
                raise UsageQueryError(f"bucket {bucket_id!r} has invalid remaining_fraction: {rem!r}")
            rem_f = float(rem)

            raw_disabled = raw_bucket.get("disabled")
            if raw_disabled is not None and not isinstance(raw_disabled, bool):
                raise UsageQueryError(f"bucket {bucket_id!r} has invalid disabled flag: {raw_disabled!r}")
            is_disabled = bool(raw_disabled)

            reset_raw = raw_bucket.get("reset_time")
            if reset_raw is None or (isinstance(reset_raw, str) and not reset_raw.strip()):
                # agy omits `reset_time` entirely for never-opened or disabled windows
                # (observed 2026-12-09 / 2026-12-24); treat it like the epoch sentinel.
                reset_dt = None
                if not is_disabled and rem_f < 1.0 - 1e-6:
                    raise UsageQueryError(f"bucket {bucket_id!r} has no reset_time without full quota")
            else:
                reset_dt = parse_utc(reset_raw, f"bucket {bucket_id!r} reset_time")
                if reset_dt <= UNOPENED_RESET_MAX:
                    reset_dt = None
                    if not is_disabled and rem_f < 1.0 - 1e-6:
                        raise UsageQueryError(f"bucket {bucket_id!r} has an unopened window without full quota")
            pool = classify_pool(group_name, bucket_id)
            bucket_status = classify_bucket_status(rem_f, reset_dt, disabled=is_disabled)
            duration = WINDOW_DURATIONS.get(window)

            if reset_dt is None:
                reset_utc_out = None
                reset_bj_out = None
                resets_in_seconds = None
                implied_start_utc = None
                implied_start_bj = None
                sliding_untouched = False
            else:
                reset_utc_out = fmt_utc(reset_dt)
                reset_bj_out = fmt_bj(reset_dt)
                resets_in_seconds = max(0, int((reset_dt - observed_at).total_seconds()))
                if duration is not None:
                    implied_dt = reset_dt - duration
                    implied_start_utc = fmt_utc(implied_dt)
                    implied_start_bj = fmt_bj(implied_dt)
                    sliding_untouched = (
                        bucket_status == "ACTIVE"
                        and rem_f >= 1.0 - 1e-6
                        and abs(implied_dt - observed_at) <= SLIDING_UNTOUCHED_TOLERANCE
                    )
                else:
                    implied_start_utc = None
                    implied_start_bj = None
                    sliding_untouched = False

            if is_disabled:
                implied_note: str | None = (
                    "Bucket disabled by parent (weekly) limit exhaustion; remaining_fraction "
                    "does not represent usable 5h capacity."
                )
            elif sliding_untouched:
                implied_note = (
                    "Untouched 100% bucket whose reset_time slides with observed_at until "
                    "the first request locks the window."
                )
            elif implied_start_utc is not None:
                implied_note = "Rolling-window opening (first post-reset request), not exact server reset instant."
            else:
                implied_note = None

            entry = {
                "id": bucket_id,
                "pool": pool,
                "group_name": group_name,
                "group_models": group_desc,
                "window": window,
                "status": bucket_status,
                "disabled": is_disabled,
                "sliding_untouched": sliding_untouched,
                "remaining_fraction": rem_f,
                "remaining_pct": round(rem_f * 100.0, 2),
                "used_pct": round((1.0 - rem_f) * 100.0, 2),
                "raw_reset_time": raw_bucket.get("reset_time"),
                "reset_time_utc": reset_utc_out,
                "reset_time_bj": reset_bj_out,
                "resets_in_seconds": resets_in_seconds,
                "implied_window_start_utc": implied_start_utc,
                "implied_window_start_bj": implied_start_bj,
                "implied_start_note": implied_note,
            }
            buckets.append(entry)
            pools_summary.setdefault(pool, {"group_name": group_name, "windows": {}})
            pools_summary[pool]["windows"][window] = {
                "id": bucket_id,
                "status": bucket_status,
                "disabled": is_disabled,
                "remaining_pct": entry["remaining_pct"],
                "reset_time_bj": reset_bj_out,
            }

    if not buckets:
        raise UsageQueryError("agy /usage returned zero quota buckets")

    return {
        "schema_version": 1,
        "provider": "antigravity",
        "source": "agy -p /usage --output-format json",
        "observed_at_utc": fmt_utc(observed_at),
        "observed_at_bj": fmt_bj(observed_at),
        "account_id": account_id,
        "buckets": buckets,
        "pools": pools_summary,
    }


def fetch_live_agy_usage(agy_bin: str, timeout: float) -> dict[str, Any]:
    resolved = _resolve_agy_bin(agy_bin)
    if not resolved:
        raise UsageQueryError(
            f"Antigravity CLI ({agy_bin!r}) not found in PATH; install agy or pass --agy-bin / --input-json."
        )
    try:
        proc = subprocess.run(
            [resolved, "-p", "/usage", "--output-format", "json"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise UsageQueryError(f"agy /usage timed out after {timeout}s") from exc
    except OSError as exc:
        raise UsageQueryError(f"Failed to execute {resolved!r}: {exc}") from exc

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()[:300]
        raise UsageQueryError(f"agy /usage exited {proc.returncode}: {err}")

    raw_out = proc.stdout.strip()
    if not raw_out:
        raise UsageQueryError("agy /usage returned empty stdout")

    try:
        return json.loads(raw_out)
    except json.JSONDecodeError as exc:
        raise UsageQueryError(f"agy /usage returned invalid JSON: {exc}") from exc


def validate_snapshot(obj: Any, label: str) -> None:
    if not isinstance(obj, dict) or not isinstance(obj.get("buckets"), list) or not obj["buckets"]:
        raise UsageQueryError(f"{label} must be an object with a non-empty buckets array")
    parse_utc(obj.get("observed_at_utc"), f"{label}.observed_at_utc")
    for index, bucket in enumerate(obj["buckets"]):
        prefix = f"{label}.buckets[{index}]"
        if not isinstance(bucket, dict):
            raise UsageQueryError(f"{prefix} must be an object")
        for field in ("id", "pool", "window", "status"):
            value = bucket.get(field)
            if not isinstance(value, str) or not value.strip():
                raise UsageQueryError(f"{prefix}.{field} must be a non-empty string")
        if bucket["pool"] not in ("gemini", "3p", "other"):
            raise UsageQueryError(f"{prefix}.pool is unknown")
        if bucket["status"] not in ("ACTIVE", "UNOPENED", "SOFT_LOCKOUT", "LOCKED", "DISABLED"):
            raise UsageQueryError(f"{prefix}.status is unknown")
        disabled_raw = bucket.get("disabled")
        if disabled_raw is not None and not isinstance(disabled_raw, bool):
            raise UsageQueryError(f"{prefix}.disabled must be a boolean")
        for field, maximum in (("remaining_fraction", 1), ("remaining_pct", 100)):
            number = bucket.get(field)
            if isinstance(number, bool) or not isinstance(number, (int, float)) or not 0 <= number <= maximum:
                raise UsageQueryError(f"{prefix}.{field} must be a number in [0, {maximum}]")
        reset_time = bucket.get("reset_time_utc")
        reset_at = parse_utc(reset_time, f"{prefix}.reset_time_utc") if reset_time is not None else None
        if reset_at is not None and reset_at <= UNOPENED_RESET_MAX:
            raise UsageQueryError(f"{prefix}.reset_time_utc must use null for the epoch sentinel")
        fraction = bucket["remaining_fraction"]
        status = bucket["status"]
        is_disabled = (status == "DISABLED") if disabled_raw is None else disabled_raw
        if (
            status != classify_bucket_status(fraction, reset_at, disabled=is_disabled)
            or (status == "UNOPENED" and fraction < 1.0 - 1e-6)
        ):
            raise UsageQueryError(f"{prefix}.status is inconsistent with remaining_fraction, disabled, or reset_time_utc")
    identity = obj.get("identity")
    if identity is not None:
        if not isinstance(identity, dict) or not isinstance(identity.get("signals"), dict):
            raise UsageQueryError(f"{label}.identity must be an object with a signals object")
        for key, entry in identity["signals"].items():
            signal_prefix = f"{label}.identity.signals.{key}"
            if not isinstance(entry, dict) or entry.get("status") not in ("ok", "unavailable"):
                raise UsageQueryError(f"{signal_prefix}.status must be 'ok' or 'unavailable'")
            if entry["status"] == "ok" and (not isinstance(entry.get("fp"), str) or not entry["fp"].strip()):
                raise UsageQueryError(f"{signal_prefix}.fp must be a non-empty string when status is 'ok'")


def load_snapshots(ledger_path: Path) -> list[dict[str, Any]]:
    if not ledger_path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with ledger_path.open("r", encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise UsageQueryError(
                    f"Corrupted JSONL in {ledger_path} line {lineno}: {exc}"
                ) from exc
            validate_snapshot(obj, f"Snapshot in {ledger_path} line {lineno}")
            rows.append(obj)
    return rows


def append_snapshot(ledger_path: Path, snapshot: dict[str, Any]) -> None:
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = ledger_path.parent / ".usage-snapshots.lock"
    with lock_path.open("a+", encoding="utf-8") as lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        try:
            # Validate existing ledger before appending so corruption never hides.
            load_snapshots(ledger_path)
            fd = os.open(str(ledger_path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as out_fh:
                try:
                    os.fchmod(out_fh.fileno(), 0o600)
                except OSError as exc:
                    raise UsageQueryError(f"Cannot secure snapshot ledger permissions: {exc}") from exc
                out_fh.write(json.dumps(snapshot, ensure_ascii=False, sort_keys=True) + "\n")
                out_fh.flush()
                os.fsync(out_fh.fileno())
        finally:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)


def diff_snapshots(previous: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    prev_map = {b["id"]: b for b in previous.get("buckets", []) if isinstance(b, dict) and "id" in b}
    curr_map = {b["id"]: b for b in current.get("buckets", []) if isinstance(b, dict) and "id" in b}
    prev_obs = parse_utc(previous["observed_at_utc"], "previous.observed_at_utc")
    curr_obs = parse_utc(current["observed_at_utc"], "current.observed_at_utc")
    prev_acct = previous.get("account_id")
    curr_acct = current.get("account_id")
    label_binding = "unverified"
    if all(isinstance(acct, str) and acct.strip() for acct in (prev_acct, curr_acct)):
        label_binding = "verified" if prev_acct == curr_acct else "mismatch"
    identity_binding = identity_binding_between(previous, current)
    if label_binding == "mismatch" or identity_binding == "mismatch":
        account_binding = "mismatch"
    elif identity_binding == "verified":
        account_binding = "verified"
    else:
        account_binding = "unverified"
    blocked_kind = None
    if curr_obs <= prev_obs:
        blocked_kind = "non_monotonic_observation"
    elif account_binding == "mismatch":
        blocked_kind = "account_mismatch"

    transitions: list[dict[str, Any]] = []
    for bid, curr in curr_map.items():
        prev = prev_map.get(bid)
        if prev is None:
            transitions.append({
                "id": bid,
                "pool": curr["pool"],
                "window": curr["window"],
                "kind": blocked_kind or "new_bucket",
                "candidate_reset_jump": False,
                "cause": "unattributed",
            })
            continue

        rem_delta = round(curr["remaining_fraction"] - prev["remaining_fraction"], 6)
        prev_reset = parse_utc(prev["reset_time_utc"], "prev.reset_time_utc") if prev.get("reset_time_utc") else None
        curr_reset = parse_utc(curr["reset_time_utc"], "curr.reset_time_utc") if curr.get("reset_time_utc") else None

        shift_seconds: int | None = None
        if prev_reset is not None and curr_reset is not None:
            shift_seconds = int((curr_reset - prev_reset).total_seconds())

        # Determine whether the prior window naturally expired between observations.
        natural_window_passed = (
            prev_reset is not None and curr_obs >= prev_reset - NATURAL_ROLLOVER_TOLERANCE
        )
        prev_disabled = prev["status"] == "DISABLED"
        curr_disabled = curr["status"] == "DISABLED"
        prev_sliding = _is_untouched_sliding_bucket(prev, prev_obs)
        curr_sliding = _is_untouched_sliding_bucket(curr, curr_obs)
        curr_duration = WINDOW_DURATIONS.get(str(curr.get("window") or ""))
        curr_implied_start = (
            curr_reset - curr_duration
            if (curr_reset is not None and curr_duration is not None)
            else None
        )
        sliding_window_settled = (
            prev_sliding
            and not curr_disabled
            and curr["status"] != "UNOPENED"
            and rem_delta <= 0.001
            and curr_implied_start is not None
            and prev_obs - SLIDING_UNTOUCHED_TOLERANCE
            <= curr_implied_start
            <= curr_obs + SLIDING_UNTOUCHED_TOLERANCE
        )
        reset_to_unopened = prev["status"] not in ("UNOPENED", "DISABLED") and curr["status"] == "UNOPENED"
        reset_shifted_forward = shift_seconds is not None and shift_seconds > 600
        large_forward_shift = shift_seconds is not None and shift_seconds > 1800
        upward_jump = rem_delta >= CANDIDATE_JUMP_DELTA

        if prev_disabled and curr_disabled:
            kind = "unchanged"
            candidate_reset_jump = False
        elif curr_disabled:
            kind = "disabled_by_parent_limit"
            candidate_reset_jump = False
        elif prev_disabled:
            kind = "reenabled_from_disabled"
            candidate_reset_jump = False
        elif prev_sliding and (curr_sliding or curr["status"] == "UNOPENED"):
            kind = "untouched_sliding_window"
            candidate_reset_jump = False
        elif sliding_window_settled:
            kind = "normal_consumption" if rem_delta < -0.001 else "unchanged"
            candidate_reset_jump = False
        elif (
            reset_to_unopened
            or (upward_jump and (reset_shifted_forward or not natural_window_passed))
            or (large_forward_shift and not natural_window_passed)
        ):
            if natural_window_passed:
                kind = "natural_rollover_candidate"
                candidate_reset_jump = False
            else:
                kind = "premature_jump_candidate"
                candidate_reset_jump = True
        elif rem_delta < -0.001:
            kind = "normal_consumption"
            candidate_reset_jump = False
        elif rem_delta > 0.001:
            kind = "small_rebound_or_refund"
            candidate_reset_jump = False
        else:
            kind = "unchanged"
            candidate_reset_jump = False

        if blocked_kind is not None:
            kind = blocked_kind
            candidate_reset_jump = False
        elif candidate_reset_jump and account_binding == "unverified":
            kind = "unverified_account_binding"
            candidate_reset_jump = False

        transitions.append({
            "id": bid,
            "pool": curr["pool"],
            "window": curr["window"],
            "previous_status": prev["status"],
            "current_status": curr["status"],
            "previous_remaining_pct": prev["remaining_pct"],
            "current_remaining_pct": curr["remaining_pct"],
            "remaining_delta_pct": round(rem_delta * 100.0, 2),
            "previous_reset_time_utc": prev.get("reset_time_utc"),
            "current_reset_time_utc": curr.get("reset_time_utc"),
            "reset_shift_seconds": shift_seconds,
            "natural_window_passed": natural_window_passed,
            "kind": kind,
            "candidate_reset_jump": candidate_reset_jump,
            "cause": "unattributed",
        })

    return {
        "previous_observed_at_utc": fmt_utc(prev_obs),
        "current_observed_at_utc": fmt_utc(curr_obs),
        "elapsed_seconds": int((curr_obs - prev_obs).total_seconds()),
        "account_binding": account_binding,
        "identity_binding": identity_binding,
        **({"kind": blocked_kind} if blocked_kind is not None else {}),
        "any_candidate_reset_jump": any(t["candidate_reset_jump"] for t in transitions),
        "transitions": transitions,
        "attribution_note": (
            "Local snapshot diff detects window shape only; run reset_attribution.py with "
            "first-party/community evidence before claiming a global reset. Pairing requires "
            "matching account-bound identity fingerprints: a fingerprint change is an account "
            "switch (break the pair), and label equality never proves binding."
        ),
    }


def render_markdown(snapshot: dict[str, Any], diff_obj: dict[str, Any] | None) -> str:
    lines = [
        f"Antigravity live quota — {snapshot['observed_at_bj']} ({snapshot['observed_at_utc']})",
        "",
        "| Bucket | Pool | Window | Status | Remaining | Reset (Beijing) | Implied Window Start (Beijing) |",
        "|---|---|---|---|---|---|---|",
    ]
    for b in snapshot["buckets"]:
        if b["status"] == "DISABLED":
            rem_s = "N/A (周限停用 / disabled)"
            reset_s = b["reset_time_bj"] or "周限停用 (DISABLED)"
            start_s = "—"
        else:
            rem_s = f"{b['remaining_pct']:.2f}%"
            reset_s = b["reset_time_bj"] or "未开窗 (UNOPENED)"
            start_s = b["implied_window_start_bj"] or "—"
            if b.get("sliding_untouched") and b["implied_window_start_bj"]:
                start_s = f"{start_s} (未消费滑动)"
        lines.append(
            f"| `{b['id']}` | {b['pool']} | {b['window']} | {b['status']} | "
            f"{rem_s} | {reset_s} | {start_s} |"
        )
    if diff_obj is not None:
        lines.append("")
        if diff_obj["previous_observed_at_utc"] is None:
            lines.append(f"Diff: {diff_obj['attribution_note']}")
            return "\n".join(lines)
        lines.append(
            f"Diff vs `{diff_obj['previous_observed_at_utc']}` "
            f"(elapsed {diff_obj['elapsed_seconds']}s, "
            f"account_binding={diff_obj.get('account_binding', 'unverified')}, "
            f"identity_binding={diff_obj.get('identity_binding', 'unverified')}, "
            f"any_candidate_reset_jump={diff_obj['any_candidate_reset_jump']}):"
        )
        for t in diff_obj["transitions"]:
            if "previous_status" not in t:
                lines.append(f"- `{t['id']}`: {t['kind'].replace('_', ' ')}")
            elif t["previous_status"] == "DISABLED" or t["current_status"] == "DISABLED":
                prev_disp = "DISABLED" if t["previous_status"] == "DISABLED" else f"{t['previous_remaining_pct']:.2f}%"
                curr_disp = "DISABLED" if t["current_status"] == "DISABLED" else f"{t['current_remaining_pct']:.2f}%"
                shift_disp = f"{t['reset_shift_seconds']}s" if t.get("reset_shift_seconds") is not None else "N/A"
                lines.append(
                    f"- `{t['id']}` ({t['kind']}): {prev_disp} → {curr_disp}, "
                    f"reset_shift={shift_disp}, natural_passed={t['natural_window_passed']}"
                )
            else:
                shift_disp = f"{t['reset_shift_seconds']}s" if t.get("reset_shift_seconds") is not None else "N/A"
                lines.append(
                    f"- `{t['id']}` ({t['kind']}): {t['previous_remaining_pct']:.2f}% → "
                    f"{t['current_remaining_pct']:.2f}% ({t['remaining_delta_pct']:+.2f}pp), "
                    f"reset_shift={shift_disp}, natural_passed={t['natural_window_passed']}"
                )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Read and optionally record/diff Google Antigravity quota via agy CLI."
    )
    p.add_argument("--agy-bin", default="agy", help="Path or command name for agy CLI (default: agy)")
    p.add_argument("--timeout", type=float, default=20.0, help="Subprocess timeout in seconds (default: 20)")
    p.add_argument("--input-json", type=Path, help="Read a saved `agy -p /usage --output-format json` file instead of calling agy")
    p.add_argument("--observed-at", help="Override observation UTC ISO timestamp (for offline replay)")
    p.add_argument("--state-dir", type=Path, help="Override local snapshot state directory")
    p.add_argument("--record", action="store_true", help="Append a snapshot to the local ledger (non-managed runs only)")
    p.add_argument("--diff", action="store_true", help="Compare against the latest local snapshot (non-managed runs only)")
    p.add_argument("--no-ledger", action="store_true", help="Skip the local ledger and reject --diff or --record")
    p.add_argument("--account-id", help="Local opaque label for the observed account, e.g. primary")
    p.add_argument("--markdown", action="store_true", help="Render human-readable Markdown instead of JSON")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.no_ledger and (args.diff or args.record):
        print(json.dumps({"ok": False, "error": "--no-ledger cannot be combined with --diff or --record"}), file=sys.stderr)
        return 2
    account_id = args.account_id.strip() if args.account_id is not None else None
    if account_id == "":
        print(json.dumps({"ok": False, "error": "--account-id must be a non-empty opaque label"}), file=sys.stderr)
        return 2
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        print(json.dumps({"ok": False, "error": "timeout must be a finite positive number"}), file=sys.stderr)
        return 2

    try:
        observed_at = parse_utc(args.observed_at, "--observed-at") if args.observed_at else datetime.now(timezone.utc)
        if args.input_json is not None:
            raw_payload = json.loads(args.input_json.read_text(encoding="utf-8"))
        else:
            raw_payload = fetch_live_agy_usage(args.agy_bin, args.timeout)
        snapshot = normalize_usage_payload(raw_payload, observed_at, account_id)

        diff_obj: dict[str, Any] | None = None
        recorded_path: str | None = None
        if args.diff or args.record:
            state_dir = args.state_dir.expanduser() if args.state_dir else default_state_dir()
            ledger_path = state_dir / "usage-snapshots.jsonl"
            snapshot["identity"] = collect_identity_signals(args.timeout, agy_bin=args.agy_bin)
        if args.diff:
            existing = load_snapshots(ledger_path)
            if existing:
                diff_obj = diff_snapshots(existing[-1], snapshot)
            else:
                diff_obj = {
                    "previous_observed_at_utc": None,
                    "current_observed_at_utc": snapshot["observed_at_utc"],
                    "elapsed_seconds": None,
                    "any_candidate_reset_jump": False,
                    "transitions": [],
                    "attribution_note": "No previous snapshot in ledger; baseline established only if --record is passed.",
                }

        if args.record:
            append_snapshot(ledger_path, snapshot)
            recorded_path = str(ledger_path)

        if args.markdown:
            print(render_markdown(snapshot, diff_obj))
        else:
            out: dict[str, Any] = {"ok": True, "snapshot": snapshot}
            if diff_obj is not None:
                out["diff"] = diff_obj
            if recorded_path is not None:
                out["recorded_to"] = recorded_path
            print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    except (UsageQueryError, OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
