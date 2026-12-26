#!/usr/bin/env python3
"""Deterministic local registry, preferences, receipts, and post-top-up hook runner.

Implements Dependency Inversion for api-provider-topup:
- Stores non-secret provider metadata, preferences, and order-bound receipts
  outside the Skill bundle at
  `${API_PROVIDER_TOPUP_CONFIG_DIR:-${XDG_CONFIG_HOME:-~/.config}/api-provider-topup}`.
- Enforces strict slug allowlists, symlink rejection, atomic 0600/0700 writes,
  immutable fail-closed payment invariants, strict ASCII URL/port/userinfo
  checks, secondary defense-in-depth Anti-Secret scanning, mode-scoped live
  prerequisite checks, order-bound settlement verification, persistent hook
  mutation state (preventing duplicate POST on resume), and origin-scoped
  no-redirect private-CIDR HTTP hooks with full key+value secret scrubbing.

Exit codes:
  0: Ready / operation succeeded (note: show-provider and list-providers also
     return 0 on successful readback even when JSON `ready` is false).
  2: Invalid args, unsafe slug/URL/path, symlink violation, malformed JSON,
     unsafe payment policy, secret-in-state violation, contradictory hook
     expectations, unconfirmed delete, missing order evidence, dry-run auth
     failure, settlement_unconfirmed, hook_already_executed, or definite
     mutation failure. Structured JSON error on stderr; zero tracebacks.
  3: Valid execution needing context (`needs_context`), disambiguation
     (`ambiguous`), settlement reconciliation (`reconciliation_needed`), or
     uncertain hook reconciliation (`hook_uncertain` / `hook_reconciliation_needed`).
     Structured JSON payload on stdout.
  4: Hook mutation (`--execute`) succeeded (persisted as `hook_executed`) or
     `--verify-only` ran, but post-hook verification readback failed, missed
     its expected value, or returned an incomplete response. Retry safely with
     `--verify-only` instead of repeating POST. Structured JSON on stdout.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import http.client
import ipaddress
import json
import math
import os
import re
import secrets
import socket
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Set, Tuple

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None  # type: ignore[assignment]

SCHEMA_VERSION = 1

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
RECEIPT_ID_RE = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
ENV_VAR_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
JSON_PATH_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9-]+$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
ASCII_PORT_RE = re.compile(r"^[0-9]{1,5}$")
ASCII_HOSTNAME_RE = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.?$"
)
EMBEDDED_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)

VALID_MODES = (
    "check-balance",
    "topup-qr",
    "reissue-qr",
    "confirm-and-recover",
    "register",
)

VALID_RECEIPT_PHASES = (
    "awaiting_payment",
    "balance_confirmed",
    "hook_dispatching",
    "hook_executed",
    "hook_uncertain",
    "verified",
)

PROGRESSED_RECEIPT_PHASES = frozenset({
    "balance_confirmed",
    "hook_dispatching",
    "hook_executed",
    "hook_uncertain",
    "verified",
})

POST_SETTLEMENT_PHASES = frozenset({
    "hook_dispatching",
    "hook_executed",
    "hook_uncertain",
    "verified",
})

MODE_BLOCKING_SLOTS: Dict[str, Tuple[str, ...]] = {
    "check-balance": ("console_url", "account_identifier", "credential_ref"),
    "topup-qr": ("console_url", "topup_url", "account_identifier", "credential_ref"),
    "reissue-qr": ("console_url", "topup_url", "account_identifier", "credential_ref"),
    "confirm-and-recover": ("console_url", "account_identifier", "credential_ref"),
    "register": (),
}

OPTIONAL_PROVIDER_SLOTS: Tuple[str, ...] = (
    "topup_url",
    "browser_profile",
    "preferred_channel",
    "currency",
    "fee_notes",
    "post_topup_hook",
)

CLEARABLE_PROVIDER_FIELDS = frozenset({
    "display_name",
    "aliases",
    "console_url",
    "topup_url",
    "account_identifier",
    "browser_profile",
    "preferred_channel",
    "currency",
    "fee_notes",
    "credential_ref",
    "post_topup_hook",
    "extra_doc_paths",
    "notes",
})

CLEARABLE_PREF_FIELDS = frozenset({
    "default_browser_profile",
    "notes",
    "preferred_payment_channels",
    "qr_output_mode",
    "max_autonomous_verification_probe_usd",
})

ALLOWED_CREDENTIAL_KINDS = frozenset({
    "markdown_file",
    "browser_autofill",
    "env_var",
    "keychain",
    "password_manager_cli",
    "manual_handoff",
})

ALLOWED_HOOK_KINDS = frozenset({"none", "http_post_json"})
ALLOWED_HOOK_METHODS = frozenset({"POST", "PUT", "PATCH"})
ALLOWED_QR_MODES = frozenset({"auto", "orca-html", "png"})

DEFAULT_PREFERENCES: Dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "require_explicit_user_payment_action": True,
    "allow_auto_charge_saved_card": False,
    "max_autonomous_verification_probe_usd": 0.0,
    "preferred_payment_channels": ["wechat_pay", "alipay"],
    "default_browser_profile": None,
    "qr_output_mode": "auto",
    "notes": "",
}

ALLOWED_POINTER_KEYS = frozenset({
    "credential_ref",
    "password_pattern",
    "email_pattern",
    "username_env",
    "password_env",
    "token_json_path",
    "auth_token_json_path",
    "auth_env_var",
    "auth_config_path",
    "auth_header_name",
    "auth_scheme",
    "post_topup_hook",
    "login_data_path",
    "item_ref",
    "qr_pixel_sha256",
})

SAFE_POINTER_SUFFIXES = (
    "_env",
    "_env_var",
    "_pattern",
    "_json_path",
    "_config_path",
    "_ref",
    "_header_name",
    "_scheme",
    "_hint",
)

FORBIDDEN_SECRET_KEYS = frozenset({
    "password",
    "passwd",
    "pwd",
    "passphrase",
    "secret",
    "client_secret",
    "webhook_secret",
    "signing_secret",
    "api_key",
    "apikey",
    "api_secret",
    "access_key",
    "secret_key",
    "token",
    "access_token",
    "refresh_token",
    "id_token",
    "session_token",
    "service_token",
    "bearer_token",
    "auth_token",
    "csrf_token",
    "cookie",
    "cookies",
    "set_cookie",
    "private_key",
    "ssh_key",
    "pem",
    "authorization",
    "auth_header",
    "x_api_key",
    "credential",
    "credentials",
})

FORBIDDEN_KEY_SUFFIXES = (
    "_password",
    "_passwd",
    "_secret",
    "_api_key",
    "_apikey",
    "_token",
    "_cookie",
    "_cookies",
    "_private_key",
    "_auth_header",
)

SECRET_QUERY_PARAMS = frozenset({
    "token",
    "key",
    "secret",
    "password",
    "passwd",
    "apikey",
    "api_key",
    "access_token",
    "refresh_token",
    "session",
    "session_id",
    "auth",
    "sig",
    "signature",
    "client_secret",
})

SAFE_AUTH_PROSE_WORDS = frozenset({
    "authentication",
    "authorization",
    "credentials",
    "header",
    "scheme",
    "token",
    "tokens",
    "flow",
    "mode",
    "auth",
})

BEARER_BASIC_RE = re.compile(r"(?i)(?:^|\s)(?:Bearer|Basic)\s+(\S+)")

SECRET_VALUE_PATTERNS: Tuple[Tuple[str, re.Pattern], ...] = (
    (
        "sk_api_key",
        re.compile(
            r"(?<![A-Za-z0-9_-])sk-(?:ant-|proj-|svcacct-|admin-|or-v1-|live-|test-)?[A-Za-z0-9_-]{16,}"
        ),
    ),
    (
        "github_token",
        re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    ),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    (
        "stripe_secret_or_session",
        re.compile(r"\b(?:cs|pk|sk|rk|whsec)_(?:live|test)_[A-Za-z0-9]{12,}\b"),
    ),
    ("jwt_token", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{6,}\b")),
    ("pem_private_key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    (
        "cookie_value",
        re.compile(r"(?i)\b(?:sessionid|sid|__Secure-[A-Za-z0-9_-]+|connect\.sid)=[A-Za-z0-9._%-]{12,}"),
    ),
)

# Exact permitted destination networks under default allow_non_private_host=False.
# Deliberately avoids Python's broader ip.is_private (which accepts RFC 5737/3849
# documentation ranges such as 192.0.2.1 and 2001:db8::1) and link-local ranges.
ALLOWED_PRIVATE_V4_NETS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),  # RFC 6598 / Tailscale CGNAT
)

ALLOWED_PRIVATE_V6_NETS = (
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),  # IPv6 ULA
)

SETTLEMENT_EPSILON = 1e-6
MAX_VERIFY_PROJECTION_BYTES = 2048
MAX_HTTP_READ_BYTES = 262144


class RegistryError(Exception):
    """Structured fail-closed error emitted as JSON on stderr (exit 2)."""

    def __init__(self, code: str, message: str, details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


class UncertainWriteError(Exception):
    """Raised when a POST mutation fails after send/timeout/5xx with uncertain server state."""

    def __init__(self, code: str, reason: str, http_status: Optional[int] = None) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.http_status = http_status


def _is_int_not_bool(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num_not_bool(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _json_equal(left: Any, right: Any) -> bool:
    """Strict JSON equality: bool is never equal to int/float (False != 0, True != 1)."""
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return float(left) == float(right)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_json_equal(a, b) for a, b in zip(left, right))
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_json_equal(left[k], right[k]) for k in left)
    return type(left) is type(right) and left == right


def validate_slug(slug: Any) -> str:
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug) or ".." in slug:
        raise RegistryError(
            "invalid_slug",
            "Provider slug must match ^[a-z0-9][a-z0-9._-]{0,63}$ without '..'.",
            {"slug": slug},
        )
    return slug


def resolve_config_dir() -> Path:
    """Resolve config dir matching `${API_PROVIDER_TOPUP_CONFIG_DIR:-${XDG_CONFIG_HOME:-~/.config}/api-provider-topup}`."""
    override = os.environ.get("API_PROVIDER_TOPUP_CONFIG_DIR")
    if override and override.strip():
        return Path(os.path.expanduser(override.strip()))
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg and xdg.strip():
        base = Path(os.path.expanduser(xdg.strip()))
    else:
        base = Path.home() / ".config"
    return base / "api-provider-topup"


def _canonicalize_local_path(raw_path: str) -> str:
    return str(Path(os.path.expanduser(raw_path.strip())).resolve())


def _ensure_not_symlink(path: Path, label: str) -> None:
    if path.is_symlink():
        raise RegistryError(
            "symlink_violation",
            f"Refusing symlinked {label}: {path}",
            {"path": str(path), "label": label},
        )


def _ensure_dir_safe(
    path: Path, label: str, create: bool = False, enforce_mode: bool = False
) -> None:
    _ensure_not_symlink(path, label)
    if path.exists():
        if not path.is_dir():
            raise RegistryError(
                "invalid_store_path",
                f"Expected directory for {label}, found non-directory: {path}",
                {"path": str(path), "label": label},
            )
        if create or enforce_mode:
            os.chmod(path, 0o700)
    elif create:
        path.mkdir(parents=True, mode=0o700, exist_ok=True)
        os.chmod(path, 0o700)


def _atomic_write_json(target: Path, payload: Dict[str, Any], label: str) -> None:
    parent = target.parent
    _ensure_dir_safe(parent, f"{label} directory", create=True, enforce_mode=True)
    _ensure_not_symlink(target, label)
    resolved_parent = parent.resolve()
    resolved_target = target.resolve()
    if not resolved_target.is_relative_to(resolved_parent):
        raise RegistryError(
            "path_traversal",
            f"Resolved target path escapes {label} directory.",
            {"path": str(target)},
        )
    data = (json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=False) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=str(parent))
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        _ensure_not_symlink(target, label)
        os.replace(str(tmp_path), str(target))
        os.chmod(target, 0o600)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def _read_json_file(path: Path, label: str) -> Dict[str, Any]:
    _ensure_not_symlink(path, label)
    if not path.is_file():
        raise RegistryError("invalid_store_path", f"Expected regular file for {label}: {path}")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise RegistryError("read_error", f"Failed to read {label}: {type(exc).__name__}", {"path": str(path)}) from exc
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RegistryError(
            "invalid_utf8",
            f"{label} is not valid UTF-8.",
            {"path": str(path)},
        ) from exc
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RegistryError(
            "malformed_json",
            f"{label} contains malformed JSON (line {exc.lineno}, col {exc.colno}).",
            {"path": str(path)},
        ) from exc
    if not isinstance(parsed, dict):
        raise RegistryError(
            "invalid_schema",
            f"{label} must contain a JSON object.",
            {"path": str(path)},
        )
    return parsed


def _looks_like_auth_secret(value: str) -> bool:
    stripped = value.strip()
    for match in BEARER_BASIC_RE.finditer(value):
        candidate = match.group(1).rstrip(",.;:)")
        if len(candidate) < 8:
            continue
        if candidate.lower() in SAFE_AUTH_PROSE_WORDS:
            continue
        has_token_chars = bool(re.search(r"[0-9._+/=-]", candidate))
        has_mixed_case = any(c.islower() for c in candidate) and any(c.isupper() for c in candidate)
        is_exact_header = match.group(0).strip() == stripped
        if has_token_chars or has_mixed_case or is_exact_header:
            return True
    return False


def _check_secret_string(value: str, field_path: str) -> None:
    if _looks_like_auth_secret(value):
        raise RegistryError(
            "secret_in_state",
            f"Secret-like value (auth_header_value) is forbidden in persisted state at '{field_path}'.",
            {"field": field_path, "rule": "auth_header_value"},
        )
    for pattern_name, pattern in SECRET_VALUE_PATTERNS:
        if pattern.search(value):
            raise RegistryError(
                "secret_in_state",
                f"Secret-like value ({pattern_name}) is forbidden in persisted state at '{field_path}'.",
                {"field": field_path, "rule": pattern_name},
            )
    for url_match in EMBEDDED_URL_RE.finditer(value):
        raw_url = url_match.group(0).rstrip(".,;)")
        parsed = urllib.parse.urlsplit(raw_url)
        if parsed.username is not None or parsed.password is not None:
            raise RegistryError(
                "secret_in_state",
                f"Embedded URL userinfo is forbidden in persisted state at '{field_path}'.",
                {"field": field_path, "rule": "url_userinfo"},
            )
    if "?" in value or ("#" in value and "=" in value):
        parsed = urllib.parse.urlsplit(value)
        param_sources = []
        if parsed.query:
            param_sources.append(("secret_query_param", parsed.query))
        elif "?" in value:
            param_sources.append(("secret_query_param", value.split("?", 1)[1].split("#", 1)[0]))
        if parsed.fragment and "=" in parsed.fragment:
            param_sources.append(("secret_fragment_param", parsed.fragment))
        for rule_name, qs in param_sources:
            for param_name, param_val in urllib.parse.parse_qsl(qs, keep_blank_values=True):
                norm_param = param_name.strip().lower().replace("-", "_")
                if norm_param in SECRET_QUERY_PARAMS and param_val.strip():
                    raise RegistryError(
                        "secret_in_state",
                        f"URL parameter '{param_name}' carries a secret-like value at '{field_path}'.",
                        {"field": field_path, "rule": rule_name, "param": param_name},
                    )


def _is_forbidden_key(key: str) -> bool:
    norm = key.strip().lower().replace("-", "_")
    if norm in ALLOWED_POINTER_KEYS:
        return False
    if any(norm.endswith(suffix) for suffix in SAFE_POINTER_SUFFIXES):
        return False
    if norm in FORBIDDEN_SECRET_KEYS:
        return True
    return any(norm.endswith(suffix) for suffix in FORBIDDEN_KEY_SUFFIXES)


def scan_for_secrets(obj: Any, path: str = "$") -> None:
    """Secondary defense-in-depth scan rejecting forbidden keys and secret-shaped strings."""
    if isinstance(obj, dict):
        for key, value in obj.items():
            key_str = str(key)
            child_path = f"{path}.{key_str}"
            if _is_forbidden_key(key_str):
                raise RegistryError(
                    "secret_in_state",
                    f"Forbidden secret key '{key_str}' at '{child_path}'. Store only typed pointers.",
                    {"field": child_path, "rule": "forbidden_key"},
                )
            scan_for_secrets(value, child_path)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            scan_for_secrets(item, f"{path}[{idx}]")
    elif isinstance(obj, str):
        _check_secret_string(obj, path)


def _validate_ascii_hostname(hostname: str, field: str) -> None:
    if not hostname or not hostname.isascii() or len(hostname) > 253:
        raise RegistryError(
            "invalid_url",
            f"'{field}' must contain a valid ASCII hostname or IP literal.",
            {"field": field},
        )
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in hostname):
        raise RegistryError(
            "invalid_url",
            f"'{field}' hostname must not contain whitespace or control characters.",
            {"field": field},
        )
    try:
        ipaddress.ip_address(hostname)
        return
    except ValueError:
        pass
    if not ASCII_HOSTNAME_RE.fullmatch(hostname):
        raise RegistryError(
            "invalid_url",
            f"'{field}' has an invalid hostname syntax.",
            {"field": field},
        )


def _validate_port(parsed: urllib.parse.SplitResult, field: str) -> Optional[int]:
    netloc = parsed.netloc
    if not netloc.isascii():
        raise RegistryError(
            "invalid_url",
            f"'{field}' authority (host/port) must be pure ASCII.",
            {"field": field},
        )
    hostport = netloc.rsplit("@", 1)[-1]
    if hostport.startswith("["):
        closing = hostport.find("]")
        if closing == -1:
            raise RegistryError("invalid_url", f"'{field}' has malformed IPv6 host syntax.", {"field": field})
        rest = hostport[closing + 1 :]
    else:
        if hostport.count(":") > 1:
            raise RegistryError("invalid_url", f"'{field}' has malformed host:port syntax.", {"field": field})
        rest = hostport.partition(":")[1] + hostport.partition(":")[2] if ":" in hostport else ""
    if rest:
        if not rest.startswith(":"):
            raise RegistryError("invalid_url", f"'{field}' has malformed port delimiter.", {"field": field})
        raw_port = rest[1:]
        if not ASCII_PORT_RE.fullmatch(raw_port):
            raise RegistryError(
                "invalid_url",
                f"'{field}' must specify an ASCII numeric TCP port in 1..65535.",
                {"field": field},
            )
        port_num = int(raw_port)
        if port_num < 1 or port_num > 65535:
            raise RegistryError(
                "invalid_url",
                f"'{field}' TCP port must be in 1..65535.",
                {"field": field},
            )
        return port_num
    try:
        port_val = parsed.port
    except ValueError as exc:
        raise RegistryError(
            "invalid_url",
            f"'{field}' has an invalid TCP port.",
            {"field": field},
        ) from exc
    if port_val is not None and (port_val < 1 or port_val > 65535):
        raise RegistryError(
            "invalid_url",
            f"'{field}' TCP port must be in 1..65535.",
            {"field": field},
        )
    return port_val


def _validate_http_url(url: Any, field: str) -> str:
    if not isinstance(url, str) or not url.strip():
        raise RegistryError("invalid_schema", f"'{field}' must be a non-empty HTTP(S) URL.")
    cleaned = url.strip()
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise RegistryError(
            "invalid_url",
            f"'{field}' must not contain whitespace or control characters.",
            {"field": field},
        )
    parsed = urllib.parse.urlsplit(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise RegistryError(
            "invalid_url",
            f"'{field}' must use an http or https URL with a valid hostname.",
            {"field": field, "scheme": parsed.scheme},
        )
    if parsed.username is not None or parsed.password is not None:
        raise RegistryError(
            "secret_in_state",
            f"'{field}' must not contain embedded URL credentials.",
            {"field": field, "rule": "url_userinfo"},
        )
    _validate_port(parsed, field)
    _validate_ascii_hostname(parsed.hostname, field)
    _check_secret_string(cleaned, field)
    return cleaned


def _url_origin(url: str) -> Tuple[str, str, int]:
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower().rstrip(".")
    port = parsed.port
    if port is None:
        port = 443 if scheme == "https" else 80
    return scheme, host, port


def is_private_or_loopback_host(hostname: str) -> bool:
    """Allow ONLY exact localhost or numeric IPs in Loopback, RFC1918, CGNAT 100.64/10, or IPv6 ULA."""
    host = hostname.strip().lower().rstrip(".")
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if isinstance(ip, ipaddress.IPv4Address):
        return any(ip in net for net in ALLOWED_PRIVATE_V4_NETS)
    return any(ip in net for net in ALLOWED_PRIVATE_V6_NETS)


def _validate_hook_host_policy(url: str, allow_non_private: bool, field: str) -> None:
    parsed = urllib.parse.urlsplit(url)
    hostname = parsed.hostname or ""
    if not allow_non_private and not is_private_or_loopback_host(hostname):
        raise RegistryError(
            "disallowed_hook_host",
            f"Hook {field} host '{hostname}' is outside allowed private/loopback/CGNAT CIDRs and allow_non_private_host is false.",
            {"field": field, "hostname": hostname},
        )


def _validate_non_empty_str(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RegistryError("invalid_schema", f"'{field}' must be a non-empty string.")
    return value.strip()


def _validate_str_list(value: Any, field: str) -> List[str]:
    if not isinstance(value, list):
        raise RegistryError("invalid_schema", f"'{field}' must be a list of non-empty strings.")
    result: List[str] = []
    for idx, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise RegistryError(
                "invalid_schema",
                f"'{field}[{idx}]' must be a non-empty string.",
            )
        result.append(item.strip())
    return result


def validate_credential_ref(ref: Any, normalize_paths: bool = False) -> Dict[str, Any]:
    if not isinstance(ref, dict):
        raise RegistryError("invalid_schema", "'credential_ref' must be an object.")
    kind = ref.get("kind")
    if kind not in ALLOWED_CREDENTIAL_KINDS:
        raise RegistryError(
            "invalid_schema",
            f"'credential_ref.kind' must be one of {sorted(ALLOWED_CREDENTIAL_KINDS)}.",
            {"kind": kind},
        )
    scan_for_secrets(ref, "$.credential_ref")
    cleaned = dict(ref)

    if kind == "markdown_file":
        raw_path = _validate_non_empty_str(cleaned.get("path"), "credential_ref.path")
        cleaned["path"] = _canonicalize_local_path(raw_path) if normalize_paths else raw_path
        for opt in ("email_pattern", "password_pattern", "section_hint"):
            if opt in cleaned and cleaned[opt] is not None:
                if not isinstance(cleaned[opt], str):
                    raise RegistryError("invalid_schema", f"'credential_ref.{opt}' must be a string.")
                if opt.endswith("_pattern") and cleaned[opt]:
                    try:
                        compiled = re.compile(cleaned[opt])
                    except re.error as exc:
                        raise RegistryError(
                            "invalid_regex",
                            f"'credential_ref.{opt}' is not a valid regex: {exc}",
                            {"field": f"credential_ref.{opt}"},
                        ) from exc
                    if compiled.groups < 1:
                        raise RegistryError(
                            "invalid_regex",
                            f"'credential_ref.{opt}' must contain at least one capture group (...) for extraction.",
                            {"field": f"credential_ref.{opt}"},
                        )
    elif kind == "browser_autofill":
        cleaned["origin_hint"] = _validate_http_url(
            cleaned.get("origin_hint"), "credential_ref.origin_hint"
        )
        if "browser_profile" in cleaned and cleaned["browser_profile"] is not None:
            cleaned["browser_profile"] = _validate_non_empty_str(
                cleaned["browser_profile"], "credential_ref.browser_profile"
            )
        if "login_data_path" in cleaned and cleaned["login_data_path"] is not None:
            ldp = _validate_non_empty_str(cleaned["login_data_path"], "credential_ref.login_data_path")
            cleaned["login_data_path"] = _canonicalize_local_path(ldp) if normalize_paths else ldp
    elif kind == "env_var":
        u_env = cleaned.get("username_env")
        p_env = cleaned.get("password_env")
        if u_env is None and p_env is None:
            raise RegistryError(
                "invalid_schema",
                "'credential_ref' of kind 'env_var' requires 'username_env' and/or 'password_env'.",
            )
        for opt, val in (("username_env", u_env), ("password_env", p_env)):
            if val is not None:
                if not isinstance(val, str) or not ENV_VAR_RE.fullmatch(val):
                    raise RegistryError(
                        "invalid_schema",
                        f"'credential_ref.{opt}' must be a valid environment variable name.",
                    )
    elif kind == "keychain":
        cleaned["service"] = _validate_non_empty_str(cleaned.get("service"), "credential_ref.service")
        cleaned["account"] = _validate_non_empty_str(cleaned.get("account"), "credential_ref.account")
    elif kind == "password_manager_cli":
        cleaned["tool"] = _validate_non_empty_str(cleaned.get("tool"), "credential_ref.tool")
        cleaned["item_ref"] = _validate_non_empty_str(cleaned.get("item_ref"), "credential_ref.item_ref")
        if "vault" in cleaned and cleaned["vault"] is not None:
            cleaned["vault"] = _validate_non_empty_str(cleaned["vault"], "credential_ref.vault")
    elif kind == "manual_handoff":
        if "login_url" in cleaned and cleaned["login_url"] is not None:
            cleaned["login_url"] = _validate_http_url(cleaned["login_url"], "credential_ref.login_url")
        if "instructions" in cleaned and cleaned["instructions"] is not None and not isinstance(
            cleaned["instructions"], str
        ):
            raise RegistryError("invalid_schema", "'credential_ref.instructions' must be a string.")
    return cleaned


def validate_post_topup_hook(hook: Any, normalize_paths: bool = False) -> Dict[str, Any]:
    if not isinstance(hook, dict):
        raise RegistryError("invalid_schema", "'post_topup_hook' must be an object.")
    kind = hook.get("kind")
    if kind not in ALLOWED_HOOK_KINDS:
        raise RegistryError(
            "invalid_schema",
            f"'post_topup_hook.kind' must be one of {sorted(ALLOWED_HOOK_KINDS)}.",
            {"kind": kind},
        )
    scan_for_secrets(hook, "$.post_topup_hook")
    if kind == "none":
        return {"kind": "none"}

    cleaned = dict(hook)
    url = _validate_http_url(cleaned.get("url"), "post_topup_hook.url")
    cleaned["url"] = url
    method = cleaned.get("method", "POST")
    if not isinstance(method, str) or method.upper() not in ALLOWED_HOOK_METHODS:
        raise RegistryError(
            "invalid_schema",
            f"'post_topup_hook.method' must be one of {sorted(ALLOWED_HOOK_METHODS)}.",
        )
    cleaned["method"] = method.upper()

    body = cleaned.get("body", {})
    if not isinstance(body, dict):
        raise RegistryError("invalid_schema", "'post_topup_hook.body' must be a JSON object.")

    allow_non_private = cleaned.get("allow_non_private_host", False)
    if not isinstance(allow_non_private, bool):
        raise RegistryError("invalid_schema", "'post_topup_hook.allow_non_private_host' must be a boolean.")

    _validate_hook_host_policy(url, allow_non_private, "url")

    has_cfg = cleaned.get("auth_config_path") is not None
    has_path = cleaned.get("auth_token_json_path") is not None
    has_env = cleaned.get("auth_env_var") is not None
    if has_cfg != has_path:
        raise RegistryError(
            "invalid_schema",
            "'auth_config_path' and 'auth_token_json_path' must be provided together.",
        )
    if has_cfg and has_env:
        raise RegistryError(
            "invalid_schema",
            "Specify either auth_config_path+auth_token_json_path or auth_env_var, not both.",
        )
    if has_cfg:
        cfg_p = _validate_non_empty_str(cleaned["auth_config_path"], "post_topup_hook.auth_config_path")
        cleaned["auth_config_path"] = _canonicalize_local_path(cfg_p) if normalize_paths else cfg_p
        jp = _validate_non_empty_str(cleaned["auth_token_json_path"], "post_topup_hook.auth_token_json_path")
        if not JSON_PATH_RE.fullmatch(jp):
            raise RegistryError(
                "invalid_schema",
                "'post_topup_hook.auth_token_json_path' must be a dotted JSON key path.",
            )
    if has_env:
        env_name = cleaned["auth_env_var"]
        if not isinstance(env_name, str) or not ENV_VAR_RE.fullmatch(env_name):
            raise RegistryError(
                "invalid_schema",
                "'post_topup_hook.auth_env_var' must be a valid environment variable name.",
            )

    header_name = cleaned.get("auth_header_name", "Authorization")
    if not isinstance(header_name, str) or not HEADER_NAME_RE.fullmatch(header_name):
        raise RegistryError("invalid_schema", "'post_topup_hook.auth_header_name' is invalid.")
    auth_scheme = cleaned.get("auth_scheme", "Bearer")
    if auth_scheme is not None and (not isinstance(auth_scheme, str) or "\n" in auth_scheme or "\r" in auth_scheme):
        raise RegistryError("invalid_schema", "'post_topup_hook.auth_scheme' is invalid.")

    if cleaned.get("verify_url") is not None:
        v_url = _validate_http_url(cleaned["verify_url"], "post_topup_hook.verify_url")
        cleaned["verify_url"] = v_url
        _validate_hook_host_policy(v_url, allow_non_private, "verify_url")
    if cleaned.get("verify_json_path") is not None:
        v_jp = _validate_non_empty_str(cleaned["verify_json_path"], "post_topup_hook.verify_json_path")
        if not JSON_PATH_RE.fullmatch(v_jp):
            raise RegistryError(
                "invalid_schema",
                "'post_topup_hook.verify_json_path' must be a dotted JSON key path.",
            )

    if "verify_expect_non_null" in cleaned and cleaned["verify_expect_non_null"] is not None:
        if not isinstance(cleaned["verify_expect_non_null"], bool):
            raise RegistryError("invalid_schema", "'post_topup_hook.verify_expect_non_null' must be a boolean.")
        if cleaned["verify_expect_non_null"] and (
            not cleaned.get("verify_url") or not cleaned.get("verify_json_path")
        ):
            raise RegistryError(
                "invalid_schema",
                "'verify_expect_non_null' requires both 'verify_url' and 'verify_json_path'.",
            )
    if "verify_expect_equals" in cleaned:
        if not cleaned.get("verify_url") or not cleaned.get("verify_json_path"):
            raise RegistryError(
                "invalid_schema",
                "'verify_expect_equals' requires both 'verify_url' and 'verify_json_path'.",
            )
        if cleaned["verify_expect_equals"] is None and cleaned.get("verify_expect_non_null") is True:
            raise RegistryError(
                "contradictory_verify_expectation",
                "'verify_expect_equals: null' contradicts 'verify_expect_non_null: true'.",
            )

    if cleaned.get("timeout_seconds") is not None:
        timeout = cleaned["timeout_seconds"]
        if (
            not _is_num_not_bool(timeout)
            or not math.isfinite(float(timeout))
            or float(timeout) <= 0
            or float(timeout) > 120
        ):
            raise RegistryError(
                "invalid_schema",
                "'post_topup_hook.timeout_seconds' must be a finite number in (0, 120].",
            )

    return cleaned


def validate_preferences(data: Dict[str, Any]) -> Dict[str, Any]:
    scan_for_secrets(data, "$.preferences")
    ver = data.get("schema_version")
    if not _is_int_not_bool(ver) or ver != SCHEMA_VERSION:
        raise RegistryError(
            "invalid_schema",
            f"preferences.json 'schema_version' must be integer {SCHEMA_VERSION}.",
        )
    merged = dict(DEFAULT_PREFERENCES)
    for key, value in data.items():
        if key == "schema_version":
            continue
        if key == "require_explicit_user_payment_action":
            if not isinstance(value, bool):
                raise RegistryError("invalid_schema", "preferences.require_explicit_user_payment_action must be boolean.")
            if value is not True:
                raise RegistryError(
                    "unsafe_payment_policy",
                    "require_explicit_user_payment_action must remain true; this Skill requires human payment confirmation.",
                )
            merged[key] = True
        elif key == "allow_auto_charge_saved_card":
            if not isinstance(value, bool):
                raise RegistryError("invalid_schema", "preferences.allow_auto_charge_saved_card must be boolean.")
            if value is not False:
                raise RegistryError(
                    "unsafe_payment_policy",
                    "allow_auto_charge_saved_card must remain false; this Skill never auto-charges saved bank cards.",
                )
            merged[key] = False
        elif key == "max_autonomous_verification_probe_usd":
            if not _is_num_not_bool(value) or not math.isfinite(float(value)) or float(value) < 0.0:
                raise RegistryError(
                    "invalid_schema",
                    "preferences.max_autonomous_verification_probe_usd must be a finite number >= 0.0.",
                )
            merged[key] = float(value)
        elif key == "preferred_payment_channels":
            merged[key] = _validate_str_list(value, "preferences.preferred_payment_channels")
        elif key == "default_browser_profile":
            if value is not None:
                merged[key] = _validate_non_empty_str(value, "preferences.default_browser_profile")
            else:
                merged[key] = None
        elif key == "qr_output_mode":
            if value not in ALLOWED_QR_MODES:
                raise RegistryError(
                    "invalid_schema",
                    f"preferences.qr_output_mode must be one of {sorted(ALLOWED_QR_MODES)}.",
                )
            merged[key] = value
        elif key == "notes":
            if not isinstance(value, str):
                raise RegistryError("invalid_schema", "preferences.notes must be a string.")
            merged[key] = value
        else:
            raise RegistryError("invalid_schema", f"Unknown field in preferences.json: '{key}'.")
    return merged


def validate_provider_profile(
    data: Dict[str, Any],
    expected_slug: Optional[str] = None,
    normalize_paths: bool = False,
) -> Dict[str, Any]:
    scan_for_secrets(data, "$.provider")
    ver = data.get("schema_version")
    if not _is_int_not_bool(ver) or ver != SCHEMA_VERSION:
        raise RegistryError(
            "invalid_schema",
            f"Provider profile 'schema_version' must be integer {SCHEMA_VERSION}.",
        )
    slug = validate_slug(data.get("slug"))
    if expected_slug is not None and slug != expected_slug:
        raise RegistryError(
            "invalid_schema",
            f"Provider profile slug '{slug}' does not match filename '{expected_slug}'.",
        )

    allowed_keys = {"schema_version", "slug"} | CLEARABLE_PROVIDER_FIELDS
    unknown = set(data.keys()) - allowed_keys
    if unknown:
        raise RegistryError(
            "invalid_schema",
            f"Unknown field(s) in provider profile '{slug}': {sorted(unknown)}.",
        )

    cleaned: Dict[str, Any] = {"schema_version": SCHEMA_VERSION, "slug": slug}

    for str_field in (
        "display_name",
        "account_identifier",
        "browser_profile",
        "preferred_channel",
        "currency",
        "fee_notes",
        "notes",
    ):
        if str_field in data and data[str_field] is not None:
            if str_field == "notes":
                if not isinstance(data[str_field], str):
                    raise RegistryError("invalid_schema", "'notes' must be a string.")
                cleaned[str_field] = data[str_field]
            elif str_field == "currency":
                cleaned[str_field] = _validate_non_empty_str(data[str_field], str_field).upper()
            else:
                cleaned[str_field] = _validate_non_empty_str(data[str_field], str_field)

    for url_field in ("console_url", "topup_url"):
        if url_field in data and data[url_field] is not None:
            cleaned[url_field] = _validate_http_url(data[url_field], url_field)

    if "aliases" in data and data["aliases"] is not None:
        cleaned["aliases"] = _validate_str_list(data["aliases"], "aliases")
    else:
        cleaned["aliases"] = []

    if "extra_doc_paths" in data and data["extra_doc_paths"] is not None:
        raw_docs = _validate_str_list(data["extra_doc_paths"], "extra_doc_paths")
        cleaned["extra_doc_paths"] = (
            [_canonicalize_local_path(p) for p in raw_docs] if normalize_paths else raw_docs
        )
    else:
        cleaned["extra_doc_paths"] = []

    if "credential_ref" in data and data["credential_ref"] is not None:
        cleaned["credential_ref"] = validate_credential_ref(
            data["credential_ref"], normalize_paths=normalize_paths
        )

    if "post_topup_hook" in data and data["post_topup_hook"] is not None:
        cleaned["post_topup_hook"] = validate_post_topup_hook(
            data["post_topup_hook"], normalize_paths=normalize_paths
        )

    return cleaned


def validate_receipt(
    data: Dict[str, Any],
    expected_slug: Optional[str] = None,
    normalize_paths: bool = False,
) -> Dict[str, Any]:
    scan_for_secrets(data, "$.receipt")
    ver = data.get("schema_version")
    if not _is_int_not_bool(ver) or ver != SCHEMA_VERSION:
        raise RegistryError(
            "invalid_schema",
            f"Receipt 'schema_version' must be integer {SCHEMA_VERSION}.",
        )
    slug = validate_slug(data.get("slug"))
    if expected_slug is not None and slug != expected_slug:
        raise RegistryError(
            "invalid_schema",
            f"Receipt slug '{slug}' does not match filename '{expected_slug}'.",
        )
    account = _validate_non_empty_str(data.get("account_identifier"), "receipt.account_identifier")
    currency = _validate_non_empty_str(data.get("currency"), "receipt.currency").upper()

    opening = data.get("opening_balance")
    if not _is_num_not_bool(opening) or not math.isfinite(float(opening)):
        raise RegistryError("invalid_schema", "'receipt.opening_balance' must be a finite number.")
    expected = data.get("expected_credit")
    if not _is_num_not_bool(expected) or not math.isfinite(float(expected)) or float(expected) <= 0.0:
        raise RegistryError("invalid_schema", "'receipt.expected_credit' must be a finite number > 0.")

    phase = data.get("phase", "awaiting_payment")
    if phase not in VALID_RECEIPT_PHASES:
        raise RegistryError(
            "invalid_schema",
            f"'receipt.phase' must be one of {list(VALID_RECEIPT_PHASES)}.",
        )

    raw_rid = data.get("receipt_id")
    if not isinstance(raw_rid, str) or not RECEIPT_ID_RE.fullmatch(raw_rid.strip()):
        raise RegistryError(
            "invalid_schema",
            "'receipt.receipt_id' must be a non-empty identifier matching ^[A-Za-z0-9._-]{8,64}$.",
        )
    receipt_id = raw_rid.strip()

    order_paid_confirmed = bool(data.get("order_paid_confirmed", False))
    if phase in PROGRESSED_RECEIPT_PHASES and not order_paid_confirmed:
        raise RegistryError(
            "invalid_schema",
            f"Receipt in phase '{phase}' requires order_paid_confirmed=true.",
        )

    cleaned: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "receipt_id": receipt_id,
        "slug": slug,
        "account_identifier": account,
        "currency": currency,
        "opening_balance": float(opening),
        "expected_credit": float(expected),
        "phase": phase,
        "order_paid_confirmed": order_paid_confirmed,
    }

    for opt in (
        "order_id",
        "order_evidence",
        "created_at",
        "updated_at",
        "hook_dispatched_at",
        "hook_executed_at",
        "verified_at",
    ):
        if data.get(opt) is not None:
            cleaned[opt] = _validate_non_empty_str(data[opt], f"receipt.{opt}")

    if data.get("qr_path") is not None:
        raw_qr = _validate_non_empty_str(data["qr_path"], "receipt.qr_path")
        cleaned["qr_path"] = _canonicalize_local_path(raw_qr) if normalize_paths else raw_qr

    if data.get("qr_pixel_sha256") is not None:
        px = _validate_non_empty_str(data["qr_pixel_sha256"], "receipt.qr_pixel_sha256").lower()
        if not HEX64_RE.fullmatch(px):
            raise RegistryError("invalid_schema", "'receipt.qr_pixel_sha256' must be 64 hex characters.")
        cleaned["qr_pixel_sha256"] = px

    # P1.1: Require explicit order-binding evidence (order_id, order_evidence, or qr_path + qr_pixel_sha256)
    has_order_binding = (
        bool(cleaned.get("order_id"))
        or bool(cleaned.get("order_evidence"))
        or (bool(cleaned.get("qr_path")) and bool(cleaned.get("qr_pixel_sha256")))
    )
    if not has_order_binding:
        raise RegistryError(
            "missing_order_evidence",
            "Receipt must include --order-id, --order-evidence, or both --qr-path and --qr-pixel-sha256.",
        )

    for num_opt in ("closing_balance", "observed_delta"):
        if data.get(num_opt) is not None:
            val = data[num_opt]
            if not _is_num_not_bool(val) or not math.isfinite(float(val)):
                raise RegistryError("invalid_schema", f"'receipt.{num_opt}' must be a finite number.")
            cleaned[num_opt] = float(val)

    return cleaned


def _check_receipt_matches_profile(
    receipt: Dict[str, Any], profile: Dict[str, Any]
) -> List[Dict[str, Any]]:
    mismatches: List[Dict[str, Any]] = []
    prof_acc = profile.get("account_identifier")
    if prof_acc and receipt["account_identifier"] != prof_acc:
        mismatches.append(
            {
                "field": "account_identifier",
                "receipt": receipt["account_identifier"],
                "profile": prof_acc,
            }
        )
    prof_cur = profile.get("currency")
    if prof_cur and receipt["currency"].upper() != prof_cur.strip().upper():
        mismatches.append(
            {
                "field": "currency",
                "receipt": receipt["currency"].upper(),
                "profile": prof_cur.strip().upper(),
            }
        )
    return mismatches


def load_preferences(config_dir: Path) -> Tuple[Dict[str, Any], bool]:
    _ensure_dir_safe(config_dir, "config directory", create=False)
    prefs_path = config_dir / "preferences.json"
    _ensure_not_symlink(prefs_path, "preferences.json")
    if not prefs_path.exists():
        return dict(DEFAULT_PREFERENCES), False
    raw = _read_json_file(prefs_path, "preferences.json")
    return validate_preferences(raw), True


def provider_file_path(config_dir: Path, slug: str) -> Path:
    validate_slug(slug)
    return config_dir / "providers" / f"{slug}.json"


def receipt_file_path(config_dir: Path, slug: str) -> Path:
    validate_slug(slug)
    return config_dir / "receipts" / f"{slug}.json"


def _receipt_lock_path(config_dir: Path, slug: str) -> Path:
    validate_slug(slug)
    return config_dir / "receipts" / f".{slug}.lock"


@contextlib.contextmanager
def _receipt_lock(config_dir: Path, slug: str) -> Iterator[None]:
    """Acquire an exclusive per-slug OS file lock (fcntl.flock) guarding receipt transitions."""
    _ensure_dir_safe(config_dir, "config directory", create=True, enforce_mode=True)
    receipts_dir = config_dir / "receipts"
    _ensure_dir_safe(receipts_dir, "receipts directory", create=True, enforce_mode=True)
    lock_path = _receipt_lock_path(config_dir, slug)
    _ensure_not_symlink(lock_path, f"receipt lock '{slug}'")
    open_flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(lock_path), open_flags, 0o600)
    except OSError as exc:
        raise RegistryError(
            "lock_error",
            f"Unable to open receipt lock for '{slug}' ({type(exc).__name__}).",
        ) from exc
    try:
        os.fchmod(fd, 0o600)
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def load_provider(config_dir: Path, slug: str) -> Optional[Dict[str, Any]]:
    _ensure_dir_safe(config_dir, "config directory", create=False)
    providers_dir = config_dir / "providers"
    _ensure_dir_safe(providers_dir, "providers directory", create=False)
    target = provider_file_path(config_dir, slug)
    _ensure_not_symlink(target, f"provider '{slug}'")
    if not target.exists():
        return None
    raw = _read_json_file(target, f"provider '{slug}'")
    return validate_provider_profile(raw, expected_slug=slug)


def load_receipt(config_dir: Path, slug: str) -> Optional[Dict[str, Any]]:
    _ensure_dir_safe(config_dir, "config directory", create=False)
    receipts_dir = config_dir / "receipts"
    _ensure_dir_safe(receipts_dir, "receipts directory", create=False)
    target = receipt_file_path(config_dir, slug)
    _ensure_not_symlink(target, f"receipt '{slug}'")
    if not target.exists():
        return None
    raw = _read_json_file(target, f"receipt '{slug}'")
    return validate_receipt(raw, expected_slug=slug)


def load_all_providers(config_dir: Path) -> List[Dict[str, Any]]:
    _ensure_dir_safe(config_dir, "config directory", create=False)
    providers_dir = config_dir / "providers"
    _ensure_dir_safe(providers_dir, "providers directory", create=False)
    if not providers_dir.exists():
        return []
    profiles: List[Dict[str, Any]] = []
    for entry in sorted(providers_dir.iterdir(), key=lambda p: p.name):
        if entry.name.startswith(".tmp-"):
            continue
        _ensure_not_symlink(entry, f"provider entry '{entry.name}'")
        if not entry.is_file() or entry.suffix != ".json":
            continue
        slug = validate_slug(entry.stem)
        raw = _read_json_file(entry, f"provider '{slug}'")
        profiles.append(validate_provider_profile(raw, expected_slug=slug))
    return profiles


def resolve_browser_profile(
    profile: Dict[str, Any], prefs: Dict[str, Any]
) -> Tuple[Optional[str], Optional[str]]:
    """Deterministic precedence: credential_ref.browser_profile > provider.browser_profile > preferences.default_browser_profile."""
    cred = profile.get("credential_ref")
    if isinstance(cred, dict) and isinstance(cred.get("browser_profile"), str) and cred["browser_profile"].strip():
        return cred["browser_profile"].strip(), "credential_ref"
    if isinstance(profile.get("browser_profile"), str) and profile["browser_profile"].strip():
        return profile["browser_profile"].strip(), "provider"
    if isinstance(prefs.get("default_browser_profile"), str) and prefs["default_browser_profile"].strip():
        return prefs["default_browser_profile"].strip(), "preferences"
    return None, None


def _extract_markdown_section(text: str, section_hint: str) -> Optional[str]:
    """Locate a Markdown heading section matching section_hint (case-insensitive substring)."""
    lines = text.splitlines()
    hint_low = section_hint.strip().lower()
    start_idx: Optional[int] = None
    start_level = 0
    for idx, line in enumerate(lines):
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            level = len(m.group(1))
            heading_text = m.group(2).strip().lower()
            if start_idx is None:
                if hint_low in heading_text:
                    start_idx = idx
                    start_level = level
            elif level <= start_level:
                return "\n".join(lines[start_idx:idx])
    if start_idx is not None:
        return "\n".join(lines[start_idx:])
    return None


def _check_path_readable(raw_path: str, must_be_file: bool) -> Optional[str]:
    expanded = Path(os.path.expanduser(raw_path))
    if not expanded.exists():
        return "not_found"
    if must_be_file and not expanded.is_file():
        return "not_a_file"
    if not os.access(str(expanded), os.R_OK):
        return "not_readable"
    return None


def _extract_dotted_path(data: Any, dotted_path: str) -> Tuple[bool, Any]:
    current = data
    for segment in dotted_path.split("."):
        if isinstance(current, dict) and segment in current:
            current = current[segment]
        else:
            return False, None
    return True, current


def _next_action_for_recovery(receipt: Dict[str, Any], profile: Dict[str, Any]) -> str:
    phase = receipt["phase"]
    hook = profile.get("post_topup_hook")
    has_http_hook = isinstance(hook, dict) and hook.get("kind") == "http_post_json"
    has_verify_url = has_http_hook and bool(hook.get("verify_url"))
    if phase == "awaiting_payment":
        return "verify_settlement"
    if phase == "balance_confirmed":
        return "run_hook_execute" if has_http_hook else "complete"
    if phase == "hook_executed":
        return "verify_only" if has_verify_url else "complete"
    if phase in ("hook_dispatching", "hook_uncertain"):
        return "verify_only" if has_verify_url else "manual_reconciliation"
    return "complete"


def evaluate_provider(
    profile: Dict[str, Any],
    mode: str,
    prefs: Dict[str, Any],
    receipt: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Single source of truth for mode-scoped readiness across resolve, show-provider, and list-providers."""
    blocking = MODE_BLOCKING_SLOTS[mode]
    present: List[str] = []
    missing_blocking: List[str] = []
    for slot in blocking:
        val = profile.get(slot)
        if val is not None and val != "" and val != {}:
            present.append(slot)
        else:
            missing_blocking.append(slot)

    missing_optional: List[str] = []
    for slot in OPTIONAL_PROVIDER_SLOTS:
        if slot in blocking:
            continue
        val = profile.get(slot)
        if val is None or val == "" or val == {}:
            missing_optional.append(slot)
        else:
            present.append(slot)

    resolved_bp, bp_source = resolve_browser_profile(profile, prefs)

    missing_local_paths: List[Dict[str, str]] = []
    missing_optional_paths: List[Dict[str, str]] = []
    missing_env_vars: List[Dict[str, str]] = []
    credential_issues: List[Dict[str, Any]] = []
    hook_issues: List[Dict[str, str]] = []
    receipt_issues: List[Dict[str, Any]] = []

    # 1. Supplemental extra_doc_paths NEVER block ready
    for idx, doc_path in enumerate(profile.get("extra_doc_paths") or []):
        reason = _check_path_readable(doc_path, must_be_file=False)
        if reason:
            missing_optional_paths.append(
                {"field": f"extra_doc_paths[{idx}]", "path": doc_path, "reason": reason}
            )

    # 2. Credential prerequisites (blocking only when credential_ref is required by mode)
    cred = profile.get("credential_ref")
    cred_is_blocking = "credential_ref" in blocking
    if isinstance(cred, dict) and cred_is_blocking:
        kind = cred.get("kind")
        if kind == "markdown_file":
            raw_path = cred.get("path", "")
            reason = _check_path_readable(raw_path, must_be_file=True)
            if reason:
                missing_local_paths.append(
                    {"field": "credential_ref.path", "path": raw_path, "reason": reason}
                )
            else:
                try:
                    content = Path(os.path.expanduser(raw_path)).read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    credential_issues.append(
                        {"field": "credential_ref.path", "reason": "unreadable_utf8"}
                    )
                    content = None
                if content is not None:
                    scope_text = content
                    if cred.get("section_hint"):
                        section = _extract_markdown_section(content, cred["section_hint"])
                        if section is None:
                            credential_issues.append(
                                {
                                    "field": "credential_ref.section_hint",
                                    "reason": "section_not_found",
                                    "matched": False,
                                }
                            )
                            scope_text = None
                        else:
                            scope_text = section
                    if scope_text is not None:
                        for pat_field in ("email_pattern", "password_pattern"):
                            pat = cred.get(pat_field)
                            if pat:
                                try:
                                    compiled = re.compile(pat)
                                except re.error:
                                    credential_issues.append(
                                        {
                                            "field": f"credential_ref.{pat_field}",
                                            "reason": "invalid_regex",
                                            "matched": False,
                                        }
                                    )
                                    continue
                                if compiled.groups < 1:
                                    credential_issues.append(
                                        {
                                            "field": f"credential_ref.{pat_field}",
                                            "reason": "missing_capture_group",
                                            "matched": False,
                                        }
                                    )
                                    continue
                                match = compiled.search(scope_text)
                                if match is None:
                                    credential_issues.append(
                                        {
                                            "field": f"credential_ref.{pat_field}",
                                            "reason": "pattern_no_match",
                                            "matched": False,
                                        }
                                    )
                                else:
                                    captured = match.group(1)
                                    if not isinstance(captured, str) or not captured.strip():
                                        credential_issues.append(
                                            {
                                                "field": f"credential_ref.{pat_field}",
                                                "reason": "credential_unmatched",
                                                "matched": False,
                                            }
                                        )
        elif kind == "env_var":
            for env_field in ("username_env", "password_env"):
                env_name = cred.get(env_field)
                if env_name:
                    if not os.environ.get(env_name, "").strip():
                        missing_env_vars.append(
                            {"field": f"credential_ref.{env_field}", "env_var": env_name}
                        )
        elif kind == "browser_autofill":
            if resolved_bp is None:
                credential_issues.append(
                    {"field": "browser_profile", "reason": "missing_browser_profile"}
                )
            if isinstance(cred.get("login_data_path"), str):
                reason = _check_path_readable(cred["login_data_path"], must_be_file=True)
                if reason:
                    missing_local_paths.append(
                        {
                            "field": "credential_ref.login_data_path",
                            "path": cred["login_data_path"],
                            "reason": reason,
                        }
                    )

    # 3. Post-top-up hook prerequisites: blocking ONLY in confirm-and-recover mode
    hook = profile.get("post_topup_hook")
    hook_is_blocking = mode == "confirm-and-recover"
    if isinstance(hook, dict) and hook.get("kind") == "http_post_json":
        if isinstance(hook.get("auth_config_path"), str):
            raw_cfg = hook["auth_config_path"]
            reason = _check_path_readable(raw_cfg, must_be_file=True)
            if reason:
                target_list = missing_local_paths if hook_is_blocking else missing_optional_paths
                target_list.append(
                    {"field": "post_topup_hook.auth_config_path", "path": raw_cfg, "reason": reason}
                )
            elif hook_is_blocking:
                try:
                    cfg_data = json.loads(Path(os.path.expanduser(raw_cfg)).read_text(encoding="utf-8"))
                    found, val = _extract_dotted_path(cfg_data, hook["auth_token_json_path"])
                    if not found or not isinstance(val, str) or not val.strip():
                        hook_issues.append(
                            {
                                "field": "post_topup_hook.auth_token_json_path",
                                "reason": "auth_token_missing",
                            }
                        )
                except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                    hook_issues.append(
                        {"field": "post_topup_hook.auth_config_path", "reason": "auth_config_invalid"}
                    )
        elif isinstance(hook.get("auth_env_var"), str) and hook_is_blocking:
            env_name = hook["auth_env_var"]
            if not os.environ.get(env_name, "").strip():
                missing_env_vars.append({"field": "post_topup_hook.auth_env_var", "env_var": env_name})

    # 4. Mode-bound receipt verification (P1.1, P1.2, P1.5)
    receipt_status: Optional[str] = None
    receipt_id: Optional[str] = None
    receipt_phase: Optional[str] = None
    next_action: Optional[str] = None
    prior_qr_available: Optional[bool] = None

    if mode in ("confirm-and-recover", "reissue-qr"):
        if receipt is None:
            receipt_status = "missing_prior_receipt" if mode == "reissue-qr" else "missing"
            missing_blocking.append("prior_receipt" if mode == "reissue-qr" else "active_receipt")
        else:
            receipt_id = receipt["receipt_id"]
            mismatches = _check_receipt_matches_profile(receipt, profile)
            if mismatches:
                receipt_status = "identity_mismatch"
                receipt_issues.extend(mismatches)
            else:
                receipt_status = "present"
                receipt_phase = receipt["phase"]
                present.append("prior_receipt" if mode == "reissue-qr" else "active_receipt")
                if mode == "reissue-qr":
                    qr_p = receipt.get("qr_path")
                    prior_qr_available = bool(qr_p and Path(os.path.expanduser(qr_p)).is_file())
                if mode == "confirm-and-recover":
                    next_action = _next_action_for_recovery(receipt, profile)
                    if next_action == "manual_reconciliation":
                        receipt_issues.append(
                            {
                                "field": "phase",
                                "reason": "hook_uncertain_without_verify_url",
                                "phase": receipt["phase"],
                            }
                        )
    elif receipt is not None:
        receipt_status = "present"
        receipt_id = receipt["receipt_id"]
        receipt_phase = receipt["phase"]

    ready = (
        len(missing_blocking) == 0
        and len(missing_local_paths) == 0
        and len(missing_env_vars) == 0
        and len(credential_issues) == 0
        and len(hook_issues) == 0
        and len(receipt_issues) == 0
    )

    result: Dict[str, Any] = {
        "slug": profile["slug"],
        "display_name": profile.get("display_name") or profile["slug"],
        "mode": mode,
        "ready": ready,
        "resolved_browser_profile": resolved_bp,
        "browser_profile_source": bp_source,
        "present_slots": present,
        "missing_blocking": missing_blocking,
        "missing_optional": missing_optional,
        "missing_local_paths": missing_local_paths,
        "missing_optional_paths": missing_optional_paths,
        "missing_env_vars": missing_env_vars,
        "credential_issues": credential_issues,
        "hook_issues": hook_issues,
        "receipt_status": receipt_status,
        "receipt_id": receipt_id,
        "receipt_phase": receipt_phase,
        "receipt_issues": receipt_issues,
        "prior_qr_available": prior_qr_available,
        "next_action": next_action,
        "profile": profile,
    }
    if receipt is not None:
        result["receipt"] = receipt
    return result


def _resolve_hook_auth(hook: Dict[str, Any]) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Return (header_name, header_value, raw_token) without logging the secret."""
    header_name = hook.get("auth_header_name", "Authorization")
    scheme = hook.get("auth_scheme", "Bearer")
    raw_token: Optional[str] = None

    if hook.get("auth_config_path") is not None:
        cfg_path = Path(os.path.expanduser(hook["auth_config_path"]))
        if not cfg_path.is_file():
            raise RegistryError(
                "hook_auth_missing",
                f"Hook auth_config_path not found: {hook['auth_config_path']}",
            )
        try:
            cfg_data = json.loads(cfg_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RegistryError(
                "hook_auth_invalid",
                f"Unable to parse auth_config_path JSON ({type(exc).__name__}).",
            ) from exc
        found, value = _extract_dotted_path(cfg_data, hook["auth_token_json_path"])
        if not found or not isinstance(value, str) or not value.strip():
            raise RegistryError(
                "hook_auth_missing",
                f"Token not found or empty at '{hook['auth_token_json_path']}' in auth_config_path.",
            )
        raw_token = value.strip()
    elif hook.get("auth_env_var") is not None:
        env_name = hook["auth_env_var"]
        env_val = os.environ.get(env_name)
        if not env_val or not env_val.strip():
            raise RegistryError(
                "hook_auth_missing",
                f"Environment variable '{env_name}' is unset or empty.",
            )
        raw_token = env_val.strip()
    else:
        return None, None, None

    header_value = f"{scheme} {raw_token}" if scheme else raw_token
    return header_name, header_value, raw_token


def _scrub_str(text: str, secret: Optional[str], max_len: int = 200) -> str:
    out = text.replace(secret, "[REDACTED]") if secret else text
    return out[:max_len]


def _scrub_and_bound_obj(value: Any, secret: Optional[str], depth: int = 0) -> Any:
    """Recursively scrub BOTH dictionary keys AND values, bounding depth and size."""
    if depth > 4:
        return "[TRUNCATED]"
    if isinstance(value, str):
        return _scrub_str(value, secret)
    if isinstance(value, list):
        return [_scrub_and_bound_obj(item, secret, depth + 1) for item in value[:20]]
    if isinstance(value, dict):
        scrubbed_dict: Dict[str, Any] = {}
        for k, v in list(value.items())[:20]:
            safe_k = _scrub_str(str(k), secret, max_len=120)
            scrubbed_dict[safe_k] = _scrub_and_bound_obj(v, secret, depth + 1)
        return scrubbed_dict
    return value


def _project_safe_extracted_value(value: Any, secret: Optional[str]) -> Any:
    projected = _scrub_and_bound_obj(value, secret)
    serialized = json.dumps(projected, ensure_ascii=False)
    if len(serialized.encode("utf-8")) > MAX_VERIFY_PROJECTION_BYTES:
        return {"truncated": True, "type": type(value).__name__}
    return projected


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Fail-closed transport guard: never auto-follow redirects (prevents auth header forwarding)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        raise RegistryError(
            "redirect_blocked",
            f"Hook HTTP redirects are disabled for credential safety (received HTTP {code}).",
            {"http_status": int(code)},
        )


def _build_opener(url: str) -> urllib.request.OpenerDirector:
    handlers: List[Any] = [_NoRedirectHandler()]
    hostname = urllib.parse.urlsplit(url).hostname or ""
    if is_private_or_loopback_host(hostname):
        handlers.append(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers)


def _is_definite_pre_send_error(exc: Exception) -> bool:
    """Return True only when connection was refused before any request could be sent."""
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, ConnectionRefusedError):
            return True
    return isinstance(exc, ConnectionRefusedError)


def _http_request_minimal(
    url: str,
    method: str,
    body: Optional[Dict[str, Any]],
    headers: Dict[str, str],
    timeout: float,
    parse_json_body: bool = False,
    is_mutation: bool = False,
) -> Tuple[int, Any]:
    """Execute HTTP request without redirects, rejecting incomplete Content-Length reads."""
    payload_bytes: Optional[bytes] = None
    req_headers = dict(headers)
    if body is not None:
        payload_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=payload_bytes, headers=req_headers, method=method)
    opener = _build_opener(url)
    try:
        with opener.open(req, timeout=timeout) as resp:
            status = int(getattr(resp, "status", resp.getcode()))
            cl_header = resp.headers.get("Content-Length")
            raw_body = resp.read(MAX_HTTP_READ_BYTES)
            if cl_header is not None and re.fullmatch(r"[0-9]+", cl_header.strip()):
                expected_len = int(cl_header.strip())
                required_len = expected_len if parse_json_body else min(expected_len, MAX_HTTP_READ_BYTES)
                if len(raw_body) < required_len:
                    if is_mutation:
                        raise UncertainWriteError("incomplete_response", "POST response ended short of Content-Length.")
                    raise RegistryError(
                        "incomplete_response",
                        "HTTP response ended short of advertised Content-Length.",
                        {"http_status": status, "expected_bytes": expected_len, "received_bytes": len(raw_body)},
                    )
    except (RegistryError, UncertainWriteError):
        raise
    except urllib.error.HTTPError as exc:
        code = int(exc.code)
        if is_mutation and 500 <= code <= 599:
            raise UncertainWriteError(
                "hook_http_5xx",
                f"Hook HTTP {method} returned server error {code} (side effect may have been applied).",
                http_status=code,
            ) from exc
        raise RegistryError(
            "hook_http_error",
            f"Hook HTTP {method} returned status {code}.",
            {"http_status": code},
        ) from exc
    except (http.client.IncompleteRead, http.client.RemoteDisconnected, socket.timeout, TimeoutError) as exc:
        if is_mutation:
            raise UncertainWriteError("hook_uncertain", f"Uncertain mutation transport error ({type(exc).__name__}).") from exc
        raise RegistryError(
            "incomplete_response",
            f"Hook HTTP {method} did not complete cleanly ({type(exc).__name__}).",
        ) from exc
    except (urllib.error.URLError, OSError) as exc:
        if is_mutation and not _is_definite_pre_send_error(exc):
            raise UncertainWriteError("hook_uncertain", f"Uncertain mutation network error ({type(exc).__name__}).") from exc
        raise RegistryError(
            "hook_network_error",
            f"Hook HTTP {method} network error ({type(exc).__name__}).",
        ) from exc

    if not parse_json_body:
        return status, None
    try:
        parsed_body: Any = json.loads(raw_body.decode("utf-8", errors="replace")) if raw_body.strip() else None
    except json.JSONDecodeError:
        parsed_body = None
    return status, parsed_body


def _evaluate_verification_readback(
    validated_hook: Dict[str, Any],
    verify_headers: Dict[str, str],
    same_origin: bool,
    auth_sent: bool,
    timeout: float,
    raw_token: Optional[str],
) -> Tuple[bool, str, Dict[str, Any]]:
    verify_url = validated_hook["verify_url"]
    verify_json_path = validated_hook.get("verify_json_path")
    has_expect_eq = "verify_expect_equals" in validated_hook
    expect_eq = validated_hook.get("verify_expect_equals")
    expect_non_null = bool(validated_hook.get("verify_expect_non_null", False))

    try:
        v_status, v_body = _http_request_minimal(
            url=verify_url,
            method="GET",
            body=None,
            headers=verify_headers,
            timeout=timeout,
            parse_json_body=True,
            is_mutation=False,
        )
    except RegistryError as exc:
        return (
            False,
            "verification_failed",
            {
                "verify_url": verify_url,
                "same_origin": same_origin,
                "auth_sent": auth_sent,
                "error": exc.code,
                "http_status": exc.details.get("http_status"),
            },
        )

    extracted_found: Optional[bool] = None
    extracted_value: Any = None
    safe_extracted: Any = None
    passed = True
    failure_status = "verified"

    if verify_json_path:
        extracted_found, extracted_value = _extract_dotted_path(v_body, verify_json_path)
        safe_extracted = _project_safe_extracted_value(extracted_value, raw_token) if extracted_found else None
        if not extracted_found:
            passed = False
            failure_status = "verify_path_missing"
        else:
            # P1.3: Evaluate BOTH verify_expect_non_null and verify_expect_equals independently
            if expect_non_null and extracted_value is None:
                passed = False
                failure_status = "verification_failed"
            if has_expect_eq and not _json_equal(extracted_value, expect_eq):
                passed = False
                failure_status = "verification_failed"
            if not has_expect_eq and not expect_non_null:
                if extracted_value is False or extracted_value is None:
                    passed = False
                    failure_status = "verification_failed"

    info: Dict[str, Any] = {
        "verify_url": verify_url,
        "http_status": v_status,
        "same_origin": same_origin,
        "auth_sent": auth_sent,
        "verify_json_path": verify_json_path,
        "extracted_found": extracted_found,
        "extracted_value": safe_extracted,
        "expectation_passed": passed,
    }
    if has_expect_eq:
        info["verify_expect_equals"] = _project_safe_extracted_value(expect_eq, raw_token)
    if expect_non_null:
        info["verify_expect_non_null"] = True
    return passed, failure_status, info


def _safe_print_json(payload: Dict[str, Any], secret_to_scrub: Optional[str] = None, stream: Any = None) -> None:
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    if secret_to_scrub and secret_to_scrub in text:
        text = text.replace(secret_to_scrub, "[REDACTED]")
    print(text, file=stream or sys.stdout)


# ── Command Handlers ──────────────────────────────────────────────────────────


def cmd_resolve(args: argparse.Namespace) -> int:
    config_dir = resolve_config_dir()
    prefs, prefs_exists = load_preferences(config_dir)
    profiles = load_all_providers(config_dir)
    mode = args.mode
    query = args.provider.strip() if args.provider else None

    def _emit_profile(profile: Dict[str, Any], matched_by: str) -> int:
        receipt = load_receipt(config_dir, profile["slug"])
        eval_res = evaluate_provider(profile, mode, prefs, receipt=receipt)
        status = "ready" if eval_res["ready"] else "needs_context"
        payload = {
            "status": status,
            "matched_by": matched_by,
            "config_dir": str(config_dir),
            "preferences_persisted": prefs_exists,
            "preferences": prefs,
            **eval_res,
        }
        _safe_print_json(payload)
        return 0 if eval_res["ready"] else 3

    if query:
        exact = [p for p in profiles if p["slug"] == query.lower()]
        if exact:
            return _emit_profile(exact[0], "slug")

        q_low = query.lower()
        alias_matches = [
            p
            for p in profiles
            if any(a.lower() == q_low for a in (p.get("aliases") or []))
            or (p.get("display_name") or "").strip().lower() == q_low
        ]
        if len(alias_matches) == 1:
            return _emit_profile(alias_matches[0], "alias")
        if len(alias_matches) > 1:
            _safe_print_json(
                {
                    "status": "ambiguous",
                    "ready": False,
                    "mode": mode,
                    "query": query,
                    "config_dir": str(config_dir),
                    "candidates": [
                        {
                            "slug": p["slug"],
                            "display_name": p.get("display_name") or p["slug"],
                            "aliases": p.get("aliases") or [],
                        }
                        for p in alias_matches
                    ],
                    "preferences_persisted": prefs_exists,
                    "preferences": prefs,
                }
            )
            return 3

        missing = list(MODE_BLOCKING_SLOTS[mode])
        if mode == "confirm-and-recover":
            missing.append("active_receipt")
        elif mode == "reissue-qr":
            missing.append("prior_receipt")
        _safe_print_json(
            {
                "status": "needs_context",
                "ready": False,
                "reason": "provider_not_found",
                "mode": mode,
                "query": query,
                "config_dir": str(config_dir),
                "available_providers": [p["slug"] for p in profiles],
                "missing_blocking": missing,
                "missing_local_paths": [],
                "preferences_persisted": prefs_exists,
                "preferences": prefs,
            }
        )
        return 3

    if not profiles:
        missing = list(MODE_BLOCKING_SLOTS[mode])
        if mode == "confirm-and-recover":
            missing.append("active_receipt")
        elif mode == "reissue-qr":
            missing.append("prior_receipt")
        _safe_print_json(
            {
                "status": "needs_context",
                "ready": False,
                "reason": "no_providers_registered",
                "mode": mode,
                "config_dir": str(config_dir),
                "available_providers": [],
                "missing_blocking": missing,
                "missing_local_paths": [],
                "preferences_persisted": prefs_exists,
                "preferences": prefs,
            }
        )
        return 3

    if len(profiles) == 1:
        return _emit_profile(profiles[0], "sole_provider")

    _safe_print_json(
        {
            "status": "ambiguous",
            "ready": False,
            "mode": mode,
            "query": None,
            "config_dir": str(config_dir),
            "candidates": [
                {
                    "slug": p["slug"],
                    "display_name": p.get("display_name") or p["slug"],
                    "aliases": p.get("aliases") or [],
                }
                for p in profiles
            ],
            "preferences_persisted": prefs_exists,
            "preferences": prefs,
        }
    )
    return 3


def cmd_show_provider(args: argparse.Namespace) -> int:
    config_dir = resolve_config_dir()
    prefs, _ = load_preferences(config_dir)
    slug = validate_slug(args.slug)
    profile = load_provider(config_dir, slug)
    if profile is None:
        raise RegistryError("provider_not_found", f"Provider '{slug}' is not registered.", {"slug": slug})
    receipt = load_receipt(config_dir, slug)
    eval_res = evaluate_provider(profile, args.mode, prefs, receipt=receipt)
    _safe_print_json(
        {
            "status": "ready" if eval_res["ready"] else "needs_context",
            "config_dir": str(config_dir),
            **eval_res,
        }
    )
    return 0


def cmd_list_providers(args: argparse.Namespace) -> int:
    config_dir = resolve_config_dir()
    prefs, _ = load_preferences(config_dir)
    profiles = load_all_providers(config_dir)
    items = []
    for profile in profiles:
        receipt = load_receipt(config_dir, profile["slug"])
        eval_res = evaluate_provider(profile, args.mode, prefs, receipt=receipt)
        items.append(
            {
                "slug": eval_res["slug"],
                "display_name": eval_res["display_name"],
                "aliases": profile.get("aliases") or [],
                "mode": args.mode,
                "ready": eval_res["ready"],
                "resolved_browser_profile": eval_res["resolved_browser_profile"],
                "browser_profile_source": eval_res["browser_profile_source"],
                "missing_blocking": eval_res["missing_blocking"],
                "missing_local_paths": eval_res["missing_local_paths"],
                "missing_optional_paths": eval_res["missing_optional_paths"],
                "missing_env_vars": eval_res["missing_env_vars"],
                "credential_issues": eval_res["credential_issues"],
                "hook_issues": eval_res["hook_issues"],
                "receipt_status": eval_res["receipt_status"],
                "receipt_id": eval_res["receipt_id"],
                "receipt_phase": eval_res["receipt_phase"],
                "receipt_issues": eval_res["receipt_issues"],
                "prior_qr_available": eval_res["prior_qr_available"],
                "next_action": eval_res["next_action"],
            }
        )
    _safe_print_json(
        {
            "status": "ok",
            "config_dir": str(config_dir),
            "mode": args.mode,
            "count": len(items),
            "providers": items,
        }
    )
    return 0


def _merge_unique_str_list(existing: Sequence[str], additions: Sequence[str], replace: bool) -> List[str]:
    result: List[str] = [] if replace else list(existing)
    seen: Set[str] = {item.lower() for item in result}
    for item in additions:
        val = item.strip()
        if not val:
            raise RegistryError("invalid_schema", "List values cannot be empty.")
        if val.lower() not in seen:
            result.append(val)
            seen.add(val.lower())
    return result


def cmd_save_provider(args: argparse.Namespace) -> int:
    config_dir = resolve_config_dir()
    prefs, _ = load_preferences(config_dir)
    slug = validate_slug(args.slug)
    existing = load_provider(config_dir, slug)
    merged: Dict[str, Any] = dict(existing) if existing is not None else {
        "schema_version": SCHEMA_VERSION,
        "slug": slug,
        "aliases": [],
        "extra_doc_paths": [],
    }

    for field_name in args.clear_field or []:
        if field_name not in CLEARABLE_PROVIDER_FIELDS:
            raise RegistryError(
                "invalid_argument",
                f"Field '{field_name}' cannot be cleared. Allowed: {sorted(CLEARABLE_PROVIDER_FIELDS)}.",
            )
        if field_name in ("aliases", "extra_doc_paths"):
            merged[field_name] = []
        else:
            merged.pop(field_name, None)

    simple_map = {
        "display_name": args.display_name,
        "console_url": args.console_url,
        "topup_url": args.topup_url,
        "account_identifier": args.account_identifier,
        "browser_profile": args.browser_profile,
        "preferred_channel": args.preferred_channel,
        "currency": args.currency,
        "fee_notes": args.fee_notes,
        "notes": args.notes,
    }
    for key, val in simple_map.items():
        if val is not None:
            merged[key] = val

    if args.alias is not None:
        merged["aliases"] = _merge_unique_str_list(
            merged.get("aliases") or [], args.alias, replace=bool(args.replace_aliases)
        )
    if args.extra_doc_path is not None:
        merged["extra_doc_paths"] = _merge_unique_str_list(
            merged.get("extra_doc_paths") or [],
            args.extra_doc_path,
            replace=bool(args.replace_extra_doc_paths),
        )

    if args.credential_ref_json is not None:
        try:
            cred_obj = json.loads(args.credential_ref_json)
        except json.JSONDecodeError as exc:
            raise RegistryError("malformed_json", f"Invalid --credential-ref-json: {exc.msg}") from exc
        merged["credential_ref"] = cred_obj

    if args.post_topup_hook_json is not None:
        try:
            hook_obj = json.loads(args.post_topup_hook_json)
        except json.JSONDecodeError as exc:
            raise RegistryError("malformed_json", f"Invalid --post-topup-hook-json: {exc.msg}") from exc
        merged["post_topup_hook"] = hook_obj

    validated = validate_provider_profile(merged, expected_slug=slug, normalize_paths=True)
    _ensure_dir_safe(config_dir, "config directory", create=True, enforce_mode=True)
    target = provider_file_path(config_dir, slug)
    _atomic_write_json(target, validated, f"provider '{slug}'")

    receipt = load_receipt(config_dir, slug)
    eval_res = evaluate_provider(validated, args.mode, prefs, receipt=receipt)
    _safe_print_json(
        {
            "status": "saved",
            "path": str(target),
            **eval_res,
        }
    )
    return 0


def cmd_delete_provider(args: argparse.Namespace) -> int:
    config_dir = resolve_config_dir()
    slug = validate_slug(args.slug)
    if not args.confirm:
        raise RegistryError(
            "confirmation_required",
            "Refusing to delete provider profile without explicit --confirm flag.",
            {"slug": slug},
        )
    _ensure_dir_safe(config_dir, "config directory", create=False)
    providers_dir = config_dir / "providers"
    _ensure_dir_safe(providers_dir, "providers directory", create=False)
    target = provider_file_path(config_dir, slug)
    _ensure_not_symlink(target, f"provider '{slug}'")
    if not target.exists():
        raise RegistryError("provider_not_found", f"Provider '{slug}' does not exist.", {"slug": slug})
    resolved_providers = providers_dir.resolve()
    resolved_target = target.resolve()
    if not resolved_target.is_relative_to(resolved_providers):
        raise RegistryError("path_traversal", "Resolved provider path escapes providers directory.")
    target.unlink()
    _safe_print_json({"status": "deleted", "slug": slug})
    return 0


def _parse_bool_arg(raw: str, flag: str) -> bool:
    low = raw.strip().lower()
    if low in ("true", "1", "yes"):
        return True
    if low in ("false", "0", "no"):
        return False
    raise RegistryError("invalid_argument", f"Flag {flag} expects 'true' or 'false', got {raw!r}.")


def _parse_finite_float(raw: str, flag: str) -> float:
    try:
        val = float(raw)
    except ValueError as exc:
        raise RegistryError("invalid_argument", f"Flag {flag} must be a finite number.") from exc
    if not math.isfinite(val):
        raise RegistryError("invalid_argument", f"Flag {flag} must be a finite number.")
    return val


def cmd_show_preferences(args: argparse.Namespace) -> int:
    config_dir = resolve_config_dir()
    prefs, exists = load_preferences(config_dir)
    _safe_print_json(
        {
            "status": "ok",
            "config_dir": str(config_dir),
            "persisted": exists,
            "preferences": prefs,
        }
    )
    return 0


def cmd_save_preferences(args: argparse.Namespace) -> int:
    config_dir = resolve_config_dir()
    prefs, _ = load_preferences(config_dir)
    updated = dict(prefs)

    for field_name in args.clear_field or []:
        if field_name not in CLEARABLE_PREF_FIELDS:
            raise RegistryError(
                "invalid_argument",
                f"Preference field '{field_name}' cannot be cleared. Allowed: {sorted(CLEARABLE_PREF_FIELDS)}.",
            )
        updated[field_name] = DEFAULT_PREFERENCES[field_name]

    if args.require_explicit_user_payment_action is not None:
        updated["require_explicit_user_payment_action"] = _parse_bool_arg(
            args.require_explicit_user_payment_action, "--require-explicit-user-payment-action"
        )
    if args.allow_auto_charge_saved_card is not None:
        updated["allow_auto_charge_saved_card"] = _parse_bool_arg(
            args.allow_auto_charge_saved_card, "--allow-auto-charge-saved-card"
        )
    if args.max_autonomous_verification_probe_usd is not None:
        updated["max_autonomous_verification_probe_usd"] = _parse_finite_float(
            args.max_autonomous_verification_probe_usd, "--max-autonomous-verification-probe-usd"
        )
    if args.preferred_payment_channels is not None:
        channels = [c.strip() for c in args.preferred_payment_channels.split(",") if c.strip()]
        if not channels:
            raise RegistryError("invalid_argument", "--preferred-payment-channels cannot be empty.")
        updated["preferred_payment_channels"] = channels
    if args.default_browser_profile is not None:
        updated["default_browser_profile"] = args.default_browser_profile
    if args.qr_output_mode is not None:
        updated["qr_output_mode"] = args.qr_output_mode
    if args.notes is not None:
        updated["notes"] = args.notes

    validated = validate_preferences(updated)
    _ensure_dir_safe(config_dir, "config directory", create=True, enforce_mode=True)
    prefs_path = config_dir / "preferences.json"
    _atomic_write_json(prefs_path, validated, "preferences.json")
    _safe_print_json(
        {
            "status": "saved",
            "path": str(prefs_path),
            "preferences": validated,
        }
    )
    return 0


def _is_same_order(existing: Dict[str, Any], incoming: Dict[str, Any]) -> bool:
    ex_oid = (existing.get("order_id") or "").strip().lower()
    in_oid = (incoming.get("order_id") or "").strip().lower()
    if ex_oid and in_oid and ex_oid == in_oid:
        return True
    ex_px = (existing.get("qr_pixel_sha256") or "").strip().lower()
    in_px = (incoming.get("qr_pixel_sha256") or "").strip().lower()
    if ex_px and in_px and ex_px == in_px:
        return True
    ex_ev = (existing.get("order_evidence") or "").strip().lower()
    in_ev = (incoming.get("order_evidence") or "").strip().lower()
    if not ex_oid and not in_oid and ex_ev and in_ev and ex_ev == in_ev:
        return True
    return False


def cmd_save_receipt(args: argparse.Namespace) -> int:
    config_dir = resolve_config_dir()
    slug = validate_slug(args.slug)
    profile = load_provider(config_dir, slug)

    # P1.1: save-receipt ONLY creates initial awaiting_payment receipts
    if args.phase != "awaiting_payment":
        raise RegistryError(
            "invalid_initial_phase",
            "save-receipt only creates initial 'awaiting_payment' receipts; "
            "settlement and recovery transitions happen exclusively via verify-settlement and run-hook.",
            {"requested_phase": args.phase},
        )

    account = args.account
    if not account:
        if profile and profile.get("account_identifier"):
            account = profile["account_identifier"]
        else:
            raise RegistryError(
                "invalid_argument",
                "Specify --account or register the provider's account_identifier first.",
            )
    elif profile and profile.get("account_identifier") and account.strip() != profile["account_identifier"]:
        raise RegistryError(
            "account_mismatch",
            "Receipt --account does not match registered provider account_identifier.",
            {"receipt_account": account.strip(), "profile_account": profile["account_identifier"]},
        )

    currency = _validate_non_empty_str(args.currency, "--currency").upper()
    if profile and profile.get("currency") and currency != profile["currency"].strip().upper():
        raise RegistryError(
            "currency_mismatch",
            "Receipt --currency does not match registered provider currency.",
            {"receipt_currency": currency, "profile_currency": profile["currency"].strip().upper()},
        )

    now = _utc_now_iso()
    receipt_id = f"rcpt_{secrets.token_hex(8)}"
    payload: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "receipt_id": receipt_id,
        "slug": slug,
        "account_identifier": account.strip(),
        "currency": currency,
        "opening_balance": _parse_finite_float(args.opening_balance, "--opening-balance"),
        "expected_credit": _parse_finite_float(args.expected_credit, "--expected-credit"),
        "phase": "awaiting_payment",
        "order_paid_confirmed": False,
        "created_at": now,
        "updated_at": now,
    }
    if args.order_id is not None:
        payload["order_id"] = args.order_id
    if args.order_evidence is not None:
        payload["order_evidence"] = args.order_evidence
    if args.qr_path is not None:
        payload["qr_path"] = args.qr_path
    if args.qr_pixel_sha256 is not None:
        payload["qr_pixel_sha256"] = args.qr_pixel_sha256

    validated = validate_receipt(payload, expected_slug=slug, normalize_paths=True)

    with _receipt_lock(config_dir, slug):
        existing = load_receipt(config_dir, slug)
        if existing is not None and existing["phase"] != "awaiting_payment" and _is_same_order(existing, validated):
            raise RegistryError(
                "order_already_progressed",
                f"Order already progressed to phase '{existing['phase']}' (receipt_id={existing['receipt_id']}) "
                "and cannot be reset to awaiting_payment via save-receipt.",
                {
                    "slug": slug,
                    "existing_receipt_id": existing["receipt_id"],
                    "existing_phase": existing["phase"],
                    "order_id": existing.get("order_id"),
                },
            )
        target = receipt_file_path(config_dir, slug)
        _atomic_write_json(target, validated, f"receipt '{slug}'")

    _safe_print_json(
        {
            "status": "saved",
            "path": str(target),
            "receipt_id": validated["receipt_id"],
            "receipt": validated,
        }
    )
    return 0


def cmd_show_receipt(args: argparse.Namespace) -> int:
    config_dir = resolve_config_dir()
    slug = validate_slug(args.slug)
    receipt = load_receipt(config_dir, slug)
    if receipt is None:
        raise RegistryError("receipt_not_found", f"No active receipt for '{slug}'.", {"slug": slug})
    _safe_print_json({"status": "ok", "receipt_id": receipt["receipt_id"], "receipt": receipt})
    return 0


def cmd_clear_receipt(args: argparse.Namespace) -> int:
    config_dir = resolve_config_dir()
    slug = validate_slug(args.slug)
    if not args.confirm:
        raise RegistryError(
            "confirmation_required",
            "Refusing to clear receipt without explicit --confirm flag.",
            {"slug": slug},
        )
    _ensure_dir_safe(config_dir, "config directory", create=False)
    receipts_dir = config_dir / "receipts"
    _ensure_dir_safe(receipts_dir, "receipts directory", create=False)
    target = receipt_file_path(config_dir, slug)
    _ensure_not_symlink(target, f"receipt '{slug}'")
    if not target.exists():
        raise RegistryError("receipt_not_found", f"No active receipt for '{slug}'.", {"slug": slug})
    with _receipt_lock(config_dir, slug):
        _ensure_not_symlink(target, f"receipt '{slug}'")
        if not target.exists():
            raise RegistryError("receipt_not_found", f"No active receipt for '{slug}'.", {"slug": slug})
        resolved_receipts = receipts_dir.resolve()
        resolved_target = target.resolve()
        if not resolved_target.is_relative_to(resolved_receipts):
            raise RegistryError("path_traversal", "Resolved receipt path escapes receipts directory.")
        target.unlink()
    _safe_print_json({"status": "cleared", "slug": slug})
    return 0


def cmd_verify_settlement(args: argparse.Namespace) -> int:
    config_dir = resolve_config_dir()
    slug = validate_slug(args.slug)
    profile = load_provider(config_dir, slug)
    if profile is None:
        raise RegistryError("provider_not_found", f"Provider '{slug}' is not registered.", {"slug": slug})

    # P1.1: Require explicit binding to the observed order or receipt revision
    exp_rid = args.expected_receipt_id.strip() if args.expected_receipt_id else None
    exp_oid = args.expected_order_id.strip() if args.expected_order_id else None
    if not exp_rid and not exp_oid:
        raise RegistryError(
            "missing_receipt_binding",
            "verify-settlement requires --expected-receipt-id and/or --expected-order-id "
            "to bind settlement attestation to the observed order.",
            {"slug": slug},
        )

    # P2.2: Never silently skip currency verification when profile has no currency configured
    observed_cur: Optional[str] = None
    if args.currency is not None:
        observed_cur = _validate_non_empty_str(args.currency, "--currency").upper()
    elif not profile.get("currency"):
        raise RegistryError(
            "missing_currency_observation",
            "Provider profile has no currency configured; pass live observed --currency "
            "to verify against receipt.currency before settling.",
            {"slug": slug},
        )

    closing = _parse_finite_float(args.closing_balance, "--closing-balance")

    with _receipt_lock(config_dir, slug):
        receipt = load_receipt(config_dir, slug)
        if receipt is None:
            raise RegistryError("receipt_not_found", f"No active receipt for '{slug}'.", {"slug": slug})

        # P1.1: Compare observed order_id / receipt_id against current receipt on disk
        binding_mismatches: List[Dict[str, Any]] = []
        if exp_rid and receipt["receipt_id"] != exp_rid:
            binding_mismatches.append(
                {"field": "receipt_id", "expected": exp_rid, "actual": receipt["receipt_id"]}
            )
        if exp_oid:
            actual_oid = (receipt.get("order_id") or "").strip()
            if not actual_oid or actual_oid != exp_oid:
                binding_mismatches.append(
                    {"field": "order_id", "expected": exp_oid, "actual": actual_oid or None}
                )
        if binding_mismatches:
            _safe_print_json(
                {
                    "status": "reconciliation_needed",
                    "reason": "receipt_order_mismatch",
                    "settled": False,
                    "slug": slug,
                    "receipt_id": receipt["receipt_id"],
                    "order_id": receipt.get("order_id"),
                    "mismatches": binding_mismatches,
                    "phase": receipt["phase"],
                    "message": (
                        "Active receipt does not match the observed --expected-receipt-id / --expected-order-id; "
                        "stop for reconciliation without mutating the replacement receipt."
                    ),
                }
            )
            return 3

        # P1.1 + P2.2: Strict account and currency identity binding before balance evaluation
        mismatches = _check_receipt_matches_profile(receipt, profile)
        if observed_cur is not None and observed_cur != receipt["currency"].upper():
            mismatches.append(
                {"field": "currency", "receipt": receipt["currency"].upper(), "observed": observed_cur}
            )
        if mismatches:
            _safe_print_json(
                {
                    "status": "reconciliation_needed",
                    "reason": "identity_mismatch",
                    "settled": False,
                    "slug": slug,
                    "receipt_id": receipt["receipt_id"],
                    "mismatches": mismatches,
                    "phase": receipt["phase"],
                    "message": (
                        "Receipt account/currency does not match current provider profile or observed currency; "
                        "stop for reconciliation without mutating the receipt."
                    ),
                }
            )
            return 3

        opening = float(receipt["opening_balance"])
        expected = float(receipt["expected_credit"])
        delta = closing - opening
        shortfall = max(0.0, expected - delta)
        delta_met = (delta + SETTLEMENT_EPSILON) >= expected

        if not delta_met:
            _safe_print_json(
                {
                    "status": "reconciliation_needed",
                    "reason": "balance_shortfall",
                    "settled": False,
                    "slug": slug,
                    "receipt_id": receipt["receipt_id"],
                    "account_identifier": receipt["account_identifier"],
                    "currency": receipt["currency"],
                    "order_id": receipt.get("order_id"),
                    "opening_balance": opening,
                    "closing_balance": closing,
                    "observed_delta": round(delta, 6),
                    "expected_credit": expected,
                    "shortfall": round(shortfall, 6),
                    "order_paid_confirmed": bool(args.order_paid_confirmed),
                    "phase": receipt["phase"],
                    "message": (
                        "Observed balance delta is below expected_credit; stop for reconciliation "
                        "and do not trigger post-top-up recovery hooks."
                    ),
                }
            )
            return 3

        # P1.1: Marking balance_confirmed requires explicit --order-paid-confirmed attestation
        if args.mark_confirmed and not args.order_paid_confirmed:
            _safe_print_json(
                {
                    "status": "reconciliation_needed",
                    "reason": "order_paid_unconfirmed",
                    "settled": False,
                    "balance_delta_met": True,
                    "slug": slug,
                    "receipt_id": receipt["receipt_id"],
                    "account_identifier": receipt["account_identifier"],
                    "currency": receipt["currency"],
                    "order_id": receipt.get("order_id"),
                    "opening_balance": opening,
                    "closing_balance": closing,
                    "observed_delta": round(delta, 6),
                    "expected_credit": expected,
                    "shortfall": 0.0,
                    "order_paid_confirmed": False,
                    "phase": receipt["phase"],
                    "message": (
                        "Marking settlement balance_confirmed requires --order-paid-confirmed in addition to "
                        "matching balance delta; verify billing/order status before confirming."
                    ),
                }
            )
            return 3

        updated_receipt = dict(receipt)
        receipt_updated = False
        already_past_settlement = receipt["phase"] in POST_SETTLEMENT_PHASES
        if args.mark_confirmed and not already_past_settlement:
            updated_receipt["phase"] = "balance_confirmed"
            updated_receipt["closing_balance"] = closing
            updated_receipt["observed_delta"] = round(delta, 6)
            updated_receipt["order_paid_confirmed"] = True
            updated_receipt["updated_at"] = _utc_now_iso()
            validated = validate_receipt(updated_receipt, expected_slug=slug)
            _atomic_write_json(receipt_file_path(config_dir, slug), validated, f"receipt '{slug}'")
            updated_receipt = validated
            receipt_updated = True

    _safe_print_json(
        {
            "status": "settled",
            "settled": True,
            "slug": slug,
            "receipt_id": updated_receipt["receipt_id"],
            "account_identifier": updated_receipt["account_identifier"],
            "currency": updated_receipt["currency"],
            "order_id": updated_receipt.get("order_id"),
            "opening_balance": opening,
            "closing_balance": closing,
            "observed_delta": round(delta, 6),
            "expected_credit": expected,
            "shortfall": 0.0,
            "order_paid_confirmed": bool(args.order_paid_confirmed),
            "phase": updated_receipt["phase"],
            "receipt_updated": receipt_updated,
            "already_past_settlement": already_past_settlement,
        }
    )
    return 0


def _persist_receipt_phase(
    config_dir: Path,
    slug: str,
    receipt: Dict[str, Any],
    new_phase: str,
    timestamp_field: Optional[str] = None,
) -> Dict[str, Any]:
    now = _utc_now_iso()
    updated = dict(receipt)
    updated["phase"] = new_phase
    updated["updated_at"] = now
    if timestamp_field:
        updated[timestamp_field] = now
    validated = validate_receipt(updated, expected_slug=slug)
    _atomic_write_json(receipt_file_path(config_dir, slug), validated, f"receipt '{slug}'")
    return validated


def cmd_run_hook(args: argparse.Namespace) -> int:
    config_dir = resolve_config_dir()
    slug = validate_slug(args.slug)
    profile = load_provider(config_dir, slug)
    if profile is None:
        raise RegistryError("provider_not_found", f"Provider '{slug}' is not registered.", {"slug": slug})

    hook = profile.get("post_topup_hook")
    if not hook or hook.get("kind") == "none":
        if args.verify_only:
            raise RegistryError(
                "invalid_schema",
                "Cannot run --verify-only when provider has no http_post_json hook.",
                {"slug": slug},
            )
        _safe_print_json({"status": "no_hook", "slug": slug, "executed": False})
        return 0

    validated_hook = validate_post_topup_hook(hook)
    url = validated_hook["url"]
    method = str(validated_hook.get("method", "POST")).upper()
    body = validated_hook.get("body", {})
    allow_non_private = bool(validated_hook.get("allow_non_private_host", False))
    timeout = float(validated_hook.get("timeout_seconds", 15.0))
    verify_url = validated_hook.get("verify_url")
    verify_json_path = validated_hook.get("verify_json_path")

    auth_source: Optional[str] = None
    if validated_hook.get("auth_config_path") is not None:
        auth_source = f"auth_config_path:{validated_hook['auth_token_json_path']}"
    elif validated_hook.get("auth_env_var") is not None:
        auth_source = f"env:{validated_hook['auth_env_var']}"

    same_origin: Optional[bool] = None
    if verify_url:
        same_origin = _url_origin(verify_url) == _url_origin(url)

    # Dry-run (default): fail closed when configured auth cannot be resolved
    if not args.execute and not args.verify_only:
        if auth_source is not None:
            _resolve_hook_auth(validated_hook)
        _safe_print_json(
            {
                "status": "dry_run",
                "slug": slug,
                "executed": False,
                "method": method,
                "url": url,
                "body": body,
                "allow_non_private_host": allow_non_private,
                "auth_configured": auth_source is not None,
                "auth_source": auth_source,
                "auth_resolved": True if auth_source is not None else None,
                "verify_url": verify_url,
                "verify_same_origin": same_origin,
                "verify_will_send_auth": bool(same_origin and auth_source is not None) if verify_url else None,
                "verify_json_path": verify_json_path,
                "verify_expect_equals": validated_hook.get("verify_expect_equals")
                if "verify_expect_equals" in validated_hook
                else None,
                "verify_expect_non_null": validated_hook.get("verify_expect_non_null"),
                "timeout_seconds": timeout,
            }
        )
        return 0

    if args.verify_only and not verify_url:
        raise RegistryError(
            "invalid_schema",
            "Cannot run --verify-only because post_topup_hook has no verify_url configured.",
            {"slug": slug},
        )

    header_name, header_value, raw_token = _resolve_hook_auth(validated_hook)
    mut_headers: Dict[str, str] = {"Accept": "application/json"}
    if header_name and header_value:
        mut_headers[header_name] = header_value

    verify_headers: Dict[str, str] = {"Accept": "application/json"}
    verify_auth_sent = False
    if verify_url and same_origin and header_name and header_value:
        verify_headers[header_name] = header_value
        verify_auth_sent = True

    if args.verify_only:
        passed, v_status_label, v_info = _evaluate_verification_readback(
            validated_hook=validated_hook,
            verify_headers=verify_headers,
            same_origin=bool(same_origin),
            auth_sent=verify_auth_sent,
            timeout=timeout,
            raw_token=raw_token,
        )
        receipt_present = False
        receipt_id: Optional[str] = None
        receipt_phase: Optional[str] = None
        receipt_mismatches: List[Dict[str, Any]] = []
        receipt_identity_matched: Optional[bool] = None
        receipt_updated = False
        order_recovery_confirmed = False

        with _receipt_lock(config_dir, slug):
            receipt = load_receipt(config_dir, slug)
            if receipt is not None:
                receipt_present = True
                receipt_id = receipt["receipt_id"]
                receipt_phase = receipt["phase"]
                receipt_mismatches = _check_receipt_matches_profile(receipt, profile)
                receipt_identity_matched = len(receipt_mismatches) == 0
                if passed and receipt_identity_matched:
                    if receipt["phase"] in ("hook_dispatching", "hook_executed", "hook_uncertain"):
                        updated = _persist_receipt_phase(config_dir, slug, receipt, "verified", "verified_at")
                        receipt_phase = updated["phase"]
                        receipt_updated = True
                        order_recovery_confirmed = True
                    elif receipt["phase"] == "verified":
                        order_recovery_confirmed = True

        if not passed:
            status_label = v_status_label
        elif order_recovery_confirmed:
            status_label = "verified"
        else:
            status_label = "endpoint_verified_only"

        _safe_print_json(
            {
                "status": status_label,
                "slug": slug,
                "executed_mutation": False,
                "write_succeeded": None,
                "endpoint_verified": passed,
                "verified": passed,
                "receipt_present": receipt_present,
                "receipt_id": receipt_id,
                "receipt_identity_matched": receipt_identity_matched,
                "receipt_mismatches": receipt_mismatches,
                "receipt_updated": receipt_updated,
                "order_recovery_confirmed": order_recovery_confirmed,
                "receipt_phase": receipt_phase,
                "verification": v_info,
            },
            secret_to_scrub=raw_token,
        )
        return 0 if passed else 4

    # P1.2: Exclusive pre-send claim fence (hook_dispatching) inside OS file lock
    with _receipt_lock(config_dir, slug):
        receipt = load_receipt(config_dir, slug)
        if receipt is None:
            raise RegistryError(
                "settlement_unconfirmed",
                "Refusing run-hook --execute without a confirmed settlement receipt. "
                "Run save-receipt and verify-settlement --expected-order-id <id> --order-paid-confirmed --mark-confirmed first.",
                {"slug": slug},
            )
        mismatches = _check_receipt_matches_profile(receipt, profile)
        if mismatches:
            raise RegistryError(
                "identity_mismatch",
                "Active receipt identity does not match registered provider profile.",
                {"slug": slug, "receipt_id": receipt["receipt_id"], "mismatches": mismatches},
            )
        phase = receipt["phase"]
        if phase == "awaiting_payment" or (phase == "balance_confirmed" and not receipt.get("order_paid_confirmed")):
            raise RegistryError(
                "settlement_unconfirmed",
                "Receipt settlement is not fully confirmed (requires phase=balance_confirmed with order_paid_confirmed=true); "
                "run verify-settlement --expected-order-id <id> --order-paid-confirmed --mark-confirmed first.",
                {
                    "slug": slug,
                    "receipt_id": receipt["receipt_id"],
                    "phase": phase,
                    "order_paid_confirmed": bool(receipt.get("order_paid_confirmed")),
                },
            )
        if phase in ("hook_executed", "verified"):
            raise RegistryError(
                "hook_already_executed",
                f"Hook mutation already completed for this order (phase={phase}); use --verify-only instead of repeating POST.",
                {
                    "slug": slug,
                    "receipt_id": receipt["receipt_id"],
                    "phase": phase,
                    "retry_hint": f"run-hook --slug {slug} --verify-only",
                },
            )
        if phase in ("hook_dispatching", "hook_uncertain"):
            _safe_print_json(
                {
                    "status": "hook_reconciliation_needed",
                    "slug": slug,
                    "receipt_id": receipt["receipt_id"],
                    "executed_mutation": False,
                    "write_uncertain": True,
                    "receipt_phase": phase,
                    "retry_hint": f"run-hook --slug {slug} --verify-only",
                    "message": (
                        f"Order already claimed in phase '{phase}'; refusing duplicate POST. "
                        "Run --verify-only to check live gateway state before any manual recovery."
                    ),
                },
                secret_to_scrub=raw_token,
            )
            return 3

        # Durably claim BEFORE sending any HTTP bytes so concurrent or interrupted runs NEVER repeat POST
        receipt = _persist_receipt_phase(config_dir, slug, receipt, "hook_dispatching", "hook_dispatched_at")

    # Execute POST mutation outside lock (concurrent callers fail fast on hook_dispatching)
    try:
        http_status, _ = _http_request_minimal(
            url=url,
            method=method,
            body=body,
            headers=mut_headers,
            timeout=timeout,
            parse_json_body=False,
            is_mutation=True,
        )
    except UncertainWriteError as exc:
        final_phase = "hook_dispatching"
        persist_err = False
        try:
            with _receipt_lock(config_dir, slug):
                updated = _persist_receipt_phase(config_dir, slug, receipt, "hook_uncertain")
                final_phase = updated["phase"]
        except OSError:
            persist_err = True
        unc_payload: Dict[str, Any] = {
            "status": "hook_uncertain",
            "slug": slug,
            "receipt_id": receipt["receipt_id"],
            "executed_mutation": True,
            "write_succeeded": None,
            "write_uncertain": True,
            "error": exc.code,
            "receipt_phase": final_phase,
            "retry_hint": f"run-hook --slug {slug} --verify-only",
            "message": "POST outcome was uncertain; persisted non-retryable phase to block duplicate writes.",
        }
        if exc.http_status is not None:
            unc_payload["http_status"] = exc.http_status
        if persist_err:
            unc_payload["receipt_persistence_error"] = True
        _safe_print_json(unc_payload, secret_to_scrub=raw_token)
        return 3
    except RegistryError as exc:
        # Fail-closed: transition hook_dispatching -> hook_uncertain (never revert to balance_confirmed)
        final_phase = "hook_dispatching"
        try:
            with _receipt_lock(config_dir, slug):
                updated = _persist_receipt_phase(config_dir, slug, receipt, "hook_uncertain")
                final_phase = updated["phase"]
        except OSError:
            pass
        exc.details["receipt_id"] = receipt["receipt_id"]
        exc.details["receipt_phase"] = final_phase
        raise

    # Persist hook_executed IMMEDIATELY after POST 2xx and BEFORE GET verify_url!
    # Even if this local persistence fails with OSError, hook_dispatching is ALREADY durably on disk!
    try:
        with _receipt_lock(config_dir, slug):
            receipt = _persist_receipt_phase(config_dir, slug, receipt, "hook_executed", "hook_executed_at")
    except OSError as exc:
        _safe_print_json(
            {
                "status": "hook_persistence_failed",
                "slug": slug,
                "receipt_id": receipt["receipt_id"],
                "executed": True,
                "executed_mutation": True,
                "write_succeeded": True,
                "verified": False,
                "receipt_phase": "hook_dispatching",
                "receipt_persistence_error": True,
                "error": type(exc).__name__,
                "http_status": http_status,
                "retry_hint": f"run-hook --slug {slug} --verify-only",
                "message": (
                    "POST succeeded, but updating local receipt to hook_executed failed; "
                    "pre-send claim hook_dispatching remains on disk to block duplicate POST. "
                    "Use --verify-only to complete recovery."
                ),
            },
            secret_to_scrub=raw_token,
        )
        return 4

    if not verify_url:
        _safe_print_json(
            {
                "status": "ok",
                "slug": slug,
                "receipt_id": receipt["receipt_id"],
                "executed": True,
                "executed_mutation": True,
                "write_succeeded": True,
                "verified": None,
                "receipt_phase": receipt["phase"],
                "method": method,
                "url": url,
                "http_status": http_status,
                "verification": None,
            },
            secret_to_scrub=raw_token,
        )
        return 0

    passed, v_status_label, v_info = _evaluate_verification_readback(
        validated_hook=validated_hook,
        verify_headers=verify_headers,
        same_origin=bool(same_origin),
        auth_sent=verify_auth_sent,
        timeout=timeout,
        raw_token=raw_token,
    )
    persist_verified_err = False
    if passed:
        try:
            with _receipt_lock(config_dir, slug):
                receipt = _persist_receipt_phase(config_dir, slug, receipt, "verified", "verified_at")
        except OSError:
            persist_verified_err = True

    out_payload: Dict[str, Any] = {
        "status": ("hook_persistence_failed" if persist_verified_err else "verified") if passed else v_status_label,
        "slug": slug,
        "receipt_id": receipt["receipt_id"],
        "executed": True,
        "executed_mutation": True,
        "write_succeeded": True,
        "verified": passed,
        "receipt_phase": receipt["phase"],
        "method": method,
        "url": url,
        "http_status": http_status,
        "verification": v_info,
    }
    if persist_verified_err:
        out_payload["receipt_persistence_error"] = True
        out_payload["retry_hint"] = f"run-hook --slug {slug} --verify-only"
    elif not passed:
        out_payload["retry_hint"] = f"run-hook --slug {slug} --verify-only"
    _safe_print_json(out_payload, secret_to_scrub=raw_token)
    return 0 if (passed and not persist_verified_err) else 4


class _JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        raise RegistryError("invalid_argument", message)


def build_parser() -> argparse.ArgumentParser:
    parser = _JsonArgumentParser(
        prog="provider_registry.py",
        description=(
            "Manage non-secret local provider profiles, fail-closed top-up "
            "preferences, order-bound settlement receipts, and post-top-up hooks."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_resolve = sub.add_parser("resolve", help="Resolve provider context and mode-scoped readiness.")
    p_resolve.add_argument("--provider", help="Provider slug, alias, or display name.")
    p_resolve.add_argument("--mode", choices=VALID_MODES, default="topup-qr", help="Execution mode.")
    p_resolve.set_defaults(func=cmd_resolve)

    p_show = sub.add_parser(
        "show-provider",
        help="Show one provider and mode readiness (exits 0 on readback; inspect JSON ready).",
    )
    p_show.add_argument("--slug", required=True, help="Provider slug.")
    p_show.add_argument("--mode", choices=VALID_MODES, default="topup-qr", help="Execution mode.")
    p_show.set_defaults(func=cmd_show_provider)

    p_list = sub.add_parser(
        "list-providers",
        help="List all providers with mode readiness (exits 0 on readback; inspect JSON ready).",
    )
    p_list.add_argument("--mode", choices=VALID_MODES, default="topup-qr", help="Execution mode.")
    p_list.set_defaults(func=cmd_list_providers)

    p_save = sub.add_parser(
        "save-provider",
        help="Create or merge top-level provider slots (replaces supplied credential_ref/post_topup_hook whole).",
    )
    p_save.add_argument("--slug", required=True, help="Provider slug (a-z0-9._-).")
    p_save.add_argument("--mode", choices=VALID_MODES, default="topup-qr", help="Mode for readiness summary.")
    p_save.add_argument("--display-name", help="Human-readable provider name.")
    p_save.add_argument("--alias", action="append", help="Alias to add (repeatable).")
    p_save.add_argument("--replace-aliases", action="store_true", help="Replace aliases instead of merging.")
    p_save.add_argument("--console-url", help="Provider dashboard/console URL.")
    p_save.add_argument("--topup-url", help="Provider billing/top-up URL.")
    p_save.add_argument("--account-identifier", help="Non-secret account email or username.")
    p_save.add_argument("--browser-profile", help="Explicit browser profile ID.")
    p_save.add_argument("--preferred-channel", help="Preferred QR payment channel (e.g. wechat_pay).")
    p_save.add_argument("--currency", help="Billing currency label (e.g. USD, CNY).")
    p_save.add_argument("--fee-notes", help="Channel fee comparison notes.")
    p_save.add_argument("--notes", help="Non-secret operational notes.")
    p_save.add_argument("--credential-ref-json", help="JSON object replacing credential_ref.")
    p_save.add_argument("--post-topup-hook-json", help="JSON object replacing post_topup_hook.")
    p_save.add_argument("--extra-doc-path", action="append", help="Supplemental local doc path (repeatable).")
    p_save.add_argument(
        "--replace-extra-doc-paths",
        action="store_true",
        help="Replace extra_doc_paths instead of merging.",
    )
    p_save.add_argument(
        "--clear-field",
        action="append",
        help="Replaceable field name to clear before applying updates (repeatable).",
    )
    p_save.set_defaults(func=cmd_save_provider)

    p_del = sub.add_parser("delete-provider", help="Delete a provider profile (requires --confirm).")
    p_del.add_argument("--slug", required=True, help="Provider slug.")
    p_del.add_argument("--confirm", action="store_true", help="Confirm permanent profile deletion.")
    p_del.set_defaults(func=cmd_delete_provider)

    p_sprefs = sub.add_parser("show-preferences", help="Show effective preferences with fail-closed defaults.")
    p_sprefs.set_defaults(func=cmd_show_preferences)

    p_wprefs = sub.add_parser("save-preferences", help="Update user preferences outside the Skill bundle.")
    p_wprefs.add_argument(
        "--require-explicit-user-payment-action",
        help="Immutable safety invariant: only 'true' is accepted.",
    )
    p_wprefs.add_argument(
        "--allow-auto-charge-saved-card",
        help="Immutable safety invariant: only 'false' is accepted.",
    )
    p_wprefs.add_argument(
        "--max-autonomous-verification-probe-usd",
        help="Non-negative USD cap for automated post-top-up smoke API calls (default 0.0).",
    )
    p_wprefs.add_argument(
        "--preferred-payment-channels",
        help="Comma-separated preferred payment channels (e.g. wechat_pay,alipay).",
    )
    p_wprefs.add_argument("--default-browser-profile", help="Fallback browser profile ID.")
    p_wprefs.add_argument("--qr-output-mode", choices=sorted(ALLOWED_QR_MODES), help="QR card output mode.")
    p_wprefs.add_argument("--notes", help="Non-secret notes.")
    p_wprefs.add_argument("--clear-field", action="append", help="Reset preference field to default (repeatable).")
    p_wprefs.set_defaults(func=cmd_save_preferences)

    p_srec = sub.add_parser(
        "save-receipt",
        help="Persist an order-bound non-secret settlement receipt (requires order or QR evidence).",
    )
    p_srec.add_argument("--slug", required=True, help="Provider slug.")
    p_srec.add_argument("--account", help="Target account identifier (defaults to registered profile account).")
    p_srec.add_argument("--currency", required=True, help="Currency label (e.g. USD, CNY).")
    p_srec.add_argument("--opening-balance", required=True, help="Observed live balance before payment.")
    p_srec.add_argument("--expected-credit", required=True, help="Expected credit addition (> 0).")
    p_srec.add_argument("--order-id", help="Provider order ID or invoice reference.")
    p_srec.add_argument("--order-evidence", help="Short non-secret order creation evidence.")
    p_srec.add_argument("--qr-path", help="Local path to the rendered QR PNG.")
    p_srec.add_argument("--qr-pixel-sha256", help="64-hex normalized pixel SHA-256 of rendered QR.")
    p_srec.add_argument(
        "--phase",
        default="awaiting_payment",
        help="Initial receipt phase (only 'awaiting_payment' is allowed; later phases transition via verify-settlement and run-hook).",
    )
    p_srec.set_defaults(func=cmd_save_receipt)

    p_grec = sub.add_parser("show-receipt", help="Show the active recovery receipt for a provider.")
    p_grec.add_argument("--slug", required=True, help="Provider slug.")
    p_grec.set_defaults(func=cmd_show_receipt)

    p_crec = sub.add_parser("clear-receipt", help="Delete the active receipt (requires --confirm).")
    p_crec.add_argument("--slug", required=True, help="Provider slug.")
    p_crec.add_argument("--confirm", action="store_true", help="Confirm permanent receipt removal.")
    p_crec.set_defaults(func=cmd_clear_receipt)

    p_vset = sub.add_parser(
        "verify-settlement",
        help="Verify order/receipt binding, identity, currency, and balance delta against receipt.",
    )
    p_vset.add_argument("--slug", required=True, help="Provider slug.")
    p_vset.add_argument("--closing-balance", required=True, help="Observed live balance after payment.")
    p_vset.add_argument(
        "--expected-receipt-id",
        help="Expected receipt_id from resolve/show-receipt (at least one of --expected-receipt-id or --expected-order-id is required).",
    )
    p_vset.add_argument(
        "--expected-order-id",
        help="Expected provider order_id observed in billing history (at least one of --expected-receipt-id or --expected-order-id is required).",
    )
    p_vset.add_argument(
        "--currency",
        help="Observed live billing currency (cross-checked against receipt; required when profile has no currency configured).",
    )
    p_vset.add_argument(
        "--order-paid-confirmed",
        action="store_true",
        help="Attest that provider billing/order status shows the bound order as paid (required with --mark-confirmed).",
    )
    p_vset.add_argument(
        "--mark-confirmed",
        action="store_true",
        help="Advance persisted receipt phase to balance_confirmed (requires --order-paid-confirmed).",
    )
    p_vset.set_defaults(func=cmd_verify_settlement)

    p_hook = sub.add_parser(
        "run-hook",
        help="Preview (--dry-run), execute (--execute), or re-check readback (--verify-only) for post_topup_hook.",
    )
    p_hook.add_argument("--slug", required=True, help="Provider slug.")
    mode_grp = p_hook.add_mutually_exclusive_group()
    mode_grp.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate auth and print redacted execution plan without network calls (default).",
    )
    mode_grp.add_argument(
        "--execute",
        action="store_true",
        help="Execute post_topup_hook HTTP mutation (requires balance_confirmed receipt) and persist outcome.",
    )
    mode_grp.add_argument(
        "--verify-only",
        action="store_true",
        help="Run only the verify_url GET readback + expectation check without repeating POST.",
    )
    p_hook.set_defaults(func=cmd_run_hook)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        return int(args.func(args))
    except RegistryError as exc:
        err_payload: Dict[str, Any] = {
            "status": "error",
            "error": exc.code,
            "message": exc.message,
        }
        if exc.details:
            err_payload["details"] = exc.details
        _safe_print_json(err_payload, stream=sys.stderr)
        return 2
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    except Exception as exc:
        _safe_print_json(
            {
                "status": "error",
                "error": "unexpected_error",
                "message": f"Unexpected internal error ({type(exc).__name__}).",
            },
            stream=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
