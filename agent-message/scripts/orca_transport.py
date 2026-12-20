#!/usr/bin/env python3
"""Orca CLI orchestration transport for agent-message.

Discovers Orca Bots and chats via `orca bot list` / `orca bot chats`, sends
messages via `orca orchestration send --body-file -`, and reads receiver-side
delivery/read evidence via `orca orchestration inbox --full --json`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any


MACOS_ORCA_BUNDLE_BIN = Path("/Applications/Orca.app/Contents/Resources/bin/orca")
DEFAULT_DISCOVERY_TIMEOUT_SECONDS = 10.0
DEFAULT_SEND_TIMEOUT_SECONDS = 30.0
DEFAULT_INBOX_TIMEOUT_SECONDS = 15.0

ORCA_MESSAGE_TYPES = (
    "status",
    "question",
    "handoff",
    "dispatch",
    "worker_done",
    "merge_ready",
    "escalation",
    "decision_gate",
)
ORCA_BOT_TYPES = ("status", "question", "handoff")
ORCA_PRIORITIES = ("normal", "high", "urgent")

_PRE_SEND_ERROR_CODES = frozenset({
    "invalid_argument",
    "not_found",
    "bot_not_found",
    "chat_not_found",
    "runtime_unavailable",
    "runtime_access_denied",
    "permission_denied",
})

_ASCII_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:@-]{0,127}")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


class OrcaError(ValueError):
    """Base error for Orca transport validation and execution."""

    def __init__(self, message: str, *, outcome: str = "not_sent") -> None:
        super().__init__(message)
        self.outcome = outcome


class OrcaTargetError(OrcaError):
    """Malformed or disallowed Orca address or argument."""


class OrcaUnavailableError(OrcaError):
    """Orca CLI binary is missing or the Orca runtime is unavailable."""


class OrcaTransportError(OrcaError):
    """Orca CLI invocation failed or returned invalid JSON."""


def is_orca_target(target: str | None) -> bool:
    return isinstance(target, str) and target.startswith("orca:")


def _reject_unsafe_token(value: str, label: str, *, allow_unicode: bool = False) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise OrcaTargetError(f"invalid Orca {label}: must be nonempty without leading/trailing whitespace")
    if value.startswith("-"):
        raise OrcaTargetError(f"invalid Orca {label}: must not start with '-'")
    if _CONTROL_CHARS_RE.search(value):
        raise OrcaTargetError(f"invalid Orca {label}: control characters are not allowed")
    if allow_unicode:
        if "/" in value or len(value) > 128:
            raise OrcaTargetError(f"invalid Orca {label}: must not contain '/' and must be <=128 chars")
        return value
    if not _ASCII_ID_RE.fullmatch(value) or ".." in value:
        raise OrcaTargetError(
            f"invalid Orca {label}: use 1-128 ASCII letters, digits, '.', '_', ':', '@', or '-', without '..'"
        )
    return value


def parse_orca_target(target: str) -> dict[str, Any]:
    """Parse canonical Orca target addresses.

    Supported forms:
      - orca:bot:<Name>
      - orca:bot:<Name>/<chat-id>
      - orca:session:<chat-id>
      - orca:dispatch:<id>
      - orca:run:<id>
      - orca:term:<handle>
    """
    if not is_orca_target(target):
        raise OrcaTargetError("expected an orca:<kind>:<id> address")
    rest = target.removeprefix("orca:")
    if ":" not in rest:
        raise OrcaTargetError(
            "expected orca:bot:<Name>[/<chat-id>], orca:session:<id>, "
            "orca:dispatch:<id>, orca:run:<id>, or orca:term:<handle>"
        )
    kind, ident = rest.split(":", 1)
    if kind == "bot":
        if "/" in ident:
            bot_name, chat_id = ident.split("/", 1)
            bot_name = _reject_unsafe_token(bot_name, "bot name", allow_unicode=True)
            chat_id = _reject_unsafe_token(chat_id, "chat id")
            canonical = f"orca:bot:{bot_name}/{chat_id}"
            return {
                "kind": "bot",
                "bot": bot_name,
                "chat": chat_id,
                "cli_to": f"bot:{bot_name}",
                "to_handle": f"orca_session_id:{chat_id}",
                "canonical": canonical,
            }
        bot_name = _reject_unsafe_token(ident, "bot name", allow_unicode=True)
        return {
            "kind": "bot",
            "bot": bot_name,
            "chat": None,
            "cli_to": f"bot:{bot_name}",
            "to_handle": None,
            "canonical": f"orca:bot:{bot_name}",
        }
    if kind == "session":
        chat_id = _reject_unsafe_token(ident, "session id")
        return {
            "kind": "session",
            "chat": chat_id,
            "cli_to": f"orca_session_id:{chat_id}",
            "to_handle": f"orca_session_id:{chat_id}",
            "canonical": f"orca:session:{chat_id}",
        }
    if kind == "dispatch":
        dispatch_id = _reject_unsafe_token(ident, "dispatch id")
        return {
            "kind": "dispatch",
            "dispatch_id": dispatch_id,
            "cli_to": f"dispatch:{dispatch_id}",
            "to_handle": f"dispatch:{dispatch_id}",
            "canonical": f"orca:dispatch:{dispatch_id}",
        }
    if kind == "run":
        run_id = _reject_unsafe_token(ident, "run id")
        return {
            "kind": "run",
            "run_id": run_id,
            "cli_to": f"run:{run_id}",
            "to_handle": f"run:{run_id}",
            "canonical": f"orca:run:{run_id}",
        }
    if kind == "term":
        handle = _reject_unsafe_token(ident, "terminal handle")
        return {
            "kind": "term",
            "handle": handle,
            "cli_to": handle,
            "to_handle": handle,
            "canonical": f"orca:term:{handle}",
        }
    raise OrcaTargetError(
        f"unsupported Orca target kind {kind!r}; expected bot, session, dispatch, run, or term"
    )


def canonicalize_target(target: str, *, chat: str | None = None) -> dict[str, Any]:
    """Parse target and fold optional --orca-chat into a single canonical Orca address."""
    parsed = parse_orca_target(target)
    effective_chat = parsed.get("chat")
    if chat is not None:
        cleaned_chat = _reject_unsafe_token(chat, "chat id")
        if parsed["kind"] != "bot":
            raise OrcaTargetError("--orca-chat is only valid for orca:bot:<Name> targets")
        if effective_chat is not None and effective_chat != cleaned_chat:
            raise OrcaTargetError(
                f"conflicting Orca chat ids: target specifies {effective_chat!r}, --orca-chat specifies {cleaned_chat!r}"
            )
        effective_chat = cleaned_chat
    if parsed["kind"] == "bot" and effective_chat:
        return {
            **parsed,
            "chat": effective_chat,
            "to_handle": f"orca_session_id:{effective_chat}",
            "canonical": f"orca:bot:{parsed['bot']}/{effective_chat}",
        }
    return parsed


def handle_to_canonical_address(handle: str | None) -> str | None:
    """Convert raw Orca inbox handles to canonical peer.py addresses when possible."""
    if not isinstance(handle, str) or not handle.strip():
        return None
    raw = handle.strip()
    if raw == "local-script" or raw.startswith(
        ("claude-session:", "claude-pid:", "codex:", "antigravity:", "agy:", "dsh:", "orca:")
    ):
        return raw
    if raw.startswith("orca_session_id:"):
        ident = raw.removeprefix("orca_session_id:")
        try:
            _reject_unsafe_token(ident, "session id")
            return f"orca:session:{ident}"
        except OrcaTargetError:
            return raw
    if raw.startswith("bot:"):
        name = raw.removeprefix("bot:")
        try:
            _reject_unsafe_token(name, "bot name", allow_unicode=True)
            return f"orca:bot:{name}"
        except OrcaTargetError:
            return raw
    if raw.startswith("dispatch:"):
        ident = raw.removeprefix("dispatch:")
        try:
            _reject_unsafe_token(ident, "dispatch id")
            return f"orca:dispatch:{ident}"
        except OrcaTargetError:
            return raw
    if raw.startswith("run:"):
        ident = raw.removeprefix("run:")
        try:
            _reject_unsafe_token(ident, "run id")
            return f"orca:run:{ident}"
        except OrcaTargetError:
            return raw
    try:
        _reject_unsafe_token(raw, "terminal handle")
        return f"orca:term:{raw}"
    except OrcaTargetError:
        return raw


def _resolve_candidate_binary(candidate: str, label: str) -> str:
    if "\x00" in candidate or _CONTROL_CHARS_RE.search(candidate):
        raise OrcaUnavailableError(f"invalid {label}: control characters are not allowed")
    if os.sep in candidate or candidate.startswith("~"):
        expanded = os.path.expanduser(candidate)
        if os.path.isfile(expanded) and os.access(expanded, os.X_OK):
            return expanded
        raise OrcaUnavailableError(f"{label} is not executable: {candidate}")
    resolved = shutil.which(candidate)
    if not resolved:
        raise OrcaUnavailableError(f"{label} is not executable: {candidate}")
    return resolved


def resolve_orca_binary(explicit: str | Path | None = None) -> str:
    """Resolve the Orca CLI executable without falling back to GNOME Orca on Linux."""
    if explicit is not None:
        candidate = str(explicit).strip()
        if not candidate or candidate.lower() == "none":
            raise OrcaUnavailableError("Orca transport disabled (--orca-bin none)")
        return _resolve_candidate_binary(candidate, "configured Orca CLI")

    env_cmd = os.environ.get("ORCA_CLI_COMMAND", "").strip()
    if env_cmd:
        if env_cmd.lower() == "none":
            raise OrcaUnavailableError("Orca transport disabled (ORCA_CLI_COMMAND=none)")
        return _resolve_candidate_binary(env_cmd, "ORCA_CLI_COMMAND")

    if sys.platform == "linux":
        linux_bin = shutil.which("orca-ide")
        if linux_bin:
            return linux_bin
        raise OrcaUnavailableError("Orca CLI ('orca-ide' or ORCA_CLI_COMMAND) not found on Linux")

    path_bin = shutil.which("orca")
    if path_bin:
        return path_bin
    if sys.platform == "darwin" and MACOS_ORCA_BUNDLE_BIN.is_file() and os.access(MACOS_ORCA_BUNDLE_BIN, os.X_OK):
        return str(MACOS_ORCA_BUNDLE_BIN)
    raise OrcaUnavailableError("Orca CLI executable not found (checked ORCA_CLI_COMMAND, PATH, and Orca.app)")


def _run_orca_json(
    args: list[str],
    *,
    orca_bin: str | Path | None = None,
    input_text: str | None = None,
    timeout: float = DEFAULT_DISCOVERY_TIMEOUT_SECONDS,
    mutating: bool = False,
) -> dict[str, Any]:
    binary = resolve_orca_binary(orca_bin)
    cmd = [binary, *args]
    try:
        proc = subprocess.run(
            cmd,
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise OrcaTransportError(
            f"Orca command timed out after {timeout:.0f}s: {' '.join(args[:3])}",
            outcome="unknown" if mutating else "not_sent",
        ) from exc
    except OSError as exc:
        raise OrcaUnavailableError(f"failed to execute Orca CLI ({binary}): {exc}") from exc

    raw = (proc.stdout or "").strip()
    payload: dict[str, Any] | None = None
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                payload = parsed
        except ValueError:
            payload = None

    if proc.returncode != 0 or (payload is not None and payload.get("ok") is False):
        err_obj = payload.get("error") if isinstance(payload, dict) else None
        code = err_obj.get("code") if isinstance(err_obj, dict) else None
        msg = (
            err_obj.get("message")
            if isinstance(err_obj, dict) and isinstance(err_obj.get("message"), str)
            else ((proc.stderr or "").strip() or raw or f"exit {proc.returncode}")
        )
        if code in ("runtime_unavailable", "runtime_access_denied"):
            raise OrcaUnavailableError(f"Orca runtime unavailable ({code}): {msg}")
        outcome = "not_sent" if (not mutating or code in _PRE_SEND_ERROR_CODES) else "unknown"
        raise OrcaTransportError(
            f"Orca CLI error{f' ({code})' if code else ''}: {msg}",
            outcome=outcome,
        )

    if payload is None or payload.get("ok") is not True or not isinstance(payload.get("result"), dict):
        raise OrcaTransportError(
            f"Orca CLI returned unexpected JSON shape for {' '.join(args[:3])}",
            outcome="unknown" if mutating else "not_sent",
        )
    return payload["result"]


def _bot_chats(
    bot_name: str,
    *,
    orca_bin: str | Path | None = None,
    timeout: float = DEFAULT_DISCOVERY_TIMEOUT_SECONDS,
) -> list[dict[str, Any]]:
    result = _run_orca_json(
        ["bot", "chats", "--bot", bot_name, "--json"],
        orca_bin=orca_bin,
        timeout=timeout,
    )
    chats = result.get("chats")
    return [c for c in chats if isinstance(c, dict)] if isinstance(chats, list) else []


def list_endpoints(
    limit: int,
    *,
    orca_bin: str | Path | None = None,
    strict: bool = False,
    include_chats: bool = True,
    timeout: float = DEFAULT_DISCOVERY_TIMEOUT_SECONDS,
) -> tuple[list[dict[str, Any]], bool, str | None]:
    """List reachable Orca Bots and their active non-closed chats."""
    try:
        result = _run_orca_json(["bot", "list", "--json"], orca_bin=orca_bin, timeout=timeout)
    except OrcaError as exc:
        if strict:
            raise
        return [], False, str(exc)

    bots = result.get("bots")
    if not isinstance(bots, list):
        if strict:
            raise OrcaTransportError("Orca bot list returned no 'bots' array")
        return [], False, "Orca bot list returned unexpected schema"

    rows: list[dict[str, Any]] = []
    truncated = False
    warning: str | None = None

    for bot in bots:
        if not isinstance(bot, dict):
            continue
        name = bot.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        try:
            _reject_unsafe_token(name, "bot name", allow_unicode=True)
        except OrcaTargetError:
            continue
        paused = bool(bot.get("paused", False))
        agent = bot.get("agent")
        bot_id = bot.get("id")
        specialty = bot.get("specialty") or ""
        if len(rows) >= limit:
            truncated = True
            break
        rows.append({
            "provider": "orca",
            "kind": "bot",
            "address": f"orca:bot:{name}",
            "id": bot_id or name,
            "name": name,
            "chat_id": None,
            "title": str(specialty).splitlines()[0][:100] if specialty else name,
            "status": "paused" if paused else "active",
            "agent": agent,
            "alive": not paused,
            "reachable": True,
            "cwd": None,
            "delivery_hint": "orca_orchestration",
        })
        if include_chats:
            try:
                chats = _bot_chats(name, orca_bin=orca_bin, timeout=timeout)
            except OrcaError as exc:
                if warning is None:
                    warning = f"bot {name!r} chats unavailable: {exc}"
                continue
            for chat in chats:
                if chat.get("closed"):
                    continue
                chat_id = chat.get("id")
                if not isinstance(chat_id, str) or not chat_id:
                    continue
                try:
                    _reject_unsafe_token(chat_id, "chat id")
                except OrcaTargetError:
                    continue
                if len(rows) >= limit:
                    truncated = True
                    break
                rows.append({
                    "provider": "orca",
                    "kind": "bot_chat",
                    "address": f"orca:bot:{name}/{chat_id}",
                    "id": chat_id,
                    "name": name,
                    "chat_id": chat_id,
                    "title": chat.get("title") or ("Home" if chat.get("home") else "(untitled)"),
                    "home": bool(chat.get("home", False)),
                    "last_activity_at": chat.get("lastActivityAt"),
                    "status": "paused" if paused else "active",
                    "agent": agent,
                    "alive": not paused,
                    "reachable": True,
                    "cwd": None,
                    "delivery_hint": "orca_orchestration",
                })
        if truncated:
            break
    return rows, truncated, warning


def _sanitize_auto_subject(raw: str) -> str:
    cleaned = " ".join(_CONTROL_CHARS_RE.sub(" ", raw).split())
    cleaned = cleaned.lstrip("- \t").strip()
    if not cleaned:
        return "peer message"
    return cleaned[:120]


def _default_subject(body: str, topic: str | None) -> str:
    if isinstance(topic, str) and topic.strip():
        return _sanitize_auto_subject(topic)
    for ln in body.splitlines():
        stripped = ln.strip()
        if not stripped:
            continue
        if stripped.startswith((
            "[peer-coordination:",
            "[fan-out:",
            "[peer-message-id:",
            "Before acting on this coordination,",
        )):
            continue
        return _sanitize_auto_subject(stripped)
    return "peer message"


def _validate_explicit_subject(subject: str) -> str:
    if not isinstance(subject, str) or not subject.strip():
        raise OrcaTargetError("invalid --orca-subject: must be nonempty")
    if _CONTROL_CHARS_RE.search(subject):
        raise OrcaTargetError("invalid --orca-subject: control characters are not allowed")
    cleaned = " ".join(subject.strip().split())
    if cleaned.startswith("-"):
        raise OrcaTargetError("invalid --orca-subject: must not start with '-'")
    return cleaned[:120]


def _resolve_orca_type(parsed: dict[str, Any], kind: str, explicit_type: str | None) -> str:
    if explicit_type is not None:
        if explicit_type not in ORCA_MESSAGE_TYPES:
            raise OrcaTargetError(
                f"invalid --orca-type {explicit_type!r}; choose from {', '.join(ORCA_MESSAGE_TYPES)}"
            )
        if parsed["kind"] == "bot" and explicit_type not in ORCA_BOT_TYPES:
            raise OrcaTargetError(
                f"Orca bot targets only accept --orca-type in {', '.join(ORCA_BOT_TYPES)}, got {explicit_type!r}"
            )
        return explicit_type
    if kind == "request":
        return "question"
    return "status"


def _normalize_sender_handle(sender: str) -> str:
    if is_orca_target(sender):
        parsed = parse_orca_target(sender)
        return parsed.get("to_handle") or parsed["cli_to"]
    return _reject_unsafe_token(sender, "sender handle", allow_unicode=True)


def send_message(
    target: str,
    body: str,
    sender: str,
    *,
    message_id: str,
    kind: str = "notice",
    topic: str | None = None,
    orca_type: str | None = None,
    priority: str = "normal",
    subject: str | None = None,
    chat: str | None = None,
    on_server: str | None = None,
    on_client: str | None = None,
    run_id: str | None = None,
    thread_id: str | None = None,
    orca_bin: str | Path | None = None,
    timeout: float = DEFAULT_SEND_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Send one message through `orca orchestration send --body-file - --json`."""
    parsed = canonicalize_target(target, chat=chat)
    if priority not in ORCA_PRIORITIES:
        raise OrcaTargetError(f"invalid --orca-priority {priority!r}; choose from {', '.join(ORCA_PRIORITIES)}")
    resolved_type = _resolve_orca_type(parsed, kind, orca_type)
    effective_chat = parsed.get("chat")

    if on_server is not None and on_client is not None:
        raise OrcaTargetError("use either --orca-on or --orca-on-client, not both")

    effective_subject = (
        _validate_explicit_subject(subject)
        if subject is not None
        else _default_subject(body, topic)
    )

    cmd = [
        "orchestration",
        "send",
        "--to", parsed["cli_to"],
        "--type", resolved_type,
        "--priority", priority,
        "--subject", effective_subject,
        "--body-file", "-",
        "--json",
    ]
    if effective_chat:
        cmd.extend(["--chat", effective_chat])
    if sender:
        cmd.extend(["--from", _normalize_sender_handle(sender)])
    if on_server is not None:
        cmd.extend(["--on", _reject_unsafe_token(on_server, "remote server", allow_unicode=True)])
    if on_client is not None:
        cmd.extend(["--on-client", _reject_unsafe_token(on_client, "remote client", allow_unicode=True)])
    if run_id is not None:
        cmd.extend(["--run", _reject_unsafe_token(run_id, "run id")])
    if thread_id is not None:
        cmd.extend(["--thread-id", _reject_unsafe_token(thread_id, "thread id")])

    result = _run_orca_json(
        cmd,
        orca_bin=orca_bin,
        input_text=body,
        timeout=timeout,
        mutating=True,
    )
    orca_msg_id = result.get("messageId")
    if not isinstance(orca_msg_id, str) or not orca_msg_id:
        raise OrcaTransportError(
            "Orca orchestration send succeeded without returning result.messageId",
            outcome="unknown",
        )
    canonical = parsed["canonical"]
    if parsed["kind"] == "bot" and effective_chat and "/" not in canonical:
        canonical = f"orca:bot:{parsed['bot']}/{effective_chat}"
    return {
        "provider": "orca",
        "target": canonical,
        "target_id": effective_chat or parsed.get("bot") or parsed["cli_to"],
        "message_id": message_id,
        "orca_message_id": orca_msg_id,
        "transport_status": "accepted",
        "delivery_status": "accepted_orca_orchestration",
        "route": "orca_orchestration_send",
        "orca_type": resolved_type,
        "orca_priority": priority,
        "orca_next": result.get("next"),
        "provenance_boundary": "advisory_text_only",
    }


def _target_handles(
    parsed: dict[str, Any],
    *,
    orca_bin: str | Path | None = None,
    timeout: float = DEFAULT_DISCOVERY_TIMEOUT_SECONDS,
) -> set[str]:
    if parsed.get("to_handle"):
        return {parsed["to_handle"]}
    if parsed["kind"] == "bot":
        handles: set[str] = {f"bot:{parsed['bot']}"}
        for chat in _bot_chats(parsed["bot"], orca_bin=orca_bin, timeout=timeout):
            cid = chat.get("id")
            if isinstance(cid, str) and cid:
                handles.add(f"orca_session_id:{cid}")
        return handles
    return {parsed["cli_to"]}


def _fetch_inbox_messages(
    *,
    limit: int = 100,
    run_id: str | None = None,
    terminal: str | None = None,
    orca_bin: str | Path | None = None,
    timeout: float = DEFAULT_INBOX_TIMEOUT_SECONDS,
) -> list[dict[str, Any]]:
    cmd = ["orchestration", "inbox", "--limit", str(limit), "--full", "--json"]
    if run_id:
        cmd.extend(["--run", _reject_unsafe_token(run_id, "run id")])
    if terminal:
        cmd.extend(["--terminal", _reject_unsafe_token(terminal, "terminal handle", allow_unicode=True)])
    result = _run_orca_json(cmd, orca_bin=orca_bin, timeout=timeout)
    messages = result.get("messages")
    return [m for m in messages if isinstance(m, dict)] if isinstance(messages, list) else []


def extract_coordination_header(body: str | None) -> dict[str, Any] | None:
    """Parse leading `[peer-coordination: {...}]` metadata line from an Orca body."""
    if not isinstance(body, str) or not body:
        return None
    first_line = body.splitlines()[0].strip()
    prefix = "[peer-coordination: "
    if not (first_line.startswith(prefix) and first_line.endswith("]")):
        return None
    try:
        parsed = json.loads(first_line[len(prefix):-1])
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def extract_coordination_message_id(body: str | None) -> str | None:
    header = extract_coordination_header(body)
    if header and isinstance(header.get("id"), str) and header["id"].strip():
        return header["id"].strip()
    if isinstance(body, str):
        for ln in body.splitlines()[:3]:
            stripped = ln.strip()
            if stripped.startswith("[peer-message-id: ") and stripped.endswith("]"):
                candidate = stripped[len("[peer-message-id: "):-1].strip()
                if candidate:
                    return candidate
    return None


def _extract_in_reply_to(body: str | None) -> str | None:
    header = extract_coordination_header(body)
    if header and isinstance(header.get("in_reply_to"), str) and header["in_reply_to"].strip():
        return header["in_reply_to"].strip()
    if isinstance(body, str):
        for ln in body.splitlines():
            stripped = ln.strip()
            if stripped.startswith("in_reply_to:"):
                val = stripped.split(":", 1)[1].strip()
                if val:
                    return val
    return None


def _message_matches_id(msg: dict[str, Any], message_id: str) -> bool:
    if not message_id:
        return False
    if msg.get("id") == message_id:
        return True
    coord_id = extract_coordination_message_id(msg.get("body"))
    if coord_id is not None and coord_id == message_id:
        return True
    return False


def _single_terminal_filter(handles: set[str]) -> str | None:
    if len(handles) == 1:
        return next(iter(handles))
    return None


def verify_message(
    target: str,
    message_id: str,
    *,
    limit: int = 100,
    orca_bin: str | Path | None = None,
    timeout: float = DEFAULT_INBOX_TIMEOUT_SECONDS,
) -> dict[str, Any] | None:
    """Verify receiver-side delivery/read evidence in Orca orchestration inbox."""
    parsed = parse_orca_target(target)
    handles = _target_handles(parsed, orca_bin=orca_bin, timeout=timeout)
    messages = _fetch_inbox_messages(
        limit=limit,
        run_id=parsed.get("run_id") if parsed["kind"] == "run" else None,
        terminal=_single_terminal_filter(handles),
        orca_bin=orca_bin,
        timeout=timeout,
    )
    for msg in messages:
        to_handle = msg.get("to_handle") or msg.get("to")
        if handles and to_handle not in handles:
            continue
        if not _message_matches_id(msg, message_id):
            continue
        read_flag = bool(msg.get("read"))
        delivered_at = msg.get("delivered_at")
        if read_flag:
            delivery_status = "verified_read"
        elif delivered_at:
            delivery_status = "verified_delivered"
        else:
            delivery_status = "verified_queued"
        return {
            "provider": "orca",
            "delivery_status": delivery_status,
            "message_id": message_id,
            "orca_message_id": msg.get("id"),
            "to_handle": to_handle,
            "from_handle": msg.get("from_handle") or msg.get("from"),
            "read": read_flag,
            "delivered_at": delivered_at,
            "created_at": msg.get("created_at"),
            "evidence": "orca_orchestration_inbox",
        }
    return None


def read_inbox(
    target: str,
    *,
    limit: int = 50,
    include_drained: bool = False,
    orca_bin: str | Path | None = None,
    timeout: float = DEFAULT_INBOX_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Read messages addressed to an Orca target from `orca orchestration inbox`."""
    parsed = parse_orca_target(target)
    handles = _target_handles(parsed, orca_bin=orca_bin, timeout=timeout)
    messages = _fetch_inbox_messages(
        limit=limit,
        run_id=parsed.get("run_id") if parsed["kind"] == "run" else None,
        terminal=_single_terminal_filter(handles),
        orca_bin=orca_bin,
        timeout=timeout,
    )
    matched: list[dict[str, Any]] = []
    unread_count = 0
    for msg in messages:
        to_handle = msg.get("to_handle") or msg.get("to")
        if handles and to_handle not in handles:
            continue
        drained = bool(msg.get("read"))
        if not drained:
            unread_count += 1
        if drained and not include_drained:
            continue
        raw_sender = msg.get("from_handle") or msg.get("from")
        canonical_sender = handle_to_canonical_address(raw_sender) or "unknown"
        body = msg.get("body")
        matched.append({
            "message_id": msg.get("id"),
            "orca_message_id": msg.get("id"),
            "coord_message_id": extract_coordination_message_id(body),
            "sender": canonical_sender,
            "reply_to": canonical_sender if canonical_sender != "unknown" else None,
            "from_handle": raw_sender,
            "to_handle": to_handle,
            "subject": msg.get("subject"),
            "envelope": body,
            "orca_type": msg.get("type"),
            "orca_priority": msg.get("priority"),
            "delivered_at": msg.get("delivered_at"),
            "created_at": msg.get("created_at"),
            "drained": drained,
            "source": "orca_orchestration_inbox",
        })
    return {
        "provider": "orca",
        "target": parsed["canonical"],
        "path": "orca orchestration inbox",
        "exists": bool(matched or unread_count),
        "total_count": sum(
            1 for m in messages if (m.get("to_handle") or m.get("to")) in handles
        ),
        "unread_count": unread_count,
        "items": matched,
    }


def read_replies(
    target: str,
    message_id: str,
    *,
    alternate_ids: list[str] | None = None,
    limit: int = 20,
    orca_bin: str | Path | None = None,
    timeout: float = DEFAULT_INBOX_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Read correlated Orca orchestration replies addressed to an Orca target or sender handle."""
    handles: set[str]
    canonical: str
    if is_orca_target(target):
        parsed = parse_orca_target(target)
        handles = _target_handles(parsed, orca_bin=orca_bin, timeout=timeout)
        canonical = parsed["canonical"]
        run_id = parsed.get("run_id") if parsed["kind"] == "run" else None
    else:
        handles = {target}
        canonical = target
        run_id = None

    candidate_ids = {mid for mid in [message_id, *(alternate_ids or [])] if isinstance(mid, str) and mid}
    messages = _fetch_inbox_messages(
        limit=max(limit * 3, 100),
        run_id=run_id,
        terminal=_single_terminal_filter(handles),
        orca_bin=orca_bin,
        timeout=timeout,
    )
    matched: list[dict[str, Any]] = []
    for msg in messages:
        to_handle = msg.get("to_handle") or msg.get("to")
        if handles and to_handle not in handles:
            continue
        msg_id = msg.get("id")
        if msg_id in candidate_ids:
            continue
        body = msg.get("body") if isinstance(msg.get("body"), str) else ""
        thread_id = msg.get("thread_id")
        in_reply_to = _extract_in_reply_to(body)
        if thread_id not in candidate_ids and in_reply_to not in candidate_ids:
            continue
        raw_sender = msg.get("from_handle") or msg.get("from")
        matched.append({
            "reply_id": msg_id,
            "sender": handle_to_canonical_address(raw_sender) or "unknown",
            "envelope": body,
            "evidence": {
                "kind": "orca_orchestration_inbox",
                "orca_message_id": msg_id,
                "to_handle": to_handle,
                "delivered_at": msg.get("delivered_at"),
                "read": bool(msg.get("read")),
            },
        })
    returned = matched[:limit]
    return {
        "provider": "orca",
        "target": canonical,
        "message_id": message_id,
        "reply_status": "found" if matched else "no_replies",
        "reply_count": len(matched),
        "returned_count": len(returned),
        "truncated": len(matched) > limit,
        "replies": returned,
    }
