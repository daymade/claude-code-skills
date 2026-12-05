#!/usr/bin/env python3
"""Persistent worker state, path scopes, and metric primitives."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import math
import os
from pathlib import Path
import posixpath
import re
import sys
import tempfile
from typing import Any, Iterator, Optional
import uuid


TERMINAL_STATUSES = (
    "completed",
    "failed",
    "cancelled",
    "timeout",
)


ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")


MODEL_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}$")


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso_ts(ts_str: Optional[str]) -> Optional[float]:
    if not ts_str or not isinstance(ts_str, str):
        return None
    raw = ts_str.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(raw).timestamp()
    except ValueError:
        return None


def _safe_nonneg_int(val: Any) -> int:
    if isinstance(val, bool) or val is None:
        return 0
    if isinstance(val, int):
        return max(0, val)
    if isinstance(val, float):
        return max(0, int(val)) if math.isfinite(val) else 0
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return 0
        try:
            return max(0, int(s))
        except ValueError:
            try:
                f = float(s)
                return max(0, int(f)) if math.isfinite(f) else 0
            except ValueError:
                return 0
    return 0


def _safe_nonneg_float(val: Any) -> Optional[float]:
    if isinstance(val, bool) or val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f) or f < 0:
        return None
    return f


def _compute_usage_metrics(usage: Optional[dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(usage, dict):
        return {
            "input_tokens": 0,
            "cached_input_tokens": 0,
            "uncached_input_tokens": 0,
            "output_tokens": 0,
            "cache_hit_pct": None,
        }
    inp = _safe_nonneg_int(usage.get("input_tokens"))
    cached = _safe_nonneg_int(usage.get("cached_input_tokens"))
    out = _safe_nonneg_int(usage.get("output_tokens"))
    uncached = max(0, inp - cached)
    pct = round(min(100.0, (cached / inp) * 100.0), 1) if inp > 0 else None
    return {
        "input_tokens": inp,
        "cached_input_tokens": cached,
        "uncached_input_tokens": uncached,
        "output_tokens": out,
        "cache_hit_pct": pct,
    }


def default_state_dir() -> Path:
    override = os.environ.get("SOL_ORCH_STATE_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return Path.home() / ".local" / "share" / "sol-orchestrator" / "codex-cli"


def validate_identifier(value: str, label: str) -> str:
    val = (value or "").strip()
    if not val or not ID_RE.match(val):
        raise ValueError(
            f"Invalid {label} {value!r}: must match {ID_RE.pattern} (no slashes or spaces)."
        )
    return val


def validate_model_name(value: str) -> str:
    val = (value or "").strip()
    if not val or not MODEL_RE.match(val):
        raise ValueError(f"Invalid model name {value!r}: must not start with '-' or contain whitespace.")
    return val


def generate_run_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"run-{stamp}-{uuid.uuid4().hex[:6]}"


def _ensure_private_dir(path: Path) -> None:
    missing: list[Path] = []
    cur = path
    while not cur.exists() and cur != cur.parent:
        missing.append(cur)
        cur = cur.parent
    path.mkdir(parents=True, exist_ok=True)
    for d in reversed(missing):
        try:
            os.chmod(str(d), 0o700)
        except OSError:
            pass
    try:
        os.chmod(str(path), 0o700)
    except OSError:
        pass


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    _ensure_private_dir(path.parent)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp_name, str(path))
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _atomic_write_text(path: Path, text: str) -> None:
    _ensure_private_dir(path.parent)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", suffix=".txt", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp_name, str(path))
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _read_json(path: Path) -> Optional[dict[str, Any]]:
    if not path.is_file():
        return None
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError, ValueError):
        return None


@contextmanager
def _run_lock(run_dir: Path, *, create: bool = True) -> Iterator[None]:
    lock_path = run_dir / ".lock"
    while True:
        if create:
            _ensure_private_dir(run_dir)
        try:
            fh = lock_path.open("a+", encoding="utf-8")
        except FileNotFoundError:
            if create:
                continue
            raise
        with fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                # A waiter may have opened the old inode before prune removed the run.
                try:
                    current = lock_path.stat()
                except FileNotFoundError:
                    continue
                if not os.path.samestat(os.fstat(fh.fileno()), current):
                    continue
                yield
                return
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


@contextmanager
def _global_lock(state_dir: Path) -> Iterator[None]:
    """Short-lived state-dir lock serializing cross-run collision checks and state reservation."""
    _ensure_private_dir(state_dir)
    lock_path = state_dir / ".global.lock"
    with lock_path.open("a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _run_dir(state_dir: Path, run_id: str) -> Path:
    return state_dir / "runs" / validate_identifier(run_id, "run_id")


def _worker_dir(state_dir: Path, run_id: str, worker_name: str) -> Path:
    return _run_dir(state_dir, run_id) / "workers" / validate_identifier(worker_name, "worker_name")


def _normalize_owned_path(p: str) -> str:
    """Canonicalize a relative owned_path; map '.' to '' (whole workdir) and reject escapes/NUL."""
    if "\x00" in p:
        raise ValueError(f"owned_paths must not contain NUL bytes: {p!r}")
    raw = p.strip()
    if os.name == "nt":
        raw = raw.replace("\\", "/")
    if not raw:
        return ""
    if raw.startswith("/") or (len(raw) >= 2 and raw[1] == ":"):
        raise ValueError(f"owned_paths must be relative to workdir, got absolute path: {p!r}")
    norm = posixpath.normpath(raw)
    if norm == ".":
        return ""
    if norm == ".." or norm.startswith("../"):
        raise ValueError(f"owned_paths must stay inside workdir (no '..' escape): {p!r}")
    return norm


def _normalize_rel_for_match(p: str) -> str:
    raw = p.replace("\\", "/") if os.name == "nt" else p
    if not raw:
        return ""
    norm = posixpath.normpath(raw)
    return "" if norm == "." else norm


def _paths_overlap(a: str, b: str) -> bool:
    na = _normalize_rel_for_match(a)
    nb = _normalize_rel_for_match(b)
    if not na or not nb:
        return True
    if na == nb:
        return True
    return na.startswith(nb + "/") or nb.startswith(na + "/")


def _path_in_owned(rel_path: str, owned_paths: list[str]) -> bool:
    if not owned_paths:
        return True
    norm = _normalize_rel_for_match(rel_path)
    for owned in owned_paths:
        o = _normalize_rel_for_match(owned)
        if not o or norm == o or norm.startswith(o + "/"):
            return True
    return False


def _effective_ownership(owned_paths: list[str]) -> list[str]:
    """Empty owned_paths on a writable worker means whole-workdir ownership ('')."""
    return owned_paths if owned_paths else [""]


def _validate_session_id(sid: str) -> str:
    """Validate a Codex session/thread ID before passing it as a CLI positional argument."""
    val = (sid or "").strip()
    if not val:
        raise ValueError("codex_session_id must be non-empty")
    if val.startswith("-"):
        raise ValueError(f"Invalid codex_session_id (must not start with '-'): {val!r}")
    if any(ch.isspace() or ch == "\x00" for ch in val):
        raise ValueError(f"Invalid codex_session_id (contains whitespace/NUL): {val!r}")
    return val


def _abs_owned_scopes(
    workdir: str,
    owned_paths: list[str],
    add_dirs: Optional[list[str]] = None,
) -> list[str]:
    """Convert workdir-relative owned_paths + writable add_dirs into resolved POSIX absolute prefixes."""
    return [scope for scope, _ in _abs_owned_scopes_with_sources(workdir, owned_paths, add_dirs)]


def _abs_owned_scopes_with_sources(
    workdir: str,
    owned_paths: list[str],
    add_dirs: Optional[list[str]] = None,
) -> list[tuple[str, str]]:
    """Pair each resolved writable scope with its request field."""
    try:
        wd_path = Path(workdir).resolve()
    except (OSError, RuntimeError):
        wd_path = Path(os.path.abspath(workdir))
    wd_abs = wd_path.as_posix().rstrip("/")
    scopes: list[tuple[str, str]] = []
    for p in _effective_ownership(owned_paths):
        norm = _normalize_rel_for_match(p)
        if not norm:
            scope = wd_abs
        else:
            cand = wd_path / norm
            # Resolve symlinks on existing paths (or existing parent dirs) so symlinked aliases collide properly
            try:
                resolved = cand.resolve() if cand.exists() or cand.is_symlink() else (cand.parent.resolve() / cand.name)
                scope = resolved.as_posix().rstrip("/")
            except (OSError, RuntimeError):
                scope = f"{wd_abs}/{norm}"
        scopes.append((scope, "owned_paths"))
    for ad in add_dirs or []:
        if ad and str(ad).strip():
            try:
                scope = Path(ad).expanduser().resolve().as_posix().rstrip("/")
            except (OSError, RuntimeError):
                scope = str(ad).rstrip("/")
            scopes.append((scope, "add_dirs"))
    return scopes


def _norm_scope_cmp(scope: str) -> str:
    # Normalize case on macOS (case-insensitive APFS default) and Windows so Src/a.py collides with src/a.py
    normed = os.path.normcase(scope)
    if sys.platform == "darwin":
        return normed.lower()
    return normed


def _abs_scopes_overlap(a: str, b: str) -> bool:
    ac = _norm_scope_cmp(a)
    bc = _norm_scope_cmp(b)
    if ac == bc:
        return True
    return ac.startswith(bc + "/") or bc.startswith(ac + "/")


def _union_duration(intervals: list[tuple[float, float]]) -> float:
    duration = 0.0
    covered_until = float("-inf")
    for start, end in sorted(intervals):
        duration += max(0.0, end - max(start, covered_until))
        covered_until = max(end, covered_until)
    return duration


def _compact_number(value: Optional[float]) -> Optional[float]:
    return int(value) if value is not None and value == int(value) else value


def _sanitize_md_inline(val: Any) -> str:
    s = str(val if val is not None else "").replace("\r", " ").replace("\n", " ")
    return s.replace("|", "\\|").replace("`", "'").strip()
