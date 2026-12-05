#!/usr/bin/env python3
"""Zero-dependency multi-threaded stdio MCP server for Codex CLI orchestration.

The exposed tool names and input schemas are defined in `TOOLS` below.

Python 3.9+ stdlib only. Thread-safe stdout framing, strict RFC 8259 JSON, bounded
worker pool, and safe UTF-8 decoding so `ping`, `notifications/cancelled`, and
concurrent `sol_status`/`sol_cancel` calls stay responsive while `sol_wait` blocks.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
import threading
import time
from typing import Any, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import sol_engine as engine
import quota_policy

SERVER_INFO = {
    "name": "sol-orchestrator",
    "version": "1.0.0",
}

PROTOCOL_VERSION = "2024-11-05"
MAX_CONCURRENT_CALLS = 32
MCP_WAIT_MAX_SECONDS = 150

TOOLS = [
    {
        "name": "sol_health",
        "description": (
            "Read-only preflight check for local Codex CLI executable, version, ChatGPT OAuth "
            "login status, and state ledger directory (runs zero model turns)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "sol_quota_policy",
        "description": (
            "Show the effective quota policy or resolve a role's dispatch and wait strategy. "
            "Provide role when requesting a specific backend. "
            "Reads local configuration without launching a model."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "role": {"type": "string", "enum": list(quota_policy.ROLES)},
                "backend": {"type": "string", "enum": list(quota_policy.RESOLVE_BACKENDS)},
            },
            "if": {"required": ["backend"]},
            "then": {"required": ["role"]},
        },
    },
    {
        "name": "sol_spawn",
        "description": (
            "Spawn a Codex CLI worker asynchronously and enforce disjoint write ownership across active runs."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "worker_name": {
                    "type": "string",
                    "description": "Short unique worker name for this role (e.g. 'parser', 'api-tests').",
                },
                "prompt": {
                    "type": "string",
                    "description": "Clear, self-contained task brief with acceptance criteria and verification commands.",
                },
                "workdir": {
                    "type": "string",
                    "description": "Local directory in which to start Codex CLI.",
                },
                "run_id": {
                    "type": "string",
                    "description": "Shared run ID to group parallel workers (auto-generated if omitted).",
                },
                "goal": {
                    "type": "string",
                    "description": "Worker goal; the first non-empty goal is the fallback run goal.",
                },
                "run_goal": {
                    "type": "string",
                    "description": "Explicit shared goal for the entire run, including multi-repo runs.",
                },
                "verification_mode": {
                    "type": "string",
                    "enum": list(engine.VALID_VERIFICATION_MODES),
                    "default": "git",
                    "description": "Use external_probe for system work that requires an independent coordinator live check.",
                },
                "role": {
                    "type": "string",
                    "description": "Human-readable role title (e.g. 'Backend API Implementer').",
                },
                "quota_role": {
                    "type": "string",
                    "enum": list(quota_policy.ROLES),
                    "description": "Dispatch role, independent of the human-readable role title.",
                },
                "owned_paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Disjoint relative paths owned by this worker (enforced across concurrent writers).",
                },
                "allow_overlap": {
                    "type": "boolean",
                    "default": False,
                    "description": "Set true only if intentionally allowing overlapping writable workers (codex-cli).",
                },
                "model": {
                    "type": "string",
                    "description": "Override SOL_DEFAULT_MODEL or the model configured in Codex.",
                },
                "reasoning_effort": {
                    "type": "string",
                    "enum": list(engine.VALID_EFFORTS),
                    "description": "Optional reasoning effort override (low/medium/high/xhigh/max/ultra; codex-cli).",
                },
                "sandbox": {
                    "type": "string",
                    "enum": list(engine.VALID_SANDBOXES),
                    "default": engine.DEFAULT_SANDBOX,
                    "description": "Codex sandbox mode (use 'read-only' for parallel research/review workers).",
                },
                "disable_mcp": {
                    "type": "boolean",
                    "description": (
                        "Local Codex only. Defaults to true for read-only/workspace-write and false for danger-full-access. "
                        "The setting applies to resumes."
                    ),
                },
                "add_dirs": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Extra writable directories (codex-cli workspace-write; forwarded across sol_resume).",
                },
                "timeout_seconds": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": engine.MAX_TIMEOUT_SECONDS,
                    "default": engine.DEFAULT_TIMEOUT_SECONDS,
                    "description": "Per-turn execution timeout in seconds.",
                },
                "backend": {
                    "type": "string",
                    "enum": [*quota_policy.SOL_BACKENDS, "auto"],
                    "description": "Omit or use auto to follow quota policy order (codex-cli in the default policy).",
                },
                "wrap_contract": {
                    "type": "boolean",
                    "default": True,
                    "description": "Prepend the concise executor scope/verification contract header.",
                },
            },
            "required": ["worker_name", "prompt", "workdir"],
        },
    },
    {
        "name": "sol_wait",
        "description": (
            "Wait until `any` or `all` workers in a run reach a terminal state (or timeout). "
            "Runs on a dedicated thread and honors MCP `notifications/cancelled`. "
            "Pass `only_running=true` (or explicit `worker_names`) when polling iteratively with mode='any', "
            "and `compact=true` for a small progress snapshot. Use the background CLI for long waits."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_id": {"type": "string"},
                "worker_names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional subset of workers to wait on.",
                },
                "mode": {"type": "string", "enum": ["any", "all"], "default": "any"},
                "only_running": {
                    "type": "boolean",
                    "default": False,
                    "description": "Filter out workers already in terminal state before waiting (prevents 0ms re-triggers in mode='any' loops).",
                },
                "include_last_message": {
                    "type": "boolean",
                    "default": True,
                    "description": "Include worker last_message prose in response (set false to reduce token usage).",
                },
                "compact": {"type": "boolean", "default": False, "description": "Return a concise progress snapshot."},
                "timeout_seconds": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MCP_WAIT_MAX_SECONDS,
                    "default": 120,
                    "description": "MCP waits are capped at 150 seconds. Use the background CLI for longer waits.",
                },
            },
            "required": ["run_id"],
        },
    },
    {
        "name": "sol_status",
        "description": (
            "Inspect run summary, aggregate token/prompt-cache/parallel-speedup metrics, and per-worker state: "
            "status, codex_session_id, live JSONL event activity, stderr_file, usage metrics, error classification, and latest worker report."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_id": {"type": "string"},
                "worker_name": {"type": "string", "description": "Optional single worker filter."},
                "include_last_message": {"type": "boolean", "default": True},
                "max_message_chars": {"type": "integer", "minimum": 500, "maximum": 32000, "default": 8000},
                "compact": {"type": "boolean", "default": False, "description": "Return a concise progress snapshot."},
            },
            "required": ["run_id"],
        },
    },
    {
        "name": "sol_diff",
        "description": (
            "Independently verify real filesystem/git changes (including staged index diffs) against spawn baselines, "
            "separating owned_changed_files, sibling_owned_files, preexisting_dirty_files, and out_of_scope_files. "
            "Omit the worker name to aggregate the run and detect shared-file overlap."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_id": {"type": "string"},
                "worker_name": {
                    "type": "string",
                    "description": "Optional single worker name; omit (or pass null) to inspect aggregated run-level diff across all workers.",
                },
                "max_chars": {"type": "integer", "minimum": 500, "maximum": 64000, "default": 16000},
                "path_filter": {
                    "type": "string",
                    "description": "Optional relative path (or '<outside-workdir>/<repo_rel>') to narrow diff, including out-of-scope files.",
                },
                "include_patches": {
                    "type": "boolean",
                    "default": True,
                    "description": "Set false to skip patch bodies and return compact file maps, diff_stat, and verdict.",
                },
            },
            "required": ["run_id"],
        },
    },
    {
        "name": "sol_resume",
        "description": (
            "Send orchestrator review feedback or next-step instructions into an existing worker's warm "
            "Codex session using codex exec resume. Runs asynchronously."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_id": {"type": "string"},
                "worker_name": {"type": "string"},
                "prompt": {
                    "type": "string",
                    "description": "Surgical review feedback or next task instructions.",
                },
                "model": {"type": "string", "description": "Optional model override for this resumed session."},
                "reasoning_effort": {
                    "type": "string",
                    "enum": list(engine.VALID_EFFORTS),
                    "description": "Optional reasoning effort override.",
                },
                "allow_overlap": {
                    "type": "boolean",
                    "default": False,
                    "description": "Allow overlapping writable scopes.",
                },
                "timeout_seconds": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": engine.MAX_TIMEOUT_SECONDS,
                    "default": engine.DEFAULT_TIMEOUT_SECONDS,
                    "description": "Per-turn execution timeout in seconds.",
                },
                "wrap_contract": {
                    "type": "boolean",
                    "default": True,
                    "description": "Prepend the concise resume contract header.",
                },
            },
            "required": ["run_id", "worker_name", "prompt"],
        },
    },
    {
        "name": "sol_cancel",
        "description": "Terminate a running worker and its Codex process group.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_id": {"type": "string"},
                "worker_name": {"type": "string"},
            },
            "required": ["run_id", "worker_name"],
        },
    },
    {
        "name": "sol_list_runs",
        "description": "List recent runs or scan all runs for active workers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 15},
                "only_running": {"type": "boolean", "default": False, "description": "Scan all runs, regardless of limit."},
            },
        },
    },
]

_WRITE_LOCK = threading.Lock()
_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT_BY_ID: dict[Any, list[threading.Event]] = {}
_ALL_INFLIGHT_CANCELS: set[threading.Event] = set()
_WORKER_SEM = threading.Semaphore(MAX_CONCURRENT_CALLS)


def _reject_nonfinite_constant(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant not allowed: {token}")


def _write_message(msg: dict[str, Any]) -> None:
    payload = json.dumps(msg, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    with _WRITE_LOCK:
        try:
            sys.stdout.write(payload + "\n")
            sys.stdout.flush()
        except BrokenPipeError:
            pass


def _error_response(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _tool_result(req_id: Any, payload: Any, is_error: bool = False, compact: bool = False) -> dict[str, Any]:
    text = payload if isinstance(payload, str) else json.dumps(
        payload, ensure_ascii=False, allow_nan=False,
        indent=None if compact else 2, separators=(",", ":") if compact else None,
    )
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "result": {
            "content": [{"type": "text", "text": text}],
            "isError": is_error,
        },
    }


def _safe_int(value: Any, default: int, field_name: str = "integer") -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer, got boolean {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return int(value.strip())
        except ValueError:
            pass
    raise ValueError(f"{field_name} must be an integer, got {value!r}")


def _strict_bool(value: Any, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{field_name} must be a JSON boolean")
    return value


def _safe_bool(value: Any, default: bool = False, field_name: str = "boolean") -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in {"true", "1", "yes"}:
            return True
        if low in {"false", "0", "no", ""}:
            return False
    raise ValueError(f"{field_name} must be a boolean, got {value!r}")


def _safe_opt_str(value: Any, field_name: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string, got {type(value).__name__}")
    s = value.strip()
    return s if s else None


def _safe_req_str(value: Any, field_name: str) -> str:
    val = _safe_opt_str(value, field_name)
    if val is None:
        raise ValueError(f"{field_name} is required and must be a non-empty string")
    return val


def _safe_str_list(value: Any, field_name: str) -> Optional[list[str]]:
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise ValueError(f"{field_name} must be an array of strings")
    return value


def _execute_tool(
    req_id: Any,
    name: str,
    args: dict[str, Any],
    state_dir: Optional[Path],
    cancel_event: Optional[threading.Event] = None,
) -> dict[str, Any]:
    try:
        if name == "sol_health":
            res = engine.health_check(state_dir=state_dir)
            return _tool_result(req_id, res)

        if name == "sol_quota_policy":
            role = args.get("role")
            backend = args.get("backend")
            if "backend" in args and "role" not in args:
                raise ValueError("role is required when backend is provided")
            if "role" in args and role not in quota_policy.ROLES:
                raise ValueError(f"role must be one of {quota_policy.ROLES}")
            if "backend" in args and backend not in quota_policy.RESOLVE_BACKENDS:
                raise ValueError(f"backend must be one of {quota_policy.RESOLVE_BACKENDS}")
            policy = quota_policy.load()
            res = quota_policy.resolve(policy, role, backend) if role is not None else policy.show()
            return _tool_result(req_id, res)


        if name == "sol_spawn":
            res = engine.spawn_worker(
                prompt=_safe_req_str(args.get("prompt"), "prompt"),
                workdir=_safe_req_str(args.get("workdir"), "workdir"),
                worker_name=_safe_req_str(args.get("worker_name"), "worker_name"),
                run_id=_safe_opt_str(args.get("run_id"), "run_id"),
                goal=_safe_opt_str(args.get("goal"), "goal"),
                run_goal=_safe_opt_str(args.get("run_goal"), "run_goal"),
                verification_mode=_safe_opt_str(args.get("verification_mode"), "verification_mode") or "git",
                role=_safe_opt_str(args.get("role"), "role"),
                quota_role=_safe_opt_str(args.get("quota_role"), "quota_role"),
                owned_paths=_safe_str_list(args.get("owned_paths"), "owned_paths"),
                allow_overlap=_safe_bool(args.get("allow_overlap"), False, "allow_overlap"),
                model=_safe_opt_str(args.get("model"), "model"),
                reasoning_effort=_safe_opt_str(args.get("reasoning_effort"), "reasoning_effort"),
                sandbox=_safe_opt_str(args.get("sandbox"), "sandbox") or engine.DEFAULT_SANDBOX,
                disable_mcp=(
                    _strict_bool(args["disable_mcp"], "disable_mcp") if "disable_mcp" in args else None
                ),
                add_dirs=_safe_str_list(args.get("add_dirs"), "add_dirs"),
                timeout_seconds=_safe_int(args.get("timeout_seconds"), engine.DEFAULT_TIMEOUT_SECONDS, "timeout_seconds"),
                backend=_safe_opt_str(args.get("backend"), "backend"),
                wrap_contract=_safe_bool(args.get("wrap_contract"), True, "wrap_contract"),
                state_dir=state_dir,
            )
            return _tool_result(req_id, res)

        if name == "sol_wait":
            requested_timeout = _safe_int(args.get("timeout_seconds"), 120, "timeout_seconds")
            timeout = min(requested_timeout, MCP_WAIT_MAX_SECONDS)
            compact = _safe_bool(args.get("compact"), False, "compact")
            res = engine.wait_workers(
                run_id=_safe_req_str(args.get("run_id"), "run_id"),
                worker_names=_safe_str_list(args.get("worker_names"), "worker_names"),
                mode=_safe_opt_str(args.get("mode"), "mode") or "any",
                only_running=_safe_bool(args.get("only_running"), False, "only_running"),
                include_last_message=_safe_bool(args.get("include_last_message"), True, "include_last_message"),
                timeout_seconds=timeout,
                cancel_event=cancel_event,
                state_dir=state_dir,
                compact=compact,
            )
            if timeout < requested_timeout:
                res["timeout_seconds_clamped_to"] = timeout
            return _tool_result(req_id, res, compact=compact)

        if name == "sol_status":
            compact = _safe_bool(args.get("compact"), False, "compact")
            res = engine.get_status(
                run_id=_safe_req_str(args.get("run_id"), "run_id"),
                worker_name=_safe_opt_str(args.get("worker_name"), "worker_name"),
                include_last_message=_safe_bool(args.get("include_last_message"), True, "include_last_message"),
                max_message_chars=_safe_int(args.get("max_message_chars"), 8000, "max_message_chars"),
                state_dir=state_dir,
                compact=compact,
            )
            return _tool_result(req_id, res, compact=compact)

        if name == "sol_diff":
            raw_wname = args.get("worker_name")
            if raw_wname is not None and (not isinstance(raw_wname, str) or not raw_wname.strip()):
                raise ValueError("worker_name must be a non-empty string when provided; omit it for run-level diff")
            wname = raw_wname.strip() if isinstance(raw_wname, str) else None
            max_c = _safe_int(args.get("max_chars"), 16000, "max_chars")
            pf = _safe_opt_str(args.get("path_filter"), "path_filter")
            inc_patches = _safe_bool(args.get("include_patches"), True, "include_patches")
            if wname is None:
                res = engine.diff_run(
                    run_id=_safe_req_str(args.get("run_id"), "run_id"),
                    max_chars=max_c,
                    path_filter=pf,
                    include_patches=inc_patches,
                    state_dir=state_dir,
                )
            else:
                res = engine.diff_worker(
                    run_id=_safe_req_str(args.get("run_id"), "run_id"),
                    worker_name=wname,
                    max_chars=max_c,
                    path_filter=pf,
                    include_patch=inc_patches,
                    state_dir=state_dir,
                )
            return _tool_result(req_id, res)

        if name == "sol_resume":
            res = engine.resume_worker(
                run_id=_safe_req_str(args.get("run_id"), "run_id"),
                worker_name=_safe_req_str(args.get("worker_name"), "worker_name"),
                prompt=_safe_req_str(args.get("prompt"), "prompt"),
                model=_safe_opt_str(args.get("model"), "model"),
                reasoning_effort=_safe_opt_str(args.get("reasoning_effort"), "reasoning_effort"),
                allow_overlap=_safe_bool(args.get("allow_overlap"), False, "allow_overlap"),
                timeout_seconds=_safe_int(args.get("timeout_seconds"), engine.DEFAULT_TIMEOUT_SECONDS, "timeout_seconds"),
                wrap_contract=_safe_bool(args.get("wrap_contract"), True, "wrap_contract"),
                state_dir=state_dir,
            )
            return _tool_result(req_id, res)

        if name == "sol_cancel":
            res = engine.cancel_worker(
                run_id=_safe_req_str(args.get("run_id"), "run_id"),
                worker_name=_safe_req_str(args.get("worker_name"), "worker_name"),
                state_dir=state_dir,
            )
            return _tool_result(req_id, res)

        if name == "sol_list_runs":
            res = engine.list_runs(
                limit=_safe_int(args.get("limit"), 15, "limit"),
                only_running=_strict_bool(args.get("only_running", False), "only_running"),
                state_dir=state_dir,
            )
            return _tool_result(req_id, res)

        return _error_response(req_id, -32602, f"Unknown tool: {name}")
    except Exception as exc:
        return _tool_result(req_id, {"error": str(exc), "error_type": type(exc).__name__}, is_error=True)


def _is_valid_jsonrpc_id(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, bool):
        return False
    if isinstance(val, (str, int)):
        return True
    if isinstance(val, float):
        return math.isfinite(val)
    return False


def handle_request(req: dict[str, Any], state_dir: Optional[Path]) -> Optional[dict[str, Any]]:
    is_notification = "id" not in req
    req_id = req.get("id")
    jsonrpc = req.get("jsonrpc")
    method = req.get("method")
    raw_params = req.get("params")

    if not is_notification and not _is_valid_jsonrpc_id(req_id):
        return _error_response(None, -32600, "Invalid Request: 'id' must be a string, finite number, or null")

    if jsonrpc != "2.0" or not isinstance(method, str) or not method:
        return _error_response(req_id, -32600, "Invalid Request: expected jsonrpc='2.0' and non-empty string method")

    if is_notification and (
        not method.startswith("notifications/") or (raw_params is not None and not isinstance(raw_params, dict))
    ):
        return _error_response(None, -32600, "Invalid Request: expected a request id or a valid notification")

    if method == "notifications/cancelled":
        if isinstance(raw_params, dict) and "requestId" in raw_params:
            target_id = raw_params["requestId"]
            if _is_valid_jsonrpc_id(target_id) and target_id is not None:
                with _INFLIGHT_LOCK:
                    for ev in list(_INFLIGHT_BY_ID.get(target_id) or []):
                        ev.set()
        return None

    if method == "notifications/initialized" or is_notification:
        return None

    if raw_params is None:
        params: dict[str, Any] = {}
    elif isinstance(raw_params, dict):
        params = raw_params
    else:
        return _error_response(req_id, -32602, "params must be an object")

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or not name:
            return _error_response(req_id, -32602, "tools/call requires non-empty string 'name'")
        raw_args = params.get("arguments")
        if raw_args is None:
            args: dict[str, Any] = {}
        elif isinstance(raw_args, dict):
            args = raw_args
        else:
            return _error_response(req_id, -32602, "arguments must be an object")
        return _execute_tool(req_id, name, args, state_dir)

    return _error_response(req_id, -32601, f"Method not found: {method}")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, default=None, help="Override state ledger directory.")
    args = parser.parse_args(argv)
    state_dir = args.state_dir.expanduser().resolve() if args.state_dir else None

    threads: list[threading.Thread] = []

    def _run_async_tool(req_id: Any, name: str, tool_args: dict[str, Any], cancel_ev: threading.Event) -> None:
        try:
            resp = _execute_tool(req_id, name, tool_args, state_dir, cancel_event=cancel_ev)
            _write_message(resp)
        finally:
            with _INFLIGHT_LOCK:
                _ALL_INFLIGHT_CANCELS.discard(cancel_ev)
                if req_id is not None:
                    lst = _INFLIGHT_BY_ID.get(req_id)
                    if lst is not None:
                        try:
                            lst.remove(cancel_ev)
                        except ValueError:
                            pass
                        if not lst:
                            _INFLIGHT_BY_ID.pop(req_id, None)
            _WORKER_SEM.release()

    # Read raw bytes from stdin.buffer so malformed UTF-8 bytes never crash the MCP server
    for raw_bytes in sys.stdin.buffer:
        line = raw_bytes.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        try:
            req = json.loads(line, parse_constant=_reject_nonfinite_constant)
        except ValueError as exc:
            _write_message(_error_response(None, -32700, f"Parse error: {exc}"))
            continue
        if not isinstance(req, dict):
            _write_message(_error_response(None, -32600, "Invalid Request: expected JSON object"))
            continue

        # Dispatch all tools/call executions off the reader thread so ping, cancel, and sibling calls never freeze
        if (
            req.get("jsonrpc") == "2.0"
            and req.get("method") == "tools/call"
            and "id" in req
            and isinstance(req.get("params"), dict)
            and isinstance(req["params"].get("name"), str)
            and req["params"].get("name")
        ):
            req_id = req["id"]
            if not _is_valid_jsonrpc_id(req_id):
                _write_message(_error_response(None, -32600, "Invalid Request: 'id' must be a string, finite number, or null"))
                continue
            t_name = req["params"]["name"]
            raw_t_args = req["params"].get("arguments")
            if raw_t_args is None:
                t_args: dict[str, Any] = {}
            elif isinstance(raw_t_args, dict):
                t_args = raw_t_args
            else:
                _write_message(_error_response(req_id, -32602, "arguments must be an object"))
                continue

            if not _WORKER_SEM.acquire(blocking=False):
                _write_message(_error_response(req_id, -32000, f"Server busy: >={MAX_CONCURRENT_CALLS} concurrent tool calls"))
                continue

            cancel_ev = threading.Event()
            with _INFLIGHT_LOCK:
                _ALL_INFLIGHT_CANCELS.add(cancel_ev)
                if req_id is not None:
                    _INFLIGHT_BY_ID.setdefault(req_id, []).append(cancel_ev)
            th = threading.Thread(
                target=_run_async_tool,
                args=(req_id, t_name, t_args, cancel_ev),
                daemon=True,
            )
            th.start()
            threads = [t for t in threads if t.is_alive()]
            threads.append(th)
            continue

        resp = handle_request(req, state_dir)
        if resp is not None:
            _write_message(resp)

    # Signal ALL in-flight cancel events (including id=None and duplicate ids) on EOF and share one 5s shutdown budget
    with _INFLIGHT_LOCK:
        for ev in list(_ALL_INFLIGHT_CANCELS):
            ev.set()
    deadline = time.monotonic() + 5.0
    for th in threads:
        rem = deadline - time.monotonic()
        if rem <= 0:
            break
        th.join(timeout=rem)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
