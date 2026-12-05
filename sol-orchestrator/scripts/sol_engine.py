#!/usr/bin/env python3
"""Orchestrate local Codex CLI workers with atomic state and process-group lifecycle."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import json
import os
from pathlib import Path
import select
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
from typing import Any, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import quota_policy
import sol_diff
from sol_process import process_identity

from sol_store import (
    ID_RE,
    TERMINAL_STATUSES,
    _abs_owned_scopes_with_sources,
    _abs_scopes_overlap,
    _atomic_write_json,
    _atomic_write_text,
    _compact_number,
    _compute_usage_metrics,
    _global_lock,
    _normalize_owned_path,
    _parse_iso_ts,
    _read_json,
    _run_dir,
    _run_lock,
    _safe_nonneg_float,
    _safe_nonneg_int,
    _union_duration,
    _validate_session_id,
    _worker_dir,
    default_state_dir,
    generate_run_id,
    utc_now,
    validate_identifier,
    validate_model_name,
)
from sol_jsonl import (
    _TURN_COMPLETION_RESET_EVENTS,
    _discover_disable_mcp_config_overrides,
    _format_timeout_detail,
    build_executor_prompt,
    classify_failure,
    extract_session_id_from_event,
    summarize_jsonl_activity,
)
from sol_diff import (
    _git_probe,
    _local_review_commits,
    _read_index_shas,
    _stat_fingerprint,
)

DEFAULT_SANDBOX = "workspace-write"
DEFAULT_TIMEOUT_SECONDS = 900
MAX_TIMEOUT_SECONDS = 3600
POST_TURN_HOOK_GRACE_SECONDS: float = 45.0
VALID_SANDBOXES = ("read-only", "workspace-write", "danger-full-access")
VALID_VERIFICATION_MODES = ("git", "external_probe")
VALID_EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra")
CODEX_APP_BUNDLE = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"
_DETACHED_PROCS: list[subprocess.Popen[Any]] = []
_DETACHED_LOCK = threading.Lock()

def _spawn_model(model: Optional[str]) -> Optional[str]:
    # Leave model resolution to Codex when no override was requested. Its
    # effective configuration can depend on the profile and the workdir.
    selected = model if model is not None else os.environ.get("SOL_DEFAULT_MODEL", "").strip()
    return validate_model_name(selected) if model is not None or selected else None


def resolve_codex_binary() -> str:
    """Resolve Codex CLI executable: CODEX_BIN > PATH > ~/.local/bin/codex > app bundle."""
    override = os.environ.get("CODEX_BIN", "").strip()
    if override:
        p = Path(override).expanduser()
        if p.is_file() and os.access(str(p), os.X_OK):
            return str(p.absolute())
        raise RuntimeError(f"CODEX_BIN is set but not executable: {override}")

    found = shutil.which("codex")
    if found and os.access(found, os.X_OK):
        return found

    local_bin = Path.home() / ".local" / "bin" / "codex"
    if local_bin.is_file() and os.access(str(local_bin), os.X_OK):
        return str(local_bin)

    if os.path.isfile(CODEX_APP_BUNDLE) and os.access(CODEX_APP_BUNDLE, os.X_OK):
        return CODEX_APP_BUNDLE

    raise RuntimeError(
        "Codex CLI executable not found (checked CODEX_BIN, PATH, ~/.local/bin/codex, ChatGPT.app bundle)."
    )


def _sanitized_child_env(extra_env: Optional[dict[str, str]] = None) -> dict[str, str]:
    """Build child environment for Codex CLI: preserve ChatGPT OAuth, never leak OpenAI/Codex API keys."""
    env = dict(os.environ)
    if extra_env:
        env.update(extra_env)
    env.pop("OPENAI_API_KEY", None)
    env.pop("CODEX_API_KEY", None)
    path_parts = env.get("PATH", "").split(":") if env.get("PATH") else []
    for extra in (str(Path.home() / ".local" / "bin"), "/opt/homebrew/bin", "/usr/local/bin"):
        if extra not in path_parts and os.path.isdir(extra):
            path_parts.insert(0, extra)
    env["PATH"] = ":".join(p for p in path_parts if p)
    return env


def _reap_detached_procs() -> None:
    """Reap finished detached runner handles to prevent zombies in long-lived MCP processes."""
    with _DETACHED_LOCK:
        alive: list[subprocess.Popen[Any]] = []
        for p in _DETACHED_PROCS:
            if p.poll() is None:
                alive.append(p)
        _DETACHED_PROCS[:] = alive


def _pid_alive(pid: Optional[int]) -> bool:
    if not pid or pid <= 0:
        return False
    # Reap any zombie runner children owned by this process before probing os.kill(pid, 0)
    _reap_detached_procs()
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _local_processes(state: dict[str, Any]) -> list[tuple[int, Optional[str]]]:
    processes = []
    for role in ("codex", "runner"):
        pid = state.get(f"{role}_pid")
        if type(pid) is int and pid > 0:
            identity = state.get(f"{role}_identity")
            processes.append((pid, identity if isinstance(identity, str) and identity else None))
    return processes


def _capture_process_identity(pid: int) -> Optional[str]:
    try:
        return process_identity(pid)
    except ProcessLookupError:
        return None


def _process_identity_match(pid: int, identity: Optional[str]) -> Optional[bool]:
    """True for a verified live match, False for exit/reuse, None for a live unverified PID."""
    if identity is not None:
        _reap_detached_procs()
        try:
            current = process_identity(pid)
        except ProcessLookupError:
            return False
        if current is not None:
            return current == identity
    return None if _pid_alive(pid) else False


def _worker_alive(state: dict[str, Any]) -> bool:
    return any(_process_identity_match(*process) is not False for process in _local_processes(state))


def _clear_worker_processes(state: dict[str, Any]) -> None:
    state.update(runner_pid=None, runner_identity=None, codex_pid=None, codex_identity=None)


def _cancellation_requested(state: dict[str, Any], turn: dict[str, Any]) -> bool:
    return bool(
        state.get("cancel_requested") or turn.get("cancel_requested")
        or state.get("status") == "cancelled" or turn.get("status") == "cancelled"
    )


def _record_local_cancel_request(state: dict[str, Any], turn: dict[str, Any], now: str) -> None:
    for record in (state, turn):
        record["cancel_requested"] = True
        record.setdefault("cancel_requested_at", now)
        record["post_turn_hook_timeout"] = False


def _set_worker_turn_error(
    state: dict[str, Any], turn: Optional[dict[str, Any]], error_class: Optional[str], error: Optional[str],
) -> None:
    state.update(error_class=error_class, error=error)
    if turn is not None:
        turn.update(error_class=error_class, error=error)


def _backfill_turn_error(state: dict[str, Any], turn: Optional[dict[str, Any]]) -> None:
    """Preserve worker-only diagnostics from ledgers written before per-turn errors."""
    error_class, error = state.get("error_class"), state.get("error")
    if turn is None or turn.get("status") == "completed" or (error_class is None and error is None):
        return
    if turn.get("error_class") is None and turn.get("error") is None:
        turn.update(error_class=error_class, error=error)
    else:
        turn.setdefault("error_class", error_class)
        turn.setdefault("error", error)


def _mark_local_cancelled(state: dict[str, Any], now: str) -> None:
    _clear_worker_processes(state)
    state.update(
        status="cancelled",
        post_turn_hook_timeout=False, updated_at=now,
    )
    turns = state.get("turns") or []
    _set_worker_turn_error(state, turns[-1] if turns else None, "cancelled", "Cancelled by orchestrator.")
    if turns:
        turns[-1].update(status="cancelled", finished_at=turns[-1].get("finished_at") or now,
                         post_turn_hook_timeout=False)


def _mark_dead_runner_failed(state: dict[str, Any]) -> None:
    """Mark a crashed local runner consistently across both worker state and latest turn."""
    now = utc_now()
    state["status"] = "failed"
    _clear_worker_processes(state)
    turns = state.get("turns") or []
    t = turns[-1] if turns else None
    _set_worker_turn_error(
        state, t, "runner_exited_unexpectedly", "Background runner process exited without writing terminal state.",
    )
    if t is not None:
        t["status"] = "failed"
        if not t.get("finished_at"):
            t["finished_at"] = now
    state["updated_at"] = now


def _settle_dead_local_worker(state: dict[str, Any]) -> None:
    turns = state.get("turns") or []
    if _cancellation_requested(state, turns[-1] if turns else {}):
        _mark_local_cancelled(state, utc_now())
    else:
        _mark_dead_runner_failed(state)


def _same_run_directory(left: Path, right: Path) -> bool:
    try:
        return left.samefile(right)
    except OSError:
        return left.resolve() == right.resolve()


def _check_writer_collisions_locked(
    state_dir: Path,
    candidate_run_id: str,
    candidate_worker: str,
    workdir: str,
    owned_paths: list[str],
    sandbox: str,
    allow_overlap: bool,
    add_dirs: Optional[list[str]] = None,
    held_run_id: Optional[str] = None,
) -> None:
    """Enforce disjoint write ownership across ALL runs in state_dir (must be called under _global_lock)."""
    if sandbox == "read-only" or allow_overlap:
        return
    runs_root = state_dir / "runs"
    if not runs_root.is_dir():
        return
    cand_scopes = _abs_owned_scopes_with_sources(workdir, owned_paths, add_dirs=add_dirs)
    candidate_dir = runs_root / candidate_run_id
    held_dir = runs_root / held_run_id if held_run_id is not None else None
    for run_entry in runs_root.iterdir():
        if not run_entry.is_dir():
            continue
        workers_root = run_entry / "workers"
        if not workers_root.is_dir():
            continue
        for existing_dir in workers_root.iterdir():
            if existing_dir.name == candidate_worker and _same_run_directory(run_entry, candidate_dir):
                continue
            st_file = existing_dir / "state.json"
            if not st_file.is_file():
                continue
            existing = _read_json(st_file)
            if not existing or existing.get("status") not in ("running", "cancelled"):
                continue
            if existing.get("sandbox") == "read-only":
                continue
            exist_wd = existing.get("workdir")
            if not exist_wd:
                continue
            # Reconcile stale crashed runners SAFELY under that run's lock + re-read so we never overwrite a fresh completion
            if not _worker_alive(existing):
                if existing["status"] == "cancelled":
                    continue
                already_locked = held_dir is not None and _same_run_directory(run_entry, held_dir)
                with (nullcontext() if already_locked else _run_lock(run_entry)):
                    fresh_ex = _read_json(st_file)
                    if (
                        fresh_ex
                        and fresh_ex.get("status") == "running"
                        and not _worker_alive(fresh_ex)
                    ):
                        _settle_dead_local_worker(fresh_ex)
                        _atomic_write_json(st_file, fresh_ex)
                        continue
                    if not fresh_ex or (
                        fresh_ex.get("status") != "running" and not (
                            fresh_ex.get("status") == "cancelled"
                            and _worker_alive(fresh_ex)
                        )
                    ):
                        continue
                    existing = fresh_ex
            exist_add = existing.get("add_dirs") if existing.get("sandbox") != "read-only" else None
            exist_scopes = _abs_owned_scopes_with_sources(exist_wd, existing.get("owned_paths") or [], add_dirs=exist_add)
            for e_scope, e_source in exist_scopes:
                for n_scope, n_source in cand_scopes:
                    if _abs_scopes_overlap(e_scope, n_scope):
                        guidance = "Partition owned_paths cleanly or pass allow_overlap=true."
                        if "add_dirs" in (n_source, e_source):
                            guidance = (
                                "add_dirs grants extra writable roots and participates in writer collision checks. "
                                "Omit shared read-only reference directories from add_dirs. "
                                "Read-only access does not require add_dirs. "
                                "Pass allow_overlap=true only when intentionally sharing a writable root."
                            )
                        raise ValueError(
                            f"Owned path collision: worker {candidate_run_id}/{candidate_worker!r} "
                            f"({n_source}: {n_scope}) overlaps running worker "
                            f"{run_entry.name}/{existing['worker_name']!r} ({e_source}: {e_scope}). {guidance}"
                        )


def _reconcile_worker(
    state_dir: Path,
    run_id: str,
    worker_name: str,
) -> dict[str, Any]:
    wdir = _worker_dir(state_dir, run_id, worker_name)
    state_path = wdir / "state.json"
    state = _read_json(state_path)
    if state is None:
        raise FileNotFoundError(f"Worker not found: run_id={run_id}, worker_name={worker_name}")

    if state.get("backend", "codex-cli") != "codex-cli":
        raise ValueError("Worker state was created by a different backend. Use a separate state directory.")

    if state.get("status") == "running":
        if not _worker_alive(state):
            with _run_lock(_run_dir(state_dir, run_id), create=False):
                fresh = _read_json(state_path)
                if fresh and fresh.get("status") == "running":
                    if not _worker_alive(fresh):
                        _settle_dead_local_worker(fresh)
                        _atomic_write_json(state_path, fresh)
                        return fresh
                return fresh or state
    return state


def health_check(state_dir: Optional[Path] = None) -> dict[str, Any]:
    """Read-only environment readiness check (zero model turns)."""
    sdir = state_dir or default_state_dir()
    out: dict[str, Any] = {
        "backend": "codex-cli",
        "default_model": None,
        "state_dir": str(sdir),
        "codex_path": None,
        "codex_version": None,
        "login_present": None,
        "auth_mode": "unknown",
        "live_quota_checked": False,
        "errors": [],
    }
    try:
        out["default_model"] = _spawn_model(None)
        codex_path = resolve_codex_binary()
        out["codex_path"] = codex_path
    except Exception as exc:
        out["errors"].append(str(exc))
        return out

    env = _sanitized_child_env()
    try:
        ver = subprocess.run([codex_path, "--version"], capture_output=True, text=True, timeout=10, env=env)
        if ver.returncode == 0:
            out["codex_version"] = (ver.stdout or ver.stderr).strip()
        else:
            out["errors"].append(f"version_check_rc={ver.returncode}: {(ver.stderr or ver.stdout).strip()[:200]}")
    except Exception as exc:
        out["errors"].append(f"version_check_failed: {exc}")

    try:
        st = subprocess.run([codex_path, "login", "status"], capture_output=True, text=True, timeout=15, env=env)
        lines = (st.stdout + "\n" + st.stderr).splitlines()
        if st.returncode == 0 and any("Logged in using ChatGPT" in ln for ln in lines):
            out["login_present"] = True
            out["auth_mode"] = "chatgpt"
        elif st.returncode == 0 and any("Logged in using " in ln for ln in lines):
            out["login_present"] = True
            out["auth_mode"] = "other"
        elif st.returncode != 0 and any("Not logged in" in ln for ln in lines):
            out["login_present"] = False
        elif st.returncode != 0:
            out["errors"].append(f"login_status_rc={st.returncode}: {(st.stderr or st.stdout).strip()[:200]}")
    except Exception as exc:
        out["errors"].append(f"login_status_failed: {exc}")

    return out


def _run_workspaces(run_dir: Path, meta: dict[str, Any]) -> list[str]:
    paths: dict[str, None] = {}
    names = meta.get("workers")
    for name in names if isinstance(names, list) else ():
        if not isinstance(name, str) or not ID_RE.fullmatch(name):
            continue
        state = _read_json(run_dir / "workers" / name / "state.json") or {}
        workdir = state.get("workdir")
        if isinstance(workdir, str) and workdir:
            paths[workdir] = None
    if paths:
        return list(paths)
    workspaces = meta.get("workspaces")
    if isinstance(workspaces, list) and all(isinstance(path, str) for path in workspaces) and workspaces:
        return workspaces
    workspace = meta.get("workspace")
    return [workspace] if isinstance(workspace, str) and workspace else []


def _sanitize_run_metadata(meta: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Keep display metadata safe to publish without mutating the ledger."""
    clean = dict(meta)
    malformed = False
    for key in ("created_at", "updated_at", "goal", "run_goal", "workspace"):
        if key in clean and not isinstance(clean[key], str):
            del clean[key]
            malformed = True
    if "workspaces" in clean:
        paths = clean["workspaces"]
        if not isinstance(paths, list):
            del clean["workspaces"]
            malformed = True
        else:
            clean["workspaces"] = [path for path in paths if isinstance(path, str)]
            malformed |= len(clean["workspaces"]) != len(paths)
    return clean, malformed


def _run_context(run_dir: Path, meta: dict[str, Any]) -> dict[str, Any]:
    meta, _ = _sanitize_run_metadata(meta)
    workspaces = _run_workspaces(run_dir, meta)
    workspace = meta.get("workspace") or (workspaces[0] if workspaces else None)
    if len(workspaces) > 1:
        workspace = f"multi-repo ({len(workspaces)} workdirs)"
    return {
        "goal": meta.get("goal", ""),
        "run_goal": meta.get("run_goal", meta.get("goal", "")),
        "workspace": workspace,
        "workspaces": workspaces,
    }


def _record_run_worker(
    run_dir: Path, run_id: str, worker_name: str, workdir: str, backend: str,
    goal: Optional[str], run_goal: Optional[str],
) -> None:
    """Update run metadata while the caller holds the run lock."""
    path = run_dir / "run.json"
    meta = _read_json(path) or {
        "run_id": run_id,
        "workspace": workdir,
        "backend": backend,
        "created_at": utc_now(),
        "workers": [],
    }
    meta["goal"] = meta.get("goal") or goal or ""
    meta["run_goal"] = run_goal or meta.get("run_goal") or meta["goal"]
    if worker_name not in meta["workers"]:
        meta["workers"].append(worker_name)
    meta["workspaces"] = _run_workspaces(run_dir, meta)
    meta["updated_at"] = utc_now()
    _atomic_write_json(path, meta)


def spawn_worker(
    prompt: str,
    workdir: str,
    worker_name: str,
    run_id: Optional[str] = None,
    goal: Optional[str] = None,
    role: Optional[str] = None,
    owned_paths: Optional[list[str]] = None,
    allow_overlap: bool = False,
    model: Optional[str] = None,
    reasoning_effort: Optional[str] = None,
    sandbox: str = DEFAULT_SANDBOX,
    add_dirs: Optional[list[str]] = None,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    backend: Optional[str] = None,
    wrap_contract: bool = True,
    state_dir: Optional[Path] = None,
    run_goal: Optional[str] = None,
    verification_mode: str = "git",
    quota_role: Optional[str] = None,
    quota_policy_path: Optional[Path] = None,
    disable_mcp: Optional[bool] = None,
) -> dict[str, Any]:
    """Spawn a Codex CLI worker asynchronously."""
    if backend is not None and backend not in (*quota_policy.SOL_BACKENDS, "auto"):
        raise ValueError(f"Unsupported backend {backend!r}: expected codex-cli or auto.")
    policy = quota_policy.load(quota_policy_path)
    dispatch_role = quota_policy.worker_role(quota_role, role)
    route = quota_policy.resolve(policy, dispatch_role, backend)
    backend = route["selected"]
    if route["dispatch"] != "sol_spawn":
        raise ValueError(
            f"quota_policy_blocked: {policy.profile} cannot dispatch {dispatch_role} via Sol "
            f"(selected={backend!r}, eligible={route['eligible']}). See quota-policy resolve."
        )
    receipt = {"quota_policy": route} if policy.configured else {}
    if not prompt or not prompt.strip():
        raise ValueError("prompt must be non-empty")
    if sandbox not in VALID_SANDBOXES:
        raise ValueError(f"sandbox must be one of {VALID_SANDBOXES}, got {sandbox!r}")
    if disable_mcp is not None and not isinstance(disable_mcp, bool):
        raise ValueError("disable_mcp must be a boolean")
    if verification_mode not in VALID_VERIFICATION_MODES:
        raise ValueError(f"verification_mode must be one of {VALID_VERIFICATION_MODES}, got {verification_mode!r}")
    if reasoning_effort is not None and reasoning_effort not in VALID_EFFORTS:
        raise ValueError(f"reasoning_effort must be one of {VALID_EFFORTS}, got {reasoning_effort!r}")
    timeout_seconds = max(1, min(int(timeout_seconds), MAX_TIMEOUT_SECONDS))

    if not workdir or not str(workdir).strip():
        raise ValueError("workdir is required and must be a non-empty directory path for backend='codex-cli'")

    validated_model = _spawn_model(model)
    if disable_mcp is None:
        disable_mcp = sandbox in ("read-only", "workspace-write")
    codex_path = resolve_codex_binary()
    sdir = state_dir or default_state_dir()
    rid = validate_identifier(run_id, "run_id") if run_id else generate_run_id()
    wname = validate_identifier(worker_name, "worker_name")

    wd = Path(workdir).expanduser().resolve()
    if not wd.is_dir():
        raise ValueError(f"workdir does not exist or is not a directory: {workdir}")

    norm_owned = [_normalize_owned_path(p) for p in (owned_paths or []) if p and p.strip()]
    norm_add_dirs: list[str] = []
    for d in add_dirs or []:
        if d and d.strip():
            ad = Path(d).expanduser().resolve()
            if not ad.is_dir():
                raise ValueError(f"add_dirs entry does not exist or is not a directory: {d}")
            norm_add_dirs.append(str(ad))

    rdir = _run_dir(sdir, rid)
    wdir = _worker_dir(sdir, rid, wname)

    with _global_lock(sdir), _run_lock(rdir):
        if (wdir / "state.json").exists():
            raise ValueError(
                f"Worker {wname!r} already exists in run {rid!r}. Use sol_resume to continue it or pick a new worker_name."
            )

        _check_writer_collisions_locked(
            state_dir=sdir,
            candidate_run_id=rid,
            candidate_worker=wname,
            workdir=str(wd),
            owned_paths=norm_owned,
            add_dirs=norm_add_dirs,
            sandbox=sandbox,
            allow_overlap=allow_overlap,
            held_run_id=rid,
        )

        git_info = _git_probe(wd)
        baseline_dirty = (
            _capture_dirty_snapshot(Path(git_info["git_root"]))
            if git_info.get("is_git_repo") and git_info.get("git_root")
            else {}
        )
        wdir.mkdir(parents=True, exist_ok=True)
        full_prompt = (
            build_executor_prompt(prompt, wname, rid, role, str(wd), norm_owned, sandbox, is_resume=False)
            if wrap_contract
            else prompt
        )
        turn_num = 1
        prompt_file = wdir / f"turn-{turn_num}.prompt.txt"
        prompt_file.write_text(full_prompt, encoding="utf-8")

        state: dict[str, Any] = {
            "run_id": rid,
            "worker_name": wname,
            "role": role or wname,
            "quota_role": dispatch_role,
            "backend": backend,
            "status": "running",
            "model": validated_model,
            "reasoning_effort": reasoning_effort,
            "sandbox": sandbox,
            "verification_mode": verification_mode,
            "workdir": str(wd),
            "add_dirs": norm_add_dirs,
            "owned_paths": norm_owned,
            "is_git_repo": git_info["is_git_repo"],
            "git_root": git_info["git_root"],
            "git_base_sha": git_info["git_base_sha"],
            "baseline_dirty_snapshot": baseline_dirty,
            "codex_path": codex_path,
            "disable_mcp": disable_mcp,
            "codex_session_id": None,
            "runner_pid": None,
            "runner_identity": None,
            "codex_pid": None,
            "codex_identity": None,
            "created_at": utc_now(),
            "updated_at": utc_now(),
            "error_class": None,
            "error": None,
            "turns": [
                {
                    "turn": turn_num,
                    "kind": "spawn",
                    "status": "running",
                    "error_class": None,
                    "error": None,
                    "started_at": utc_now(),
                    "finished_at": None,
                    "elapsed_seconds": None,
                    "exit_code": None,
                    "timeout_seconds": timeout_seconds,
                    "prompt_file": str(prompt_file),
                    "events_file": str(wdir / f"turn-{turn_num}.events.jsonl"),
                    "last_message_file": str(wdir / f"turn-{turn_num}.last.txt"),
                    "stderr_file": str(wdir / f"turn-{turn_num}.stderr.log"),
                }
            ],
        }
        _atomic_write_json(wdir / "state.json", state)
        _record_run_worker(rdir, rid, wname, str(wd), backend, goal, run_goal)

        try:
            runner_pid, runner_identity = _launch_runner(sdir, rid, wname, turn_num, timeout_seconds)
        except Exception as exc:
            state["status"] = "failed"
            t = state["turns"][0]
            _set_worker_turn_error(state, t, "launch_failed", f"Failed to launch background runner: {exc}")
            t.update(status="failed", finished_at=utc_now())
            state["updated_at"] = utc_now()
            _atomic_write_json(wdir / "state.json", state)
            raise

        state.update(runner_pid=runner_pid, runner_identity=runner_identity)
        state["updated_at"] = utc_now()
        _atomic_write_json(wdir / "state.json", state)

    return {
        "run_id": rid,
        "worker_name": wname,
        "status": "running",
        "backend": "codex-cli",
        "model": state["model"],
        "sandbox": state["sandbox"],
        "disable_mcp": disable_mcp,
        "verification_mode": verification_mode,
        "workdir": state["workdir"],
        "owned_paths": state["owned_paths"],
        "git_base_sha": state["git_base_sha"],
        "runner_pid": runner_pid,
        "turn": turn_num,
        "state_file": str(wdir / "state.json"),
        **receipt,
    }


def resume_worker(
    run_id: str,
    worker_name: str,
    prompt: str,
    model: Optional[str] = None,
    reasoning_effort: Optional[str] = None,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    allow_overlap: bool = False,
    wrap_contract: bool = True,
    state_dir: Optional[Path] = None,
    quota_policy_path: Optional[Path] = None,
) -> dict[str, Any]:
    """Resume an existing worker's warm Codex session."""
    if not prompt or not prompt.strip():
        raise ValueError("prompt must be non-empty")
    if reasoning_effort is not None and reasoning_effort not in VALID_EFFORTS:
        raise ValueError(f"reasoning_effort must be one of {VALID_EFFORTS}, got {reasoning_effort!r}")
    if model is not None:
        model = validate_model_name(model)
    timeout_seconds = max(1, min(int(timeout_seconds), MAX_TIMEOUT_SECONDS))
    policy = quota_policy.load(quota_policy_path)

    sdir = state_dir or default_state_dir()
    rid = validate_identifier(run_id, "run_id")
    wname = validate_identifier(worker_name, "worker_name")
    rdir = _run_dir(sdir, rid)
    wdir = _worker_dir(sdir, rid, wname)

    _reconcile_worker(sdir, rid, wname)

    # Local Codex resume: acquire global + run lock for cross-run collision check and state update
    with _global_lock(sdir), _run_lock(rdir, create=False):
        state = _read_json(wdir / "state.json")
        if state is None:
            raise FileNotFoundError(f"Worker not found: run_id={rid}, worker_name={wname}")
        if state.get("status") in ("running", "starting") or (
            state.get("status") == "cancelled" and _worker_alive(state)
        ):
            raise RuntimeError(
                f"Worker {wname!r} is still active (status={state.get('status')}, pid={state.get('runner_pid')}). "
                "Wait for it to finish or cancel it before resuming."
            )
        dispatch_role = quota_policy.worker_role(state.get("quota_role"), state.get("role"))
        quota_policy.validate_resume(policy, dispatch_role)
        sid = state.get("codex_session_id")
        if not sid:
            # Recover session_id from latest JSONL events if state.json missed it (matches sol_status)
            turns_prev = state.get("turns") or []
            if turns_prev and turns_prev[-1].get("events_file"):
                ev_summary = summarize_jsonl_activity(Path(turns_prev[-1]["events_file"]))
                sid = ev_summary.get("codex_session_id")
                if sid:
                    state["codex_session_id"] = sid
        if not sid:
            raise RuntimeError(
                f"Worker {wname!r} has no recorded codex_session_id (previous turn may have failed before session start). "
                "Spawn a fresh worker instead."
            )
        sid = _validate_session_id(str(sid))

        # Local Codex resume: enforce cross-run ownership collision guard against concurrent writers too
        _check_writer_collisions_locked(
            state_dir=sdir,
            candidate_run_id=rid,
            candidate_worker=wname,
            workdir=state["workdir"],
            owned_paths=state.get("owned_paths") or [],
            add_dirs=state.get("add_dirs") or [],
            sandbox=state.get("sandbox") or DEFAULT_SANDBOX,
            allow_overlap=allow_overlap,
            held_run_id=rid,
        )

        state["codex_path"] = resolve_codex_binary()
        turns = state["turns"]
        turn_num = len(turns) + 1
        full_prompt = (
            build_executor_prompt(
                prompt,
                wname,
                rid,
                state.get("role"),
                state["workdir"],
                state.get("owned_paths") or [],
                state.get("sandbox") or DEFAULT_SANDBOX,
                is_resume=True,
            )
            if wrap_contract
            else prompt
        )
        prompt_file = wdir / f"turn-{turn_num}.prompt.txt"
        prompt_file.write_text(full_prompt, encoding="utf-8")

        if model:
            state["model"] = model
        if reasoning_effort is not None:
            state["reasoning_effort"] = reasoning_effort
        _backfill_turn_error(state, turns[-1] if turns else None)
        state["status"] = "running"
        state.pop("post_turn_hook_timeout", None)
        state.pop("cancel_requested", None)
        state.pop("cancel_requested_at", None)
        state["git_end_sha"] = None
        state["error_class"] = None
        state["error"] = None
        _clear_worker_processes(state)
        turns.append(
            {
                "turn": turn_num,
                "kind": "resume",
                "status": "running",
                "error_class": None,
                "error": None,
                "started_at": utc_now(),
                "finished_at": None,
                "elapsed_seconds": None,
                "exit_code": None,
                "timeout_seconds": timeout_seconds,
                "prompt_file": str(prompt_file),
                "events_file": str(wdir / f"turn-{turn_num}.events.jsonl"),
                "last_message_file": str(wdir / f"turn-{turn_num}.last.txt"),
                "stderr_file": str(wdir / f"turn-{turn_num}.stderr.log"),
            }
        )
        state["updated_at"] = utc_now()
        _atomic_write_json(wdir / "state.json", state)

        try:
            runner_pid, runner_identity = _launch_runner(sdir, rid, wname, turn_num, timeout_seconds)
        except Exception as exc:
            state["status"] = "failed"
            t = state["turns"][-1]
            _set_worker_turn_error(state, t, "launch_failed", f"Failed to launch background runner: {exc}")
            t.update(status="failed", finished_at=utc_now())
            state["updated_at"] = utc_now()
            _atomic_write_json(wdir / "state.json", state)
            raise

        state.update(runner_pid=runner_pid, runner_identity=runner_identity)
        state["updated_at"] = utc_now()
        _atomic_write_json(wdir / "state.json", state)

    return {
        "run_id": rid,
        "worker_name": wname,
        "backend": "codex-cli",
        "status": "running",
        "codex_session_id": sid,
        "model": state["model"],
        "workdir": state["workdir"],
        "runner_pid": runner_pid,
        "turn": turn_num,
    }


def _launch_runner(
    state_dir: Path, run_id: str, worker_name: str, turn_num: int, timeout_seconds: int,
) -> tuple[int, Optional[str]]:
    _reap_detached_procs()
    engine_path = str(Path(__file__).resolve())
    cmd = [
        sys.executable,
        engine_path,
        "_run-turn",
        "--state-dir",
        str(state_dir),
        "--run-id",
        run_id,
        "--worker",
        worker_name,
        "--turn",
        str(turn_num),
        "--timeout",
        str(timeout_seconds),
    ]
    wdir = _worker_dir(state_dir, run_id, worker_name)
    runner_err = (wdir / f"turn-{turn_num}.runner.log").open("ab")
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=runner_err,
            start_new_session=True,
            close_fds=True,
            env=_sanitized_child_env(),
        )
        # Capture while this child is still owned and before another thread can reap it.
        identity = _capture_process_identity(proc.pid)
        with _DETACHED_LOCK:
            _DETACHED_PROCS.append(proc)
        return proc.pid, identity
    finally:
        runner_err.close()


def _terminate_pgrp(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGTERM)
    except OSError:
        pass


def _kill_pgrp(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        pass


def _run_turn_entry(state_dir: Path, run_id: str, worker_name: str, turn_num: int, timeout_seconds: int) -> int:
    """Detached background process that runs a single Codex exec/resume turn and updates state.json."""
    rdir = _run_dir(state_dir, run_id)
    wdir = _worker_dir(state_dir, run_id, worker_name)
    state_path = wdir / "state.json"

    state = _read_json(state_path)
    if not state:
        return 1
    turn_idx = turn_num - 1
    if turn_idx < 0 or turn_idx >= len(state["turns"]):
        return 1
    turn = state["turns"][turn_idx]

    started = time.monotonic()
    timed_out = False
    post_turn_hook_timed_out = False
    cancelled = False
    codex_proc: Optional[subprocess.Popen[bytes]] = None
    stderr_fh: Optional[Any] = None
    events_fh: Optional[Any] = None
    timer: Optional[threading.Timer] = None
    exit_code = -1
    launcher_err: Optional[str] = None

    events_path = Path(turn["events_file"])
    last_msg_path = Path(turn["last_message_file"])
    stderr_path = Path(turn["stderr_file"])

    def _handle_sigterm(_signum: int, _frame: Any) -> None:
        nonlocal cancelled
        cancelled = True
        if codex_proc and codex_proc.poll() is None:
            _terminate_pgrp(codex_proc.pid)

    signal.signal(signal.SIGTERM, _handle_sigterm)

    try:
        codex_path = state.get("codex_path") or resolve_codex_binary()
        workdir = state["workdir"]
        model = state.get("model")
        sandbox = state.get("sandbox") or DEFAULT_SANDBOX
        effort = state.get("reasoning_effort")
        add_dirs = state.get("add_dirs") or []
        prompt_text = Path(turn["prompt_file"]).read_text(encoding="utf-8")

        is_resume = turn["kind"] == "resume"
        if is_resume:
            sid = _validate_session_id(str(state.get("codex_session_id") or ""))
            cmd = [codex_path, "exec", "resume"]
            if model:
                cmd.extend(["-m", model])
            if effort:
                cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
            if sandbox:
                cmd.extend(["-c", f'sandbox_mode="{sandbox}"'])
            if add_dirs and sandbox == "workspace-write":
                roots_toml = json.dumps(add_dirs, ensure_ascii=False)
                cmd.extend(["-c", f"sandbox_workspace_write.writable_roots={roots_toml}"])
            positionals = [sid, "-"]
        else:
            cmd = [codex_path, "exec", "-s", sandbox, "-C", workdir]
            if model:
                cmd.extend(["-m", model])
            if effort:
                cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
            for ad in add_dirs:
                cmd.extend(["--add-dir", ad])
            positionals = ["-"]
        if state.get("disable_mcp"):
            cmd.extend(_discover_disable_mcp_config_overrides())
        cmd.extend(["--skip-git-repo-check", "--json", "-o", str(last_msg_path), *positionals])

        # Reserve the child PID under the same lock used to record cancellation.
        with _run_lock(rdir, create=False):
            cur = _read_json(state_path)
            if not cur or len(cur.get("turns") or []) != turn_num:
                return 1
            cancelled = cancelled or _cancellation_requested(cur, cur["turns"][turn_idx])
            last_msg_path.unlink(missing_ok=True)
            stderr_fh = stderr_path.open("wb")
            events_fh = events_path.open("wb")
            if not cancelled:
                codex_proc = subprocess.Popen(
                    cmd,
                    cwd=workdir,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=stderr_fh,
                    start_new_session=True,
                    env=_sanitized_child_env({
                        "SOL_ORCHESTRATOR_WORKER": "1",
                        "SOL_RUN_ID": run_id,
                        "SOL_WORKER_NAME": worker_name,
                        "SOL_WORKER_SANDBOX": sandbox,
                        "SOL_WORKER_ROLE": state.get("quota_role") or "",
                        "SOL_TURN": str(turn_num),
                    }),
                )
                cur.update(codex_pid=codex_proc.pid, codex_identity=_capture_process_identity(codex_proc.pid))
                cur["updated_at"] = utc_now()
                _atomic_write_json(state_path, cur)

        if codex_proc is None:
            exit_code = -signal.SIGTERM
        else:
            # Close SIGTERM race window right after Popen
            if cancelled:
                _terminate_pgrp(codex_proc.pid)

            def _on_timeout() -> None:
                nonlocal timed_out
                timed_out = True
                if codex_proc is not None:
                    _terminate_pgrp(codex_proc.pid)
                    time.sleep(3)
                    # Unconditionally SIGKILL the process group so grandchildren holding stdout cannot hang the reader
                    _kill_pgrp(codex_proc.pid)

            timer = threading.Timer(float(timeout_seconds), _on_timeout)
            timer.daemon = True
            timer.start()

            def _feed_stdin() -> None:
                assert codex_proc is not None and codex_proc.stdin is not None
                try:
                    codex_proc.stdin.write(prompt_text.encode("utf-8"))
                except OSError:
                    pass
                finally:
                    try:
                        codex_proc.stdin.close()
                    except OSError:
                        pass

            writer = threading.Thread(target=_feed_stdin, daemon=True)
            writer.start()

            discovered_sid = state.get("codex_session_id")
            assert codex_proc.stdout is not None
            stdout_fd = codex_proc.stdout.fileno()
            stdout_open = True
            buf = b""
            turn_completed_seen = False
            turn_completed_at: Optional[float] = None
            post_exit_deadline: Optional[float] = None
            while True:
                ready, _, _ = select.select([stdout_fd] if stdout_open else [], [], [], 0.25)
                if ready:
                    chunk = os.read(stdout_fd, 65536)
                    stdout_open = bool(chunk)
                    buf += chunk
                    while b"\n" in buf or (not stdout_open and buf):
                        line, separator, buf = buf.partition(b"\n")
                        raw_line = line + separator
                        try:
                            ev = json.loads(raw_line.decode("utf-8", errors="replace"))
                        except ValueError:
                            ev = None
                        events_fh.write(raw_line)
                        events_fh.flush()
                        if not isinstance(ev, dict):
                            continue
                        event_type = ev.get("type")
                        if event_type == "turn.completed":
                            turn_completed_seen = True
                            turn_completed_at = time.monotonic()
                        elif event_type in _TURN_COMPLETION_RESET_EVENTS:
                            turn_completed_seen = False
                            turn_completed_at = None
                        if not discovered_sid:
                            sid_hit = extract_session_id_from_event(ev)
                            if sid_hit:
                                discovered_sid = sid_hit
                                with _run_lock(rdir, create=False):
                                    cur = _read_json(state_path)
                                    if cur and len(cur.get("turns") or []) == turn_num:
                                        cur["codex_session_id"] = discovered_sid
                                        cur["updated_at"] = utc_now()
                                        _atomic_write_json(state_path, cur)
                # Always check exit / timeout / cancellation on EVERY iteration (not only in `else`),
                # so continuous stdout output from a child or descendant cannot starve termination.
                if codex_proc.poll() is not None:
                    if not stdout_open or (
                        post_exit_deadline is not None and time.monotonic() >= post_exit_deadline
                    ):
                        if post_turn_hook_timed_out:
                            _kill_pgrp(codex_proc.pid)
                        elif stdout_open:
                            _terminate_pgrp(codex_proc.pid)
                        break
                    if post_exit_deadline is None:
                        post_exit_deadline = time.monotonic() + 0.5
                elif timed_out or cancelled or post_turn_hook_timed_out:
                    # Give SIGKILL timer up to 4s to finish killing codex_proc
                    if post_exit_deadline is None:
                        post_exit_deadline = time.monotonic() + 4.0
                    elif time.monotonic() >= post_exit_deadline:
                        _kill_pgrp(codex_proc.pid)
                        break
                elif (
                    turn_completed_seen and turn_completed_at is not None
                    and time.monotonic() - turn_completed_at >= POST_TURN_HOOK_GRACE_SECONDS
                ):
                    post_turn_hook_timed_out = True
                    timer.cancel()
                    _terminate_pgrp(codex_proc.pid)
                    post_exit_deadline = time.monotonic() + 1.0

            if buf:
                events_fh.write(buf)
                events_fh.flush()

            writer.join(timeout=5)
            try:
                exit_code = codex_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                _kill_pgrp(codex_proc.pid)
                exit_code = codex_proc.wait(timeout=3)
    except Exception as exc:
        launcher_err = f"[sol_engine] launcher exception: {exc}"
        if stderr_fh is not None:
            try:
                stderr_fh.write((launcher_err + "\n").encode("utf-8"))
            except OSError:
                pass
        if codex_proc is not None and codex_proc.poll() is None:
            _terminate_pgrp(codex_proc.pid)
            try:
                codex_proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                _kill_pgrp(codex_proc.pid)
                codex_proc.wait(timeout=2)
        exit_code = -1
    finally:
        if timer is not None:
            timer.cancel()
        if codex_proc is not None and codex_proc.stdout is not None:
            try:
                codex_proc.stdout.close()
            except OSError:
                pass
        if stderr_fh is not None:
            stderr_fh.close()
        if events_fh is not None:
            events_fh.close()

    elapsed = round(time.monotonic() - started, 2)
    jsonl_summary = summarize_jsonl_activity(events_path)
    stderr_text = stderr_path.read_text(encoding="utf-8", errors="replace") if stderr_path.is_file() else ""
    if launcher_err and launcher_err not in stderr_text:
        stderr_text = (stderr_text + "\n" + launcher_err).strip()

    last_message = (jsonl_summary.get("last_agent_message") or "").strip() if codex_proc is not None else ""
    if last_message:
        # Publish the same current answer through both JSONL and the report file.
        _atomic_write_text(last_msg_path, last_message)
    elif codex_proc is not None and last_msg_path.is_file():
        if jsonl_summary.get("requires_file_provenance"):
            # The untagged -o file cannot identify which inner turn wrote it.
            last_msg_path.unlink(missing_ok=True)
        else:
            last_message = last_msg_path.read_text(encoding="utf-8", errors="replace").strip()

    timeout_occurred = timed_out or post_turn_hook_timed_out
    preserve_completed = bool(
        timeout_occurred and not cancelled and jsonl_summary.get("turn_completed_seen") and last_message
    )
    err_class = classify_failure(
        exit_code=exit_code,
        stderr_text=stderr_text,
        error_messages=jsonl_summary.get("error_messages") or [],
        timed_out=timeout_occurred,
        cancelled=cancelled,
    )
    if cancelled:
        final_status = "cancelled"
    elif preserve_completed:
        final_status = "completed"
        err_class = None
    elif timeout_occurred:
        final_status = "timeout"
    elif exit_code == 0:
        final_status = "completed"
    else:
        final_status = "failed"

    end_git = _git_probe(Path(state["workdir"])) if state.get("workdir") else {"is_git_repo": False}
    end_head_sha = end_git.get("git_base_sha") if end_git.get("is_git_repo") else None

    with _run_lock(rdir, create=False):
        cur = _read_json(state_path)
        if not cur or len(cur.get("turns") or []) != turn_num:
            return 1
        t = cur["turns"][turn_idx]
        if _cancellation_requested(cur, t):
            final_status, preserve_completed = "cancelled", False
        now = utc_now()
        if jsonl_summary.get("codex_session_id") and not cur.get("codex_session_id"):
            cur["codex_session_id"] = jsonl_summary["codex_session_id"]
        cur.update(git_end_sha=end_head_sha, post_turn_hook_timeout=preserve_completed, updated_at=now)
        t.update(
            elapsed_seconds=elapsed, exit_code=exit_code, git_end_sha=end_head_sha,
            usage=jsonl_summary.get("usage"), post_turn_hook_timeout=preserve_completed,
        )
        if final_status == "cancelled":
            _record_local_cancel_request(cur, t, now)
            if _worker_alive(cur):
                # The runner cannot confirm its own exit. The canceller or the
                # next reconciliation commits terminal state after both PIDs die.
                cur["status"] = t["status"] = "running"
            else:
                _mark_local_cancelled(cur, now)
        else:
            _clear_worker_processes(cur)
            cur["status"] = final_status
            t.update(status=final_status, finished_at=now)
            error = None
            if final_status == "timeout":
                idle_seconds = _seconds_since_last_event(jsonl_summary, time.time())
                detail = _format_timeout_detail(jsonl_summary, stderr_text, idle_seconds)
                timeout_budget = POST_TURN_HOOK_GRACE_SECONDS if post_turn_hook_timed_out else timeout_seconds
                error = f"Worker timed out after {timeout_budget:g}s" + (f" (last log: {detail})" if detail else "")
            elif final_status == "failed":
                err_parts = jsonl_summary.get("error_messages") or []
                error = (
                    err_parts[-1]
                    if err_parts
                    else (stderr_text.strip()[-600:] if stderr_text.strip() else f"exit_code={exit_code}")
                )
            _set_worker_turn_error(cur, t, err_class, error)

        _atomic_write_json(state_path, cur)

        run_meta_path = rdir / "run.json"
        run_meta = _read_json(run_meta_path)
        if run_meta:
            run_meta["updated_at"] = utc_now()
            _atomic_write_json(run_meta_path, run_meta)

    return 0


def _seconds_since_last_event(activity: dict[str, Any], reference_ts: Optional[float]) -> Optional[float]:
    mtime_ns = activity.get("last_event_mtime_ns")
    if not activity.get("event_count") or mtime_ns is None or reference_ts is None:
        return None
    return round(max(0.0, reference_ts - mtime_ns / 1_000_000_000), 1)


def _format_worker_status(
    state: dict[str, Any],
    include_last_message: bool = True,
    max_message_chars: int = 8000,
) -> dict[str, Any]:
    max_message_chars = max(500, min(int(max_message_chars), 32000))
    turns = state.get("turns") or []
    latest_turn = turns[-1] if turns else {}
    events_path = Path(latest_turn["events_file"]) if latest_turn.get("events_file") else None
    activity = summarize_jsonl_activity(events_path) if events_path else {}

    last_msg = None
    if include_last_message:
        raw_msg = (activity.get("last_agent_message") or "").strip()
        if not raw_msg and not activity.get("requires_file_provenance") and latest_turn.get("last_message_file"):
            lm_path = Path(latest_turn["last_message_file"])
            if lm_path.is_file():
                raw_msg = lm_path.read_text(encoding="utf-8", errors="replace").strip()
        if raw_msg:
            last_msg = raw_msg[:max_message_chars] + ("\n...[truncated]" if len(raw_msg) > max_message_chars else "")

    # Aggregate per-turn & cumulative token / prompt-cache / elapsed metrics
    now_ts = time.time()
    turn_metrics: list[dict[str, Any]] = []
    tot_in = 0
    tot_cached = 0
    tot_out = 0
    tot_elapsed = 0.0
    for idx, t in enumerate(turns):
        t_usage = t.get("usage")
        if t_usage is None and idx == len(turns) - 1:
            t_usage = activity.get("usage")
        um = _compute_usage_metrics(t_usage)
        tot_in += um["input_tokens"]
        tot_cached += um["cached_input_tokens"]
        tot_out += um["output_tokens"]
        el = _safe_nonneg_float(t.get("elapsed_seconds"))
        if el is None:
            st_ts = _parse_iso_ts(t.get("started_at"))
            fin_ts = _parse_iso_ts(t.get("finished_at"))
            if st_ts is not None:
                el = round(max(0.0, (fin_ts if fin_ts is not None else now_ts) - st_ts), 2)
        if el is not None:
            tot_elapsed += el
        turn_metrics.append(
            {
                "turn": t.get("turn"),
                "kind": t.get("kind"),
                "status": t.get("status"),
                "elapsed_seconds": round(el, 2) if el is not None else None,
                "input_tokens": um["input_tokens"],
                "cached_input_tokens": um["cached_input_tokens"],
                "output_tokens": um["output_tokens"],
                "cache_hit_pct": um["cache_hit_pct"],
            }
        )
    worker_metrics = {
        "total_turns": len(turns),
        "total_elapsed_seconds": round(tot_elapsed, 2),
        "input_tokens": tot_in,
        "cached_input_tokens": tot_cached,
        "uncached_input_tokens": max(0, tot_in - tot_cached),
        "output_tokens": tot_out,
        "cache_hit_pct": round(min(100.0, (tot_cached / tot_in) * 100.0), 1) if tot_in > 0 else None,
        "turns": turn_metrics,
    }

    out: dict[str, Any] = {
        "worker_name": state["worker_name"],
        "role": state.get("role"),
        "backend": state.get("backend", "codex-cli"),
        "status": state["status"],
        "model": state.get("model"),
        "sandbox": state.get("sandbox"),
        "verification_mode": state.get("verification_mode", "git"),
        "workdir": state.get("workdir"),
        "owned_paths": state.get("owned_paths") or [],
        "codex_session_id": state.get("codex_session_id") or activity.get("codex_session_id"),
        "turn_count": len(turns),
        "metrics": worker_metrics,
        "latest_turn": {
            "turn": latest_turn.get("turn"),
            "kind": latest_turn.get("kind"),
            "status": latest_turn.get("status"),
            "started_at": latest_turn.get("started_at"),
            "finished_at": latest_turn.get("finished_at"),
            "elapsed_seconds": latest_turn.get("elapsed_seconds"),
            "exit_code": latest_turn.get("exit_code"),
            "stderr_file": latest_turn.get("stderr_file"),
            "usage": latest_turn.get("usage") or activity.get("usage"),
            "event_count": activity.get("event_count", 0),
            "seconds_since_last_event": _seconds_since_last_event(
                activity,
                _parse_iso_ts(latest_turn.get("finished_at"))
                if latest_turn.get("status", state["status"]) in TERMINAL_STATUSES else now_ts,
            ),
            "recent_events": activity.get("recent_events", []),
        },
        "error_class": state.get("error_class"),
        "error": state.get("error"),
        "last_message": last_msg,
    }
    if state.get("quota_role"):
        out["quota_role"] = state["quota_role"]
    if activity.get("last_active_command") is not None:
        out["latest_turn"]["last_active_command"] = activity["last_active_command"]
    if latest_turn.get("post_turn_hook_timeout") or state.get("post_turn_hook_timeout"):
        out["latest_turn"]["post_turn_hook_timeout"] = True
    return out


def _compute_run_metrics(raw_states: list[dict[str, Any]], formatted_workers: list[dict[str, Any]]) -> dict[str, Any]:
    now_ts = time.time()
    starts: list[float] = []
    ends: list[float] = []
    intervals: list[tuple[float, float]] = []
    active_worker_seconds = 0.0
    any_active = False
    for st in raw_states:
        worker_active = st.get("status") in ("running", "starting")
        any_active |= worker_active
        turns = st.get("turns") or []
        worker_intervals = []
        for index, t in enumerate(turns):
            s_ts = _parse_iso_ts(t.get("started_at"))
            f_ts = _parse_iso_ts(t.get("finished_at"))
            if s_ts is not None:
                starts.append(s_ts)
            if f_ts is not None:
                ends.append(f_ts)
            active_end = f_ts
            if (
                not t.get("finished_at")
                and worker_active
                and index == len(turns) - 1
                and t.get("status", st["status"]) in ("running", "starting")
            ):
                active_end = now_ts
            if s_ts is not None and active_end is not None and active_end > s_ts:
                worker_intervals.append((s_ts, active_end))
        intervals.extend(worker_intervals)
        active_worker_seconds += _union_duration(worker_intervals)
    wall = 0.0
    if starts:
        end_bound = now_ts if (any_active or not ends) else max(ends)
        wall = round(max(0.0, end_bound - min(starts)), 2)

    worker_elapsed_vals = [
        _safe_nonneg_float((w.get("metrics") or {}).get("total_elapsed_seconds")) or 0.0
        for w in formatted_workers
    ]
    if not any_active and worker_elapsed_vals:
        max_w_el = max(worker_elapsed_vals)
        if wall < max_w_el:
            wall = round(max_w_el, 2)

    tot_turns = sum(_safe_nonneg_int((w.get("metrics") or {}).get("total_turns")) for w in formatted_workers)
    sum_elapsed = round(sum(worker_elapsed_vals), 2)
    tot_in = sum(_safe_nonneg_int((w.get("metrics") or {}).get("input_tokens")) for w in formatted_workers)
    tot_cached = sum(_safe_nonneg_int((w.get("metrics") or {}).get("cached_input_tokens")) for w in formatted_workers)
    tot_out = sum(_safe_nonneg_int((w.get("metrics") or {}).get("output_tokens")) for w in formatted_workers)
    speedup = round(sum_elapsed / wall, 2) if wall > 0 and sum_elapsed > 0 else None

    active_wall = _union_duration(intervals)
    active_speedup = round(active_worker_seconds / active_wall, 2) if active_wall > 0 else None
    return {
        "worker_count": len(formatted_workers),
        "total_turns": tot_turns,
        "wall_clock_seconds": wall,
        "sum_worker_elapsed_seconds": sum_elapsed,
        "parallel_speedup": speedup,
        "active_wall_seconds": round(active_wall, 2),
        "active_parallel_speedup": active_speedup,
        "total_input_tokens": tot_in,
        "total_cached_input_tokens": tot_cached,
        "total_uncached_input_tokens": max(0, tot_in - tot_cached),
        "total_output_tokens": tot_out,
        "cache_hit_pct": round(min(100.0, (tot_cached / tot_in) * 100.0), 1) if tot_in > 0 else None,
    }


def _compact_status(
    run_meta: dict[str, Any],
    states: list[dict[str, Any]],
    workers: list[dict[str, Any]],
) -> dict[str, Any]:
    counts: dict[str, int] = {}
    rows = []
    for w in workers:
        counts[w["status"]] = counts.get(w["status"], 0) + 1
        turn = w["latest_turn"]
        events = turn["recent_events"]
        row = {
            "worker_name": w["worker_name"],
            "status": w["status"],
            "turn": turn["turn"],
            "elapsed_seconds": _compact_number(w["metrics"]["total_elapsed_seconds"]),
            "cache_hit_pct": _compact_number(w["metrics"]["cache_hit_pct"]),
            "error_class": w["error_class"],
            "latest_event": events[-1].split(":", 1)[0][:32] if events else None,
            "event_count": turn["event_count"],
            "seconds_since_last_event": turn["seconds_since_last_event"],
        }
        for key in ("last_active_command", "post_turn_hook_timeout"):
            if key in turn:
                row[key] = turn[key]
        exit_code = turn["exit_code"]
        error = " ".join(str(w["error"] or "").split())
        if error:
            row["error"] = error if len(error) <= 160 else error[:157] + "..."
        if exit_code is not None and (
            exit_code != 0 or error or w["error_class"] or w["status"] not in ("running", "starting", "completed")
        ):
            row["exit_code"] = exit_code
        rows.append(row)
    metrics = _compute_run_metrics(states, workers)
    run_goal = run_meta.get("run_goal", run_meta.get("goal", "")) or ""
    return {
        "run_goal": run_goal[:72],
        "summary": counts,
        "metrics": {
            key: _compact_number(metrics[key]) for key in ("parallel_speedup", "active_parallel_speedup")
        },
        "workers": rows,
    }


def get_status(
    run_id: str,
    worker_name: Optional[str] = None,
    include_last_message: bool = True,
    max_message_chars: int = 8000,
    state_dir: Optional[Path] = None,
    compact: bool = False,
) -> dict[str, Any]:
    sdir = state_dir or default_state_dir()
    rid = validate_identifier(run_id, "run_id")
    rdir = _run_dir(sdir, rid)
    run_meta = _read_json(rdir / "run.json")
    if not run_meta:
        raise FileNotFoundError(f"Run not found: {rid}")

    names = [validate_identifier(worker_name, "worker_name")] if worker_name else list(run_meta.get("workers") or [])
    raw_states: list[dict[str, Any]] = []
    workers = []
    counts: dict[str, int] = {}
    for name in names:
        st = _reconcile_worker(sdir, rid, name)
        raw_states.append(st)
        fmt = _format_worker_status(
            st, include_last_message=include_last_message and not compact, max_message_chars=max_message_chars,
        )
        workers.append(fmt)
        counts[fmt["status"]] = counts.get(fmt["status"], 0) + 1

    if compact:
        return {"run_id": rid, **_compact_status(run_meta, raw_states, workers)}
    return {
        "run_id": rid,
        **_run_context(rdir, run_meta),
        "backend": run_meta.get("backend", "codex-cli"),
        "created_at": run_meta.get("created_at"),
        "updated_at": run_meta.get("updated_at"),
        "summary": counts,
        "metrics": _compute_run_metrics(raw_states, workers),
        "workers": workers,
    }


def _is_wait_done(state: dict[str, Any]) -> bool:
    return state.get("status") in TERMINAL_STATUSES


def _wait_summary(
    run_id: str,
    run_meta: dict[str, Any],
    states: list[dict[str, Any]],
    *,
    timed_out: bool,
    wait_cancelled: bool,
    include_last_message: bool,
) -> dict[str, Any]:
    workers = [
        _format_worker_status(
            state, include_last_message=include_last_message and _is_wait_done(state),
            max_message_chars=500,
        )
        for state in states
    ]
    result = _compact_status(run_meta, states, workers)
    for row, state, worker in zip(result["workers"], states, workers):
        row["backend"] = worker["backend"]
        if not _is_wait_done(state):
            row["next_action"] = "wait"
        elif row["status"] != "completed":
            row["next_action"] = "inspect"
        elif worker["verification_mode"] == "external_probe":
            row["next_action"] = "verify-live"
        else:
            row["next_action"] = "verify-diff"
        if worker["last_message"]:
            row["worker_report"] = worker["last_message"]
    return {
        "run_id": run_id,
        "timed_out": timed_out,
        "wait_cancelled": wait_cancelled,
        **result,
    }


def wait_workers(
    run_id: str,
    worker_names: Optional[list[str]] = None,
    mode: str = "any",
    timeout_seconds: int = 120,
    poll_interval: float = 0.25,
    cancel_event: Optional[threading.Event] = None,
    state_dir: Optional[Path] = None,
    only_running: bool = False,
    include_last_message: bool = True,
    compact: bool = False,
    summary: bool = False,
) -> dict[str, Any]:
    """Wait until any or all target workers reach a terminal state (or timeout/cancelled)."""
    if mode not in ("any", "all"):
        raise ValueError(f"mode must be 'any' or 'all', got {mode!r}")
    timeout_seconds = max(1, min(int(timeout_seconds), MAX_TIMEOUT_SECONDS))

    sdir = state_dir or default_state_dir()
    rid = validate_identifier(run_id, "run_id")
    rdir = _run_dir(sdir, rid)
    run_meta = _read_json(rdir / "run.json")
    if not run_meta:
        raise FileNotFoundError(f"Run not found: {rid}")

    if worker_names is not None:
        targets = [validate_identifier(w, "worker_name") for w in worker_names]
    else:
        targets = list(run_meta.get("workers") or [])
        if not targets:
            raise ValueError(f"Run {rid!r} has no workers to wait on.")

    finished_at_start: dict[str, dict[str, Any]] = {}
    summary_targets = targets
    if only_running:
        filtered: list[str] = []
        for name in targets:
            st0 = _reconcile_worker(sdir, rid, name)
            if not _is_wait_done(st0):
                filtered.append(name)
            elif summary:
                finished_at_start[name] = st0
        targets = filtered
    if not targets:
        if summary:
            return _wait_summary(
                rid, run_meta, [finished_at_start[name] for name in summary_targets],
                timed_out=False, wait_cancelled=False, include_last_message=include_last_message,
            )
        if compact:
            return {
                "run_id": rid, "timed_out": False, "wait_cancelled": False,
                **_compact_status(run_meta, [], []),
            }
        return {
            "run_id": rid,
            "mode": mode,
            "timed_out": False,
            "wait_cancelled": False,
            "terminal_workers": [],
            "running_workers": [],
            "workers": [],
        }

    deadline = time.monotonic() + float(timeout_seconds)
    completed_now: list[str] = []
    timed_out = False
    wait_cancelled = False

    while True:
        states: dict[str, dict[str, Any]] = {}
        for name in targets:
            if cancel_event is not None and cancel_event.is_set():
                wait_cancelled = True
                break
            states[name] = _reconcile_worker(sdir, rid, name)
        if wait_cancelled:
            for name in targets:
                if name not in states:
                    states[name] = _reconcile_worker(sdir, rid, name)
            completed_now = [n for n, st in states.items() if _is_wait_done(st)]
            break

        terminal = [n for n, st in states.items() if _is_wait_done(st)]
        still_running = [n for n, st in states.items() if not _is_wait_done(st)]

        if mode == "any" and terminal:
            completed_now = terminal
            break
        if mode == "all" and not still_running:
            completed_now = terminal
            break
        if cancel_event is not None and cancel_event.is_set():
            wait_cancelled = True
            completed_now = terminal
            break
        if time.monotonic() >= deadline:
            timed_out = True
            completed_now = terminal
            break
        sleep_for = min(poll_interval, max(0.0, deadline - time.monotonic()))
        if cancel_event is not None:
            cancel_event.wait(timeout=sleep_for)
        else:
            time.sleep(sleep_for)

    _reap_detached_procs()
    if summary:
        final_states = {**finished_at_start, **states}
        return _wait_summary(
            rid, run_meta, [final_states[name] for name in summary_targets],
            timed_out=timed_out, wait_cancelled=wait_cancelled, include_last_message=include_last_message,
        )
    raw_states = [states[n] for n in targets]
    workers = [
        _format_worker_status(st, include_last_message=include_last_message and not compact)
        for st in raw_states
    ]
    if compact:
        return {
            "run_id": rid,
            "timed_out": timed_out,
            "wait_cancelled": wait_cancelled,
            **_compact_status(run_meta, raw_states, workers),
        }
    return {
        "run_id": rid,
        "mode": mode,
        "timed_out": timed_out,
        "wait_cancelled": wait_cancelled,
        "terminal_workers": completed_now,
        "running_workers": [n for n in targets if n not in completed_now],
        "workers": workers,
    }


def _capture_dirty_snapshot(git_root: Path, max_entries: int = 5000) -> dict[str, dict[str, Any]]:
    return sol_diff._capture_dirty_snapshot(
        git_root, max_entries, read_index_shas=_read_index_shas, stat_fingerprint=_stat_fingerprint,
    )


def diff_worker(
    run_id: str,
    worker_name: str,
    max_chars: int = 16000,
    path_filter: Optional[str] = None,
    include_patch: bool = True,
    state_dir: Optional[Path] = None,
    _repo_cache: Optional[dict[str, dict[str, Any]]] = None,
    _reconciled_state: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Independently inspect a worker's Git changes and ownership."""
    return sol_diff.diff_worker(
        run_id, worker_name, max_chars, path_filter, include_patch,
        state_dir or default_state_dir(), _repo_cache, _reconciled_state,
        reconcile_worker=_reconcile_worker, format_worker_status=_format_worker_status,
        git_probe=_git_probe, read_json=_read_json, read_index_shas=_read_index_shas, stat_fingerprint=_stat_fingerprint,
    )


def diff_run(
    run_id: str,
    max_chars: int = 16000,
    path_filter: Optional[str] = None,
    include_patches: bool = True,
    state_dir: Optional[Path] = None,
) -> dict[str, Any]:
    """Aggregate independent worker diffs and detect cross-worker overlap."""
    return sol_diff.diff_run(
        run_id, max_chars, path_filter, include_patches, state_dir or default_state_dir(),
        reconcile_worker=_reconcile_worker, inspect_worker=diff_worker, run_context=_run_context,
        read_json=_read_json,
    )


def review_manifest(run_id: str, state_dir: Optional[Path] = None) -> dict[str, Any]:
    """Read committed changes from each writable Git worker's saved base and live HEAD."""
    return sol_diff.review_manifest(
        run_id, state_dir or default_state_dir(), read_json=_read_json, local_review_commits=_local_review_commits,
    )


def summarize_run(
    run_id: str,
    include_diff: bool = True,
    state_dir: Optional[Path] = None,
) -> dict[str, Any]:
    """Produce a compact orchestrator scorecard combining status, metrics, and optional run-level diff."""
    st = get_status(run_id=run_id, include_last_message=False, state_dir=state_dir)
    diff_summary: Optional[dict[str, Any]] = None
    if include_diff:
        diff_summary = diff_run(
            run_id=run_id,
            include_patches=False,
            state_dir=state_dir,
        )
    diff_by_worker = {w["worker_name"]: w for w in (diff_summary.get("workers") or [])} if diff_summary else {}
    rows: list[dict[str, Any]] = []
    for w in st.get("workers") or []:
        wm = w.get("metrics") or {}
        wd = diff_by_worker.get(w["worker_name"]) or {}
        rows.append(
            {
                "worker_name": w["worker_name"],
                "backend": w.get("backend"),
                "status": w.get("status"),
                "turns": wm.get("total_turns", 0),
                "elapsed_seconds": wm.get("total_elapsed_seconds", 0.0),
                "input_tokens": wm.get("input_tokens", 0),
                "cached_input_tokens": wm.get("cached_input_tokens", 0),
                "output_tokens": wm.get("output_tokens", 0),
                "cache_hit_pct": wm.get("cache_hit_pct"),
                "owned_changed_count": len(wd.get("owned_changed_files") or []) if include_diff else None,
                "out_of_scope_count": len(wd.get("out_of_scope_files") or []) if include_diff else None,
                "error_class": w.get("error_class"),
            }
        )
    return {
        "run_id": st["run_id"],
        "goal": st.get("goal", ""),
        "run_goal": st.get("run_goal", ""),
        "workspace": st.get("workspace"),
        "workspaces": st.get("workspaces", []),
        "summary": st.get("summary") or {},
        "verdict": diff_summary.get("verdict") if diff_summary else None,
        "metrics": st.get("metrics") or {},
        "preexisting_dirty_files": diff_summary.get("preexisting_dirty_files") if diff_summary else None,
        "out_of_scope_by_worker": diff_summary.get("out_of_scope_by_worker") if diff_summary else None,
        "shared_touched_files": diff_summary.get("shared_touched_files") if diff_summary else None,
        "unverified_workers": diff_summary.get("unverified_workers") if diff_summary else None,
        "external_probe_workers": diff_summary.get("external_probe_workers") if diff_summary else None,
        "workers": rows,
    }


def cancel_worker(
    run_id: str,
    worker_name: str,
    state_dir: Optional[Path] = None,
) -> dict[str, Any]:
    sdir = state_dir or default_state_dir()
    rid = validate_identifier(run_id, "run_id")
    wname = validate_identifier(worker_name, "worker_name")
    rdir = _run_dir(sdir, rid)
    wdir = _worker_dir(sdir, rid, wname)

    state = _reconcile_worker(sdir, rid, wname)
    state_path = wdir / "state.json"
    orig_turn_count = len(state.get("turns") or [])
    with _run_lock(rdir, create=False):
        current = _read_json(state_path)
        if current is None:
            raise FileNotFoundError(f"Worker no longer exists: {rid}/{wname}")
        turns = current.get("turns") or []
        receipt = {"run_id": rid, "worker_name": wname, "status": current["status"]}
        if len(turns) != orig_turn_count:
            return {**receipt, "note": "Worker advanced to a newer turn before cancellation."}
        processes = _local_processes(current)
        if current["status"] != "running" and not (current["status"] == "cancelled" and processes):
            return {**receipt, "note": f"Worker already in terminal state ({current['status']})."}

        matches = [(pid, identity, _process_identity_match(pid, identity)) for pid, identity in processes]
        verified = [(pid, identity) for pid, identity, match in matches if match is True]
        if not verified and any(match is None for _, _, match in matches):
            if any(identity is not None for _, identity, _ in matches):
                note = "Live worker process identity could not be verified. Cancellation refused."
            else:
                note = "Worker PIDs have no recorded process identity. Cancellation refused."
            return {**receipt, "note": note}

        now = utc_now()
        _record_local_cancel_request(current, turns[-1] if turns else {}, now)
        current["updated_at"] = now
        _atomic_write_json(state_path, current)

    # Keep the recorded identities through escalation. A PID can change owners after SIGTERM.
    for pid, identity in verified:
        if _process_identity_match(pid, identity) is True:
            _terminate_pgrp(pid)
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and any(_process_identity_match(*proc) is True for proc in verified):
        time.sleep(0.2)
    for pid, identity in verified:
        if _process_identity_match(pid, identity) is True:
            _kill_pgrp(pid)
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline and any(_process_identity_match(*proc) is True for proc in verified):
        time.sleep(0.05)

    with _run_lock(rdir, create=False):
        current = _read_json(state_path)
        if current and len(current.get("turns") or []) == orig_turn_count:
            if _worker_alive(current):
                return {**receipt, "status": "running", "cancel_requested": True}
            _mark_local_cancelled(current, utc_now())
            _atomic_write_json(state_path, current)
    _reap_detached_procs()
    return {**receipt, "status": "cancelled"}


def _ledger_record(path: Path, *, required: bool = True) -> dict[str, Any]:
    if path.is_symlink():
        raise ValueError(f"Symlinked ledger record: {path.name}")
    record = _read_json(path)
    if record is None and (required or path.exists()):
        raise ValueError(f"Unreadable ledger record: {path.name}")
    return record if record is not None else {}


def _run_worker_names(run_dir: Path, meta: dict[str, Any]) -> tuple[list[str], bool]:
    declared = meta.get("workers", [])
    malformed = not isinstance(declared, list)
    names: dict[str, None] = {}
    if not malformed:
        for name in declared:
            if not isinstance(name, str) or not ID_RE.fullmatch(name):
                malformed = True
            else:
                names[name] = None
    workers_root = run_dir / "workers"
    if workers_root.is_symlink() or (workers_root.exists() and not workers_root.is_dir()):
        return [], True
    if workers_root.is_dir():
        for worker in sorted(workers_root.iterdir()):
            if worker.is_symlink():
                malformed = True
            elif worker.is_dir():
                if ID_RE.fullmatch(worker.name):
                    names[worker.name] = None
                else:
                    malformed = True
    return list(names), malformed


def _ledger_worker_state(run_dir: Path, worker: str) -> dict[str, Any]:
    worker_dir = run_dir / "workers" / worker
    if worker_dir.is_symlink():
        raise ValueError(f"Symlinked worker directory: {worker}")
    state = _ledger_record(worker_dir / "state.json")
    turns = state.get("turns", [])
    if not isinstance(state.get("status"), str) or not isinstance(turns, list) or not all(
        isinstance(turn, dict) for turn in turns
    ):
        raise ValueError(f"Malformed worker record: {worker}")
    return state


def list_runs(
    limit: int = 15, only_running: bool = False, state_dir: Optional[Path] = None,
) -> dict[str, Any]:
    # Preserve list_runs(limit, state_dir) from before the active-only filter.
    if state_dir is None and isinstance(only_running, os.PathLike):
        state_dir, only_running = Path(only_running), False
    sdir = state_dir or default_state_dir()
    runs_root = sdir / "runs"

    total_runs_scanned = 0
    skipped_malformed: set[str] = set()
    metas: list[tuple[Path, dict[str, Any]]] = []
    for entry in runs_root.iterdir() if runs_root.is_dir() else ():
        if not entry.is_dir():
            continue
        total_runs_scanned += 1
        if only_running:
            if entry.is_symlink() or not ID_RE.fullmatch(entry.name):
                continue
            try:
                meta = _ledger_record(entry / "run.json", required=False)
            except (OSError, ValueError):
                skipped_malformed.add(entry.name)
                meta = {}
            rid = entry.name
        else:
            meta = _read_json(entry / "run.json")
            if not meta:
                continue
            rid = meta.get("run_id")
            if not isinstance(rid, str) or not ID_RE.fullmatch(rid):
                skipped_malformed.add(entry.name)
                continue
        meta, malformed = _sanitize_run_metadata(meta)
        if malformed:
            skipped_malformed.add(rid)
        metas.append((entry, {**meta, "run_id": rid}))
    metas.sort(key=lambda item: item[1].get("updated_at", ""), reverse=True)
    if not only_running:
        metas = metas[:max(1, min(int(limit), 50))]

    items: list[dict[str, Any]] = []
    active_worker_count = 0
    for entry, meta in metas:
        rid = meta["run_id"]
        counts: dict[str, int] = {}
        worker_summaries = []
        active_count = 0
        if only_running:
            try:
                names, malformed = _run_worker_names(entry, meta)
            except OSError:
                skipped_malformed.add(rid)
                continue
            if malformed:
                skipped_malformed.add(rid)
        else:
            declared = meta.get("workers", [])
            if isinstance(declared, list):
                names = [name for name in declared if isinstance(name, str) and ID_RE.fullmatch(name)]
                if len(names) != len(declared):
                    skipped_malformed.add(rid)
            else:
                names = []
                skipped_malformed.add(rid)
        for wname in names:
            try:
                if only_running:
                    try:
                        st = _ledger_worker_state(entry, wname)
                    except (OSError, ValueError):
                        skipped_malformed.add(rid)
                        continue
                    if st.get("status") == "running":
                        st = _reconcile_worker(sdir, rid, wname)
                else:
                    st = _reconcile_worker(sdir, rid, wname)
                counts[st["status"]] = counts.get(st["status"], 0) + 1
                if st["status"] == "running" or (
                    st["status"] == "cancelled" and _worker_alive(st)
                ):
                    active_count += 1
                worker_summaries.append(
                    {
                        "worker_name": wname,
                        "backend": st.get("backend", "codex-cli"),
                        "status": st["status"],
                        "model": st.get("model"),
                        "codex_session_id": st.get("codex_session_id"),
                    }
                )
            except Exception:
                continue
        if only_running and not active_count:
            continue
        active_worker_count += active_count
        items.append(
            {
                "run_id": rid,
                **_run_context(
                    _run_dir(sdir, rid),
                    {**meta, "workers": [worker["worker_name"] for worker in worker_summaries] if only_running else names},
                ),
                "created_at": meta.get("created_at"),
                "updated_at": meta.get("updated_at"),
                "summary": counts,
                "workers": worker_summaries,
            }
        )
    result = {"state_dir": str(sdir), "runs": items}
    if only_running:
        result.update(
            only_running=True, total_runs_scanned=total_runs_scanned, active_worker_count=active_worker_count,
            skipped_malformed=sorted(skipped_malformed),
        )
    elif skipped_malformed:
        result["skipped_malformed"] = sorted(skipped_malformed)
    return result


_NOFOLLOW_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _prune_entry_stat(root: Path, root_fd: int, entry: Path) -> Optional[os.stat_result]:
    """Verify the path used for state reads still names the pinned ledger entry."""
    try:
        root_stat = root.lstat()
        entry_stat = entry.lstat()
        if (
            stat.S_ISDIR(root_stat.st_mode) and os.path.samestat(root_stat, os.fstat(root_fd))
            and stat.S_ISDIR(entry_stat.st_mode)
            and os.path.samestat(entry_stat, os.stat(entry.name, dir_fd=root_fd, follow_symlinks=False))
            and entry.resolve(strict=True).parent == root.resolve(strict=True)
        ):
            return entry_stat
    except FileNotFoundError:
        pass
    return None


def _remove_pruned_run(parent_fd: int, name: str) -> None:
    if sys.version_info >= (3, 11):
        shutil.rmtree(name, dir_fd=parent_fd)
        return
    # Python 3.9/3.10 shutil.rmtree has no dir_fd. Keep every lookup anchored
    # to an open directory there too, including during nested symlink swaps.
    fd = os.open(name, _NOFOLLOW_DIRECTORY, dir_fd=parent_fd)
    try:
        for child in os.listdir(fd):
            if stat.S_ISDIR(os.stat(child, dir_fd=fd, follow_symlinks=False).st_mode):
                _remove_pruned_run(fd, child)
            else:
                os.unlink(child, dir_fd=fd)
    finally:
        os.close(fd)
    os.rmdir(name, dir_fd=parent_fd)


def _prune_run_state(entry: Path, dir_mtime: float) -> tuple[float, bool, bool]:
    meta = _ledger_record(entry / "run.json", required=False)
    names, malformed = _run_worker_names(entry, meta)
    if malformed:
        raise ValueError("Malformed run worker list")
    latest_activity = dir_mtime
    run_updated = _parse_iso_ts(meta.get("updated_at"))
    if run_updated is not None:
        latest_activity = max(latest_activity, run_updated)
    active = False
    terminal = True
    for name in names:
        worker = _ledger_worker_state(entry, name)
        for record in (worker, *worker.get("turns", [])):
            for field in ("updated_at", "started_at", "finished_at"):
                when = _parse_iso_ts(record.get(field))
                if when is not None:
                    latest_activity = max(latest_activity, when)
        status = worker["status"]
        if _worker_alive(worker):
            active = True
        elif status == "running":
            # Preview uses the dead-runner predicate without mutating the ledger.
            status = "failed"
        terminal = terminal and status in TERMINAL_STATUSES
    return latest_activity, active, terminal


def _prune_candidates(
    sdir: Path, runs_root: Path, root_fd: int, cutoff: float, dry_run: bool,
) -> tuple[list[str], int, int, int, list[str]]:
    selected: list[str] = []
    skipped_malformed: list[str] = []
    total_bytes = skipped_active = total_runs_scanned = 0
    for name in sorted(os.listdir(root_fd)):
        if not ID_RE.fullmatch(name):
            continue
        entry = runs_root / name
        with _global_lock(sdir):
            before_lock = _prune_entry_stat(runs_root, root_fd, entry)
            if before_lock is None:
                continue
            total_runs_scanned += 1
            lock_path = entry / ".lock"
            if lock_path.is_symlink() or (lock_path.exists() and not lock_path.is_file()):
                skipped_malformed.append(name)
                continue
            # Orphans predate their lock file. The global lock excludes new
            # reservations and lets preview preserve the original directory mtime.
            has_lock = lock_path.exists()
            with (_run_lock(entry, create=False) if has_lock or not dry_run else nullcontext()):
                current = _prune_entry_stat(runs_root, root_fd, entry)
                if current is None or not os.path.samestat(before_lock, current):
                    continue
                dir_mtime = current.st_mtime if has_lock else before_lock.st_mtime
                try:
                    latest_activity, active, verified = _prune_run_state(entry, dir_mtime)
                except (OSError, ValueError, OverflowError):
                    skipped_malformed.append(name)
                    continue
                if latest_activity >= cutoff:
                    continue
                if active:
                    skipped_active += 1
                    continue
                if not verified:
                    continue

                size = sum(path.stat().st_size for path in entry.rglob("*") if not path.is_symlink() and path.is_file())
                if not dry_run:
                    current = _prune_entry_stat(runs_root, root_fd, entry)
                    if current is None or not os.path.samestat(before_lock, current):
                        continue
                    _remove_pruned_run(root_fd, entry.name)
                selected.append(entry.name)
                total_bytes += size
    return selected, total_bytes, skipped_active, total_runs_scanned, skipped_malformed


def prune_runs(
    older_than_days: float = 14.0, dry_run: bool = True, state_dir: Optional[Path] = None,
) -> dict[str, Any]:
    """Preview or remove old, terminal runs from the local ledger."""
    age = _safe_nonneg_float(older_than_days)
    if age is None:
        raise ValueError("older_than_days must be a finite non-negative number")
    if not isinstance(dry_run, bool):
        raise ValueError("dry_run must be a boolean")
    cutoff = time.time() - age * 86400
    sdir = state_dir or default_state_dir()
    runs_root = sdir / "runs"
    selected: list[str] = []
    skipped_malformed: list[str] = []
    total_bytes = skipped_active = total_runs_scanned = 0
    if not runs_root.is_symlink() and runs_root.is_dir():
        with _global_lock(sdir):
            try:
                root_fd = os.open(runs_root, _NOFOLLOW_DIRECTORY)
            except (FileNotFoundError, NotADirectoryError):
                root_fd = None
        if root_fd is not None:
            try:
                selected, total_bytes, skipped_active, total_runs_scanned, skipped_malformed = _prune_candidates(
                    sdir, runs_root, root_fd, cutoff, dry_run,
                )
            finally:
                os.close(root_fd)

    result = {
        "skipped_active": skipped_active, "total_runs_scanned": total_runs_scanned,
        "skipped_malformed": skipped_malformed,
    }
    if dry_run:
        return {**result, "would_remove": selected, "reclaimable_bytes": total_bytes}
    return {**result, "removed_runs": selected, "removed_count": len(selected), "reclaimed_bytes": total_bytes}


def _internal_cli(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Internal runner entry for sol_engine.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    rt = sub.add_parser("_run-turn")
    rt.add_argument("--state-dir", required=True)
    rt.add_argument("--run-id", required=True)
    rt.add_argument("--worker", required=True)
    rt.add_argument("--turn", type=int, required=True)
    rt.add_argument("--timeout", type=int, required=True)
    args = parser.parse_args(argv)
    if args.cmd == "_run-turn":
        return _run_turn_entry(Path(args.state_dir), args.run_id, args.worker, args.turn, args.timeout)
    return 1


if __name__ == "__main__":
    raise SystemExit(_internal_cli())
