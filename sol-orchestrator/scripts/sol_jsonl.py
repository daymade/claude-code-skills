#!/usr/bin/env python3
"""Codex CLI event summaries, failures, and executor prompts."""
from __future__ import annotations

from collections import deque
import copy
import json
import os
from pathlib import Path
import re
import stat
import sys
import threading
from typing import Any, Optional

from sol_store import _validate_session_id

try:
    import tomllib
except ImportError:  # Python 3.9 and 3.10
    tomllib = None

from sol_toml import parse_config as _parse_mcp_config_sections


_JSONL_CACHE: dict[tuple[str, int], tuple[int, int, int, dict[str, Any]]] = {}


_JSONL_CACHE_LOCK = threading.Lock()


_JSONL_CACHE_MAX = 64
_TURN_COMPLETION_RESET_EVENTS = ("turn.started", "item.started", "turn.failed")


def extract_session_id_from_event(event: dict[str, Any]) -> Optional[str]:
    """Extract and validate Codex thread/session ID across Codex CLI JSONL event schemas."""
    def _clean(val: Any) -> Optional[str]:
        if not isinstance(val, str) or not val.strip():
            return None
        try:
            return _validate_session_id(val)
        except ValueError:
            return None

    for key in ("thread_id", "session_id", "conversation_id"):
        hit = _clean(event.get(key))
        if hit:
            return hit
    for nested_key in ("thread", "session", "payload", "item"):
        nested = event.get(nested_key)
        if isinstance(nested, dict):
            for key in ("id", "thread_id", "session_id"):
                if nested_key in ("thread", "session") or key != "id":
                    hit = _clean(nested.get(key))
                    if hit:
                        return hit
    return None


def extract_agent_message_from_event(event: dict[str, Any]) -> Optional[str]:
    """Extract assistant text from Codex CLI JSONL event."""
    etype = event.get("type", "")
    item = event.get("item")
    if isinstance(item, dict):
        itype = item.get("type", "")
        if itype in ("agent_message", "assistant_message", "message"):
            text = item.get("text")
            if isinstance(text, str) and text.strip():
                return text
            content = item.get("content")
            if isinstance(content, list):
                parts = [
                    c.get("text", "")
                    for c in content
                    if isinstance(c, dict) and isinstance(c.get("text"), str)
                ]
                joined = "\n".join(p for p in parts if p)
                if joined.strip():
                    return joined
    if etype in ("agent_message", "assistant_message"):
        text = event.get("text") or event.get("message")
        if isinstance(text, str) and text.strip():
            return text
    return None


def summarize_jsonl_activity(jsonl_path: Path, tail_n: int = 8) -> dict[str, Any]:
    """Parse Codex JSONL stream for live progress, session_id, usage, and last message (stat-cached)."""
    summary: dict[str, Any] = {
        "event_count": 0,
        "codex_session_id": None,
        "last_agent_message": None,
        "usage": None,
        "recent_events": [],
        "error_messages": [],
        "turn_started_count": 0,
        "latest_turn_started_event": None,
        "requires_file_provenance": False,
        "turn_completed_seen": False,
        "last_active_command": None,
        "last_event_mtime_ns": None,
    }
    try:
        st = jsonl_path.stat()
    except OSError:
        return summary
    if not stat.S_ISREG(st.st_mode):
        return summary
    summary["last_event_mtime_ns"] = st.st_mtime_ns

    cache_key = (str(jsonl_path), tail_n)
    with _JSONL_CACHE_LOCK:
        hit = _JSONL_CACHE.get(cache_key)
        if hit and hit[0] == st.st_ino and hit[1] == st.st_mtime_ns and hit[2] == st.st_size:
            return copy.deepcopy(hit[3])

    recent: deque[str] = deque(maxlen=tail_n)
    active_commands: dict[str, str] = {}
    turn_seen = False
    try:
        with jsonl_path.open("r", encoding="utf-8", errors="replace") as fh:
            for raw in fh:
                line = raw.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(ev, dict):
                    continue
                summary["event_count"] += 1
                if not summary["codex_session_id"]:
                    sid = extract_session_id_from_event(ev)
                    if sid:
                        summary["codex_session_id"] = sid
                etype = str(ev.get("type") or "unknown")
                if etype == "turn.started":
                    summary["turn_started_count"] += 1
                    summary["latest_turn_started_event"] = summary["event_count"]
                    summary["requires_file_provenance"] = turn_seen
                    summary["last_agent_message"] = None
                    summary["usage"] = None
                if etype in ("turn.started", "turn.completed", "turn.failed"):
                    active_commands.clear()
                msg = extract_agent_message_from_event(ev)
                if msg:
                    summary["last_agent_message"] = msg
                if msg or etype in ("turn.started", "turn.completed", "turn.failed"):
                    turn_seen = True
                if isinstance(ev.get("usage"), dict):
                    summary["usage"] = ev["usage"]
                if etype == "turn.completed":
                    summary["turn_completed_seen"] = True
                elif etype in _TURN_COMPLETION_RESET_EVENTS:
                    summary["turn_completed_seen"] = False
                if etype in ("error", "turn.failed"):
                    err_txt = ev.get("message") or (
                        ev.get("error", {}).get("message") if isinstance(ev.get("error"), dict) else None
                    ) or json.dumps(ev, ensure_ascii=False)[:300]
                    summary["error_messages"].append(str(err_txt))
                item = ev.get("item")
                if isinstance(item, dict):
                    itype = item.get("type") or ""
                    item_id = item.get("id")
                    if isinstance(item_id, str):
                        if etype == "item.completed":
                            active_commands.pop(item_id, None)
                        elif etype == "item.started" and itype == "command_execution":
                            command = item.get("command")
                            if isinstance(command, str) and command.strip():
                                active_commands.pop(item_id, None)
                                active_commands[item_id] = command[:160]
                    if itype == "command_execution":
                        cmd_str = str(item.get("command") or "")[:100]
                        st_str = item.get("status") or ""
                        recent.append(f"{etype}:cmd({st_str}): {cmd_str}")
                    elif itype == "file_change":
                        recent.append(f"{etype}:file_change")
                    elif itype:
                        recent.append(f"{etype}:{itype}")
                    else:
                        recent.append(etype)
                else:
                    recent.append(etype)
    except OSError:
        return summary
    summary["recent_events"] = list(recent)
    if active_commands:
        summary["last_active_command"] = active_commands[next(reversed(active_commands))]
    with _JSONL_CACHE_LOCK:
        if len(_JSONL_CACHE) >= _JSONL_CACHE_MAX:
            _JSONL_CACHE.pop(next(iter(_JSONL_CACHE)))
        _JSONL_CACHE[cache_key] = (
            st.st_ino,
            st.st_mtime_ns,
            st.st_size,
            copy.deepcopy(summary),
        )
    return summary


def classify_failure(
    exit_code: int,
    stderr_text: str,
    error_messages: list[str],
    timed_out: bool = False,
    cancelled: bool = False,
) -> Optional[str]:
    if cancelled:
        return "cancelled"
    if timed_out:
        return "timeout"
    if exit_code == 0:
        return None
    blob = (stderr_text + "\n" + "\n".join(error_messages)).lower()
    if any(marker in blob for marker in ("sandbox-exec:", "sandbox_apply:", "failed to apply seatbelt")):
        return "sandbox_error"
    if any(
        k in blob
        for k in (
            "token_revoked",
            "invalid_refresh_token",
            "not logged in",
            "unauthorized",
            "authentication failed",
            "http 401",
            "status 401",
            "error 401",
        )
    ):
        return "auth_error"
    if any(
        k in blob
        for k in (
            "usage limit",
            "rate limit",
            "rate_limit",
            "insufficient_quota",
            "quota exceeded",
            "too many requests",
            "http 429",
            "status 429",
            "error 429",
            "selected model is at capacity",
            "model is at capacity",
        )
    ):
        return "quota_limit"
    if any(
        k in blob
        for k in (
            "connection refused",
            "connection reset",
            "econnreset",
            "dns error",
            "could not resolve host",
            "tls handshake",
            "certificate verify failed",
            "network is unreachable",
            "http 502",
            "http 503",
            "http 504",
            "status 502",
            "status 503",
            "status 504",
            "workspace routing discovery",
            "error sending request",
            "stream disconnected",
        )
    ):
        return "network_error"
    return "exec_error"


def _discover_disable_mcp_config_overrides(codex_home: Optional[Path] = None) -> list[str]:
    overrides = ["-c", "features.apps=false"]
    home = codex_home or Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        text = (home.expanduser() / "config.toml").read_text(encoding="utf-8")
        config = tomllib.loads(text) if tomllib is not None else _parse_mcp_config_sections(text)
    except (OSError, ValueError, RecursionError):
        return overrides
    servers = config.get("mcp_servers")
    if isinstance(servers, dict):
        for name, entry in servers.items():
            if isinstance(entry, dict) and entry.get("enabled") is not False and re.fullmatch(r"[A-Za-z0-9_-]+", name):
                overrides.extend(["-c", f"mcp_servers.{name}.enabled=false"])

    plugins = config.get("plugins")
    if isinstance(plugins, dict):
        disabled = [
            f"{json.dumps(name)}={{enabled=false}}"
            for name, entry in plugins.items()
            if isinstance(entry, dict)
            and entry.get("enabled") is not False
            and re.fullmatch(r"[A-Za-z0-9_@.-]+", name)
            and not name.endswith(("@openai-primary-runtime", "@openai-bundled"))
        ]
        if disabled:
            # Codex splits override paths on dots, even inside quotes. Use TOML
            # keys in the value, where dots stay part of the plugin identifier.
            overrides.extend(["-c", "plugins={" + ",".join(disabled) + "}"])
    return overrides


_LOG_RECORD = re.compile(
    r"^\s*(?:\d{4}-\d\d-\d\dT\S+\s+)?(?:WARN|ERROR)\s+"
    r"(?P<target>codex_mcp_startup|rmcp::transport::worker|codex_skills_extension::loader::host):\s+(?P<message>.*)"
)
_ANSI_COLOR = re.compile(r"\x1b\[[0-9;]*m")
_ACTIONABLE_STARTUP_ERROR = re.compile(
    r"\b(?:toml|parse error|syntax error|tls|ssl|certificate|x509|"
    r"permission denied|operation not permitted|no space left|disk (?:is )?full|"
    r"failed (?:to read|reading|to write|writing)|could not (?:read|write))\b",
    re.IGNORECASE,
)
_MCP_STARTUP_NOISE = re.compile(
    r"\b(?:MCP startup (?:incomplete|timed out)|MCP server unavailable|handshaking with MCP server failed|"
    r"authentication required|OAuth (?:authentication|authorization|login|token|flow|error|refresh)|"
    r"transport closed|channel closed|timed out (?:while )?handshaking|"
    r"connection refused (?:by|to|for) (?:the )?MCP server|"
    r"MCP client for \S+ failed to start:\s*.*\b(?:connection refused|server unavailable))\b",
    re.IGNORECASE,
)
_MCP_WORKER_NOISE = re.compile(
    r"\b(?:transport (?:has )?closed|(?:worker|channel|receiver|sender) (?:has )?closed|"
    r"channel disconnected|broken pipe|connection reset by peer)\b",
    re.IGNORECASE,
)


def _filter_mcp_stderr_noise(stderr_text: str) -> str:
    kept = []
    for line in stderr_text.splitlines():
        record = _LOG_RECORD.match(_ANSI_COLOR.sub("", line))
        if record and not _ACTIONABLE_STARTUP_ERROR.search(record["message"]):
            target, message = record["target"], record["message"]
            if target == "codex_skills_extension::loader::host":
                if "skills scan reached its traversal limit" in message.lower():
                    continue
            elif _MCP_STARTUP_NOISE.search(message) or (
                target == "rmcp::transport::worker" and _MCP_WORKER_NOISE.search(message)
            ):
                continue
        kept.append(line)
    return "\n".join(kept).strip()


def _format_timeout_detail(
    jsonl_summary: dict[str, Any], stderr_text: str, idle_seconds: Optional[float] = None,
) -> str:
    diagnostics = f"events={jsonl_summary.get('event_count', 0)}"
    if idle_seconds is not None:
        diagnostics += f", idle={idle_seconds:.1f}s"
    if errors := jsonl_summary.get("error_messages"):
        detail = errors[-1]
    elif command := jsonl_summary.get("last_active_command"):
        detail = f"running cmd: {command} ({diagnostics})"
    elif recent := jsonl_summary.get("recent_events"):
        detail = f"last event: {recent[-1]} ({diagnostics})"
    else:
        detail = ""
    stderr_tail = _filter_mcp_stderr_noise(stderr_text)[-300:]
    if detail and stderr_tail and stderr_tail not in detail:
        return f"{detail}; stderr: {stderr_tail}"
    return detail or stderr_tail


def build_executor_prompt(
    prompt: str,
    worker_name: str,
    run_id: str,
    role: Optional[str],
    workdir: str,
    owned_paths: list[str],
    sandbox: str,
    is_resume: bool = False,
) -> str:
    sandbox_note = ""
    if sys.platform == "darwin" and sandbox in ("workspace-write", "read-only"):
        sandbox_note = "macOS seatbelt blocks loopback socket binds and ~/.cache writes. "
        if sandbox == "read-only":
            sandbox_note += (
                "Use in-memory/mock probes or an existing usable interpreter. Avoid creating temporary "
                "directories under /tmp and report temp-directory-dependent, real-socket, or live checks "
                "for an authorized writable verifier.\n"
            )
        else:
            sandbox_note += (
                "For uv use UV_NO_CACHE=1 UV_NO_SYNC=1 or a cache in /tmp. Use in-memory/mock probes and report "
                "real-socket or live checks for the orchestrator.\n"
            )
        sandbox_note += (
            "For read-only access to SQLite WAL or external databases, use a stable database or snapshot with "
            "file:<path>?mode=ro&immutable=1 and PRAGMA query_only=ON. Plain mode=ro can fail when SQLite "
            "needs to create WAL/SHM files.\n"
        )
        if sandbox == "read-only":
            sandbox_note += (
                "git merge-tree --write-tree exits 128 when the read-only sandbox blocks writes to .git/objects/. "
                "Run read-only three-way conflict and collision checks and leave --write-tree to the orchestrator.\n"
            )
    if is_resume:
        return (
            f"[SOL-ORCHESTRATOR REVIEW FEEDBACK / FOLLOW-UP | run={run_id} worker={worker_name}]\n"
            f"{sandbox_note}"
            f"{prompt.strip()}\n\n"
            "Apply the requested changes within your owned scope, run targeted verification, "
            "and end with a concise summary: Changed files, Verification commands & results, and any Blockers."
        )
    owned_str = ", ".join(p or "<entire workdir>" for p in owned_paths) if owned_paths else "(any relevant files in workdir; stay strictly scoped)"
    role_line = f"Role: {role}\n" if role else ""
    return (
        f"[SOL-ORCHESTRATOR EXECUTOR CONTRACT]\n"
        f"Run ID: {run_id}\n"
        f"Worker: {worker_name}\n"
        f"{role_line}"
        f"Workdir: {workdir}\n"
        f"Sandbox: {sandbox}\n"
        f"{sandbox_note}"
        f"Owned paths: {owned_str}\n"
        f"Rules:\n"
        f"- Stay strictly within Owned paths unless a shared interface fix is unavoidable (if so, call it out explicitly).\n"
        f"- Do not run destructive git commands (reset --hard, force push, checkout -- .).\n"
        f"- Verify your work with real targeted tests/checks before finishing.\n"
        f"- End with a concise structured report: (1) Changed files, (2) Verification commands & exact results, (3) Assumptions / remaining risks.\n\n"
        f"[TASK]\n{prompt.strip()}\n"
    )
