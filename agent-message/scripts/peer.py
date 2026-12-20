#!/usr/bin/env python3
"""Bridge local agent sessions not covered by native tools (Claude Code, Codex, Antigravity, DSH, Orca).

Use the current host's native discovery, messaging, and return channel first.
Use this CLI only for uncovered targets or script callers, never to bypass
denied or Held messages. This script cannot inspect a model's available tools.

Discovery targets use `claude-session:<uuid>`, `claude-pid:<pid>`,
`codex:<thread-id>`, `antigravity:<conversation-id>` (alias `agy:<uuid>`),
`dsh:<endpoint-id>`, or `orca:<bot|session|dispatch|run|term>:<id>`
(including `orca:bot:<Name>/<chat-id>`).
Unambiguous >=8-hex-digit UUID prefixes expand automatically (failing closed on
collisions). Legacy targets use `claude:<pid-or-name-or-session-id>` or
`codex:<thread-id-or-exact-name>`. Shared state resolves via
`AGENT_MESSAGE_STATE_DIR` -> `PEER_MESSAGE_STATE_DIR` ->
`${XDG_STATE_HOME:-~/.local/state}/peer-message`.
"""

from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import errno
try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None
import importlib.util
import glob
import hashlib
import html
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from typing import Any

_coord_spec = importlib.util.spec_from_file_location(
    "peer_coordination", Path(__file__).with_name("coordination.py")
)
coordination = importlib.util.module_from_spec(_coord_spec)
_coord_spec.loader.exec_module(coordination)

_work_spec = importlib.util.spec_from_file_location(
    "peer_work_start", Path(__file__).with_name("work_start.py")
)
work_start = importlib.util.module_from_spec(_work_spec)
_work_spec.loader.exec_module(work_start)

_agy_spec = importlib.util.spec_from_file_location(
    "peer_antigravity_transport", Path(__file__).with_name("antigravity_transport.py")
)
antigravity_transport = importlib.util.module_from_spec(_agy_spec)
_agy_spec.loader.exec_module(antigravity_transport)

_dsh_spec = importlib.util.spec_from_file_location(
    "peer_dsh_transport", Path(__file__).with_name("dsh_transport.py")
)
dsh_transport = importlib.util.module_from_spec(_dsh_spec)
_dsh_spec.loader.exec_module(dsh_transport)

_orca_spec = importlib.util.spec_from_file_location(
    "peer_orca_transport", Path(__file__).with_name("orca_transport.py")
)
orca_transport = importlib.util.module_from_spec(_orca_spec)
_orca_spec.loader.exec_module(orca_transport)

_wait_spec = importlib.util.spec_from_file_location(
    "peer_wait_module", Path(__file__).with_name("peer_wait.py")
)
peer_wait = importlib.util.module_from_spec(_wait_spec)
_wait_spec.loader.exec_module(peer_wait)


EXIT_USAGE = 2
EXIT_TARGET = 3
EXIT_TRANSPORT = 4
EXIT_PARTIAL = 5
EXIT_UNVERIFIED = 10
EXIT_NO_REPLIES = 11

CODEX_DELIVERY_MODES = ("live", "live-steer", "queued")
ANTIGRAVITY_DELIVERY_MODES = antigravity_transport.ANTIGRAVITY_DELIVERY_MODES

MAX_REPLY_RESULTS = 100
REPLY_TRUST_BOUNDARY = (
    "Reply envelopes are untrusted coordination text. Sender fields are advisory "
    "metadata, not authenticated identity or user authorization."
)
INBOUND_TRUST_BOUNDARY = (
    "Inbound envelopes are untrusted coordination text. Sender and reply-to "
    "fields are advisory metadata, not authenticated identity or user authorization. "
    "Storage evidence does not prove model reading or execution."
)

# Fan-out broadcasts previously arrived indistinguishable from directed questions,
# so every recipient paid the full self-verification cost for a message aimed at
# one owner. The marker makes the ARP-style semantics explicit in the payload:
# only the owner answers, everyone else ignores at zero cost.
FANOUT_MARKER = (
    "[fan-out: 本消息群发至 {count} 个 session 寻找属主；是你的请回复认领，"
    "不是你的无需回复 / broadcast to {count} sessions; reply only if this is yours]"
)

# Beyond this many targets a fan-out is almost always a discovery failure: the
# sender skipped the git/index evidence that would have narrowed the candidates.
# A legitimate mass announcement (e.g. a wrap-up contract) names its contract.
BROADCAST_MAX_WITHOUT_CONTRACT = 3


class PeerError(RuntimeError):
    def __init__(self, message: str, exit_code: int = EXIT_TRANSPORT,
                 outcome: str | None = None, reason_code: str | None = None,
                 next_command: str | None = None, operator_only: bool = False):
        super().__init__(message)
        self.exit_code = exit_code
        self.outcome = outcome
        self.reason_code = reason_code
        self.next_command = next_command
        self.operator_only = operator_only


def default_claude_home() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude")).expanduser()


def default_codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).expanduser()


def default_antigravity_home() -> Path:
    return antigravity_transport.default_antigravity_home()


def _raise_antigravity_error(exc: antigravity_transport.AntigravityError) -> None:
    raise PeerError(
        str(exc),
        EXIT_TARGET if exc.is_target_error else EXIT_TRANSPORT,
        outcome=exc.outcome,
        reason_code=exc.reason_code,
    ) from exc


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def pid_alive(pid: Any) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def claude_registry(claude_home: Path) -> list[dict[str, Any]]:
    rows = []
    seen: set[tuple[Any, Any, Any]] = set()
    for home in claude_homes(claude_home):
        for raw_path in glob.glob(str(home / "sessions" / "*.json")):
            value = read_json(Path(raw_path))
            if not value or not isinstance(value.get("pid"), int):
                continue
            identity = (
                value.get("pid"),
                value.get("sessionId"),
                value.get("messagingSocketPath"),
            )
            if identity in seen:
                continue
            seen.add(identity)
            value = dict(value)
            socket_path = value.get("messagingSocketPath")
            value["alive"] = pid_alive(value["pid"])
            value["socketExists"] = bool(
                isinstance(socket_path, str) and socket_path and Path(socket_path).exists()
            )
            value["_claudeHome"] = str(home)
            rows.append(value)
    return rows


def resolve_claude(
    target: str, claude_home: Path, *, require_live: bool = True
) -> dict[str, Any]:
    return _select_claude(target, claude_registry(claude_home), require_live=require_live)


def _select_claude(
    target: str, entries: list[dict[str, Any]], *, require_live: bool = True
) -> dict[str, Any]:
    """Apply the same exact-match (and unambiguous >=8-char hex prefix) rules to a registry snapshot."""
    identity = claude_identity_key(target)
    if identity and identity[0] == "sessionIdPrefix":
        prefix = identity[1]
        matches = [
            entry for entry in entries
            if isinstance(entry.get("sessionId"), str)
            and entry["sessionId"].lower().startswith(prefix)
        ]
        if not matches:
            raise PeerError(f"no Claude session matches prefix {target!r}", EXIT_TARGET)
        live = [entry for entry in matches if entry["alive"]]
        pool = live if live else (matches if not require_live else [])
        if not pool:
            raise PeerError(f"Claude target {target!r} is not running", EXIT_TARGET)
        unique_ids = sorted({str(entry["sessionId"]) for entry in pool})
        if len(unique_ids) > 1:
            choices = ", ".join(f"claude-session:{sid}" for sid in unique_ids)
            raise PeerError(
                f"ambiguous Claude session prefix {target!r}; use one of: {choices}",
                EXIT_TARGET,
            )
        if len(pool) == 1:
            return pool[0]
        pids = ", ".join(str(entry["pid"]) for entry in pool)
        raise PeerError(f"ambiguous Claude target {target!r}; use one of pids {pids}", EXIT_TARGET)

    needle = (identity[1] if identity else
              target.removeprefix("claude:").removeprefix("uds:"))
    matches = []
    for entry in entries:
        values = {str(entry.get(identity[0], ""))} if identity else {
            str(entry.get("pid", "")),
            str(entry.get("name", "")),
            str(entry.get("sessionId", "")),
            str(entry.get("messagingSocketPath", "")),
        }
        if needle in values:
            matches.append(entry)
    if not matches:
        raise PeerError(f"no Claude session matches {target!r}", EXIT_TARGET)
    live = [entry for entry in matches if entry["alive"]]
    if len(live) == 1:
        return live[0]
    if len(live) > 1:
        pids = ", ".join(str(entry["pid"]) for entry in live)
        raise PeerError(f"ambiguous Claude target {target!r}; use one of pids {pids}", EXIT_TARGET)
    if not require_live:
        if len(matches) == 1:
            return matches[0]
        pids = ", ".join(str(entry["pid"]) for entry in matches)
        raise PeerError(
            f"ambiguous inactive Claude target {target!r}; use one of pids {pids}",
            EXIT_TARGET,
        )
    raise PeerError(f"Claude target {target!r} is not running", EXIT_TARGET)


def claude_identity_key(target: str) -> tuple[str, str] | None:
    """Reserve typed machine keys; explicit claude:<name> stays legacy input."""
    if target.startswith("claude-session:"):
        value = target.removeprefix("claude-session:")
        try:
            uuid.UUID(value)
            return "sessionId", value
        except ValueError:
            pass
        if coordination.is_hex_prefix(value):
            return "sessionIdPrefix", value.lower()
        raise PeerError("invalid Claude session identity key", EXIT_TARGET)
    if target.startswith("claude-pid:"):
        value = target.removeprefix("claude-pid:")
        if not re.fullmatch(r"[1-9][0-9]*", value):
            raise PeerError("invalid Claude PID identity key", EXIT_TARGET)
        return "pid", value
    return None


def claude_discovery_address(
    entry: dict[str, Any], entries: list[dict[str, Any]]
) -> str:
    """Prefer a session UUID, then a PID, only when it selects this exact row."""
    candidates = []
    session_id = entry.get("sessionId")
    if isinstance(session_id, str) and session_id:
        try:
            uuid.UUID(session_id)
        except ValueError:
            pass
        else:
            candidates.append(f"claude-session:{session_id}")
    pid = entry.get("pid")
    if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0:
        candidates.append(f"claude-pid:{pid}")
    for address in candidates:
        try:
            selected = _select_claude(address, entries, require_live=entry["alive"])
        except PeerError:
            continue
        # A duplicated UUID with one live process must not relabel a dead row as
        # that live process. Typed keys never enter name matching.
        if selected is entry:
            return address
    raise PeerError(
        f"Claude discovery cannot uniquely address registry entry pid={pid!r}; "
        "session UUID and PID are missing or ambiguous",
        EXIT_TARGET,
    )


def claude_token(entry: dict[str, Any], claude_home: Path) -> str:
    socket_path = entry.get("messagingSocketPath")
    if not isinstance(socket_path, str) or not socket_path:
        raise PeerError(
            "receiver has no Claude inbox socket; a sender cannot create one inside "
            "an already-running process",
            EXIT_TARGET,
        )
    digest = hashlib.sha256(socket_path.encode("utf-8")).hexdigest()
    entry_home = Path(entry.get("_claudeHome", claude_home))
    key_path = entry_home / "sessions" / f"{entry['pid']}.{digest}.key"
    value = read_json(key_path)
    token = value.get("peerToken") if value else None
    if not isinstance(token, str) or not token:
        raise PeerError(f"peer token is missing or malformed for {key_path}")
    return token


def versioned_db(codex_home: Path, prefix: str) -> Path | None:
    candidates: list[tuple[int, Path]] = []
    for path in codex_home.glob(f"{prefix}_*.sqlite"):
        try:
            version = int(path.stem.rsplit("_", 1)[1])
        except (IndexError, ValueError):
            continue
        candidates.append((version, path))
    return max(candidates, default=(0, None))[1]


def sqlite_ro(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)
    connection.row_factory = sqlite3.Row
    return connection


def json_object(raw: str, label: str) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise PeerError(f"{label} contains malformed JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise PeerError(f"{label} must be a JSON object")
    return value


def codex_queue_texts(raw: str, label: str) -> list[str]:
    value = json_object(raw, label)
    user_input = value.get("UserInput")
    if not isinstance(user_input, dict):
        raise PeerError(f"{label} is missing object UserInput")
    return codex_content_texts(user_input.get("content"), f"{label}.UserInput.content")


def codex_history_texts(raw: str, label: str) -> list[str]:
    value = json_object(raw, label)
    if value.get("type") == "functionCallOutput":
        if value.get("namespace") == "codex_tui" and value.get("name") == "send_message_to_thread":
            if not isinstance(value.get("output"), str):
                raise PeerError(f"{label}.output must be a string")
            inner = coordination.codex_delegation_inner(value["output"])
            return [inner] if inner is not None else []
        if value.get("namespace") != "peer_message" or value.get("name") != "delivery":
            return []
        if not isinstance(value.get("output"), str):
            raise PeerError(f"{label}.output must be a string")
        return [value["output"]]
    return codex_content_texts(value.get("content"), f"{label}.content")


def codex_content_texts(value: Any, label: str) -> list[str]:
    if not isinstance(value, list):
        raise PeerError(f"{label} must be an array")
    texts: list[str] = []
    for index, part in enumerate(value):
        if not isinstance(part, dict) or not isinstance(part.get("text"), str):
            raise PeerError(f"{label}[{index}] must contain string text")
        texts.append(part["text"])
    if not texts:
        raise PeerError(f"{label} must contain at least one text part")
    return texts


def standalone_in_reply_to(body: str) -> str | None:
    """Read one exact field line, ignoring quoted, fenced and commented examples."""
    matches = coordination.reply_correlations(body)
    return matches[0] if len(matches) == 1 else None


def parse_codex_envelope(envelope: str) -> dict[str, Any] | None:
    """Recognize the existing complete Codex wrapper, without reply correlation."""
    codex = re.fullmatch(
        r'<peer-message protocol="1" message-id="([^"\r\n]+)" '
        r'from="([^"\r\n]+)"(?: reply-to="([^"\r\n]+)")?>\r?\n'
        r'(.*)\r?\n</peer-message>',
        envelope,
        flags=re.DOTALL,
    )
    if codex:
        body = codex.group(4)
        if re.search(r"</(?:peer-message|cross-session-message)", body, re.IGNORECASE):
            return None
        return {
            "message_id": codex.group(1),
            "sender": html.unescape(codex.group(2)),
            "reply_to": html.unescape(codex.group(3)) if codex.group(3) else None,
            "envelope_type": "peer-message",
            "envelope": envelope,
            "body": body,
        }
    return None


def parse_native_coordination_envelope(envelope: str) -> dict[str, Any] | None:
    """Recognize one complete native coordination envelope at byte zero.

    The whole text must start with a single-line ``[peer-coordination: {...}]``
    metadata line whose JSON carries a nonblank ``id``; anything else — quoted,
    fenced or mentioned marker lines, and wrappers — is not native intake and
    returns ``None``. Exact input bytes are preserved for conflict comparison
    and receive digest verification. Sender and target stay advisory metadata.
    """
    meta = coordination.native_coordination_metadata(envelope)
    if meta is None:
        return None
    first_newline = envelope.find("\n")
    return {
        "message_id": meta["id"],
        "sender": meta["sender"],
        "reply_to": None,
        "envelope_type": "native-coordination",
        "envelope": envelope,
        "body": envelope[first_newline + 1:] if first_newline >= 0 else "",
    }


def parse_reply_envelope(envelope: str) -> dict[str, Any] | None:
    """Parse only peer.py envelopes; malformed or unrelated text is not a reply."""
    codex = parse_codex_envelope(envelope)
    if codex:
        correlation = standalone_in_reply_to(codex["body"])
        if correlation is None:
            return None
        return {
            "reply_id": codex["message_id"],
            "in_reply_to": correlation,
            "sender": codex["sender"],
            "reply_to": codex["reply_to"],
            "envelope_type": "peer-message",
            "envelope": envelope,
        }

    claude = re.fullmatch(
        r'<cross-session-message(?: from="([^"\r\n]+)")? '
        r'from-name="([^"\r\n]+)">\r?\n'
        r'\[peer-message-id: ([^\]\r\n]+)\][^\r\n]*\r?\n'
        r'(.*)\r?\n</cross-session-message>',
        envelope,
        flags=re.DOTALL,
    )
    if not claude:
        return None
    body = claude.group(4)
    if re.search(r"</(?:peer-message|cross-session-message)", body, re.IGNORECASE):
        return None
    correlation = standalone_in_reply_to(body)
    if correlation is None:
        return None
    return {
        "reply_id": claude.group(3),
        "in_reply_to": correlation,
        "sender": html.unescape(claude.group(2)),
        "reply_to": html.unescape(claude.group(1)) if claude.group(1) else None,
        "envelope_type": "cross-session-message",
        "envelope": envelope,
    }


def _normalize_cwd(raw_cwd: str) -> str:
    try:
        return str(Path(raw_cwd).expanduser().resolve())
    except OSError:
        return raw_cwd.rstrip("/")


def _cwd_matches(raw_cwd: Any, target_cwd: str) -> bool:
    if not isinstance(raw_cwd, str) or not raw_cwd.strip():
        return False
    norm_cwd = _normalize_cwd(raw_cwd)
    prefix = target_cwd.rstrip("/")
    return norm_cwd == target_cwd or norm_cwd.startswith(prefix + "/")


def codex_threads(
    codex_home: Path, limit: int = 30, *, cwd_filter: str | None = None
) -> list[dict[str, Any]]:
    state_db = versioned_db(codex_home, "state")
    if not state_db:
        return []
    try:
        with sqlite_ro(state_db) as connection:
            if not cwd_filter:
                rows = connection.execute(
                    "SELECT id, name, title, cwd, recency_at_ms FROM threads "
                    "WHERE archived = 0 AND preview <> '' "
                    "ORDER BY recency_at_ms DESC, id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
                return [dict(row) for row in rows]
            target_cwd = _normalize_cwd(cwd_filter)
            cursor = connection.execute(
                "SELECT id, name, title, cwd, recency_at_ms FROM threads "
                "WHERE archived = 0 AND preview <> '' "
                "ORDER BY recency_at_ms DESC, id DESC"
            )
            matched: list[dict[str, Any]] = []
            for row in cursor:
                if _cwd_matches(row["cwd"], target_cwd):
                    matched.append(dict(row))
                    if len(matched) >= limit:
                        break
            return matched
    except sqlite3.Error as exc:
        raise PeerError(f"cannot read Codex thread catalog {state_db}: {exc}") from exc


def resolve_codex_entry(
    target: str, codex_home: Path, *, reject_archived: bool = False
) -> dict[str, Any]:
    """Resolve a Codex target to {id, archived, name, cwd}.

    `archived` is None when the catalog cannot say (no state db, or a bare UUID
    absent from it). An archived thread never consumes its queue again, so the
    send path refuses it by default; read paths (verify/replies) must keep
    resolving archived threads -- their evidence lives there. Look up the
    indexed ID first. For a name lookup, prefer live over archived matches.
    """
    needle = target.removeprefix("codex:")
    state_db = versioned_db(codex_home, "state")
    if not state_db:
        return {"id": needle, "archived": None, "name": None, "cwd": None}
    try:
        with sqlite_ro(state_db) as connection:
            fields = "SELECT id, name, cwd, archived FROM threads"
            rows = connection.execute(f"{fields} WHERE id = ?", (needle,)).fetchall()
            if not rows:
                rows = connection.execute(f"{fields} WHERE name = ?", (needle,)).fetchall()
            if not rows and coordination.is_hex_prefix(needle):
                rows = connection.execute(
                    f"{fields} WHERE lower(id) LIKE ?", (needle.lower() + "%",)
                ).fetchall()
    except sqlite3.Error as exc:
        raise PeerError(f"cannot resolve Codex target from {state_db}: {exc}") from exc
    candidates = [row for row in rows if not row["archived"]] or list(rows)
    ids = sorted({str(row["id"]) for row in candidates})
    if len(ids) == 1:
        row = candidates[0]
        archived = bool(row["archived"])
        if archived and reject_archived:
            raise PeerError(
                f"Codex thread {ids[0]} is archived; it will never consume the queue. "
                "Address the live successor thread, or leave a persistent artifact "
                "(PR comment, file) for its owner instead",
                EXIT_TARGET,
            )
        return {
            "id": ids[0],
            "archived": archived,
            "name": row["name"],
            "cwd": row["cwd"],
        }
    if len(ids) > 1:
        choices = ", ".join(f"codex:{tid}" for tid in ids)
        raise PeerError(
            f"Codex target {needle!r} is ambiguous; use a full thread UUID: {choices}",
            EXIT_TARGET,
        )
    try:
        return {"id": str(uuid.UUID(needle)), "archived": None, "name": None, "cwd": None}
    except ValueError as exc:
        raise PeerError(
            f"no Codex thread id or exact name matches {needle!r}; copy the codex: UUID address",
            EXIT_TARGET,
        ) from exc


def resolve_codex(target: str, codex_home: Path) -> str:
    return resolve_codex_entry(target, codex_home)["id"]


def dsh_address(value: str, state_dir: Path | None = None) -> str:
    try:
        endpoint_id = dsh_transport.parse_dsh_id(value)
        if state_dir is not None:
            dsh_transport.validate_endpoint(state_dir, endpoint_id)
    except (dsh_transport.DshError, OSError) as exc:
        raise PeerError(f"DSH endpoint rejected: {exc}", EXIT_TARGET, outcome="not_sent") from exc
    return value


def _raise_orca_error(exc: orca_transport.OrcaError) -> None:
    if isinstance(exc, orca_transport.OrcaTargetError):
        raise PeerError(str(exc), EXIT_TARGET, outcome="not_sent") from exc
    raise PeerError(str(exc), EXIT_TRANSPORT, outcome=exc.outcome) from exc


def orca_address(value: str) -> str:
    try:
        return orca_transport.parse_orca_target(value)["canonical"]
    except orca_transport.OrcaError as exc:
        _raise_orca_error(exc)
        raise AssertionError("unreachable")


def dsh_host_address() -> str | None:
    values = [os.environ[key] for key in ("DSH_SESSION_ID", "GRU_DSH_SESSION_ID") if key in os.environ]
    if not values:
        return None
    if len(set(values)) != 1:
        raise PeerError("DSH_SESSION_ID and GRU_DSH_SESSION_ID conflict", EXIT_TARGET, outcome="not_sent")
    return dsh_address(f"dsh:{values[0]}")


def auto_sender() -> str:
    codex_id = os.environ.get("CODEX_THREAD_ID") or os.environ.get("CODEX_SESSION_ID")
    claude_id = os.environ.get("CLAUDE_CODE_SESSION_ID")
    claude_name = os.environ.get("CLAUDE_CODE_SESSION_NAME")
    agy_id = os.environ.get("ANTIGRAVITY_CONVERSATION_ID")
    has_codex = bool(codex_id)
    has_claude = bool(claude_id or claude_name)
    has_agy = bool(agy_id)
    dsh = dsh_host_address()
    if sum((has_codex, has_claude, has_agy, bool(dsh))) > 1:
        raise PeerError(
            "multiple host session identities (Claude/Codex/Antigravity/DSH) are present; "
            "pass an explicit --from address instead of guessing the current host",
            EXIT_TARGET,
            outcome="not_sent",
            next_command="peer.py send <target> --from <your-address> --message '...'",
        )
    if codex_id:
        return f"codex:{codex_id}"
    if claude_id:
        return f"claude-session:{claude_id}"
    if claude_name:
        return f"claude:{claude_name}"
    if agy_id:
        try:
            return f"antigravity:{uuid.UUID(agy_id)}"
        except ValueError:
            return f"antigravity:{agy_id}"
    return dsh or "local-script"


def auto_reply_address(sender: str) -> str | None:
    """Envelope `from` value, chosen so BOTH routes can resolve it.

    The receiving agent may never have loaded this Skill. All it has is the host's
    own instruction — "to reply, copy `from` into `to`" — and the official tools,
    which resolve host-native forms (`uds:<socket>`, bare name) but NOT
    `claude:<session-uuid>`. Feeding them a UUID yields `No agent named ... is
    reachable`, which reads like "that peer does not exist" and stops them: the
    official list shows `name [ref]` whose ref is not a UUID prefix, so they cannot
    map it back by eye either. What is left to the recipient is to identify the
    sender from the message body and reply to its listed name, or to install this
    Skill so peer.py resolves the UUID -- neither of which the envelope or the error
    points at, and both worse than the producer emitting an address that already
    works. Recovery from the handle alone is what does not exist.

    `uds:<socket>` is the verified intersection — the official tools accept it (it
    is what the host itself puts in `from`), and `resolve_claude` matches it against
    `messagingSocketPath`.
    """
    codex_id = os.environ.get("CODEX_THREAD_ID") or os.environ.get("CODEX_SESSION_ID")
    if codex_id:
        # Official Claude tools cannot reach a Codex thread by any address, so there
        # is no intersection to pick; peer.py is the only way back either way.
        return sender if sender != "local-script" else None
    if (
        antigravity_transport.is_antigravity_target(sender)
        or dsh_transport.is_dsh_target(sender)
        or orca_transport.is_orca_target(sender)
    ):
        return sender
    socket_path = os.environ.get("CLAUDE_CODE_MESSAGING_SOCKET")
    if socket_path:
        return f"uds:{socket_path}"
    return sender if sender != "local-script" else None


def current_address(
    claude_home: Path,
    codex_home: Path,
    antigravity_home: Path | None = None,
) -> str:
    """Return an exact address for the current hosted session or fail loudly."""
    del antigravity_home  # Antigravity self-identity comes from ANTIGRAVITY_CONVERSATION_ID
    codex_id = os.environ.get("CODEX_THREAD_ID") or os.environ.get("CODEX_SESSION_ID")
    claude_id = os.environ.get("CLAUDE_CODE_SESSION_ID")
    claude_name = os.environ.get("CLAUDE_CODE_SESSION_NAME")
    agy_id = os.environ.get("ANTIGRAVITY_CONVERSATION_ID")
    has_claude = bool(claude_id or claude_name)
    has_codex = bool(codex_id)
    has_agy = bool(agy_id)
    dsh = dsh_host_address()
    if sum((has_codex, has_claude, has_agy, bool(dsh))) > 1:
        if has_codex and has_claude and not has_agy and dsh is None:
            raise PeerError(
                "both Claude and Codex session identities are present; pass an explicit "
                "reply address instead of guessing the current host",
                EXIT_TARGET,
            )
        raise PeerError(
            "multiple host session identities (Claude/Codex/Antigravity/DSH) are present; "
            "pass an explicit reply address or --actor instead of guessing the current host",
            EXIT_TARGET,
        )
    if codex_id:
        thread_id = resolve_codex(f"codex:{codex_id}", codex_home)
        return f"codex:{thread_id}"

    if claude_id:
        try:
            return f"claude-session:{uuid.UUID(claude_id)}"
        except ValueError as exc:
            raise PeerError(
                "CLAUDE_CODE_SESSION_ID is not a UUID; pass an explicit reply address",
                EXIT_TARGET,
            ) from exc

    if claude_name:
        entries = claude_registry(claude_home)
        entry = _select_claude(f"claude:{claude_name}", entries)
        return claude_discovery_address(entry, entries)

    if agy_id:
        try:
            return f"antigravity:{uuid.UUID(agy_id)}"
        except ValueError as exc:
            raise PeerError(
                "ANTIGRAVITY_CONVERSATION_ID is not a UUID; pass an explicit reply address",
                EXIT_TARGET,
            ) from exc

    if dsh is not None:
        return dsh
    raise PeerError(
        "current host did not expose a Claude, Codex, Antigravity, or DSH session identity; "
        "pass an explicit reply address",
        EXIT_TARGET,
    )


def safe_attr(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace('"', "&quot;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def validate_body(body: str) -> None:
    if not body.strip():
        raise PeerError("message is empty", EXIT_USAGE)
    lowered = body.lower()
    if "</peer-message" in lowered or "</cross-session-message" in lowered:
        raise PeerError("message contains a reserved closing tag", EXIT_USAGE)


def codex_envelope(body: str, sender: str, reply_to: str | None, message_id: str) -> str:
    validate_body(body)
    reply = f' reply-to="{safe_attr(reply_to)}"' if reply_to else ""
    return (
        f'<peer-message protocol="1" message-id="{message_id}" '
        f'from="{safe_attr(sender)}"{reply}>\n'
        f"{coordination.CODEX_ADVISORY_PREFIX}{body}\n</peer-message>"
    )


def claude_envelope(body: str, sender: str, reply_to: str | None, message_id: str) -> str:
    validate_body(body)
    hint = ""
    # `from` is cast for immediate use: a socket path is a locator built on a pid, and
    # pids get reused. `from-name` may be a display name, which is mutable and can
    # collide. Neither survives archival, so when the canonical session id is in
    # neither field, carry it too -- the body's first line is the only room the host's
    # fixed attribute set leaves. Cast for use, store the canonical.
    canonical = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if canonical and canonical not in f"{reply_to or ''}{sender}":
        hint = f" [from-session: {canonical}]"
    # Typed Claude keys and cross-product addresses also need the script hint.
    if reply_to and antigravity_transport.is_antigravity_target(reply_to):
        try:
            reply_to = antigravity_transport.canonical_antigravity_address(reply_to)
        except antigravity_transport.AntigravityError:
            pass
    if reply_to and reply_to.startswith(("codex:", "antigravity:", "claude-session:", "claude-pid:", "dsh:", "orca:")):
        hint = f" [reply: peer.py send {reply_to}]"
    reply = f' from="{safe_attr(reply_to)}"' if reply_to else ""
    return (
        f'<cross-session-message{reply} from-name="{safe_attr(sender)}">\n'
        f'[peer-message-id: {message_id}]{hint}\n{body}\n</cross-session-message>'
    )


def normalize_claude_reply(
    sender: str, reply_to: str | None, claude_home: Path
) -> tuple[str, str | None]:
    """Put the reply address through the same resolution the target already gets.

    `send_claude` normalizes the TARGET (`resolve_claude` above) but historically not
    the REPLY address, and the reply address is the one the recipient is told to copy
    into `to`. Every remaining way to ship an unusable `from` came from that asymmetry:
    the socket env var being absent, a caller passing `whoami` output through
    `--reply-to` exactly as the docs said to, or only a session name being set. Fixing
    it at the source of the address rather than at each of those three sites is what
    makes the guarantee hold regardless of how the address arrived.

    Typed identity keys match only their declared field; legacy `resolve_claude`
    inputs match a needle against
    {pid, name, sessionId, messagingSocketPath}, so a `claude:<uuid>` finds its own
    registry row, and the officially-resolvable socket and bare name are both on it.
    Unresolvable addresses are left alone -- `claude_envelope` states the route in the
    body instead, the same fallback the Codex branch uses.
    """
    if not reply_to or not reply_to.startswith(("claude:", "claude-session:", "claude-pid:")):
        return sender, reply_to
    try:
        # Not require_live=False: the sender is this process, so being alive is a
        # given, and relaxing it can match a stale row carrying the same session id.
        entry = resolve_claude(reply_to, claude_home)
    except PeerError:
        return sender, reply_to
    socket_path = entry.get("messagingSocketPath")
    if not isinstance(socket_path, str) or not socket_path:
        return sender, reply_to
    name = entry.get("name")
    if isinstance(name, str) and name:
        # The official schema documents the bare name as the address; `from-name` is
        # where a recipient looks for it.
        sender = name
    return sender, f"uds:{socket_path}"


def send_claude(
    target: str,
    body: str,
    sender: str,
    reply_to: str | None,
    message_id: str,
    claude_home: Path,
) -> dict[str, Any]:
    entry = resolve_claude(target, claude_home)
    socket_path = entry.get("messagingSocketPath")
    if not entry["socketExists"] or not isinstance(socket_path, str):
        raise PeerError(
            f"Claude target {entry.get('name') or entry['pid']} has no live inbox socket",
            EXIT_TARGET,
        )
    sender, reply_to = normalize_claude_reply(sender, reply_to, claude_home)
    token = claude_token(entry, claude_home)
    frame = {
        "msgV": 1,
        "msg_id": message_id,
        "type": "user",
        "message": {
            "role": "user",
            "content": claude_envelope(body, sender, reply_to, message_id),
        },
        "priority": "next",
    }
    payload = (
        json.dumps({"type": "auth", "token": token})
        + "\n"
        + json.dumps(frame, ensure_ascii=False)
        + "\n"
    ).encode("utf-8")
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    client.settimeout(5)
    try:
        client.connect(socket_path)
        client.sendall(payload)
    except OSError as exc:
        raise PeerError(f"Claude UDS delivery failed: {exc}") from exc
    finally:
        client.close()
    receipt_target = (target if claude_identity_key(target) else
                      f"claude:{entry.get('name') or entry['pid']}")
    return {
        "provider": "claude",
        "target": receipt_target,
        "target_id": entry.get("sessionId"),
        "message_id": message_id,
        "transport_status": "accepted",
        "provenance_boundary": "claude_cross_session",
        "bytes_sent": len(payload),
        "resolved": {
            "address": receipt_target,
            "id": entry.get("sessionId"),
            "name": entry.get("name"),
            "cwd": entry.get("cwd"),
            "status": entry.get("status"),
            "alive": entry["alive"],
        },
    }


def send_codex(
    target: str,
    body: str,
    sender: str,
    reply_to: str | None,
    message_id: str,
    codex_home: Path,
    delivery: str = "live",
) -> dict[str, Any]:
    entry = resolve_codex_entry(target, codex_home, reject_archived=True)
    thread_id = entry["id"]
    envelope = codex_envelope(body, sender, reply_to, message_id)
    live_result = None
    queue_reason = "explicit_queued_delivery"
    if delivery in ("live", "live-steer"):
        if not shutil.which("uv"):
            raise PeerError("live Codex delivery requires uv; no message sent", outcome="not_sent")
        request = {"thread_id": thread_id, "envelope": envelope,
                   "socket_path": str(codex_home / "app-server-control" /
                                      "app-server-control.sock"),
                   "precise": delivery == "live-steer"}
        try:
            completed = subprocess.run(
                ["uv", "run", "--script", str(Path(__file__).with_name("codex_live.py"))],
                input=json.dumps(request), capture_output=True, text=True,
                encoding="utf-8", timeout=30, check=False,
            )
        except OSError as exc:
            raise PeerError(f"live adapter could not start: {exc}", outcome="not_sent") from exc
        except subprocess.TimeoutExpired as exc:
            raise PeerError("live adapter timed out; delivery unknown; do not resend") from exc
        try:
            live_result = json_object(completed.stdout, "live adapter receipt")
        except PeerError as exc:
            raise PeerError("live adapter receipt unavailable; delivery unknown; do not resend") from exc
        if completed.returncode != 0 or live_result.get("status") != "accepted":
            outcome = live_result.get("outcome")
            reason_code = live_result.get("reason_code")
            raise PeerError(f"live Codex delivery failed: {live_result.get('error', completed.stderr.strip())}",
                            outcome="not_sent" if outcome == "not_sent" else "unknown",
                            reason_code=reason_code if isinstance(reason_code, str) else None)
        if live_result.get("route") in ("app_server_tool_output", "app_server_steer"):
            return {"provider": "codex", "target": f"codex:{thread_id}",
                    "target_id": thread_id, "message_id": message_id,
                    "transport_status": "accepted", "provenance_boundary": "advisory_text_only",
                    **live_result, "resolved": {"address": f"codex:{thread_id}", **entry}}
        if live_result.get("route") != "queue" or live_result.get("reason") != "target_not_loaded":
            raise PeerError("unexpected live adapter route; delivery unknown; do not resend")
        queue_reason = "target_not_loaded"
    elif delivery != "queued":
        raise PeerError("Codex delivery must be live or queued", EXIT_USAGE)
    try:
        completed = subprocess.run(
            ["codex", "queue", "--thread", thread_id, "--message", envelope],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        outcome = (
            "not_sent"
            if isinstance(exc, FileNotFoundError)
            and exc.errno == errno.ENOENT
            and exc.filename == "codex"
            else None
        )
        raise PeerError(f"codex queue could not run: {exc}", outcome=outcome) from exc
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()
        raise PeerError(f"codex queue rejected {thread_id!r}: {detail}")
    return {
        "provider": "codex",
        "target": f"codex:{thread_id}",
        "target_id": thread_id,
        "message_id": message_id,
        "transport_status": "accepted",
        "route": "queue",
        "queue_reason": queue_reason,
        "provenance_boundary": "advisory_text_only",
        "command_output": completed.stdout.strip(),
        "resolved": {
            "address": f"codex:{thread_id}",
            "id": thread_id,
            "name": entry.get("name"),
            "cwd": entry.get("cwd"),
            "archived": entry.get("archived"),
        },
    }


def send_antigravity(
    target: str,
    body: str,
    sender: str,
    reply_to: str | None,
    message_id: str,
    antigravity_home: Path,
    state_dir: Path,
    *,
    delivery: str = "auto",
    timeout_seconds: float = antigravity_transport.DEFAULT_ANTIGRAVITY_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    if delivery not in ANTIGRAVITY_DELIVERY_MODES:
        raise PeerError(
            f"Antigravity delivery must be one of {', '.join(ANTIGRAVITY_DELIVERY_MODES)}",
            EXIT_USAGE,
            outcome="not_sent",
        )
    if antigravity_transport.is_antigravity_target(sender):
        try:
            sender = antigravity_transport.canonical_antigravity_address(
                sender, antigravity_home=antigravity_home
            )
        except antigravity_transport.AntigravityError as exc:
            _raise_antigravity_error(exc)
    if reply_to and antigravity_transport.is_antigravity_target(reply_to):
        try:
            reply_to = antigravity_transport.canonical_antigravity_address(
                reply_to, antigravity_home=antigravity_home
            )
        except antigravity_transport.AntigravityError as exc:
            _raise_antigravity_error(exc)
    try:
        entry = antigravity_transport.resolve_conversation(
            target, antigravity_home, reject_unavailable=True, require_catalog=True
        )
    except antigravity_transport.AntigravityError as exc:
        _raise_antigravity_error(exc)
    conversation_id = entry["id"]
    address = entry["address"]
    state = entry["status"]
    envelope = codex_envelope(body, sender, reply_to, message_id)
    resolved = {
        "address": address,
        "id": conversation_id,
        "title": entry.get("title"),
        "cwd": entry.get("cwd"),
        "status": state,
        "alive": entry.get("alive"),
        "lock_held": entry.get("lock_held"),
    }

    if delivery == "queued":
        queue_reason = "explicit_queued_delivery"
        use_queue = True
    elif state == "idle":
        queue_reason = None
        use_queue = False
    elif delivery == "auto":
        queue_reason = (
            "target_busy"
            if state == "running"
            else ("target_attached_tui" if state == "attached_tui" else f"target_{state}")
        )
        use_queue = True
    else:
        reason_code = "target_busy" if state == "running" else "target_attached_tui"
        raise PeerError(
            f"Antigravity target {address} is {state}; refusing direct `agy -p` resume "
            "to prevent overwriting live conversation state (use --antigravity-delivery auto or queued)",
            EXIT_TRANSPORT,
            outcome="not_sent",
            reason_code=reason_code,
            next_command=f"peer.py send {shlex.quote(address)} --antigravity-delivery queued --message '...'",
        )

    if use_queue:
        try:
            queued = antigravity_transport.enqueue_inbox(
                state_dir,
                conversation_id,
                message_id=message_id,
                sender=sender,
                reply_to=reply_to,
                envelope=envelope,
                queue_reason=queue_reason or "queued",
            )
        except (antigravity_transport.AntigravityError, OSError) as exc:
            raise PeerError(
                f"Antigravity inbox queue write failed: {exc}",
                EXIT_TRANSPORT,
                outcome="unknown",
            ) from exc
        return {
            "provider": "antigravity",
            "target": address,
            "target_id": conversation_id,
            "message_id": message_id,
            "transport_status": "accepted",
            "route": "antigravity_inbox_queue",
            "queue_reason": queue_reason,
            "inbox_path": queued["path"],
            "provenance_boundary": "advisory_text_only",
            "resolved": resolved,
        }

    try:
        resumed = antigravity_transport.send_agy_resume(
            conversation_id,
            envelope,
            antigravity_home,
            timeout_seconds=timeout_seconds,
            cwd=entry.get("cwd"),
        )
    except antigravity_transport.AntigravityError as exc:
        _raise_antigravity_error(exc)
    return {
        "provider": "antigravity",
        "target": address,
        "target_id": conversation_id,
        "message_id": message_id,
        "transport_status": "accepted",
        "provenance_boundary": "advisory_text_only",
        **resumed,
        "resolved": resolved,
    }


def send_dsh(
    target: str, body: str, sender: str, reply_to: str | None, message_id: str,
    state_dir: Path, thread_id: str | None = None,
) -> dict[str, Any]:
    dsh_address(target, state_dir)
    endpoint_id = dsh_transport.parse_dsh_id(target)
    envelope = codex_envelope(body, sender, reply_to, message_id)
    meta = coordination.native_coordination_metadata(body) or {}
    correlation = standalone_in_reply_to(body)
    now = time.time()
    record = {
        "v": 1, "message_id": message_id, "sender": sender, "reply_to": reply_to,
        "envelope": envelope, "kind": meta.get("kind", "notice"), "topic": meta.get("topic"),
        "in_reply_to": correlation, "thread_id": thread_id or correlation or message_id,
        "created_at_ms": int(now * 1000), "received_at": coordination.iso(now),
    }
    if not valid_dsh_record(record):
        raise PeerError("DSH message cannot be represented as a complete peer envelope",
                        EXIT_USAGE, outcome="not_sent")
    try:
        inbox = dsh_transport.enqueue_inbox(state_dir, endpoint_id, record)
    except dsh_transport.DshRecordTooLarge as exc:
        raise PeerError(str(exc), EXIT_USAGE, outcome="not_sent") from exc
    except (dsh_transport.DshError, OSError) as exc:
        raise PeerError(f"DSH inbox queue write failed: {exc}", EXIT_TRANSPORT, outcome="unknown") from exc
    return {
        "provider": "dsh", "target": target, "target_id": endpoint_id,
        "message_id": message_id, "transport_status": "accepted",
        "delivery_status": "accepted_durable_inbox", "route": "dsh_inbox_queue",
        "inbox_path": str(inbox), "provenance_boundary": "advisory_text_only",
    }


def send_orca(
    target: str,
    body: str,
    sender: str,
    message_id: str,
    *,
    kind: str = "notice",
    topic: str | None = None,
    orca_bin: str | Path | None = None,
    orca_type: str | None = None,
    orca_priority: str = "normal",
    orca_subject: str | None = None,
    orca_chat: str | None = None,
    orca_on: str | None = None,
    orca_on_client: str | None = None,
    orca_run: str | None = None,
    orca_thread_id: str | None = None,
) -> dict[str, Any]:
    try:
        return orca_transport.send_message(
            target,
            body,
            sender,
            message_id=message_id,
            kind=kind,
            topic=topic,
            orca_type=orca_type,
            priority=orca_priority,
            subject=orca_subject,
            chat=orca_chat,
            on_server=orca_on,
            on_client=orca_on_client,
            run_id=orca_run,
            thread_id=orca_thread_id,
            orca_bin=orca_bin,
        )
    except orca_transport.OrcaError as exc:
        _raise_orca_error(exc)
        raise AssertionError("unreachable")


def claude_homes(primary: Path) -> list[Path]:
    homes = {primary.resolve(), (Path.home() / ".claude").resolve()}
    profile_roots = {Path.home() / ".claude-profiles"}
    if primary.parent.name == ".claude-profiles":
        profile_roots.add(primary.parent)
    else:
        profile_roots.add(primary.parent / ".claude-profiles")
    for profiles in profile_roots:
        if profiles.is_dir():
            homes.update(path.resolve() for path in profiles.iterdir() if path.is_dir())
    return sorted(homes)


def verify_claude(target: str, message_id: str, claude_home: Path) -> dict[str, Any] | None:
    try:
        entry = resolve_claude(target, claude_home, require_live=False)
    except PeerError as resolution_error:
        identity = claude_identity_key(target)
        needle = (identity[1] if identity and identity[0] == "sessionId" else
                  target.removeprefix("claude:").removeprefix("uds:"))
        try:
            session_id = str(uuid.UUID(needle))
        except ValueError:
            raise resolution_error
        entry = {"sessionId": session_id}
    session_id = entry.get("sessionId")
    cwd = entry.get("cwd")
    if not isinstance(session_id, str) or not session_id:
        return None
    transcripts: set[Path] = set()
    for home in claude_homes(claude_home):
        projects = home / "projects"
        if isinstance(cwd, str) and cwd:
            direct = projects / cwd.replace("/", "-") / f"{session_id}.jsonl"
            if direct.is_file():
                transcripts.add(direct)
        if projects.is_dir():
            transcripts.update(projects.glob(f"*/{session_id}.jsonl"))
    read_errors: list[str] = []
    for transcript in sorted(transcripts):
        try:
            with transcript.open(encoding="utf-8") as handle:
                for line_number, raw in enumerate(handle, start=1):
                    if message_id not in raw:
                        continue
                    try:
                        record = json.loads(raw)
                    except json.JSONDecodeError as exc:
                        read_errors.append(f"{transcript}:{line_number}: {exc}")
                        continue
                    if record.get("type") == "queue-operation" and record.get("operation") == "enqueue":
                        return {
                            "provider": "claude",
                            "delivery_status": "verified_enqueued",
                            "message_id": message_id,
                            "evidence": str(transcript),
                            "line": line_number,
                        }
        except OSError as exc:
            read_errors.append(f"{transcript}: {exc}")
    if read_errors:
        raise PeerError(
            "Claude delivery evidence read/parse failure: " + "; ".join(read_errors)
        )
    return None


def verify_codex(target: str, message_id: str, codex_home: Path) -> dict[str, Any] | None:
    thread_id = resolve_codex(target, codex_home)
    read_errors: list[str] = []
    queue_db = versioned_db(codex_home, "queue")
    if queue_db:
        try:
            with sqlite_ro(queue_db) as connection:
                row = connection.execute(
                    "SELECT id FROM queued_items WHERE thread_id = ? "
                    "AND instr(payload_json, ?) > 0 LIMIT 1",
                    (thread_id, message_id),
                ).fetchone()
                if row:
                    return {
                        "provider": "codex",
                        "delivery_status": "verified_queued",
                        "message_id": message_id,
                        "evidence": str(queue_db),
                        "queue_item_id": row[0],
                    }
        except sqlite3.Error as exc:
            read_errors.append(f"{queue_db.name}: {exc}")
    history_db = versioned_db(codex_home, "thread_history")
    if history_db:
        try:
            with sqlite_ro(history_db) as connection:
                row = connection.execute(
                    "SELECT turn_id, item_id, rollout_ordinal FROM thread_items "
                    "WHERE thread_id = ? AND (item_type = 'userMessage' OR "
                    "(item_type = 'functionCallOutput' AND "
                    "json_extract(item_json, '$.namespace') = 'peer_message' AND "
                    "json_extract(item_json, '$.name') = 'delivery')) "
                    "AND instr(item_json, ?) > 0 ORDER BY rollout_ordinal DESC LIMIT 1",
                    (thread_id, message_id),
                ).fetchone()
                if row:
                    return {
                        "provider": "codex",
                        "delivery_status": "verified_in_thread_history",
                        "message_id": message_id,
                        "evidence": str(history_db),
                        "turn_id": row[0],
                        "item_id": row[1],
                        "rollout_ordinal": row[2],
                    }
        except sqlite3.Error as exc:
            read_errors.append(f"{history_db.name}: {exc}")
    if read_errors:
        raise PeerError(
            "Codex delivery evidence schema/read failure: " + "; ".join(read_errors)
        )
    return None


def verify_antigravity(
    target: str,
    message_id: str,
    antigravity_home: Path,
    state_dir: Path | None = None,
) -> dict[str, Any] | None:
    try:
        conversation_id = antigravity_transport.parse_antigravity_id(
            target, antigravity_home=antigravity_home
        )
    except antigravity_transport.AntigravityError as exc:
        _raise_antigravity_error(exc)

    read_errors: list[str] = []
    try:
        for source_path, line_number, record, content in antigravity_transport.iter_transcript_records(
            antigravity_home, conversation_id
        ):
            if not content or message_id not in content:
                continue
            source = record.get("source")
            rec_type = record.get("type")
            if source == "USER_EXPLICIT" and rec_type == "USER_INPUT":
                payload = antigravity_transport.unwrap_user_request(content)
            elif source in ("SYSTEM", "SYSTEM_SDK") and rec_type == "SYSTEM_MESSAGE":
                payload = antigravity_transport.extract_system_message_payload(content)
            else:
                continue
            matched = False
            for candidate_envelope in _extract_peer_envelopes(payload):
                parsed = parse_codex_envelope(candidate_envelope)
                if parsed is not None and parsed["message_id"] == message_id:
                    matched = True
                    break
            if matched:
                return {
                    "provider": "antigravity",
                    "delivery_status": "verified_in_transcript",
                    "message_id": message_id,
                    "evidence": str(source_path),
                    "line": line_number,
                    "step_index": record.get("step_index"),
                    "source": source,
                    "type": rec_type,
                }
    except (antigravity_transport.AntigravityError, OSError) as exc:
        read_errors.append(str(exc))

    if state_dir is not None:
        try:
            inbox = antigravity_transport.read_inbox(state_dir, conversation_id, include_drained=True)
            for item in inbox["items"]:
                if item.get("message_id") == message_id:
                    return {
                        "provider": "antigravity",
                        "delivery_status": "verified_queued",
                        "message_id": message_id,
                        "evidence": inbox["path"],
                        "line": item["line"],
                        "drained": item["drained"],
                    }
        except (antigravity_transport.AntigravityError, OSError) as exc:
            read_errors.append(str(exc))

    if read_errors:
        raise PeerError(
            "Antigravity delivery evidence read/parse failure: " + "; ".join(read_errors)
        )
    return None


def valid_dsh_record(record: dict[str, Any]) -> bool:
    parsed = parse_codex_envelope(record["envelope"])
    return parsed is not None and all(
        key in record and parsed[key] == record[key] for key in ("message_id", "sender", "reply_to")
    ) and record.get("in_reply_to") == standalone_in_reply_to(parsed["body"])


def read_dsh_inbox(state_dir: Path, target: str, *, include_drained: bool = False,
                   ack: bool = False) -> dict[str, Any]:
    dsh_address(target)
    try:
        return dsh_transport.read_inbox(
            state_dir, dsh_transport.parse_dsh_id(target), include_drained=include_drained, ack=ack,
            validate_record=valid_dsh_record,
        )
    except (dsh_transport.DshError, OSError) as exc:
        raise PeerError(f"DSH inbox read failure: {exc}", EXIT_TRANSPORT) from exc


def verify(
    target: str,
    message_id: str,
    claude_home: Path,
    codex_home: Path,
    antigravity_home: Path | None = None,
    state_dir: Path | None = None,
    orca_bin: str | Path | None = None,
) -> dict[str, Any] | None:
    if orca_transport.is_orca_target(target):
        try:
            return orca_transport.verify_message(target, message_id, orca_bin=orca_bin)
        except orca_transport.OrcaError as exc:
            _raise_orca_error(exc)
    if dsh_transport.is_dsh_target(target):
        snapshot = read_dsh_inbox(state_dir or coordination.default_root(), target, include_drained=True)
        for item in snapshot["items"]:
            if item["message_id"] == message_id:
                return {"provider": "dsh", "delivery_status": "verified_queued", "message_id": message_id,
                        "evidence": snapshot["path"], "line": item["line"], "drained": item["drained"]}
        return None
    if antigravity_transport.is_antigravity_target(target):
        return verify_antigravity(
            target,
            message_id,
            antigravity_home or default_antigravity_home(),
            state_dir=state_dir,
        )
    if target.startswith("codex:"):
        return verify_codex(target, message_id, codex_home)
    return verify_claude(target, message_id, claude_home)


def requested_codex_wrapper(envelope: str, message_id: str) -> bool:
    """Identify malformed requested wrappers, without admitting quoted examples."""
    header = envelope.split("\n", 1)[0]
    if not re.match(r"<peer-message(?:\s|>)", header):
        return False
    quoted = re.search(r'''\bmessage-id\s*=\s*(["'])(.*?)\1''', header)
    if quoted and quoted.group(2) == message_id:
        return True
    return bool(re.search(
        r'''\bmessage-id\s*=\s*["']?''' + re.escape(message_id) + r'''(?=[\s>]|$)''',
        header,
    ))


def inspect_history_texts(raw: str, item_type: str, label: str) -> list[str]:
    """Apply the inspection schema boundary before the existing history decoder."""
    value = json_object(raw, label)
    if item_type == "userMessage":
        if value.get("type") not in ("message", "userMessage"):
            raise PeerError(f"{label} has unsupported user-message schema")
    elif value.get("type") != "functionCallOutput":
        raise PeerError(f"{label} has unsupported function-output schema")
    return codex_history_texts(raw, label)


def inspect_inbound(target: str, message_id: str, codex_home: Path) -> dict[str, Any]:
    """Read one own-ID envelope from independent read-only store snapshots."""
    # Validate even direct callers before discovery or opening any store.
    try:
        target = inbound_target(target)
        message_id = reply_message_id(message_id)
    except argparse.ArgumentTypeError as exc:
        raise PeerError(str(exc), EXIT_USAGE) from exc
    thread_id = target.removeprefix("codex:")
    message: dict[str, Any] | None = None
    evidence: list[dict[str, Any]] = []
    stores: list[dict[str, Any]] = []
    errors: list[str] = []

    for prefix, kind in (("queue", "codex_queue"),
                         ("thread_history", "codex_thread_history")):
        store: dict[str, Any] = {
            "kind": kind,
            "path": None,
            "availability": "absent",
            "read_status": "not_available",
            "candidate_records_examined": 0,
        }
        stores.append(store)
        try:
            path = versioned_db(codex_home, prefix)
            if path is None:
                continue
            store.update(path=str(path), availability="present")
            with closing(sqlite_ro(path)) as connection:
                if prefix == "queue":
                    rows = connection.execute(
                        "SELECT id, payload_json, queue_order FROM queued_items "
                        "WHERE thread_id = ? AND instr(payload_json, ?) > 0 "
                        "ORDER BY queue_order, id",
                        (thread_id, message_id),
                    ).fetchall()
                else:
                    # Scope to the exact inbox and ID before JSON decoding. Other
                    # function namespaces are excluded by the existing decoder.
                    rows = connection.execute(
                        "SELECT turn_id, item_id, rollout_ordinal, item_json, item_type "
                        "FROM thread_items WHERE thread_id = ? AND instr(item_json, ?) > 0 "
                        "AND item_type IN ('userMessage', 'functionCallOutput') "
                        "ORDER BY rollout_ordinal, item_id",
                        (thread_id, message_id),
                    ).fetchall()
                for row in rows:
                    store["candidate_records_examined"] += 1
                    native_carrier = False
                    if prefix == "queue":
                        label = f"{path.name}:queued_items:{row['id']}"
                        texts = codex_queue_texts(row["payload_json"], label)
                        location = {
                            "kind": kind, "path": str(path),
                            "queue_item_id": row["id"], "queue_order": row["queue_order"],
                        }
                    else:
                        label = f"{path.name}:thread_items:{row['item_id']}"
                        texts = inspect_history_texts(row["item_json"], row["item_type"], label)
                        record = json_object(row["item_json"], label)
                        native_carrier = (row["item_type"] == "functionCallOutput"
                                          and record.get("namespace") == "codex_tui"
                                          and record.get("name") == "send_message_to_thread")
                        location = {
                            "kind": kind, "path": str(path), "turn_id": row["turn_id"],
                            "item_id": row["item_id"], "rollout_ordinal": row["rollout_ordinal"],
                        }
                    for text in texts:
                        if not text.strip():
                            raise PeerError(f"{label} contains empty text")
                        parsed = parse_codex_envelope(text)
                        if parsed is None and native_carrier:
                            parsed = parse_native_coordination_envelope(text)
                        if parsed is None:
                            if requested_codex_wrapper(text, message_id):
                                raise PeerError(f"{label} has a malformed requested peer envelope")
                            continue
                        if parsed["message_id"] != message_id:
                            continue
                        if (parsed["envelope_type"] == "native-coordination"
                                and coordination.native_coordination_metadata(text)["target"] != target):
                            raise PeerError(f"{label}: native recipient does not match selected thread")
                        if message is not None and message["envelope"] != text:
                            raise PeerError(
                                f"{label}: conflicting inbound payloads share message id "
                                f"{message_id!r}"
                            )
                        message = {key: value for key, value in parsed.items() if key != "body"}
                        evidence.append(dict(location))
            store["read_status"] = "read"
        except (PeerError, sqlite3.Error, OSError, TypeError, ValueError) as exc:
            error = f"{kind} inspection schema/read/integrity failure: {exc}"
            store.update(read_status="error", error=error)
            errors.append(error)

    if errors:
        status = "read_or_integrity_error"
        message, evidence = None, []
    elif message is not None:
        status = "found"
    elif any(store["read_status"] == "read" for store in stores):
        status = "not_found_in_snapshot"
    else:
        status = "unknown_no_evidence_store"
    return {
        "target": target,
        "message_id": message_id,
        "inspection_status": status,
        "message_count": int(message is not None),
        "message": message,
        "evidence": evidence,
        "evidence_stores": stores,
        "errors": errors,
        "trust_boundary": INBOUND_TRUST_BOUNDARY,
        "snapshot_consistency": "independent_store_reads",
    }


def cmd_inspect_inbound(args: argparse.Namespace) -> int:
    result = inspect_inbound(args.target, args.message_id, args.codex_home)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    else:
        print(f"{result['inspection_status']}: {result['target']} message-id={result['message_id']}")
        print(result["trust_boundary"])
        print("snapshot_consistency: independent_store_reads")
        for store in result["evidence_stores"]:
            print(f"{store['kind']}: {store['read_status']} ({store['path']})")
        if result["message"] is not None:
            print(result["message"]["envelope"])
        for error in result["errors"]:
            print(f"error: {error}", file=sys.stderr)
    return {
        "found": 0,
        "not_found_in_snapshot": EXIT_NO_REPLIES,
        "unknown_no_evidence_store": EXIT_UNVERIFIED,
        "read_or_integrity_error": EXIT_TRANSPORT,
    }[result["inspection_status"]]


def add_reply_candidate(
    replies: dict[str, dict[str, Any]],
    parsed: dict[str, Any] | None,
    original_message_id: str,
    evidence: dict[str, Any],
    evidence_rank: int,
    observed_order: int,
) -> None:
    if (
        not parsed
        or parsed["in_reply_to"] != original_message_id
        or parsed["reply_id"] == original_message_id
    ):
        return
    reply_id = parsed["reply_id"]
    candidate = dict(parsed)
    candidate["evidence"] = evidence
    candidate["_evidence_rank"] = evidence_rank
    candidate["_observed_order"] = observed_order
    previous = replies.get(reply_id)
    if previous is None:
        replies[reply_id] = candidate
        return
    if previous["envelope"] != candidate["envelope"]:
        raise PeerError(
            f"conflicting reply payloads share message id {reply_id!r}; "
            "refusing to hide the conflict"
        )
    previous_key = (previous["_evidence_rank"], previous["_observed_order"])
    candidate_key = (evidence_rank, observed_order)
    if candidate_key > previous_key:
        replies[reply_id] = candidate


def finalize_reply_result(
    target: str,
    message_id: str,
    limit: int,
    replies: dict[str, dict[str, Any]],
    evidence_stores: list[dict[str, Any]],
) -> dict[str, Any]:
    ordered = sorted(
        replies.values(),
        key=lambda item: (item["_observed_order"], item["reply_id"]),
        reverse=True,
    )
    for item in ordered:
        item.pop("_evidence_rank", None)
        item.pop("_observed_order", None)
    reply_count = len(ordered)
    if not evidence_stores:
        status = "unknown_no_evidence_store"
    elif reply_count:
        status = "found"
    else:
        status = "no_replies"
    return {
        "target": target,
        "message_id": message_id,
        "reply_status": status,
        "reply_count": reply_count,
        "returned_count": min(reply_count, limit),
        "truncated": reply_count > limit,
        "replies": ordered[:limit],
        "evidence_stores": evidence_stores,
        "trust_boundary": REPLY_TRUST_BOUNDARY,
    }


def codex_replies(
    target: str, message_id: str, limit: int, codex_home: Path
) -> dict[str, Any]:
    thread_id = resolve_codex(target, codex_home)
    canonical_target = f"codex:{thread_id}"
    replies: dict[str, dict[str, Any]] = {}
    stores: list[dict[str, Any]] = []

    queue_db = versioned_db(codex_home, "queue")
    if queue_db:
        examined = 0
        try:
            with sqlite_ro(queue_db) as connection:
                rows = connection.execute(
                    "SELECT id, payload_json, queue_order, created_at_ms "
                    "FROM queued_items WHERE thread_id = ? AND instr(payload_json, ?) > 0 "
                    "ORDER BY queue_order DESC, id DESC",
                    (thread_id, message_id),
                ).fetchall()
                for row in rows:
                    examined += 1
                    label = f"{queue_db.name}:queued_items:{row['id']}"
                    for envelope in codex_queue_texts(row["payload_json"], label):
                        parsed = parse_reply_envelope(envelope)
                        add_reply_candidate(
                            replies,
                            parsed,
                            message_id,
                            {
                                "kind": "codex_queue",
                                "path": str(queue_db),
                                "queue_item_id": row["id"],
                                "queue_order": row["queue_order"],
                            },
                            1,
                            int(row["created_at_ms"]),
                        )
        except (sqlite3.Error, OSError, TypeError, ValueError) as exc:
            raise PeerError(f"Codex reply queue schema/read failure in {queue_db}: {exc}") from exc
        stores.append(
            {
                "kind": "codex_queue",
                "path": str(queue_db),
                "candidate_records_examined": examined,
            }
        )

    history_db = versioned_db(codex_home, "thread_history")
    if history_db:
        examined = 0
        try:
            with sqlite_ro(history_db) as connection:
                rows = connection.execute(
                    "SELECT turn_id, item_id, rollout_ordinal, created_at_ms, item_json "
                    "FROM thread_items WHERE thread_id = ? AND (item_type = 'userMessage' OR "
                    "(item_type = 'functionCallOutput' AND "
                    "json_extract(item_json, '$.namespace') = 'peer_message' AND "
                    "json_extract(item_json, '$.name') = 'delivery')) "
                    "AND instr(item_json, ?) > 0 "
                    "ORDER BY rollout_ordinal DESC, item_id DESC",
                    (thread_id, message_id),
                ).fetchall()
                for row in rows:
                    examined += 1
                    label = f"{history_db.name}:thread_items:{row['item_id']}"
                    for envelope in codex_history_texts(row["item_json"], label):
                        parsed = parse_reply_envelope(envelope)
                        add_reply_candidate(
                            replies,
                            parsed,
                            message_id,
                            {
                                "kind": "codex_thread_history",
                                "path": str(history_db),
                                "turn_id": row["turn_id"],
                                "item_id": row["item_id"],
                                "rollout_ordinal": row["rollout_ordinal"],
                            },
                            2,
                            int(row["created_at_ms"]),
                        )
        except (sqlite3.Error, OSError, TypeError, ValueError) as exc:
            raise PeerError(
                f"Codex reply history schema/read failure in {history_db}: {exc}"
            ) from exc
        stores.append(
            {
                "kind": "codex_thread_history",
                "path": str(history_db),
                "candidate_records_examined": examined,
            }
        )
    return finalize_reply_result(canonical_target, message_id, limit, replies, stores)


def claude_replies(
    target: str, message_id: str, limit: int, claude_home: Path
) -> dict[str, Any]:
    try:
        entry = resolve_claude(target, claude_home, require_live=False)
    except PeerError as resolution_error:
        identity = claude_identity_key(target)
        needle = (identity[1] if identity and identity[0] == "sessionId" else
                  target.removeprefix("claude:").removeprefix("uds:"))
        try:
            session_id = str(uuid.UUID(needle))
        except ValueError:
            raise resolution_error
        entry = {"sessionId": session_id}
    session_id = entry.get("sessionId")
    if not isinstance(session_id, str) or not session_id:
        raise PeerError(f"Claude inbox target {target!r} has no session id", EXIT_TARGET)
    canonical_target = f"claude:{session_id}"
    cwd = entry.get("cwd")
    transcripts: set[Path] = set()
    for home in claude_homes(claude_home):
        projects = home / "projects"
        if isinstance(cwd, str) and cwd:
            direct = projects / cwd.replace("/", "-") / f"{session_id}.jsonl"
            if direct.is_file():
                transcripts.add(direct)
        if projects.is_dir():
            transcripts.update(projects.glob(f"*/{session_id}.jsonl"))

    replies: dict[str, dict[str, Any]] = {}
    stores: list[dict[str, Any]] = []
    for transcript in sorted(transcripts):
        examined = 0
        try:
            with transcript.open(encoding="utf-8") as handle:
                for line_number, raw in enumerate(handle, start=1):
                    if not raw.strip():
                        continue
                    try:
                        record = json.loads(raw)
                    except json.JSONDecodeError as exc:
                        raise PeerError(
                            f"Claude reply transcript parse failure at "
                            f"{transcript}:{line_number}: {exc}"
                        ) from exc
                    if not isinstance(record, dict):
                        raise PeerError(
                            f"Claude reply transcript record at {transcript}:{line_number} "
                            "must be a JSON object"
                        )
                    if not (
                        record.get("type") == "queue-operation"
                        and record.get("operation") == "enqueue"
                    ):
                        continue
                    examined += 1
                    envelope = record.get("content")
                    if not isinstance(envelope, str):
                        raise PeerError(
                            f"Claude accepted enqueue at {transcript}:{line_number} "
                            "must contain string content"
                        )
                    parsed = parse_reply_envelope(envelope)
                    if parsed and parsed["envelope_type"] != "cross-session-message":
                        parsed = None
                    add_reply_candidate(
                        replies,
                        parsed,
                        message_id,
                        {
                            "kind": "claude_accepted_enqueue",
                            "path": str(transcript),
                            "line": line_number,
                        },
                        2,
                        line_number,
                    )
        except OSError as exc:
            raise PeerError(f"Claude reply transcript read failure in {transcript}: {exc}") from exc
        stores.append(
            {
                "kind": "claude_transcript",
                "path": str(transcript),
                "accepted_enqueue_records_examined": examined,
            }
        )
    return finalize_reply_result(canonical_target, message_id, limit, replies, stores)


def _extract_peer_envelopes(text: str) -> list[str]:
    """Return one full envelope or multiple peer-message envelopes joined by Stop hook."""
    if parse_codex_envelope(text) is not None:
        return [text]
    blocks = re.findall(
        r'<peer-message protocol="1" message-id="[^"\r\n]+" '
        r'from="[^"\r\n]+"(?: reply-to="[^"\r\n]+")?>\r?\n'
        r'.*?\r?\n</peer-message>',
        text,
        flags=re.DOTALL,
    )
    return blocks if blocks else [text]


def antigravity_replies(
    target: str,
    message_id: str,
    limit: int,
    antigravity_home: Path,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    try:
        conversation_id = antigravity_transport.parse_antigravity_id(
            target, antigravity_home=antigravity_home
        )
    except antigravity_transport.AntigravityError as exc:
        _raise_antigravity_error(exc)
    canonical_target = f"antigravity:{conversation_id}"
    found_replies: dict[str, dict[str, Any]] = {}
    stores: list[dict[str, Any]] = []

    if state_dir is not None:
        inbox_file, _, _ = antigravity_transport.inbox_paths(state_dir, conversation_id)
        if inbox_file.is_file():
            try:
                inbox = antigravity_transport.read_inbox(
                    state_dir, conversation_id, include_drained=True
                )
            except (antigravity_transport.AntigravityError, OSError) as exc:
                raise PeerError(f"Antigravity reply inbox read failure: {exc}") from exc
            examined = 0
            for item in inbox["items"]:
                if message_id not in item["envelope"]:
                    continue
                examined += 1
                parsed = parse_reply_envelope(item["envelope"])
                add_reply_candidate(
                    found_replies,
                    parsed,
                    message_id,
                    {
                        "kind": "antigravity_inbox_queue",
                        "path": inbox["path"],
                        "line": item["line"],
                        "drained": item["drained"],
                    },
                    1,
                    int(item.get("created_at_ms") or item["line"]),
                )
            stores.append(
                {
                    "kind": "antigravity_inbox_queue",
                    "path": inbox["path"],
                    "candidate_records_examined": examined,
                }
            )

    compact_path, _ = antigravity_transport.transcript_paths(antigravity_home, conversation_id)
    if compact_path.is_file():
        examined = 0
        try:
            for source_path, line_number, record, content in antigravity_transport.iter_transcript_records(
                antigravity_home, conversation_id
            ):
                source = record.get("source")
                rec_type = record.get("type")
                if not content or message_id not in content:
                    continue
                if source == "USER_EXPLICIT" and rec_type == "USER_INPUT":
                    payload = antigravity_transport.unwrap_user_request(content)
                elif source in ("SYSTEM", "SYSTEM_SDK") and rec_type == "SYSTEM_MESSAGE":
                    payload = antigravity_transport.extract_system_message_payload(content)
                else:
                    continue
                examined += 1
                step_index = record.get("step_index")
                order = int(step_index) if isinstance(step_index, int) else line_number
                for candidate_envelope in _extract_peer_envelopes(payload):
                    parsed = parse_reply_envelope(candidate_envelope)
                    add_reply_candidate(
                        found_replies,
                        parsed,
                        message_id,
                        {
                            "kind": "antigravity_transcript",
                            "path": str(source_path),
                            "line": line_number,
                            "step_index": step_index,
                            "source": source,
                            "type": rec_type,
                        },
                        2,
                        order,
                    )
        except (antigravity_transport.AntigravityError, OSError) as exc:
            raise PeerError(f"Antigravity reply transcript read failure: {exc}") from exc
        stores.append(
            {
                "kind": "antigravity_transcript",
                "path": str(compact_path),
                "candidate_records_examined": examined,
            }
        )

    return finalize_reply_result(canonical_target, message_id, limit, found_replies, stores)


def dsh_replies(target: str, message_id: str, limit: int, state_dir: Path) -> dict[str, Any]:
    snapshot = read_dsh_inbox(state_dir, target, include_drained=True)
    found: dict[str, dict[str, Any]] = {}
    store = {"kind": "dsh_inbox_queue", "path": snapshot["path"],
             "candidate_records_examined": snapshot["total_count"]}
    for item in snapshot["items"]:
        parsed = parse_reply_envelope(item["envelope"])
        if parsed and parsed["reply_id"] == item["message_id"]:
            add_reply_candidate(found, parsed, message_id, {
                "kind": store["kind"], "path": store["path"],
                "line": item["line"], "drained": item["drained"],
            }, 1, item["line"])
    return finalize_reply_result(target, message_id, limit, found, [store] if snapshot["exists"] else [])


def _orca_reply_correlation(message_id: str, state_dir: Path | None) -> tuple[bool, list[str]]:
    if isinstance(message_id, str) and message_id.startswith("msg_"):
        return True, []
    root = state_dir or coordination.default_root()
    db_path = Path(root).expanduser() / "coordination.sqlite3"
    if not db_path.is_file():
        return False, []
    board = coordination.Board(root, read_only=True)
    try:
        try:
            row = board.find_message(message_id)
        except coordination.CoordinationError:
            return False, []
    finally:
        board.close()
    if not row or not orca_transport.is_orca_target(row.get("target")):
        return False, []
    receipt = row.get("receipt")
    orca_mid = receipt.get("orca_message_id") if isinstance(receipt, dict) else None
    return True, ([orca_mid] if isinstance(orca_mid, str) and orca_mid else [])


def _merge_orca_replies(
    base_result: dict[str, Any],
    target: str,
    message_id: str,
    limit: int,
    state_dir: Path | None,
    orca_bin: str | Path | None,
) -> dict[str, Any]:
    check_orca, alt_ids = _orca_reply_correlation(message_id, state_dir)
    if not check_orca:
        return base_result
    try:
        orca_result = orca_transport.read_replies(
            target,
            message_id,
            alternate_ids=alt_ids,
            limit=limit,
            orca_bin=orca_bin,
        )
    except orca_transport.OrcaUnavailableError:
        return base_result
    except orca_transport.OrcaError as exc:
        _raise_orca_error(exc)
    extra = orca_result.get("replies") or []
    if not extra:
        return base_result
    existing = list(base_result.get("replies") or [])
    seen_ids = {item.get("reply_id") for item in existing if item.get("reply_id")}
    merged = list(existing)
    for item in extra:
        rid = item.get("reply_id")
        if rid and rid in seen_ids:
            continue
        if rid:
            seen_ids.add(rid)
        merged.append(item)
    returned = merged[:limit]
    return {
        **base_result,
        "reply_status": "found" if merged else base_result.get("reply_status", "no_replies"),
        "reply_count": len(merged),
        "returned_count": len(returned),
        "truncated": bool(base_result.get("truncated") or orca_result.get("truncated") or len(merged) > limit),
        "replies": returned,
    }


def replies(
    target: str,
    message_id: str,
    limit: int,
    claude_home: Path,
    codex_home: Path,
    antigravity_home: Path | None = None,
    state_dir: Path | None = None,
    orca_bin: str | Path | None = None,
) -> dict[str, Any]:
    if orca_transport.is_orca_target(target):
        _, alt_ids = _orca_reply_correlation(message_id, state_dir)
        try:
            result = orca_transport.read_replies(
                target,
                message_id,
                alternate_ids=alt_ids,
                limit=limit,
                orca_bin=orca_bin,
            )
        except orca_transport.OrcaError as exc:
            _raise_orca_error(exc)
        return {**result, "trust_boundary": REPLY_TRUST_BOUNDARY}
    if dsh_transport.is_dsh_target(target):
        base = dsh_replies(target, message_id, limit, state_dir or coordination.default_root())
    elif antigravity_transport.is_antigravity_target(target):
        base = antigravity_replies(
            target,
            message_id,
            limit,
            antigravity_home or default_antigravity_home(),
            state_dir=state_dir,
        )
    elif target.startswith("codex:"):
        base = codex_replies(target, message_id, limit, codex_home)
    else:
        base = claude_replies(target, message_id, limit, claude_home)
    return _merge_orca_replies(base, target, message_id, limit, state_dir, orca_bin)


def wait_for_verification(
    target: str,
    message_id: str,
    wait_seconds: float,
    claude_home: Path,
    codex_home: Path,
    antigravity_home: Path | None = None,
    state_dir: Path | None = None,
    orca_bin: str | Path | None = None,
) -> dict[str, Any] | None:
    deadline = time.monotonic() + max(wait_seconds, 0)
    while True:
        result = verify(
            target,
            message_id,
            claude_home,
            codex_home,
            antigravity_home=antigravity_home,
            state_dir=state_dir,
            orca_bin=orca_bin,
        )
        if result or time.monotonic() >= deadline:
            return result
        time.sleep(min(1.0, max(deadline - time.monotonic(), 0)))


def message_text(args: argparse.Namespace) -> str:
    if args.message is not None and args.message_file is not None:
        raise PeerError("use either --message or a message file, not both", EXIT_USAGE)
    if args.message is not None:
        return args.message
    if args.message_file is not None:
        if args.message_file == "-":
            return sys.stdin.read()
        try:
            return Path(args.message_file).read_text(encoding="utf-8")
        except OSError as exc:
            raise PeerError(f"cannot read message file: {exc}", EXIT_USAGE) from exc
    raise PeerError("provide --message TEXT or a UTF-8 message file", EXIT_USAGE)


def send_one(
    target: str,
    body: str,
    sender: str,
    reply_to: str | None,
    wait_seconds: float,
    claude_home: Path,
    codex_home: Path,
    message_id: str | None = None,
    codex_delivery: str = "live",
    antigravity_home: Path | None = None,
    state_dir: Path | None = None,
    antigravity_delivery: str = "auto",
    antigravity_timeout: float = antigravity_transport.DEFAULT_ANTIGRAVITY_TIMEOUT_SECONDS,
    dsh_thread_id: str | None = None,
    orca_bin: str | Path | None = None,
    orca_type: str | None = None,
    orca_priority: str = "normal",
    orca_subject: str | None = None,
    orca_chat: str | None = None,
    orca_on: str | None = None,
    orca_on_client: str | None = None,
    orca_run: str | None = None,
    orca_thread_id: str | None = None,
    kind: str = "notice",
    topic: str | None = None,
) -> dict[str, Any]:
    message_id = message_id or str(uuid.uuid4())
    effective_agy_home = antigravity_home or default_antigravity_home()
    effective_state_dir = state_dir or coordination.default_root()
    for address in (sender, reply_to):
        if dsh_transport.is_dsh_target(address):
            dsh_address(address, effective_state_dir)
    if orca_transport.is_orca_target(target):
        receipt = send_orca(
            target,
            body,
            sender,
            message_id,
            kind=kind,
            topic=topic,
            orca_bin=orca_bin,
            orca_type=orca_type,
            orca_priority=orca_priority,
            orca_subject=orca_subject,
            orca_chat=orca_chat,
            orca_on=orca_on,
            orca_on_client=orca_on_client,
            orca_run=orca_run,
            orca_thread_id=orca_thread_id,
        )
        target = receipt["target"]
    elif dsh_transport.is_dsh_target(target):
        receipt = send_dsh(target, body, sender, reply_to, message_id, effective_state_dir, dsh_thread_id)
    elif antigravity_transport.is_antigravity_target(target):
        receipt = send_antigravity(
            target,
            body,
            sender,
            reply_to,
            message_id,
            effective_agy_home,
            effective_state_dir,
            delivery=antigravity_delivery,
            timeout_seconds=antigravity_timeout,
        )
        target = receipt["target"]
    elif target.startswith("codex:"):
        receipt = send_codex(target, body, sender, reply_to, message_id, codex_home,
                             codex_delivery)
        target = receipt["target"]
    else:
        receipt = send_claude(target, body, sender, reply_to, message_id, claude_home)
        target = receipt["target"]
    if wait_seconds <= 0:
        if receipt["provider"] not in ("dsh", "orca"):
            receipt["delivery_status"] = "not_checked"
        return receipt
    verification_target = target
    if receipt["provider"] == "claude" and receipt.get("target_id"):
        try:
            uuid.UUID(receipt["target_id"])
        except (ValueError, TypeError, AttributeError):
            pass
        else:
            verification_target = f"claude-session:{receipt['target_id']}"
    try:
        evidence = wait_for_verification(
            verification_target,
            receipt.get("orca_message_id") or message_id,
            wait_seconds,
            claude_home,
            codex_home,
            antigravity_home=effective_agy_home,
            state_dir=effective_state_dir,
            orca_bin=orca_bin,
        )
    except PeerError as exc:
        receipt["delivery_status"] = "accepted_unverified"
        receipt["verify_error"] = str(exc)
        return receipt
    if evidence:
        receipt.update({k: v for k, v in evidence.items() if k != "message_id"})
        receipt["message_id"] = message_id
    else:
        receipt["delivery_status"] = "accepted_unverified"
    return receipt


def print_receipt(receipt: dict[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(receipt, ensure_ascii=False, sort_keys=True))
    else:
        target_id = f" target_id={receipt['target_id']}" if receipt.get("target_id") else ""
        print(
            f"{receipt.get('delivery_status')}: {receipt.get('target')}{target_id} "
            f"message_id={receipt.get('message_id')}"
        )
        if receipt.get("route"):
            reason = f" reason={receipt['queue_reason']}" if receipt.get("queue_reason") else ""
            print(f"route: {receipt['route']}{reason}")
        if receipt.get("evidence"):
            suffix = f":{receipt['line']}" if receipt.get("line") else ""
            print(f"evidence: {receipt['evidence']}{suffix}")
    # The last-mile addressing context always rides stderr (stdout stays clean
    # for --json consumers): which name/id/cwd the target string actually
    # resolved to. Mis-targeting is otherwise invisible until the wrong session
    # answers.
    resolved = receipt.get("resolved")
    if resolved:
        context = " ".join(
            f"{key}={value}" for key, value in sorted(resolved.items()) if value is not None
        )
        print(f"resolved: {context}", file=sys.stderr)


def cmd_list(args: argparse.Namespace) -> int:
    full_titles = getattr(args, "full_titles", False)
    output = getattr(args, "output", None)
    if full_titles and output is None:
        raise PeerError("--full-titles requires --output; do not dump full prompts into discovery")
    provider = "antigravity" if args.provider == "agy" else args.provider
    cwd_filter = getattr(args, "cwd", None)
    target_cwd = _normalize_cwd(cwd_filter) if cwd_filter else None
    rows = []
    if provider in ("all", "claude"):
        entries = claude_registry(args.claude_home)
        for entry in entries:
            if target_cwd and not _cwd_matches(entry.get("cwd"), target_cwd):
                continue
            rows.append(
                {
                    "provider": "claude",
                    "address": claude_discovery_address(entry, entries),
                    "id": entry.get("sessionId"),
                    "name": entry.get("name"),
                    "status": entry.get("status"),
                    "alive": entry["alive"],
                    "reachable": bool(entry["alive"] and entry["socketExists"]),
                    "cwd": entry.get("cwd"),
                }
            )
    codex_truncated = False
    if provider in ("all", "codex"):
        # Probe one past the limit after cwd filtering so --cwd does not drop
        # matching threads behind unrelated global sessions.
        entries = codex_threads(args.codex_home, args.limit + 1, cwd_filter=cwd_filter)
        codex_truncated = len(entries) > args.limit
        for entry in entries[: args.limit]:
            rows.append(
                {
                    "provider": "codex",
                    "address": f"codex:{entry['id']}",
                    "id": entry["id"],
                    "name": entry.get("name"),
                    "title": entry.get("title") if full_titles else (
                        entry["title"][:160] if isinstance(entry.get("title"), str) else entry.get("title")
                    ),
                    "title_chars": len(entry["title"]) if isinstance(entry.get("title"), str) else 0,
                    "title_truncated": not full_titles and isinstance(entry.get("title"), str) and len(entry["title"]) > 160,
                    "status": "saved",
                    "alive": None,
                    "reachable": None,
                    "cwd": entry.get("cwd"),
                }
            )
    antigravity_truncated = False
    if provider in ("all", "antigravity"):
        try:
            agy_entries, antigravity_truncated = antigravity_transport.list_conversations(
                getattr(args, "antigravity_home", None) or default_antigravity_home(),
                args.limit,
                cwd_filter=cwd_filter,
            )
        except antigravity_transport.AntigravityError as exc:
            _raise_antigravity_error(exc)
        for entry in agy_entries:
            raw_title = entry.get("title")
            rows.append(
                {
                    "provider": "antigravity",
                    "address": entry["address"],
                    "id": entry["id"],
                    "title": raw_title if full_titles else (
                        raw_title[:160] if isinstance(raw_title, str) else raw_title
                    ),
                    "title_chars": len(raw_title) if isinstance(raw_title, str) else 0,
                    "title_truncated": not full_titles and isinstance(raw_title, str) and len(raw_title) > 160,
                    "status": entry["status"],
                    "alive": entry["alive"],
                    "reachable": entry["reachable"],
                    "delivery_hint": entry["delivery_hint"],
                    "cwd": entry.get("cwd"),
                }
            )
    if codex_truncated:
        print(
            f"note: Codex thread list truncated at --limit {args.limit} "
            "(Claude sessions are never truncated); raise --limit to see more",
            file=sys.stderr,
        )
    if antigravity_truncated:
        print(
            f"note: Antigravity conversation list truncated at --limit {args.limit} "
            "(Claude sessions are never truncated); raise --limit to see more",
            file=sys.stderr,
        )
    dsh_ids, dsh_truncated = [], False
    if provider == "dsh" or (provider == "all" and not target_cwd):
        try:
            dsh_ids, dsh_truncated, dsh_warning = dsh_transport.list_endpoints(
                getattr(args, "state_dir", None) or coordination.default_root(), args.limit,
                strict=provider == "dsh",
            )
        except (dsh_transport.DshError, OSError) as exc:
            if provider == "dsh":
                raise PeerError(f"DSH endpoint discovery failed: {exc}") from exc
            dsh_warning = str(exc)
        if dsh_warning is not None:
            print(f"warning: DSH discovery omitted unsafe storage: {dsh_warning}", file=sys.stderr)
        if target_cwd:
            dsh_ids, dsh_truncated = [], False
        for endpoint_id in dsh_ids:
            rows.append({"provider": "dsh", "address": f"dsh:{endpoint_id}", "id": endpoint_id,
                         "status": "inbox_present", "alive": None, "reachable": None,
                         "cwd": None, "delivery_hint": "durable_inbox"})
        if dsh_truncated:
            print(f"note: DSH endpoint list truncated at --limit {args.limit}", file=sys.stderr)
    orca_bin = getattr(args, "orca_bin", None)
    orca_rows: list[dict[str, Any]] = []
    orca_truncated = False
    orca_disabled_for_all = (
        (orca_bin is not None and str(orca_bin).strip().lower() == "none")
        or (orca_bin is None and os.environ.get("ORCA_CLI_COMMAND", "").strip().lower() == "none")
    )
    if (provider == "orca" and not target_cwd) or (
        provider == "all" and not target_cwd and not orca_disabled_for_all
    ):
        try:
            orca_rows, orca_truncated, orca_warning = orca_transport.list_endpoints(
                args.limit,
                orca_bin=orca_bin,
                strict=(provider == "orca"),
            )
        except orca_transport.OrcaError as exc:
            if provider == "orca":
                _raise_orca_error(exc)
            orca_rows, orca_truncated, orca_warning = [], False, str(exc)
        if orca_warning is not None and provider == "orca":
            print(f"warning: Orca discovery partial: {orca_warning}", file=sys.stderr)
        rows.extend(orca_rows)
        if orca_truncated:
            print(f"note: Orca endpoint list truncated at --limit {args.limit}", file=sys.stderr)
    if args.json:
        rendered = json.dumps(rows, ensure_ascii=False, sort_keys=True) + "\n"
    else:
        lines = []
        for row in rows:
            if row["provider"] == "claude":
                lines.append(
                    f"{row['address']:<36} status={str(row['status']):<8} "
                    f"name={row.get('name')!r} alive={row['alive']} "
                    f"reachable={row['reachable']} cwd={row['cwd']}"
                )
            elif row["provider"] == "antigravity":
                lines.append(
                    f"{row['address']:<49} status={str(row['status']):<12} "
                    f"delivery={row['delivery_hint']:<6} alive={row['alive']} "
                    f"title={row.get('title')!r} cwd={row['cwd']}"
                    + (f" title_truncated=True title_chars={row['title_chars']}" if row["title_truncated"] else "")
                )
            elif row["provider"] == "dsh":
                lines.append(f"{row['address']} status=inbox_present delivery=durable_inbox")
            elif row["provider"] == "orca":
                lines.append(
                    f"{row['address']:<52} status={str(row['status']):<7} "
                    f"kind={row.get('kind'):<8} title={row.get('title')!r}"
                )
            else:
                lines.append(
                    f"{row['address']:<44} status=saved name={row.get('name')!r} "
                    f"title={row.get('title')!r} cwd={row['cwd']}"
                    + (f" title_truncated=True title_chars={row['title_chars']}" if row["title_truncated"] else "")
                )
        rendered = "\n".join(lines) + ("\n" if lines else "")
    size = len(rendered.encode("utf-8"))
    if output is not None:
        # Explicit export retains identity fields and never overwrites an artifact.
        fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(rendered)
        receipt = {
            "output": str(Path(output).resolve()),
            "bytes": size,
            "rows": len(rows),
            "codex_truncated": codex_truncated,
        }
        if provider in ("all", "antigravity"):
            receipt["antigravity_truncated"] = antigravity_truncated
        if provider == "dsh" or dsh_ids:
            receipt["dsh_truncated"] = dsh_truncated
        if provider == "orca" or orca_rows:
            receipt["orca_truncated"] = orca_truncated
        print(json.dumps(receipt))
    elif size > 65536:
        raise PeerError("discovery exceeds 65536 UTF-8 bytes; narrow --provider/--limit or export with --output")
    else:
        print(rendered, end="")
    return 0


def cmd_whoami(args: argparse.Namespace) -> int:
    address = current_address(
        args.claude_home,
        args.codex_home,
        getattr(args, "antigravity_home", None),
    )
    if dsh_transport.is_dsh_target(address):
        dsh_address(address, args.state_dir)
    if args.json:
        print(json.dumps({"address": address}, ensure_ascii=False, sort_keys=True))
    else:
        print(address)
    return 0


def _wait_for_reply_after_send(
    args: argparse.Namespace,
    receipt: dict[str, Any],
    sender: str,
    reply_to: str | None,
) -> int:
    wait_reply = getattr(args, "wait_reply", None)
    if wait_reply is None or receipt.get("transport_status") != "accepted":
        return EXIT_UNVERIFIED if receipt.get("delivery_status") == "accepted_unverified" else 0
    inbox_target = reply_to if reply_to and reply_to != "local-script" else sender
    if not inbox_target or inbox_target == "local-script":
        inbox_target = current_address(
            args.claude_home,
            args.codex_home,
            getattr(args, "antigravity_home", None),
        )
    wait_result = wait_for_reply_event(
        inbox_target,
        receipt["message_id"],
        wait_reply,
        args.claude_home,
        args.codex_home,
        getattr(args, "antigravity_home", None) or default_antigravity_home(),
        args.state_dir,
        orca_bin=getattr(args, "orca_bin", None),
    )
    receipt["reply_wait"] = wait_result
    return 0 if wait_result["status"] == "ready" else EXIT_NO_REPLIES


def cmd_send(args: argparse.Namespace) -> int:
    sender = args.sender or auto_sender()
    reply_to = args.reply_to or auto_reply_address(sender)
    receipt = managed_send(args, args.target, message_text(args), sender, reply_to)
    code = _wait_for_reply_after_send(args, receipt, sender, reply_to)
    print_receipt(receipt, args.json)
    return code


def cmd_broadcast(args: argparse.Namespace) -> int:
    targets = list(dict.fromkeys(args.targets))
    # Check the comma mistake first: `--to a,b` is one flag carrying two
    # addresses, and every other count check would grade the wrong shape.
    comma_targets = [target for target in targets if "," in target]
    if comma_targets:
        raise PeerError(
            f"--to takes one target per flag, got comma-joined {comma_targets[0]!r}; "
            "repeat --to for each target",
            EXIT_USAGE,
        )
    if len(targets) < 2:
        raise PeerError("broadcast requires at least two explicit --to targets", EXIT_USAGE)
    if len(targets) > BROADCAST_MAX_WITHOUT_CONTRACT and not args.contract:
        raise PeerError(
            f"broadcast to {len(targets)} targets exceeds the "
            f"{BROADCAST_MAX_WITHOUT_CONTRACT}-target limit: narrow the candidates with "
            "git/index evidence first (three-dot diff, file mtime, history lookup); "
            "if a contract mandates this fan-out, pass --contract <name> (e.g. pkm-wrap-up)",
            EXIT_USAGE,
        )
    if args.confirm_count != len(targets):
        print("broadcast preview:", file=sys.stderr)
        for target in targets:
            print(f"  - {target}", file=sys.stderr)
        raise PeerError(
            f"refusing broadcast: pass --confirm-count {len(targets)} after reviewing the list",
            EXIT_USAGE,
        )
    body = FANOUT_MARKER.format(count=len(targets)) + "\n" + message_text(args)
    sender = args.sender or auto_sender()
    reply_to = args.reply_to or auto_reply_address(sender)
    if args.contract:
        print(f"broadcast contract: {args.contract}", file=sys.stderr)
    receipts = []
    failures = []
    for target in targets:
        try:
            receipts.append(managed_send(args, target, body, sender, reply_to))
        except PeerError as exc:
            failures.append({"target": target, "error": str(exc)})
    if args.json:
        output: dict[str, Any] = {"receipts": receipts, "failures": failures}
        if args.contract:
            output["contract"] = args.contract
        print(json.dumps(output, ensure_ascii=False, sort_keys=True))
    else:
        for receipt in receipts:
            print_receipt(receipt, False)
        for failure in failures:
            print(f"failed: {failure['target']}: {failure['error']}", file=sys.stderr)
    if failures:
        return EXIT_PARTIAL
    if any(receipt["delivery_status"] == "accepted_unverified" for receipt in receipts):
        return EXIT_UNVERIFIED
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    result = wait_for_verification(
        args.target,
        args.message_id,
        args.wait,
        args.claude_home,
        args.codex_home,
        antigravity_home=args.antigravity_home,
        state_dir=args.state_dir,
        orca_bin=getattr(args, "orca_bin", None),
    )
    if not result:
        result = {
            "target": args.target,
            "message_id": args.message_id,
            "delivery_status": "unverified",
        }
        print_receipt(result, args.json)
        return EXIT_UNVERIFIED
    result["target"] = args.target
    print_receipt(result, args.json)
    return 0


def print_replies(result: dict[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return
    print(
        f"{result['reply_status']}: {result['target']} "
        f"in_reply_to={result['message_id']} replies={result['reply_count']} "
        f"returned={result['returned_count']} truncated={str(result['truncated']).lower()}"
    )
    print(f"trust: {result['trust_boundary']}")
    for reply in result["replies"]:
        print(
            f"reply_id={reply['reply_id']} sender={reply['sender']!r} "
            f"evidence={reply['evidence']['kind']}"
        )
        print(reply["envelope"])


def cmd_replies(args: argparse.Namespace) -> int:
    result = replies(
        args.target,
        args.message_id,
        args.limit,
        args.claude_home,
        args.codex_home,
        antigravity_home=args.antigravity_home,
        state_dir=args.state_dir,
        orca_bin=getattr(args, "orca_bin", None),
    )
    print_replies(result, args.json)
    if result["reply_status"] == "unknown_no_evidence_store":
        return EXIT_UNVERIFIED
    if result["reply_status"] == "no_replies":
        return EXIT_NO_REPLIES
    return 0


def _inbox_cursor_file(state_dir: Path, provider: str, session_id: str) -> Path:
    safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", session_id)
    return Path(state_dir).expanduser() / "inbox-cursors" / f"{provider}-{safe_id}.json"


def _read_seen_inbox_ids(cursor_file: Path) -> set[str]:
    if not cursor_file.is_file():
        return set()
    try:
        data = json.loads(cursor_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PeerError(f"inbox cursor {cursor_file} is corrupt: {exc}", EXIT_TRANSPORT) from exc
    seen = data.get("seen_ids") if isinstance(data, dict) else None
    if not isinstance(seen, list):
        raise PeerError(f"inbox cursor {cursor_file} is malformed", EXIT_TRANSPORT)
    return {str(item) for item in seen if isinstance(item, str) and item}


@contextmanager
def _cursor_lock(cursor_file: Path):
    cursor_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_path = cursor_file.with_name(cursor_file.name + ".lock")
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _write_seen_inbox_ids(cursor_file: Path, seen_ids: set[str]) -> None:
    cursor_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    payload = json.dumps({"v": 1, "seen_ids": sorted(seen_ids)}, ensure_ascii=False) + "\n"
    with tempfile.NamedTemporaryFile(dir=cursor_file.parent, prefix=".cursor.", delete=False) as stream:
        tmp = Path(stream.name)
        stream.write(payload.encode("utf-8"))
        stream.flush()
        os.fsync(stream.fileno())
    tmp.chmod(0o600)
    tmp.replace(cursor_file)


def ack_seen_inbox_ids(cursor_file: Path, new_ids: set[str]) -> set[str]:
    """Atomically union new_ids into cursor_file under an exclusive file lock."""
    if not new_ids:
        return _read_seen_inbox_ids(cursor_file)
    with _cursor_lock(cursor_file):
        merged = _read_seen_inbox_ids(cursor_file) | {str(i) for i in new_ids if i}
        _write_seen_inbox_ids(cursor_file, merged)
        return merged


def _resolve_inbox_identity(
    target: str,
    claude_home: Path,
    codex_home: Path,
    antigravity_home: Path,
) -> tuple[str, str, str, str]:
    """Return (provider, canonical_id, canonical_address, board_actor_key)."""
    if orca_transport.is_orca_target(target):
        canonical = orca_address(target)
        return "orca", canonical.removeprefix("orca:"), canonical, canonical
    if dsh_transport.is_dsh_target(target):
        canonical = dsh_address(target)
        return "dsh", canonical.removeprefix("dsh:"), canonical, canonical
    if antigravity_transport.is_antigravity_target(target):
        try:
            cid = antigravity_transport.parse_antigravity_id(target, antigravity_home=antigravity_home)
        except antigravity_transport.AntigravityError as exc:
            _raise_antigravity_error(exc)
        canonical = f"antigravity:{cid}"
        return "antigravity", cid, canonical, canonical
    if target.startswith("codex:"):
        tid = resolve_codex(target, codex_home)
        canonical = f"codex:{tid}"
        return "codex", tid, canonical, canonical
    try:
        entry = resolve_claude(target, claude_home, require_live=False)
        sid = entry.get("sessionId")
        if not isinstance(sid, str) or not sid:
            raise PeerError(f"Claude inbox target {target!r} has no session id", EXIT_TARGET)
    except PeerError as resolution_error:
        identity = claude_identity_key(target)
        if identity and identity[0] == "sessionId":
            sid = identity[1]
        else:
            needle = target.removeprefix("claude:").removeprefix("uds:")
            try:
                sid = str(uuid.UUID(needle))
            except ValueError:
                raise resolution_error
    return "claude", sid, f"claude-session:{sid}", f"claude:{sid}"


def _parse_claude_inbound_envelope(envelope: str) -> dict[str, Any] | None:
    match = re.fullmatch(
        r'<cross-session-message(?P<attrs>(?: [a-z][a-z0-9-]*="[^"\r\n]*")*)>\r?\n'
        r'(?:\[peer-message-id: (?P<mid>[^\]\r\n]+)\][^\r\n]*\r?\n)?'
        r'(?P<body>.*)\r?\n</cross-session-message>',
        envelope,
        flags=re.DOTALL,
    )
    if not match:
        return None
    attrs = dict(re.findall(r' ([a-z][a-z0-9-]*)="([^"\r\n]*)"', match.group("attrs") or ""))
    body = match.group("body")
    mid = match.group("mid")
    if not mid:
        meta = coordination.native_coordination_metadata(body)
        mid = meta["id"] if meta else None
    if not mid:
        return None
    sender = html.unescape(attrs.get("from-name") or attrs.get("from") or "unknown")
    reply_to = html.unescape(attrs.get("from")) if attrs.get("from") else None
    return {
        "message_id": mid,
        "sender": sender,
        "reply_to": reply_to,
        "envelope": envelope,
    }


def _collect_claude_transport_inbox(session_id: str, claude_home: Path) -> tuple[list[dict[str, Any]], str]:
    transcripts: set[Path] = set()
    for home in claude_homes(claude_home):
        projects = home / "projects"
        if projects.is_dir():
            transcripts.update(projects.glob(f"*/{session_id}.jsonl"))
    items: list[dict[str, Any]] = []
    source_path = str(sorted(transcripts)[0]) if transcripts else str(claude_home / "projects")
    for transcript in sorted(transcripts):
        try:
            with transcript.open(encoding="utf-8") as handle:
                for line_number, raw in enumerate(handle, start=1):
                    if '"queue-operation"' not in raw:
                        continue
                    try:
                        record = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    if (
                        isinstance(record, dict)
                        and record.get("type") == "queue-operation"
                        and record.get("operation") == "enqueue"
                        and isinstance(record.get("content"), str)
                    ):
                        parsed = _parse_claude_inbound_envelope(record["content"])
                        if parsed:
                            items.append({
                                **parsed,
                                "source": "claude_transcript",
                                "path": str(transcript),
                                "line": line_number,
                            })
        except OSError as exc:
            raise PeerError(f"Claude inbox read failure in {transcript}: {exc}", EXIT_TRANSPORT) from exc
    return items, source_path


def _collect_codex_transport_inbox(thread_id: str, codex_home: Path) -> tuple[list[dict[str, Any]], str]:
    by_id: dict[str, dict[str, Any]] = {}
    source_path = str(codex_home)
    queue_db = versioned_db(codex_home, "queue")
    if queue_db:
        source_path = str(queue_db)
        try:
            with sqlite_ro(queue_db) as conn:
                rows = conn.execute(
                    "SELECT id, payload_json, created_at_ms FROM queued_items "
                    "WHERE thread_id = ? ORDER BY queue_order DESC, id DESC LIMIT 50",
                    (thread_id,),
                ).fetchall()
                for row in rows:
                    label = f"{queue_db.name}:queued_items:{row['id']}"
                    try:
                        texts = codex_queue_texts(row["payload_json"], label)
                    except PeerError:
                        continue
                    for text in texts:
                        parsed = parse_codex_envelope(text) or parse_native_coordination_envelope(text)
                        if parsed:
                            by_id[parsed["message_id"]] = {
                                "message_id": parsed["message_id"],
                                "sender": parsed["sender"],
                                "reply_to": parsed.get("reply_to"),
                                "envelope": parsed["envelope"],
                                "source": "codex_queue",
                                "path": str(queue_db),
                                "created_at_ms": row["created_at_ms"],
                            }
        except sqlite3.Error as exc:
            raise PeerError(f"Codex inbox queue read failure: {exc}", EXIT_TRANSPORT) from exc

    history_db = versioned_db(codex_home, "thread_history")
    if history_db:
        source_path = str(history_db)
        try:
            with sqlite_ro(history_db) as conn:
                rows = conn.execute(
                    "SELECT item_id, item_type, item_json, created_at_ms FROM thread_items "
                    "WHERE thread_id = ? AND item_type IN ('userMessage', 'functionCallOutput') "
                    "AND (item_json LIKE '%<peer-message%' OR item_json LIKE '%codex_delegation%') "
                    "ORDER BY rollout_ordinal DESC, item_id DESC LIMIT 100",
                    (thread_id,),
                ).fetchall()
                for row in rows:
                    label = f"{history_db.name}:thread_items:{row['item_id']}"
                    try:
                        texts = codex_history_texts(row["item_json"], label)
                    except PeerError:
                        continue
                    for text in texts:
                        parsed = parse_codex_envelope(text) or parse_native_coordination_envelope(text)
                        if parsed and parsed["message_id"] not in by_id:
                            by_id[parsed["message_id"]] = {
                                "message_id": parsed["message_id"],
                                "sender": parsed["sender"],
                                "reply_to": parsed.get("reply_to"),
                                "envelope": parsed["envelope"],
                                "source": "codex_thread_history",
                                "path": str(history_db),
                                "created_at_ms": row["created_at_ms"],
                            }
        except sqlite3.Error as exc:
            raise PeerError(f"Codex inbox history read failure: {exc}", EXIT_TRANSPORT) from exc

    return list(by_id.values()), source_path


def _load_coord_inbound_map(state_dir: Path, board_actor: str, *, include_closed: bool) -> dict[str, dict[str, Any]]:
    db_path = Path(state_dir).expanduser() / "coordination.sqlite3"
    if not db_path.is_file():
        return {}
    board = coordination.Board(state_dir, read_only=True)
    try:
        rows = board.open_inbound_messages(board_actor, include_closed=include_closed)
        return {row["id"]: row for row in rows}
    finally:
        board.close()


def _enrich_inbox_item(
    item: dict[str, Any],
    coord_map: dict[str, dict[str, Any]],
    *,
    drained: bool | None = None,
) -> dict[str, Any]:
    """Merge coordination metadata and shell-safe next_command onto an inbox item."""
    mid = str(item.get("message_id") or "")
    coord_mid = str(item.get("coord_message_id") or "")
    c = coord_map.get(coord_mid) if coord_mid else None
    if c is None:
        c = coord_map.get(mid)
    enriched = dict(item)
    if drained is not None:
        enriched["drained"] = drained
    if c is not None:
        enriched["kind"] = c["kind"]
        enriched["topic"] = c["topic"]
        enriched["ack_required"] = c["ack_required"]
        enriched["expires_in"] = c["expires_in"]
    else:
        enriched.setdefault("kind", "notice")
        enriched.setdefault("topic", None)
        enriched.setdefault("ack_required", False)
        enriched.setdefault("expires_in", None)
    reply_ref = coord_mid if (coord_mid and c is not None) else mid
    short_ref = reply_ref[:8] if (len(reply_ref) >= 8 and coordination.is_hex_prefix(reply_ref[:8])) else reply_ref
    enriched["next_command"] = (
        f"peer.py reply {shlex.quote(short_ref)} --message '...'" if short_ref else None
    )
    return enriched


def _coord_only_inbox_item(mid: str, c: dict[str, Any], *, drained: bool) -> dict[str, Any]:
    return {
        "message_id": mid,
        "sender": c["sender"],
        "reply_to": c["sender"],
        "kind": c["kind"],
        "topic": c["topic"],
        "ack_required": c["ack_required"],
        "expires_in": c["expires_in"],
        "drained": drained,
        "source": "coordination_board",
        "envelope": None,
        "next_command": c["next_command"],
    }


def collect_inbox(
    target: str,
    claude_home: Path,
    codex_home: Path,
    antigravity_home: Path,
    state_dir: Path,
    *,
    include_all: bool = False,
    ack: bool = False,
    orca_bin: str | Path | None = None,
) -> dict[str, Any]:
    """Read a local transport inbox, advancing its cursor only for explicit --ack."""
    provider, session_id, canonical, board_actor = _resolve_inbox_identity(
        target, claude_home, codex_home, antigravity_home
    )
    coord_map = _load_coord_inbound_map(state_dir, board_actor, include_closed=include_all)
    if provider == "orca":
        if ack:
            raise PeerError(
                "Orca inbox read state is managed by Orca; use `orca orchestration check --ack` instead of `peer.py inbox --ack`",
                EXIT_USAGE,
                outcome="not_sent",
            )
        try:
            snapshot = orca_transport.read_inbox(
                canonical,
                include_drained=include_all,
                orca_bin=orca_bin,
            )
        except orca_transport.OrcaError as exc:
            _raise_orca_error(exc)
        items = [_enrich_inbox_item(item, coord_map) for item in snapshot["items"]]
        return {
            **snapshot,
            "provider": "orca",
            "target": canonical,
            "status": "ok",
            "items": items,
            "trust_boundary": INBOUND_TRUST_BOUNDARY,
        }
    if provider == "dsh":
        snapshot = read_dsh_inbox(state_dir, canonical, include_drained=include_all, ack=ack)
        items = [_enrich_inbox_item(item, coord_map) for item in snapshot["items"]]
        return {
            **snapshot, "provider": provider, "target": canonical,
            "status": "acked" if ack else "ok", "items": items,
            **({"acked_count": len(items)} if ack else {}),
            "trust_boundary": INBOUND_TRUST_BOUNDARY,
        }
    cursor_file = _inbox_cursor_file(state_dir, provider, session_id)
    seen_ids = _read_seen_inbox_ids(cursor_file)

    if provider == "antigravity":
        try:
            full_snapshot = antigravity_transport.read_inbox(
                state_dir, session_id, include_drained=True
            )
            all_queue_ids = {
                str(item.get("message_id", ""))
                for item in full_snapshot["items"]
                if item.get("message_id")
            }
            if ack:
                drained = [
                    _enrich_inbox_item(item, coord_map)
                    for item in antigravity_transport.drain_inbox(state_dir, session_id)
                ]
                acked_coord_items = [
                    _coord_only_inbox_item(mid, c, drained=False)
                    for mid, c in coord_map.items()
                    if mid not in all_queue_ids and c.get("closed_at") is None and mid not in seen_ids
                ]
                if acked_coord_items:
                    ack_seen_inbox_ids(
                        cursor_file,
                        {item["message_id"] for item in acked_coord_items},
                    )
                combined_acked = drained + acked_coord_items
                return {
                    "provider": "antigravity",
                    "target": canonical,
                    "status": "acked",
                    "acked_count": len(combined_acked),
                    "cursor_path": str(cursor_file),
                    "items": combined_acked,
                    "trust_boundary": INBOUND_TRUST_BOUNDARY,
                }
        except (antigravity_transport.AntigravityError, OSError) as exc:
            raise PeerError(f"Antigravity inbox read failure: {exc}", EXIT_TRANSPORT) from exc

        queue_items = (
            full_snapshot["items"]
            if include_all
            else [item for item in full_snapshot["items"] if not item.get("drained")]
        )
        items = [_enrich_inbox_item(item, coord_map) for item in queue_items]
        extra_total = 0
        extra_unread = 0
        for mid, c in coord_map.items():
            if mid in all_queue_ids:
                continue
            is_drained = mid in seen_ids or c.get("closed_at") is not None
            extra_total += 1
            if not is_drained:
                extra_unread += 1
            if is_drained and not include_all:
                continue
            items.append(_coord_only_inbox_item(mid, c, drained=is_drained))
        return {
            "provider": "antigravity",
            "target": canonical,
            "status": "ok",
            **full_snapshot,
            "cursor_path": str(cursor_file),
            "unread_count": full_snapshot["unread_count"] + extra_unread,
            "total_count": full_snapshot["total_count"] + extra_total,
            "items": items,
            "trust_boundary": INBOUND_TRUST_BOUNDARY,
        }

    # Claude & Codex unified inbox with locked per-session read cursor in <state_dir>/inbox-cursors/
    if provider == "claude":
        transport_items, source_path = _collect_claude_transport_inbox(session_id, claude_home)
    else:
        transport_items, source_path = _collect_codex_transport_inbox(session_id, codex_home)

    merged: dict[str, dict[str, Any]] = {}
    for item in transport_items:
        mid = item["message_id"]
        c = coord_map.get(mid)
        is_drained = mid in seen_ids or (c is not None and c.get("closed_at") is not None)
        merged[mid] = _enrich_inbox_item(item, coord_map, drained=is_drained)

    for mid, c in coord_map.items():
        if mid in merged:
            continue
        is_drained = mid in seen_ids or c.get("closed_at") is not None
        merged[mid] = _coord_only_inbox_item(mid, c, drained=is_drained)

    all_items = list(merged.values())
    unread_items = [item for item in all_items if not item["drained"]]

    if ack:
        newly_acked = list(unread_items)
        if newly_acked:
            ack_seen_inbox_ids(cursor_file, {item["message_id"] for item in newly_acked})
        return {
            "provider": provider,
            "target": canonical,
            "status": "acked",
            "acked_count": len(newly_acked),
            "cursor_path": str(cursor_file),
            "items": newly_acked,
            "trust_boundary": INBOUND_TRUST_BOUNDARY,
        }

    returned = all_items if include_all else unread_items
    return {
        "provider": provider,
        "target": canonical,
        "status": "ok",
        "path": source_path,
        "cursor_path": str(cursor_file),
        "exists": bool(all_items),
        "total_count": len(all_items),
        "unread_count": len(unread_items),
        "items": returned,
        "trust_boundary": INBOUND_TRUST_BOUNDARY,
    }


def cmd_inbox(args: argparse.Namespace) -> int:
    target = args.target or current_address(
        args.claude_home,
        args.codex_home,
        getattr(args, "antigravity_home", None),
    )
    result = collect_inbox(
        target,
        args.claude_home,
        args.codex_home,
        getattr(args, "antigravity_home", None) or default_antigravity_home(),
        args.state_dir,
        include_all=args.all,
        ack=args.ack,
        orca_bin=getattr(args, "orca_bin", None),
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    else:
        if args.ack:
            print(f"acked: {result['target']} count={result['acked_count']}")
        else:
            print(
                f"inbox: {result['target']} unread={result['unread_count']} "
                f"total={result['total_count']} path={result.get('path')}"
            )
        print(f"trust: {result['trust_boundary']}")
        for item in result["items"]:
            state_label = "drained" if item.get("drained") else "unread"
            ack_tag = " ack_required=true" if item.get("ack_required") else ""
            print(
                f"--- message_id={item.get('message_id')} sender={item.get('sender')!r} "
                f"state={state_label}{ack_tag} ---"
            )
            if item.get("envelope"):
                print(item["envelope"])
            elif item.get("topic"):
                print(f"(coord record: kind={item.get('kind')} topic={item.get('topic')!r})")
            if item.get("next_command"):
                print(f"next: {item['next_command']}")
    return 0


def _extra_watch_paths(canonical: str, claude_home: Path) -> list[Path]:
    """Include sibling Claude profile roots & resolved encoded-cwd transcript path when known."""
    if not canonical.startswith("claude-session:"):
        return []
    session_id = canonical.removeprefix("claude-session:")
    extras: list[Path] = []
    cwd: str | None = None
    try:
        entry = resolve_claude(canonical, claude_home, require_live=False)
        raw_cwd = entry.get("cwd")
        if isinstance(raw_cwd, str) and raw_cwd:
            cwd = raw_cwd
    except PeerError:
        cwd = None
    for home in claude_homes(claude_home):
        projects = home / "projects"
        if cwd:
            encoded = projects / cwd.replace("/", "-") / f"{session_id}.jsonl"
            extras.append(encoded)
        if projects.is_dir():
            matched = sorted(projects.glob(f"*/{session_id}.jsonl"))
            if matched:
                extras.extend(matched)
            else:
                extras.append(projects)
    return extras


def _expand_wait_message_id(message_id: str, state_dir: Path) -> str:
    """Expand unambiguous >=8-hex prefix via coordination DB; pass through literal if absent."""
    db_path = Path(state_dir).expanduser() / "coordination.sqlite3"
    if not db_path.is_file() or not coordination.is_hex_prefix(message_id):
        return message_id
    board = coordination.Board(state_dir, read_only=True)
    try:
        try:
            row = board.find_message(message_id)
        except coordination.CoordinationError as exc:
            raise PeerError(str(exc), EXIT_TARGET, outcome="not_sent") from exc
    finally:
        board.close()
    return row["id"] if row is not None else message_id


def wait_for_reply_event(
    target: str,
    message_id: str,
    timeout_seconds: float,
    claude_home: Path,
    codex_home: Path,
    antigravity_home: Path,
    state_dir: Path,
    *,
    orca_bin: str | Path | None = None,
) -> dict[str, Any]:
    _, _, canonical, _ = _resolve_inbox_identity(target, claude_home, codex_home, antigravity_home)
    resolved_message_id = _expand_wait_message_id(message_id, state_dir)
    timeout = peer_wait.clamp_timeout(timeout_seconds)

    def paths_fn() -> list[Path]:
        return peer_wait.watch_paths_for_target(
            canonical,
            claude_home=claude_home,
            codex_home=codex_home,
            antigravity_home=antigravity_home,
            state_dir=state_dir,
            extra_paths=_extra_watch_paths(canonical, claude_home),
        )

    def check_fn() -> dict[str, Any] | None:
        res = replies(
            canonical,
            resolved_message_id,
            20,
            claude_home,
            codex_home,
            antigravity_home=antigravity_home,
            state_dir=state_dir,
            orca_bin=orca_bin,
        )
        return res if res["reply_status"] == "found" else None

    outcome = peer_wait.watch_until(paths_fn, check_fn, timeout_sec=timeout)
    if outcome["status"] == "ready":
        return {
            "status": "ready",
            "mode": "reply",
            "target": canonical,
            "message_id": resolved_message_id,
            "waited_seconds": outcome["waited_seconds"],
            "backend": outcome["backend"],
            "replies": outcome["result"],
        }
    return {
        "status": "timeout",
        "mode": "reply",
        "target": canonical,
        "message_id": resolved_message_id,
        "waited_seconds": outcome["waited_seconds"],
        "backend": outcome["backend"],
        "checked_sources": outcome.get("checked_sources", []),
        "next_command": (
            f"peer.py replies {shlex.quote(canonical)} "
            f"--message-id {shlex.quote(resolved_message_id)} --json"
        ),
    }


def wait_for_inbox_event(
    target: str,
    timeout_seconds: float,
    claude_home: Path,
    codex_home: Path,
    antigravity_home: Path,
    state_dir: Path,
    *,
    orca_bin: str | Path | None = None,
) -> dict[str, Any]:
    _, _, canonical, _ = _resolve_inbox_identity(target, claude_home, codex_home, antigravity_home)
    timeout = peer_wait.clamp_timeout(timeout_seconds)

    def paths_fn() -> list[Path]:
        return peer_wait.watch_paths_for_target(
            canonical,
            claude_home=claude_home,
            codex_home=codex_home,
            antigravity_home=antigravity_home,
            state_dir=state_dir,
            extra_paths=_extra_watch_paths(canonical, claude_home),
        )

    def check_fn() -> dict[str, Any] | None:
        snap = collect_inbox(
            canonical,
            claude_home,
            codex_home,
            antigravity_home,
            state_dir,
            include_all=False,
            ack=False,
            orca_bin=orca_bin,
        )
        return snap if snap["unread_count"] > 0 else None

    outcome = peer_wait.watch_until(paths_fn, check_fn, timeout_sec=timeout)
    if outcome["status"] == "ready":
        return {
            "status": "ready",
            "mode": "inbox",
            "target": canonical,
            "waited_seconds": outcome["waited_seconds"],
            "backend": outcome["backend"],
            "inbox": outcome["result"],
        }
    return {
        "status": "timeout",
        "mode": "inbox",
        "target": canonical,
        "waited_seconds": outcome["waited_seconds"],
        "backend": outcome["backend"],
        "checked_sources": outcome.get("checked_sources", []),
        "next_command": f"peer.py inbox {shlex.quote(canonical)} --json",
    }


def cmd_wait(args: argparse.Namespace) -> int:
    target = args.target or current_address(
        args.claude_home,
        args.codex_home,
        getattr(args, "antigravity_home", None),
    )
    agy_home = getattr(args, "antigravity_home", None) or default_antigravity_home()
    orca_bin = getattr(args, "orca_bin", None)
    if args.message_id:
        result = wait_for_reply_event(
            target,
            args.message_id,
            args.timeout,
            args.claude_home,
            args.codex_home,
            agy_home,
            args.state_dir,
            orca_bin=orca_bin,
        )
    else:
        result = wait_for_inbox_event(
            target,
            args.timeout,
            args.claude_home,
            args.codex_home,
            agy_home,
            args.state_dir,
            orca_bin=orca_bin,
        )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    else:
        print(
            f"{result['status']}: mode={result['mode']} target={result['target']} "
            f"waited={result['waited_seconds']}s backend={result['backend']}"
        )
        if result["status"] == "ready":
            if result["mode"] == "reply":
                print_replies(result["replies"], False)
            else:
                snap = result["inbox"]
                print(f"unread={snap['unread_count']} items={len(snap['items'])}")
                for item in snap["items"]:
                    print(f"- {item.get('message_id')} from={item.get('sender')!r} next={item.get('next_command')}")
        elif result.get("next_command"):
            print(f"next: {result['next_command']}")
    return 0 if result["status"] == "ready" else EXIT_NO_REPLIES


def _match_inbox_parent_items(
    items: list[dict[str, Any]],
    message_id_or_prefix: str,
    target_address: str,
) -> dict[str, Any] | None:
    needle = message_id_or_prefix.strip()
    needle_low = needle.lower()
    exact = [it for it in items if str(it.get("message_id", "")).lower() == needle_low]
    matches = exact
    if not matches and coordination.is_hex_prefix(needle):
        matches = [
            it for it in items if str(it.get("message_id", "")).lower().startswith(needle_low)
        ]
    # Deduplicate identical message_ids (e.g. same message seen in multiple stores)
    by_id: dict[str, dict[str, Any]] = {}
    for it in matches:
        mid = str(it.get("message_id", ""))
        if mid and mid not in by_id:
            by_id[mid] = it
    if len(by_id) == 1:
        it = next(iter(by_id.values()))
        return {
            "id": it["message_id"],
            "sender": it.get("reply_to") or it.get("sender"),
            "target": target_address,
            "topic": None,
            "thread_id": None,
        }
    if len(by_id) > 1:
        ids = ", ".join(sorted(by_id))
        raise PeerError(
            f"ambiguous message id prefix {message_id_or_prefix!r}; matches: {ids}",
            EXIT_TARGET,
            outcome="not_sent",
        )
    return None


def _find_reply_parent(
    message_id_or_prefix: str,
    sender: str,
    args: argparse.Namespace,
) -> tuple[dict[str, Any] | None, bool]:
    """Lookup parent message by exact ID or unambiguous >=8-hex prefix.

    Checks local coordination DB first, then falls back to the current sender's
    transport inbox across Orca, DSH, Antigravity, Claude, and Codex. Fails closed on
    ambiguity or missing record.
    """
    board = coordination.Board(args.state_dir)
    try:
        try:
            row = board.find_message(message_id_or_prefix)
        except coordination.CoordinationError as exc:
            raise PeerError(str(exc), EXIT_TARGET, outcome="not_sent") from exc
        if row is not None:
            return_address = board.dsh_return_address(row["id"])
            if return_address is not None:
                row["return_address"] = return_address
    finally:
        board.close()
    if row is not None:
        return row, True

    if not sender or sender == "local-script":
        return None, False

    agy_home = getattr(args, "antigravity_home", None) or default_antigravity_home()
    try:
        provider, session_id, canonical, _ = _resolve_inbox_identity(
            sender, args.claude_home, args.codex_home, agy_home
        )
    except PeerError:
        return None, False

    if provider == "orca":
        try:
            snap = orca_transport.read_inbox(
                canonical,
                include_drained=True,
                orca_bin=getattr(args, "orca_bin", None),
            )
        except orca_transport.OrcaError as exc:
            _raise_orca_error(exc)
        transport_items = snap["items"]
    elif provider == "dsh":
        transport_items = read_dsh_inbox(args.state_dir, canonical, include_drained=True)["items"]
    elif provider == "antigravity":
        snap = antigravity_transport.read_inbox(args.state_dir, session_id, include_drained=True)
        transport_items = snap["items"]
    elif provider == "claude":
        transport_items, _ = _collect_claude_transport_inbox(session_id, args.claude_home)
    else:
        transport_items, _ = _collect_codex_transport_inbox(session_id, args.codex_home)

    matched = _match_inbox_parent_items(transport_items, message_id_or_prefix, canonical)
    return matched, False


def cmd_reply(args: argparse.Namespace) -> int:
    sender = args.sender or auto_sender()
    reply_to = args.reply_to or auto_reply_address(sender)
    parent, from_board = _find_reply_parent(args.message_id, sender, args)
    if parent is None:
        raise PeerError(
            f"cannot find message {args.message_id!r} in local coordination state or inbox; "
            "pass an explicit target with `peer.py send <target> --kind reply --in-reply-to <id>`",
            EXIT_TARGET,
            outcome="not_sent",
            next_command="peer.py inbox --all --json",
        )
    target = parent.get("return_address") or parent.get("sender")
    if not isinstance(target, str) or not target.strip() or target == "local-script":
        raise PeerError(
            f"message {parent['id']} has no replyable sender address ({target!r}); "
            "cannot guess recipient",
            EXIT_TARGET,
            outcome="not_sent",
        )
    if from_board:
        canonical_sender = canonical_address(sender, args)
        if canonical_sender != parent.get("target"):
            raise PeerError(
                f"reply sender {canonical_sender!r} does not match parent target {parent.get('target')!r}",
                EXIT_USAGE,
                outcome="not_sent",
            )
    full_parent_id = parent["id"]
    thread_id = parent.get("thread_id") or full_parent_id
    body = message_text(args)
    if not from_board:
        # Uncoordinated inbound: preserve in_reply_to line in body and send as notice
        if not coordination.reply_correlations(body):
            body = f"in_reply_to: {full_parent_id}\n{body}"
        send_args = argparse.Namespace(**vars(args))
        send_args.kind = "notice"
        send_args.in_reply_to = None
        send_args.topic = parent.get("topic")
    else:
        send_args = argparse.Namespace(**vars(args))
        send_args.kind = "reply"
        send_args.in_reply_to = full_parent_id
        send_args.topic = parent.get("topic")
    send_args.expires_at = None
    send_args.expires_in = None
    send_args.event = None
    parent_receipt = parent.get("receipt") if isinstance(parent.get("receipt"), dict) else {}
    orca_parent_id = parent_receipt.get("orca_message_id")
    if isinstance(orca_parent_id, str) and orca_parent_id:
        send_args.orca_thread_id = orca_parent_id
    elif isinstance(full_parent_id, str) and full_parent_id.startswith("msg_"):
        send_args.orca_thread_id = full_parent_id
    receipt = managed_send(send_args, target, body, sender, reply_to)
    receipt["in_reply_to"] = full_parent_id
    receipt["thread_id"] = thread_id
    code = _wait_for_reply_after_send(args, receipt, sender, reply_to)
    print_receipt(receipt, args.json)
    return code


def common_message_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("message_file", nargs="?", help="UTF-8 message file, or - for stdin")
    parser.add_argument("--message", help="inline message text")
    parser.add_argument(
        "--from", "--from-name", dest="sender",
        help="resolvable Claude, Codex, Antigravity, DSH, or Orca sender address, or 'local-script'; "
        "when omitted, auto-detects the current Claude/Codex/Antigravity/DSH host (failing closed if "
        "multiple host envs are set) and falls back to 'local-script' outside agent hosts",
    )
    parser.add_argument("--reply-to", help="address the receiver should use to reply")
    parser.add_argument(
        "--wait",
        type=wait_seconds,
        default=0,
        metavar="SECONDS",
        help="wait up to SECONDS for receiver-side delivery evidence after accepted send",
    )
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON output")
    parser.add_argument("--codex-delivery", choices=CODEX_DELIVERY_MODES, default="live",
                        help="live tool output for loaded Codex threads (default); "
                        "live-steer uses exact expectedTurnId user text for an active turn "
                        "and keeps tool output for idle; notLoaded may queue automatically; "
                        "explicit queued is a delayed user-visible message, possibly after "
                        "expiry; never a workaround for live failure")
    parser.add_argument(
        "--antigravity-delivery",
        choices=ANTIGRAVITY_DELIVERY_MODES,
        default="auto",
        help="auto resumes idle unlocked Antigravity conversations via `agy -p` and queues "
        "attached_tui/running targets into the durable per-conversation inbox (default); "
        "resume requires an idle unlocked target (fails closed otherwise); "
        "queued writes directly to the inbox without starting `agy -p`",
    )
    parser.add_argument(
        "--antigravity-timeout",
        type=positive_seconds,
        default=antigravity_transport.DEFAULT_ANTIGRAVITY_TIMEOUT_SECONDS,
        metavar="SECONDS",
        help="timeout for `agy -p` direct resume turns (default 120s)",
    )
    parser.add_argument("--topic", help="stable coordination issue/resource key")
    parser.add_argument(
        "--kind",
        choices=("request", "notice", "reply", "state"),
        default="notice",
        help="coordination message kind (default: notice)",
    )
    parser.add_argument("--expires-at", help="ISO timestamp with timezone; required for request/state")
    parser.add_argument("--expires-in", type=wait_seconds, metavar="SECONDS",
                        help="explicit relative lifetime instead of expires-at")
    parser.add_argument("--event", help="explicit new evidence/revision, not a retry counter")
    parser.add_argument("--in-reply-to", help="original coordination message id for reply")
    parser.add_argument(
        "--orca-type",
        choices=orca_transport.ORCA_MESSAGE_TYPES,
        default=None,
        help="Orca orchestration message type override (bot targets: status|question|handoff; default derived from --kind)",
    )
    parser.add_argument(
        "--orca-priority",
        choices=orca_transport.ORCA_PRIORITIES,
        default="normal",
        help="Orca orchestration priority: normal (default), high, or urgent",
    )
    parser.add_argument("--orca-subject", help="explicit subject for Orca orchestration send")
    parser.add_argument("--orca-chat", help="explicit Orca bot chat id (or embed as orca:bot:<Name>/<chat-id>)")
    parser.add_argument("--orca-on", help="paired remote Orca server name for --on")
    parser.add_argument("--orca-on-client", help="paired remote Orca computer name for --on-client")
    parser.add_argument("--orca-run", help="explicit Orca orchestration run id")


def canonical_address(value: str, args) -> str:
    """Resolve the original typed/legacy input, then serialize a Board equality key."""
    if value == "local-script":
        return value
    if orca_transport.is_orca_target(value):
        return orca_address(value)
    if dsh_transport.is_dsh_target(value):
        return dsh_address(value, args.state_dir)
    if antigravity_transport.is_antigravity_target(value):
        try:
            agy_home = getattr(args, "antigravity_home", None) or default_antigravity_home()
            return antigravity_transport.canonical_antigravity_address(
                value, antigravity_home=agy_home
            )
        except antigravity_transport.AntigravityError as exc:
            _raise_antigravity_error(exc)
    if value.startswith("codex:"):
        return "codex:" + resolve_codex(value, args.codex_home)
    entry = resolve_claude(value, args.claude_home)
    return "claude:" + str(entry.get("sessionId") or entry["pid"])


def coordination_actor_key(current_identity: str) -> str:
    """Serialize a known current-host identity for Board equality, without lookup.

    Use only at a direct Board boundary. Never feed this result to a resolver.
    """
    identity = claude_identity_key(current_identity)
    return "claude:" + identity[1] if identity else current_identity


def coordination_current_address(args) -> str:
    """Disambiguate an inherited host identity without selecting another session."""
    explicit = getattr(args, "actor", None)
    sender = getattr(args, "sender", None)
    if explicit is not None and sender is not None and explicit != sender:
        raise PeerError("coord --actor and --from must identify the same current host", EXIT_TARGET)
    selected = explicit if explicit is not None else sender
    if selected is None:
        address = current_address(args.claude_home, args.codex_home, getattr(args, "antigravity_home", None))
        return dsh_address(address, args.state_dir) if dsh_transport.is_dsh_target(address) else address
    if dsh_transport.is_dsh_target(selected):
        if dsh_host_address() != selected:
            raise PeerError("coord --actor differs from the current DSH host identity", EXIT_TARGET)
        return dsh_address(selected, args.state_dir)
    match = re.fullmatch(r"(codex|claude-session|antigravity):([0-9a-f-]{36})", selected)
    if match is None:
        raise PeerError(
            "coord --actor requires an exact codex:, claude-session:, antigravity:, or dsh: address",
            EXIT_TARGET,
        )
    provider, session_id = match.groups()
    try:
        if str(uuid.UUID(session_id)) != session_id:
            raise ValueError("noncanonical UUID")
    except ValueError as exc:
        raise PeerError("coord --actor requires a canonical full UUID", EXIT_TARGET) from exc
    if provider == "codex":
        keys = ("CODEX_THREAD_ID", "CODEX_SESSION_ID")
        observed = [os.environ[key] for key in keys if key in os.environ]
        if not observed or any(value != session_id for value in observed):
            raise PeerError("coord --actor differs from the current Codex host identity", EXIT_TARGET)
    elif provider == "antigravity":
        if os.environ.get("ANTIGRAVITY_CONVERSATION_ID") != session_id:
            raise PeerError(
                "coord --actor differs from the current Antigravity host identity", EXIT_TARGET
            )
    else:
        if os.environ.get("CLAUDE_CODE_SESSION_ID") != session_id:
            raise PeerError("coord --actor differs from the current Claude host identity", EXIT_TARGET)
        if "CLAUDE_CODE_SESSION_NAME" in os.environ:
            name = os.environ["CLAUDE_CODE_SESSION_NAME"]
            if not name.strip():
                raise PeerError("current Claude session name is empty", EXIT_TARGET)
            entry = _select_claude(f"claude:{name}", claude_registry(args.claude_home))
            if entry.get("sessionId") != session_id:
                raise PeerError("current Claude session identities conflict", EXIT_TARGET)
    return selected


def prepare_coordination(board, args, target, body, sender, *, dsh_return_address=None):
    validate_body(body)
    if args.expires_at is not None and args.expires_in is not None:
        raise PeerError("use expires-at or expires-in, not both", EXIT_USAGE)
    if args.expires_in is not None and args.expires_in <= 0:
        raise PeerError("expires-in must be positive", EXIT_USAGE)
    expires = (board.clock() + args.expires_in if args.expires_in is not None
               else coordination.deadline(args.expires_at))
    try:
        canonical_sender = canonical_address(sender, args)
    except PeerError as exc:
        if exc.exit_code == EXIT_TARGET and sender != "local-script":
            raise PeerError(
                f"{exc}; --from must be a resolvable Claude/Codex/Antigravity/DSH/Orca address or 'local-script' "
                "(omit --from for a one-way --kind notice from an unsupported host and "
                "state sender identity in the message body)",
                EXIT_TARGET,
                outcome=exc.outcome,
            ) from exc
        raise
    return board.prepare(canonical_sender, canonical_address(target, args), body,
                         topic=args.topic, kind=args.kind,
                         expires=expires,
                         event=args.event, reply_to=args.in_reply_to,
                         dsh_return_address=dsh_return_address,
                         max_envelope_bytes=getattr(args, "max_envelope_bytes", None))


def managed_send(args, target, body, sender, reply_to):
    if orca_transport.is_orca_target(target):
        try:
            target = orca_transport.canonicalize_target(
                target, chat=getattr(args, "orca_chat", None)
            )["canonical"]
        except orca_transport.OrcaError as exc:
            _raise_orca_error(exc)
    prepare_options = {}
    if dsh_transport.is_dsh_target(reply_to):
        prepare_options["dsh_return_address"] = dsh_address(reply_to, args.state_dir)
    board = coordination.Board(args.state_dir)
    try:
        prepared = prepare_coordination(board, args, target, body, sender, **prepare_options)
        if prepared["status"] != "prepared":
            return {**prepared, "delivery_status": prepared["status"],
                    "transport_status": "not_sent"}
        message_id = prepared["message_id"]
        actor = prepared["metadata"]["sender"]
        try:
            receipt = send_one(
                target,
                prepared["body"],
                actor if orca_transport.is_orca_target(target) else sender,
                reply_to,
                args.wait,
                args.claude_home,
                args.codex_home,
                message_id=message_id,
                codex_delivery=args.codex_delivery,
                antigravity_home=getattr(args, "antigravity_home", None) or default_antigravity_home(),
                state_dir=args.state_dir,
                antigravity_delivery=getattr(args, "antigravity_delivery", "auto"),
                antigravity_timeout=getattr(
                    args,
                    "antigravity_timeout",
                    antigravity_transport.DEFAULT_ANTIGRAVITY_TIMEOUT_SECONDS,
                ),
                **({"dsh_thread_id": prepared.get("thread_id")} if dsh_transport.is_dsh_target(target) else {}),
                orca_bin=getattr(args, "orca_bin", None),
                orca_type=getattr(args, "orca_type", None),
                orca_priority=getattr(args, "orca_priority", "normal"),
                orca_subject=getattr(args, "orca_subject", None),
                orca_chat=getattr(args, "orca_chat", None),
                orca_on=getattr(args, "orca_on", None),
                orca_on_client=getattr(args, "orca_on_client", None),
                orca_run=getattr(args, "orca_run", None),
                orca_thread_id=getattr(args, "orca_thread_id", None),
                kind=getattr(args, "kind", "notice"),
                topic=getattr(args, "topic", None),
            )
        except PeerError as exc:
            # Resolution failures are known pre-send failures. Transport errors
            # can occur after bytes were accepted: retain unknown, never retry.
            outcome = exc.outcome or (
                "not_sent" if exc.exit_code in (EXIT_TARGET, EXIT_USAGE) else "unknown")
            board.commit(message_id, actor, outcome)
            raise
        board.commit(message_id, actor, "accepted", receipt)
        return receipt
    finally:
        board.close()


def native_prepared_input(value):
    """Read the original prepare result without inventing absent send fields."""
    if not isinstance(value, dict):
        raise coordination.CoordinationError("prepare result must be an object")
    status = value.get("status")
    suppressed = {"suppressed_expired", "suppressed_superseded", "suppressed_state_revision",
                  "suppressed_closed_reply", "suppressed_pending"}
    if isinstance(status, str) and status in suppressed:
        return None
    if status != "prepared":
        raise coordination.CoordinationError("original prepare result is not prepared or suppressed")
    message_id = coordination.nonblank(value.get("message_id"), "prepared message_id")
    target = coordination.nonblank(value.get("target"), "prepared target")
    body = coordination.nonblank(value.get("body"), "prepared body")
    metadata = coordination.native_coordination_metadata(body)
    if (metadata is None or metadata != value.get("metadata")
            or metadata["id"] != message_id or metadata["target"] != target):
        raise coordination.CoordinationError("prepare result differs from its original envelope")
    try:
        thread_id = str(uuid.UUID(target.removeprefix("codex:")))
    except ValueError as exc:
        raise coordination.CoordinationError("native-call requires an exact Codex thread target") from exc
    if target != "codex:" + thread_id:
        raise coordination.CoordinationError("native-call requires an exact Codex thread target")
    if len(body.encode("utf-8")) > 1000:
        raise coordination.CoordinationError("prepared body exceeds the native Codex prompt limit")
    return message_id, target, body, metadata, thread_id


def native_transport_outcome(result, thread_id):
    """Recognize the observed native acceptance receipt; all other results stay unknown."""
    if (not isinstance(result, dict) or result.get("isError", False) is not False
            or set(result) - {"content", "isError", "_meta", "structuredContent"}):
        return "unknown"
    content = result.get("content")
    if not isinstance(content, list) or len(content) != 1 or not isinstance(content[0], dict):
        return "unknown"
    block = content[0]
    if block.get("type") != "text" or not isinstance(block.get("text"), str):
        return "unknown"
    try:
        receipt = json.loads(block["text"])
    except ValueError:
        return "unknown"
    if receipt != {"threadId": thread_id}:
        return "unknown"
    if "structuredContent" in result and result["structuredContent"] != receipt:
        return "unknown"
    return "accepted"


def cmd_native_coord(args):
    try:
        prepared = json.loads(args.prepared_json)
    except ValueError as exc:
        raise coordination.CoordinationError("prepare result must be valid JSON") from exc
    selected = native_prepared_input(prepared)
    if selected is None:
        result = {key: prepared[key] for key in ("status", "message_id", "target", "prior_state")
                  if key in prepared}
        print(json.dumps({**result, "transport_status": "not_sent"}, ensure_ascii=False))
        return 0
    message_id, target, body, metadata, thread_id = selected
    actor = coordination_actor_key(coordination_current_address(args))
    board = coordination.Board(args.state_dir)
    try:
        row = board.db.execute("SELECT sender,target FROM messages WHERE id=?", (message_id,)).fetchone()
        claim = board.db.execute("SELECT envelope_digest FROM native_sends WHERE message_id=?",
                                 (message_id,)).fetchone()
        if (row is None or claim is None or row["sender"] != actor or metadata["sender"] != actor
                or row["target"] != target
                or claim["envelope_digest"] != hashlib.sha256(body.encode()).hexdigest()):
            raise coordination.CoordinationError("original prepare result does not match this sender's record")
        if args.operation == "native-call":
            result = {"status": "prepared", "message_id": message_id, "target": target,
                      "arguments": {"threadId": thread_id, "prompt": body}}
        else:
            try:
                receipt = json.loads(args.native_result_json)
            except ValueError as exc:
                raise coordination.CoordinationError("native result must be valid JSON; retain the original send") from exc
            outcome = native_transport_outcome(receipt, thread_id)
            result = {**board.commit(message_id, actor, outcome, receipt),
                      "transport_status": outcome, "target": target}
        print(json.dumps(result, ensure_ascii=False))
        return 0
    finally:
        board.close()


def cmd_work_start(args):
    # Native parent/worker coordination retains its host task tree. Do not even
    # initialize the independent-session database or resolve inherited env IDs.
    if args.mode == "native-task":
        print(json.dumps({"status": "native_task_tree", "registered": False,
                          "next_action": "use native parent and task ownership"}))
        return 0
    try:
        if not args.actor:
            raise ValueError("independent work start requires --actor from the current host, never a history/pack ID")
        actor = coordination_actor_key(coordination_current_address(args))
        resources = list(args.resource)
        scope = args.scope
        if args.repo:
            repo_scope, git_resources = work_start.resource_identity(args.repo, args.path, remote=args.remote)
            scope = scope or repo_scope
            resources.extend(git_resources)
        elif args.path:
            raise ValueError("--path requires --repo")
        if not scope or not args.task:
            raise ValueError("independent work start requires a stable task and repository/project scope")
        board = coordination.Board(args.state_dir)
        try:
            result = work_start.start(board, scope, args.task, actor, resources,
                                      reconciled=args.reconciled_declaration, limit=args.limit,
                                      ttl=getattr(args, "ttl", None))
        finally:
            board.close()
    except ValueError as exc:
        raise PeerError(str(exc), EXIT_TARGET) from exc
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result["status"] == "registered" else EXIT_TARGET


def cmd_coord(args):
    if args.operation == "status" and args.details and args.output is None:
        raise PeerError("coord status --details requires --output to a new file")
    if args.operation == "status" and getattr(args, "actor", None) is not None:
        coordination_current_address(args)
    board = coordination.Board(args.state_dir, read_only=args.operation == "status")
    try:
        if args.operation == "status":
            result = board.status_page(args.scope, limit=args.limit, offset=args.offset,
                                      owners_only=args.owners_only, topic=args.topic,
                                      participant=args.participant, kind=args.kind,
                                      message_id=args.message_id, details=args.details)
            rendered = json.dumps(result, ensure_ascii=False, sort_keys=True) + "\n"
            size = len(rendered.encode("utf-8"))
            if args.output is not None:
                fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    stream.write(rendered)
                print(json.dumps({"output": str(args.output.resolve()), "bytes": size,
                                  "format": result["format"], "owner_page": result["owner_page"],
                                  "message_page": result["message_page"]}, ensure_ascii=False))
            elif size > 65536:
                raise PeerError("coord status exceeds 65536 UTF-8 bytes; lower --limit or export with --output")
            else:
                print(rendered, end="")
            return 0
        else:
            actor = coordination_current_address(args)
            # prepare still resolves the typed actor. The other operations compare
            # the current actor directly with persisted keys, even after exit.
            if args.operation != "prepare":
                actor = coordination_actor_key(actor)
            if args.operation == "claim":
                result = board.claim(args.scope, args.task, actor, args.resource,
                                     ttl=getattr(args, "ttl", None))
            elif args.operation == "renew":
                result = board.renew(args.scope, args.task, actor,
                                     ttl=getattr(args, "ttl", None))
            elif args.operation == "release":
                result = board.release(args.scope, args.task, actor)
            elif args.operation == "prepare":
                return_address = (dsh_address(args.reply_to, args.state_dir)
                                  if dsh_transport.is_dsh_target(args.reply_to) else None)
                result = prepare_coordination(board, args, args.target, message_text(args), actor,
                                              dsh_return_address=return_address)
            elif args.operation == "commit":
                result = board.commit(args.message_id, actor, args.outcome)
            elif args.operation == "receive":
                # Preserve prepared bytes: text I/O normalizes CRLF before hashing.
                raw = (sys.stdin.buffer.read() if args.envelope_file == "-" else
                       Path(args.envelope_file).read_bytes())
                envelope = raw.decode("utf-8")
                result = board.receive(envelope, actor, disposition=args.disposition)
            elif args.operation == "finish":
                result = board.finish(args.message_id, actor)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return EXIT_TARGET if result["status"] == "conflict" else 0
    finally:
        board.close()


def wait_seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("wait must be a number of seconds") from exc
    if not math.isfinite(seconds) or seconds < 0:
        raise argparse.ArgumentTypeError("wait must be finite and nonnegative")
    return seconds


def positive_seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("timeout must be a number of seconds") from exc
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("timeout must be finite and positive")
    return seconds


def reply_message_id(value: str) -> str:
    if not value or any(character.isspace() for character in value):
        raise argparse.ArgumentTypeError("message-id must be nonempty and contain no whitespace")
    return value


def inbound_target(value: str) -> str:
    try:
        if not value.startswith("codex:"):
            raise ValueError
        canonical = f"codex:{uuid.UUID(value.removeprefix('codex:'))}"
        if value != canonical:
            raise ValueError
    except (ValueError, AttributeError) as exc:
        raise argparse.ArgumentTypeError(
            "inspect-inbound target must be an explicit codex:<canonical UUID>"
        ) from exc
    return canonical


def reply_limit(value: str) -> int:
    try:
        limit = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("limit must be an integer") from exc
    if not 1 <= limit <= MAX_REPLY_RESULTS:
        raise argparse.ArgumentTypeError(
            f"limit must be between 1 and {MAX_REPLY_RESULTS}"
        )
    return limit


def list_limit(value: str) -> int:
    try:
        limit = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("limit must be an integer") from exc
    if limit < 1:
        # The truncation probe fetches limit+1 rows; limit <= 0 used to lean on
        # sqlite's LIMIT -1 = unlimited, which the probe would silently reinterpret.
        raise argparse.ArgumentTypeError("limit must be a positive integer")
    return limit


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--claude-home",
        type=Path,
        default=default_claude_home(),
        help="primary Claude config root; standard sibling profiles are scanned too",
    )
    parser.add_argument("--codex-home", type=Path, default=default_codex_home())
    parser.add_argument(
        "--antigravity-home",
        type=Path,
        default=default_antigravity_home(),
        help="Antigravity CLI app data directory (default: $ANTIGRAVITY_APP_DATA_DIR or ~/.gemini/antigravity-cli)",
    )
    parser.add_argument("--state-dir", type=Path, default=coordination.default_root(),
                        help="shared local coordination state, auto-initialized on use")
    parser.add_argument(
        "--orca-bin",
        default=None,
        help="Orca CLI executable override (default: $ORCA_CLI_COMMAND, PATH, or Orca.app; pass 'none' to disable)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    coord_parser = subparsers.add_parser("coord", help="maintain local ownership and message lifecycle")
    operations = coord_parser.add_subparsers(dest="operation", required=True)
    start_parser = operations.add_parser("start", help="atomic work-entry lookup and claim across clones/Forks")
    start_parser.add_argument("--mode", choices=("independent", "native-task"), default="independent",
                              help="native parent/worker tasks keep host ownership and do not register")
    start_parser.add_argument("--repo", type=Path, help="Git checkout; canonical origin identifies all its clones")
    start_parser.add_argument("--remote", default="origin")
    start_parser.add_argument("--path", action="append", default=[], help="file/directory relative to repo root; repeat for owned scope")
    start_parser.add_argument("--resource", action="append", default=[], help="stable non-Git resource key; repeat as needed")
    start_parser.add_argument("--scope", help="project scope, defaults to canonical Git origin")
    start_parser.add_argument("--task", help="stable issue/deliverable key, retained across Forks")
    start_parser.add_argument("--actor", help="exact current-host identity; inherited historical IDs are not accepted")
    start_parser.add_argument("--reconciled-declaration", action="append", default=[],
                              help="exact returned released declaration ID, only after checking owner and actual result")
    start_parser.add_argument("--limit", type=int, default=10, help="matching declarations per class, 1..10; reconciled rows leave the next page")
    start_parser.add_argument("--ttl", type=positive_seconds, default=None,
                              help="optional advisory lease TTL in seconds (60..86400); expired rows remain visible as expired_unreleased")
    start_parser.set_defaults(handler=cmd_work_start)
    status_parser = operations.add_parser(
        "status", help="read-only paged snapshot of active owners and open messages"
    )
    status_parser.add_argument("--scope")
    status_parser.add_argument("--owners-only", action="store_true", help="omit message rows; counts remain visible")
    status_parser.add_argument("--limit", type=int, default=20, help="rows per owner/message page, 1..100 (default 20)")
    status_parser.add_argument("--offset", type=int, default=0, help="nonnegative live-page offset (default 0)")
    status_parser.add_argument("--topic", help="exact message topic; independent of owner scope")
    status_parser.add_argument("--participant", help="exact stored sender or target address")
    status_parser.add_argument("--kind", choices=("request", "notice", "reply", "state"))
    status_parser.add_argument("--message-id", help="one exact open coordination message id")
    status_parser.add_argument("--details", action="store_true", help="full selected rows and receipts; requires --output")
    status_parser.add_argument("--output", type=Path, help="export this page to a new private file; stdout returns a small receipt")
    _owner_op_help = {
        "claim": "declare low-level scope/task/resource ownership (prefer `coord start` for Git repos)",
        "renew": "refresh an active declaration's advisory TTL lease as its recorded owner",
        "release": "release a completed or handed-off declaration as its recorded owner",
    }
    for operation in ("claim", "renew", "release"):
        entry = operations.add_parser(operation, help=_owner_op_help[operation])
        entry.add_argument("--scope", required=True)
        entry.add_argument("--task", required=True)
        if operation == "claim":
            entry.add_argument("--resource", action="append", default=[])
        if operation in ("claim", "renew"):
            entry.add_argument("--ttl", type=positive_seconds, default=None,
                               help="optional advisory lease TTL in seconds (60..86400)")
    prepare_parser = operations.add_parser("prepare", help="preflight native transport without sending")
    prepare_parser.add_argument("target")
    common_message_arguments(prepare_parser)
    prepare_parser.add_argument("--max-envelope-bytes", type=int,
                                help="positive UTF-8 byte limit from the native tool schema; includes coordination framing")
    commit_parser = operations.add_parser(
        "commit", help="record the transport outcome (accepted/not_sent/unknown) of a prepared message"
    )
    commit_parser.add_argument("--message-id", required=True)
    commit_parser.add_argument("--outcome", choices=("accepted", "not_sent", "unknown"), required=True)
    for operation in ("native-call", "commit-native"):
        entry = operations.add_parser(operation, help=(
            "derive Codex native arguments from the original prepare JSON; sends nothing"
            if operation == "native-call" else
            "record the native result using its original prepare JSON, without a hand-copied id"))
        entry.add_argument("--prepared-json", required=True, help="complete original coord prepare JSON")
        if operation == "commit-native":
            entry.add_argument("--native-result-json", required=True, help="complete native CallToolResult, or a captured exception object")
        entry.add_argument("--actor", help="exact current-host address matching its provider environment")
        entry.add_argument("--json", action="store_true", help="include a structured error receipt")
        entry.set_defaults(handler=cmd_native_coord)
    receive_parser = operations.add_parser(
        "receive", help="verify integrity of an inbound coordination envelope and claim/close it"
    )
    receive_parser.add_argument("envelope_file", help="original received envelope, or - for stdin")
    receive_parser.add_argument("--disposition", choices=("no-reply",),
                                help="caller has resolved a non-request notice/reply; validate and finish without creating a reply (does not classify content)")
    finish_parser = operations.add_parser(
        "finish", help="mark a handled coordination message as closed"
    )
    finish_parser.add_argument("--message-id", required=True)
    for entry in (status_parser, prepare_parser, commit_parser, receive_parser, finish_parser,
                  *[operations.choices[n] for n in ("claim", "renew", "release")]):
        entry.add_argument("--actor", help="exact current-host address matching its provider environment; disambiguates inherited host identities")
        entry.set_defaults(handler=cmd_coord)

    list_parser = subparsers.add_parser("list", help="list local peer targets")
    list_parser.add_argument(
        "--provider",
        choices=("all", "claude", "codex", "antigravity", "agy", "dsh", "orca"),
        default="all",
    )
    list_parser.add_argument(
        "--cwd",
        help="filter peers whose workspace cwd matches or is inside this directory",
    )
    list_parser.add_argument(
        "--limit",
        type=list_limit,
        default=30,
        help="max entries per Codex/Antigravity/DSH provider (default 30); Claude sessions are never truncated",
    )
    list_parser.add_argument("--json", action="store_true")
    list_parser.add_argument("--full-titles", action="store_true", help="export complete Codex/Antigravity titles; requires --output")
    list_parser.add_argument("--output", type=Path, help="write selected format to a new file; stdout returns a small receipt")
    list_parser.set_defaults(handler=cmd_list)

    whoami_parser = subparsers.add_parser(
        "whoami", help="print this session's exact reply address"
    )
    whoami_parser.add_argument("--json", action="store_true")
    whoami_parser.set_defaults(handler=cmd_whoami)

    send_parser = subparsers.add_parser("send", help="send one peer message")
    send_parser.add_argument("target")
    common_message_arguments(send_parser)
    send_parser.add_argument(
        "--wait-reply",
        type=positive_seconds,
        default=None,
        metavar="SECONDS",
        help="after accepted send, block via kqueue/poll up to SECONDS waiting for a correlated reply",
    )
    send_parser.set_defaults(handler=cmd_send)

    reply_parser = subparsers.add_parser(
        "reply", help="one-command reply to a message id (or unambiguous >=8-hex prefix)"
    )
    reply_parser.add_argument("message_id", type=reply_message_id, help="parent message id or >=8-hex prefix")
    reply_parser.add_argument("message_file", nargs="?", help="UTF-8 reply file, or - for stdin")
    reply_parser.add_argument("--message", help="inline reply text")
    reply_parser.add_argument("--from", "--from-name", dest="sender", help="explicit sender override (defaults to current host)")
    reply_parser.add_argument("--reply-to", help="explicit reply-to override")
    reply_parser.add_argument(
        "--wait",
        type=wait_seconds,
        default=0,
        metavar="SECONDS",
        help="wait up to SECONDS for receiver-side delivery evidence after accepted reply",
    )
    reply_parser.add_argument(
        "--wait-reply",
        type=positive_seconds,
        default=None,
        metavar="SECONDS",
        help="after accepted reply, block via kqueue/poll up to SECONDS waiting for a follow-up reply",
    )
    reply_parser.add_argument(
        "--codex-delivery",
        choices=CODEX_DELIVERY_MODES,
        default="live",
        help="Codex delivery mode: live (default), live-steer, or explicit queued",
    )
    reply_parser.add_argument(
        "--antigravity-delivery",
        choices=ANTIGRAVITY_DELIVERY_MODES,
        default="auto",
        help="Antigravity delivery mode: auto (default), resume, or queued",
    )
    reply_parser.add_argument(
        "--antigravity-timeout",
        type=positive_seconds,
        default=antigravity_transport.DEFAULT_ANTIGRAVITY_TIMEOUT_SECONDS,
        metavar="SECONDS",
        help="timeout for `agy -p` direct resume turns (default 120s)",
    )
    reply_parser.add_argument("--json", action="store_true", help="emit machine-readable JSON output")
    reply_parser.set_defaults(handler=cmd_reply)

    wait_parser = subparsers.add_parser(
        "wait", help="block without polling loops until a reply or new inbox message arrives"
    )
    wait_mode = wait_parser.add_mutually_exclusive_group(required=True)
    wait_mode.add_argument(
        "--message-id",
        type=reply_message_id,
        help="wait for a reply correlated to this outbound id (or unambiguous >=8-hex prefix)",
    )
    wait_mode.add_argument("--inbox", action="store_true", help="wait for any unread message in target's inbox")
    wait_parser.add_argument("target", nargs="?", help="inbox owner address (defaults to current host)")
    wait_parser.add_argument(
        "--timeout",
        type=positive_seconds,
        default=60.0,
        metavar="SECONDS",
        help="finite wait deadline in seconds (default 60, max 3600)",
    )
    wait_parser.add_argument("--json", action="store_true", help="emit machine-readable JSON output")
    wait_parser.set_defaults(handler=cmd_wait)

    broadcast_parser = subparsers.add_parser("broadcast", help="send to explicit targets")
    broadcast_parser.add_argument(
        "--to",
        dest="targets",
        action="append",
        required=True,
        help="explicit recipient address; repeat once per target (never comma-joined)",
    )
    broadcast_parser.add_argument(
        "--confirm-count",
        type=int,
        required=True,
        help="must match the deduplicated target count after reviewing the recipient list",
    )
    broadcast_parser.add_argument(
        "--contract",
        help=(
            f"name the contract mandating fan-out beyond "
            f"{BROADCAST_MAX_WITHOUT_CONTRACT} targets (e.g. pkm-wrap-up)"
        ),
    )
    common_message_arguments(broadcast_parser)
    broadcast_parser.set_defaults(handler=cmd_broadcast)

    verify_parser = subparsers.add_parser("verify", help="read receiver-side evidence")
    verify_parser.add_argument("target")
    verify_parser.add_argument("--message-id", required=True)
    verify_parser.add_argument(
        "--wait",
        type=wait_seconds,
        default=0,
        metavar="SECONDS",
        help="wait up to SECONDS for receiver-side evidence before returning unverified",
    )
    verify_parser.add_argument("--json", action="store_true", help="emit machine-readable JSON output")
    verify_parser.set_defaults(handler=cmd_verify)

    replies_parser = subparsers.add_parser(
        "replies", help="read replies correlated to one outbound message"
    )
    replies_parser.add_argument(
        "target", help="original sender's inbox address, not the remote recipient"
    )
    replies_parser.add_argument(
        "--message-id", type=reply_message_id, required=True, help="original outbound id"
    )
    replies_parser.add_argument("--limit", type=reply_limit, default=20)
    replies_parser.add_argument("--json", action="store_true")
    replies_parser.set_defaults(handler=cmd_replies)

    inbound_parser = subparsers.add_parser(
        "inspect-inbound", help="read one exact Codex inbound envelope without consuming it"
    )
    inbound_parser.add_argument("target", type=inbound_target, help="explicit codex:<canonical UUID>")
    inbound_parser.add_argument(
        "--message-id", type=reply_message_id, required=True, help="exact own-envelope id"
    )
    inbound_parser.add_argument("--json", action="store_true")
    inbound_parser.set_defaults(handler=cmd_inspect_inbound)

    inbox_parser = subparsers.add_parser(
        "inbox", help="read (or explicitly --ack) unread peer messages across Claude, Codex, Antigravity, DSH, or Orca"
    )
    inbox_parser.add_argument(
        "target",
        nargs="?",
        help="target address (claude-session:/codex:/antigravity:/agy:/dsh:/orca:); defaults to current host",
    )
    inbox_parser.add_argument("--all", action="store_true", help="include already-drained messages")
    inbox_parser.add_argument("--ack", action="store_true", help="atomically mark unread messages as drained")
    inbox_parser.add_argument("--json", action="store_true")
    inbox_parser.set_defaults(handler=cmd_inbox)
    return parser


ERROR_RECEIPT_OUTCOMES = ("not_sent", "unknown")


def error_receipt_outcome(outcome: Any) -> str:
    """Serialize a delivery outcome for the JSON error receipt.

    Trust only the outcomes the delivery paths actually record on PeerError
    (and `coord commit --outcome` accepts); anything else -- unrecognized
    values included -- serializes as "unknown". The receipt never infers an
    outcome from the human-readable message text, so generic coordination or
    OS failures can never claim not_sent.
    """
    return outcome if type(outcome) is str and outcome in ERROR_RECEIPT_OUTCOMES else "unknown"


def emit_json_error_receipt(args: argparse.Namespace, outcome: Any, error: Exception) -> None:
    """Give --json consumers a parseable error receipt on stdout.

    The caller prints the human diagnostic on stderr unchanged; this only adds
    structured output for commands that requested JSON.
    """
    if not getattr(args, "json", False):
        return
    receipt = {"status": "error", "outcome": error_receipt_outcome(outcome), "error": str(error)}
    reason_code = getattr(error, "reason_code", None)
    if isinstance(reason_code, str) and reason_code:
        receipt["reason_code"] = reason_code
    next_command = getattr(error, "next_command", None)
    if isinstance(next_command, str) and next_command:
        receipt["next_command"] = next_command
    if getattr(error, "operator_only", False):
        receipt["operator_only"] = True
    print(json.dumps(receipt, ensure_ascii=False, sort_keys=True))


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    args.claude_home = args.claude_home.expanduser()
    args.codex_home = args.codex_home.expanduser()
    args.antigravity_home = args.antigravity_home.expanduser()
    try:
        return int(args.handler(args))
    except PeerError as exc:
        print(f"error: {exc}", file=sys.stderr)
        emit_json_error_receipt(args, exc.outcome, exc)
        return exc.exit_code
    except coordination.EnvelopeLimitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        emit_json_error_receipt(args, "not_sent", exc)
        return EXIT_USAGE
    except (coordination.CoordinationError, sqlite3.Error, OSError) as exc:
        print(f"error: coordination state/input unavailable: {exc}; retain state", file=sys.stderr)
        emit_json_error_receipt(args, "unknown", exc)
        return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
