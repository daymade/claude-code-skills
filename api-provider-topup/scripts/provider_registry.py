#!/usr/bin/env python3
"""Deterministic local registry, preferences store, and post-top-up hook runner.

Implements Dependency Inversion for api-provider-topup:
- Stores non-secret provider metadata and user preferences outside the Skill bundle
  at `${API_PROVIDER_TOPUP_CONFIG_DIR:-${XDG_CONFIG_HOME:-~/.config}/api-provider-topup}`.
- Enforces strict slug allowlists, symlink rejection, atomic 0600/0700 writes,
  fail-closed spend/payment defaults, recursive Anti-Secret Gate, live local
  pointer checks, and fail-closed private-host post-top-up HTTP hooks.

Exit codes:
  0: Ready / operation succeeded.
  2: Invalid args, unsafe slug/path, symlink violation, malformed JSON,
     secret-in-state violation, unconfirmed delete, or invalid/failed hook.
     Structured JSON error on stderr; zero unhandled tracebacks.
  3: Valid execution needing context (`needs_context`) or disambiguation
     (`ambiguous`). Structured JSON payload on stdout.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import math
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

SCHEMA_VERSION = 1

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
ENV_VAR_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
JSON_PATH_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9-]+$")

VALID_MODES = (
    "check-balance",
    "topup-qr",
    "reissue-qr",
    "confirm-and-recover",
    "register",
)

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
    "require_explicit_user_payment_action",
    "allow_auto_charge_saved_card",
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

CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")


class RegistryError(Exception):
    """Structured fail-closed error emitted as JSON on stderr (exit 2)."""

    def __init__(self, code: str, message: str, details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def _is_int_not_bool(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num_not_bool(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_slug(slug: Any) -> str:
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug) or ".." in slug:
        raise RegistryError(
            "invalid_slug",
            "Provider slug must match ^[a-z0-9][a-z0-9._-]{0,63}$ without '..'.",
            {"slug": slug},
        )
    return slug


def resolve_config_dir() -> Path:
    override = os.environ.get("API_PROVIDER_TOPUP_CONFIG_DIR")
    if override is not None:
        if not override.strip():
            raise RegistryError(
                "invalid_config_dir",
                "API_PROVIDER_TOPUP_CONFIG_DIR cannot be empty.",
            )
        return Path(os.path.expanduser(override))
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg and xdg.strip():
        base = Path(os.path.expanduser(xdg))
    else:
        base = Path.home() / ".config"
    return base / "api-provider-topup"


def _ensure_not_symlink(path: Path, label: str) -> None:
    if path.is_symlink():
        raise RegistryError(
            "symlink_violation",
            f"Refusing symlinked {label}: {path}",
            {"path": str(path), "label": label},
        )


def _ensure_dir_safe(path: Path, label: str, create: bool = False) -> None:
    _ensure_not_symlink(path, label)
    if path.exists():
        if not path.is_dir():
            raise RegistryError(
                "invalid_store_path",
                f"Expected directory for {label}, found non-directory: {path}",
                {"path": str(path), "label": label},
            )
    elif create:
        path.mkdir(parents=True, mode=0o700, exist_ok=True)
        os.chmod(path, 0o700)


def _atomic_write_json(target: Path, payload: Dict[str, Any], label: str) -> None:
    parent = target.parent
    _ensure_dir_safe(parent, f"{label} directory", create=True)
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
        raise RegistryError("read_error", f"Failed to read {label}: {exc}", {"path": str(path)}) from exc
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RegistryError(
            "invalid_utf8",
            f"{label} is not valid UTF-8: {exc}",
            {"path": str(path)},
        ) from exc
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RegistryError(
            "malformed_json",
            f"{label} contains malformed JSON: {exc}",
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
    """Recursively reject forbidden secret keys and secret-looking string values."""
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


def _validate_http_url(url: Any, field: str) -> str:
    if not isinstance(url, str) or not url.strip():
        raise RegistryError("invalid_schema", f"'{field}' must be a non-empty HTTP(S) URL.")
    parsed = urllib.parse.urlsplit(url.strip())
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise RegistryError(
            "invalid_url",
            f"'{field}' must use an http or https URL with a valid hostname.",
            {"field": field, "scheme": parsed.scheme},
        )
    if parsed.username or parsed.password:
        raise RegistryError(
            "secret_in_state",
            f"'{field}' must not contain embedded URL credentials.",
            {"field": field, "rule": "url_userinfo"},
        )
    return url.strip()


def is_private_or_loopback_host(hostname: str) -> bool:
    """Return True only for localhost, loopback, RFC1918, ULA/link-local, or CGNAT 100.64.0.0/10."""
    host = hostname.strip().lower().rstrip(".")
    if not host:
        return False
    if host in ("localhost", "localhost.localdomain"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_unspecified or ip.is_multicast:
        return False
    if ip.is_loopback or ip.is_private or ip.is_link_local:
        return True
    if isinstance(ip, ipaddress.IPv4Address) and ip in CGNAT_NET:
        return True
    return False


def _validate_hook_host_policy(url: str, allow_non_private: bool, field: str) -> None:
    parsed = urllib.parse.urlsplit(url)
    hostname = parsed.hostname or ""
    if not allow_non_private and not is_private_or_loopback_host(hostname):
        raise RegistryError(
            "disallowed_hook_host",
            f"Hook {field} host '{hostname}' is not private/loopback/CGNAT and allow_non_private_host is false.",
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


def validate_credential_ref(ref: Any) -> Dict[str, Any]:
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

    if kind == "markdown_file":
        _validate_non_empty_str(ref.get("path"), "credential_ref.path")
        for opt in ("email_pattern", "password_pattern", "section_hint"):
            if opt in ref and ref[opt] is not None and not isinstance(ref[opt], str):
                raise RegistryError("invalid_schema", f"'credential_ref.{opt}' must be a string.")
    elif kind == "browser_autofill":
        _validate_non_empty_str(ref.get("origin_hint"), "credential_ref.origin_hint")
        for opt in ("browser_profile", "login_data_path"):
            if opt in ref and ref[opt] is not None:
                _validate_non_empty_str(ref[opt], f"credential_ref.{opt}")
    elif kind == "env_var":
        u_env = ref.get("username_env")
        p_env = ref.get("password_env")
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
        _validate_non_empty_str(ref.get("service"), "credential_ref.service")
        _validate_non_empty_str(ref.get("account"), "credential_ref.account")
    elif kind == "password_manager_cli":
        _validate_non_empty_str(ref.get("tool"), "credential_ref.tool")
        _validate_non_empty_str(ref.get("item_ref"), "credential_ref.item_ref")
        if "vault" in ref and ref["vault"] is not None:
            _validate_non_empty_str(ref["vault"], "credential_ref.vault")
    elif kind == "manual_handoff":
        if "login_url" in ref and ref["login_url"] is not None:
            _validate_http_url(ref["login_url"], "credential_ref.login_url")
        if "instructions" in ref and ref["instructions"] is not None and not isinstance(ref["instructions"], str):
            raise RegistryError("invalid_schema", "'credential_ref.instructions' must be a string.")
    return ref


def validate_post_topup_hook(hook: Any) -> Dict[str, Any]:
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

    url = _validate_http_url(hook.get("url"), "post_topup_hook.url")
    method = hook.get("method", "POST")
    if not isinstance(method, str) or method.upper() not in ALLOWED_HOOK_METHODS:
        raise RegistryError(
            "invalid_schema",
            f"'post_topup_hook.method' must be one of {sorted(ALLOWED_HOOK_METHODS)}.",
        )
    body = hook.get("body", {})
    if not isinstance(body, dict):
        raise RegistryError("invalid_schema", "'post_topup_hook.body' must be a JSON object.")

    allow_non_private = hook.get("allow_non_private_host", False)
    if not isinstance(allow_non_private, bool):
        raise RegistryError("invalid_schema", "'post_topup_hook.allow_non_private_host' must be a boolean.")

    _validate_hook_host_policy(url, allow_non_private, "url")

    has_cfg = hook.get("auth_config_path") is not None
    has_path = hook.get("auth_token_json_path") is not None
    has_env = hook.get("auth_env_var") is not None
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
        _validate_non_empty_str(hook["auth_config_path"], "post_topup_hook.auth_config_path")
        jp = _validate_non_empty_str(hook["auth_token_json_path"], "post_topup_hook.auth_token_json_path")
        if not JSON_PATH_RE.fullmatch(jp):
            raise RegistryError(
                "invalid_schema",
                "'post_topup_hook.auth_token_json_path' must be a dotted JSON key path.",
            )
    if has_env:
        env_name = hook["auth_env_var"]
        if not isinstance(env_name, str) or not ENV_VAR_RE.fullmatch(env_name):
            raise RegistryError(
                "invalid_schema",
                "'post_topup_hook.auth_env_var' must be a valid environment variable name.",
            )

    header_name = hook.get("auth_header_name", "Authorization")
    if not isinstance(header_name, str) or not HEADER_NAME_RE.fullmatch(header_name):
        raise RegistryError("invalid_schema", "'post_topup_hook.auth_header_name' is invalid.")
    auth_scheme = hook.get("auth_scheme", "Bearer")
    if auth_scheme is not None and (not isinstance(auth_scheme, str) or "\n" in auth_scheme or "\r" in auth_scheme):
        raise RegistryError("invalid_schema", "'post_topup_hook.auth_scheme' is invalid.")

    if hook.get("verify_url") is not None:
        v_url = _validate_http_url(hook["verify_url"], "post_topup_hook.verify_url")
        _validate_hook_host_policy(v_url, allow_non_private, "verify_url")
    if hook.get("verify_json_path") is not None:
        v_jp = _validate_non_empty_str(hook["verify_json_path"], "post_topup_hook.verify_json_path")
        if not JSON_PATH_RE.fullmatch(v_jp):
            raise RegistryError(
                "invalid_schema",
                "'post_topup_hook.verify_json_path' must be a dotted JSON key path.",
            )

    if hook.get("timeout_seconds") is not None:
        timeout = hook["timeout_seconds"]
        if not _is_num_not_bool(timeout) or not math.isfinite(float(timeout)) or float(timeout) <= 0 or float(timeout) > 120:
            raise RegistryError(
                "invalid_schema",
                "'post_topup_hook.timeout_seconds' must be a finite number in (0, 120].",
            )

    return hook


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
        if key in ("require_explicit_user_payment_action", "allow_auto_charge_saved_card"):
            if not isinstance(value, bool):
                raise RegistryError("invalid_schema", f"preferences.{key} must be a boolean.")
            merged[key] = value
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


def validate_provider_profile(data: Dict[str, Any], expected_slug: Optional[str] = None) -> Dict[str, Any]:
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
        cleaned["extra_doc_paths"] = _validate_str_list(data["extra_doc_paths"], "extra_doc_paths")
    else:
        cleaned["extra_doc_paths"] = []

    if "credential_ref" in data and data["credential_ref"] is not None:
        cleaned["credential_ref"] = validate_credential_ref(data["credential_ref"])

    if "post_topup_hook" in data and data["post_topup_hook"] is not None:
        cleaned["post_topup_hook"] = validate_post_topup_hook(data["post_topup_hook"])

    return cleaned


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
    providers_dir = config_dir / "providers"
    target = providers_dir / f"{slug}.json"
    return target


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


def collect_local_pointer_paths(profile: Dict[str, Any]) -> List[Tuple[str, str, bool]]:
    """Return list of (field_name, raw_path, must_be_file)."""
    pointers: List[Tuple[str, str, bool]] = []
    cred = profile.get("credential_ref")
    if isinstance(cred, dict):
        if cred.get("kind") == "markdown_file" and isinstance(cred.get("path"), str):
            pointers.append(("credential_ref.path", cred["path"], True))
        if cred.get("kind") == "browser_autofill" and isinstance(cred.get("login_data_path"), str):
            pointers.append(("credential_ref.login_data_path", cred["login_data_path"], True))
    hook = profile.get("post_topup_hook")
    if isinstance(hook, dict) and hook.get("kind") == "http_post_json":
        if isinstance(hook.get("auth_config_path"), str):
            pointers.append(("post_topup_hook.auth_config_path", hook["auth_config_path"], True))
    for idx, doc_path in enumerate(profile.get("extra_doc_paths") or []):
        pointers.append((f"extra_doc_paths[{idx}]", doc_path, False))
    return pointers


def check_local_paths_liveness(profile: Dict[str, Any]) -> List[Dict[str, str]]:
    missing: List[Dict[str, str]] = []
    for field_name, raw_path, must_be_file in collect_local_pointer_paths(profile):
        expanded = Path(os.path.expanduser(raw_path))
        if not expanded.exists():
            missing.append({"field": field_name, "path": raw_path, "reason": "not_found"})
        elif must_be_file and not expanded.is_file():
            missing.append({"field": field_name, "path": raw_path, "reason": "not_a_file"})
        elif not os.access(str(expanded), os.R_OK):
            missing.append({"field": field_name, "path": raw_path, "reason": "not_readable"})
    return missing


def evaluate_provider(profile: Dict[str, Any], mode: str) -> Dict[str, Any]:
    """Single source of truth for readiness across resolve, show-provider, and list-providers."""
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

    missing_local_paths = check_local_paths_liveness(profile)
    ready = (len(missing_blocking) == 0) and (len(missing_local_paths) == 0)
    return {
        "slug": profile["slug"],
        "display_name": profile.get("display_name") or profile["slug"],
        "mode": mode,
        "ready": ready,
        "present_slots": present,
        "missing_blocking": missing_blocking,
        "missing_optional": missing_optional,
        "missing_local_paths": missing_local_paths,
        "profile": profile,
    }


def _extract_dotted_path(data: Any, dotted_path: str) -> Tuple[bool, Any]:
    current = data
    for segment in dotted_path.split("."):
        if isinstance(current, dict) and segment in current:
            current = current[segment]
        else:
            return False, None
    return True, current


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
            raise RegistryError("hook_auth_invalid", f"Unable to parse auth_config_path JSON: {exc}") from exc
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


def _scrub_secret(text: str, secret: Optional[str]) -> str:
    if not secret:
        return text
    return text.replace(secret, "[REDACTED]")


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Fail-closed redirect guard re-enforcing scheme and private-host policy."""

    def __init__(self, allow_non_private: bool) -> None:
        super().__init__()
        self.allow_non_private = allow_non_private

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        joined = urllib.parse.urljoin(req.full_url, newurl)
        parsed = urllib.parse.urlsplit(joined)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
            raise RegistryError("disallowed_redirect", "Hook redirect used disallowed scheme or host.")
        _validate_hook_host_policy(joined, self.allow_non_private, "redirect_target")
        return super().redirect_request(req, fp, code, msg, headers, joined)


def _build_opener(url: str, allow_non_private: bool) -> urllib.request.OpenerDirector:
    handlers: List[Any] = [_SafeRedirectHandler(allow_non_private)]
    hostname = urllib.parse.urlsplit(url).hostname or ""
    if is_private_or_loopback_host(hostname):
        handlers.append(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers)


def _http_request_json(
    url: str,
    method: str,
    body: Optional[Dict[str, Any]],
    headers: Dict[str, str],
    timeout: float,
    allow_non_private: bool,
    secret_to_scrub: Optional[str],
) -> Tuple[int, Any]:
    payload_bytes: Optional[bytes] = None
    req_headers = dict(headers)
    if body is not None:
        payload_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=payload_bytes, headers=req_headers, method=method)
    opener = _build_opener(url, allow_non_private)
    try:
        with opener.open(req, timeout=timeout) as resp:
            status = getattr(resp, "status", resp.getcode())
            raw_body = resp.read(65536).decode("utf-8", errors="replace")
    except RegistryError:
        raise
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read(4096).decode("utf-8", errors="replace")
        except Exception:
            pass
        raise RegistryError(
            "hook_http_error",
            f"Hook HTTP {method} returned status {exc.code}.",
            {"status": exc.code, "body_excerpt": _scrub_secret(err_body[:300], secret_to_scrub)},
        ) from exc
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise RegistryError(
            "hook_network_error",
            _scrub_secret(f"Hook HTTP {method} failed: {exc}", secret_to_scrub),
        ) from exc

    scrubbed = _scrub_secret(raw_body, secret_to_scrub)
    try:
        parsed_body: Any = json.loads(scrubbed) if scrubbed.strip() else None
    except json.JSONDecodeError:
        parsed_body = scrubbed[:500]
    return int(status), parsed_body


# ── Command Handlers ──────────────────────────────────────────────────────────


def cmd_resolve(args: argparse.Namespace) -> int:
    config_dir = resolve_config_dir()
    prefs, prefs_exists = load_preferences(config_dir)
    profiles = load_all_providers(config_dir)
    mode = args.mode
    query = args.provider.strip() if args.provider else None

    if query:
        # 1. Exact slug match takes precedence
        exact = [p for p in profiles if p["slug"] == query.lower()]
        if exact:
            eval_res = evaluate_provider(exact[0], mode)
            status = "ready" if eval_res["ready"] else "needs_context"
            payload = {
                "status": status,
                "matched_by": "slug",
                "config_dir": str(config_dir),
                "preferences_persisted": prefs_exists,
                "preferences": prefs,
                **eval_res,
            }
            print(json.dumps(payload, indent=2, ensure_ascii=False))
            return 0 if eval_res["ready"] else 3

        # 2. Case-insensitive alias or display_name match
        q_low = query.lower()
        alias_matches = [
            p
            for p in profiles
            if any(a.lower() == q_low for a in (p.get("aliases") or []))
            or (p.get("display_name") or "").strip().lower() == q_low
        ]
        if len(alias_matches) == 1:
            eval_res = evaluate_provider(alias_matches[0], mode)
            status = "ready" if eval_res["ready"] else "needs_context"
            payload = {
                "status": status,
                "matched_by": "alias",
                "config_dir": str(config_dir),
                "preferences_persisted": prefs_exists,
                "preferences": prefs,
                **eval_res,
            }
            print(json.dumps(payload, indent=2, ensure_ascii=False))
            return 0 if eval_res["ready"] else 3
        if len(alias_matches) > 1:
            payload = {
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
            print(json.dumps(payload, indent=2, ensure_ascii=False))
            return 3

        # 3. Not found
        payload = {
            "status": "needs_context",
            "ready": False,
            "reason": "provider_not_found",
            "mode": mode,
            "query": query,
            "config_dir": str(config_dir),
            "available_providers": [p["slug"] for p in profiles],
            "missing_blocking": list(MODE_BLOCKING_SLOTS[mode]),
            "missing_local_paths": [],
            "preferences_persisted": prefs_exists,
            "preferences": prefs,
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 3

    # No --provider supplied
    if not profiles:
        payload = {
            "status": "needs_context",
            "ready": False,
            "reason": "no_providers_registered",
            "mode": mode,
            "config_dir": str(config_dir),
            "available_providers": [],
            "missing_blocking": list(MODE_BLOCKING_SLOTS[mode]),
            "missing_local_paths": [],
            "preferences_persisted": prefs_exists,
            "preferences": prefs,
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 3

    if len(profiles) == 1:
        eval_res = evaluate_provider(profiles[0], mode)
        status = "ready" if eval_res["ready"] else "needs_context"
        payload = {
            "status": status,
            "matched_by": "sole_provider",
            "config_dir": str(config_dir),
            "preferences_persisted": prefs_exists,
            "preferences": prefs,
            **eval_res,
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0 if eval_res["ready"] else 3

    payload = {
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
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 3


def cmd_show_provider(args: argparse.Namespace) -> int:
    config_dir = resolve_config_dir()
    slug = validate_slug(args.slug)
    profile = load_provider(config_dir, slug)
    if profile is None:
        raise RegistryError("provider_not_found", f"Provider '{slug}' is not registered.", {"slug": slug})
    eval_res = evaluate_provider(profile, args.mode)
    payload = {
        "status": "ready" if eval_res["ready"] else "needs_context",
        "config_dir": str(config_dir),
        **eval_res,
    }
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def cmd_list_providers(args: argparse.Namespace) -> int:
    config_dir = resolve_config_dir()
    profiles = load_all_providers(config_dir)
    items = []
    for profile in profiles:
        eval_res = evaluate_provider(profile, args.mode)
        items.append(
            {
                "slug": eval_res["slug"],
                "display_name": eval_res["display_name"],
                "aliases": profile.get("aliases") or [],
                "mode": args.mode,
                "ready": eval_res["ready"],
                "missing_blocking": eval_res["missing_blocking"],
                "missing_local_paths": eval_res["missing_local_paths"],
            }
        )
    print(
        json.dumps(
            {
                "status": "ok",
                "config_dir": str(config_dir),
                "mode": args.mode,
                "count": len(items),
                "providers": items,
            },
            indent=2,
            ensure_ascii=False,
        )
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
            raise RegistryError("malformed_json", f"Invalid --credential-ref-json: {exc}") from exc
        merged["credential_ref"] = cred_obj

    if args.post_topup_hook_json is not None:
        try:
            hook_obj = json.loads(args.post_topup_hook_json)
        except json.JSONDecodeError as exc:
            raise RegistryError("malformed_json", f"Invalid --post-topup-hook-json: {exc}") from exc
        merged["post_topup_hook"] = hook_obj

    validated = validate_provider_profile(merged, expected_slug=slug)
    _ensure_dir_safe(config_dir, "config directory", create=True)
    target = provider_file_path(config_dir, slug)
    _atomic_write_json(target, validated, f"provider '{slug}'")

    eval_res = evaluate_provider(validated, args.mode)
    print(
        json.dumps(
            {
                "status": "saved",
                "path": str(target),
                **eval_res,
            },
            indent=2,
            ensure_ascii=False,
        )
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
    print(json.dumps({"status": "deleted", "slug": slug}, indent=2, ensure_ascii=False))
    return 0


def _parse_bool_arg(raw: str, flag: str) -> bool:
    low = raw.strip().lower()
    if low in ("true", "1", "yes"):
        return True
    if low in ("false", "0", "no"):
        return False
    raise RegistryError("invalid_argument", f"Flag {flag} expects 'true' or 'false', got {raw!r}.")


def cmd_show_preferences(args: argparse.Namespace) -> int:
    config_dir = resolve_config_dir()
    prefs, exists = load_preferences(config_dir)
    print(
        json.dumps(
            {
                "status": "ok",
                "config_dir": str(config_dir),
                "persisted": exists,
                "preferences": prefs,
            },
            indent=2,
            ensure_ascii=False,
        )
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
        try:
            cap = float(args.max_autonomous_verification_probe_usd)
        except ValueError as exc:
            raise RegistryError(
                "invalid_argument",
                "--max-autonomous-verification-probe-usd must be a number.",
            ) from exc
        updated["max_autonomous_verification_probe_usd"] = cap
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
    _ensure_dir_safe(config_dir, "config directory", create=True)
    prefs_path = config_dir / "preferences.json"
    _atomic_write_json(prefs_path, validated, "preferences.json")
    print(
        json.dumps(
            {
                "status": "saved",
                "path": str(prefs_path),
                "preferences": validated,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


def cmd_run_hook(args: argparse.Namespace) -> int:
    config_dir = resolve_config_dir()
    slug = validate_slug(args.slug)
    profile = load_provider(config_dir, slug)
    if profile is None:
        raise RegistryError("provider_not_found", f"Provider '{slug}' is not registered.", {"slug": slug})

    hook = profile.get("post_topup_hook")
    if not hook or hook.get("kind") == "none":
        print(
            json.dumps(
                {
                    "status": "no_hook",
                    "slug": slug,
                    "executed": False,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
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

    if not args.execute:
        auth_resolved = False
        auth_error: Optional[str] = None
        if auth_source is not None:
            try:
                _resolve_hook_auth(validated_hook)
                auth_resolved = True
            except RegistryError as exc:
                auth_error = exc.message
        plan = {
            "status": "dry_run",
            "slug": slug,
            "executed": False,
            "method": method,
            "url": url,
            "body": body,
            "allow_non_private_host": allow_non_private,
            "auth_configured": auth_source is not None,
            "auth_source": auth_source,
            "auth_resolved": auth_resolved if auth_source is not None else None,
            "auth_error": auth_error,
            "verify_url": verify_url,
            "verify_json_path": verify_json_path,
            "timeout_seconds": timeout,
        }
        print(json.dumps(plan, indent=2, ensure_ascii=False))
        return 0

    # Execute live HTTP hook with in-memory secret resolution
    header_name, header_value, raw_token = _resolve_hook_auth(validated_hook)
    headers: Dict[str, str] = {"Accept": "application/json"}
    if header_name and header_value:
        headers[header_name] = header_value

    http_status, resp_body = _http_request_json(
        url=url,
        method=method,
        body=body,
        headers=headers,
        timeout=timeout,
        allow_non_private=allow_non_private,
        secret_to_scrub=raw_token,
    )

    verification: Optional[Dict[str, Any]] = None
    if verify_url:
        v_status, v_body = _http_request_json(
            url=verify_url,
            method="GET",
            body=None,
            headers=headers,
            timeout=timeout,
            allow_non_private=allow_non_private,
            secret_to_scrub=raw_token,
        )
        extracted_found: Optional[bool] = None
        extracted_value: Any = None
        if verify_json_path:
            extracted_found, extracted_value = _extract_dotted_path(v_body, verify_json_path)
        verification = {
            "verify_url": verify_url,
            "http_status": v_status,
            "verify_json_path": verify_json_path,
            "extracted_found": extracted_found,
            "extracted_value": extracted_value,
            "response": v_body,
        }

    print(
        json.dumps(
            {
                "status": "ok",
                "slug": slug,
                "executed": True,
                "method": method,
                "url": url,
                "http_status": http_status,
                "response": resp_body,
                "verification": verification,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


class _JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        raise RegistryError("invalid_argument", message)


def build_parser() -> argparse.ArgumentParser:
    parser = _JsonArgumentParser(
        prog="provider_registry.py",
        description=(
            "Manage non-secret local provider profiles, fail-closed top-up "
            "preferences, and post-top-up recovery hooks."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_resolve = sub.add_parser("resolve", help="Resolve provider context and live pointer readiness.")
    p_resolve.add_argument("--provider", help="Provider slug, alias, or display name.")
    p_resolve.add_argument("--mode", choices=VALID_MODES, default="topup-qr", help="Execution mode.")
    p_resolve.set_defaults(func=cmd_resolve)

    p_show = sub.add_parser("show-provider", help="Show one registered provider and its live readiness.")
    p_show.add_argument("--slug", required=True, help="Provider slug.")
    p_show.add_argument("--mode", choices=VALID_MODES, default="topup-qr", help="Execution mode.")
    p_show.set_defaults(func=cmd_show_provider)

    p_list = sub.add_parser("list-providers", help="List all registered providers with live readiness.")
    p_list.add_argument("--mode", choices=VALID_MODES, default="topup-qr", help="Execution mode.")
    p_list.set_defaults(func=cmd_list_providers)

    p_save = sub.add_parser("save-provider", help="Create or partially update a provider profile.")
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
    p_save.add_argument("--credential-ref-json", help="JSON object describing typed credential_ref pointer.")
    p_save.add_argument("--post-topup-hook-json", help="JSON object describing post_topup_hook.")
    p_save.add_argument("--extra-doc-path", action="append", help="Local reference path to track (repeatable).")
    p_save.add_argument(
        "--replace-extra-doc-paths",
        action="store_true",
        help="Replace extra_doc_paths instead of merging.",
    )
    p_save.add_argument(
        "--clear-field",
        action="append",
        help="Optional field name to clear before applying updates (repeatable).",
    )
    p_save.set_defaults(func=cmd_save_provider)

    p_del = sub.add_parser("delete-provider", help="Delete a provider profile (requires --confirm).")
    p_del.add_argument("--slug", required=True, help="Provider slug.")
    p_del.add_argument("--confirm", action="store_true", help="Confirm permanent profile deletion.")
    p_del.set_defaults(func=cmd_delete_provider)

    p_sprefs = sub.add_parser("show-preferences", help="Show effective preferences with fail-closed defaults.")
    p_sprefs.set_defaults(func=cmd_show_preferences)

    p_wprefs = sub.add_parser("save-preferences", help="Update user preferences outside the Skill bundle.")
    p_wprefs.add_argument("--require-explicit-user-payment-action", help="Boolean: true or false.")
    p_wprefs.add_argument("--allow-auto-charge-saved-card", help="Boolean: true or false.")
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

    p_hook = sub.add_parser("run-hook", help="Preview (--dry-run) or execute (--execute) post_topup_hook.")
    p_hook.add_argument("--slug", required=True, help="Provider slug.")
    mode_grp = p_hook.add_mutually_exclusive_group()
    mode_grp.add_argument(
        "--dry-run",
        action="store_true",
        help="Print redacted execution plan without making network calls (default).",
    )
    mode_grp.add_argument(
        "--execute",
        action="store_true",
        help="Execute the post_topup_hook HTTP request and optional verify_url readback.",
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
        print(json.dumps(err_payload, indent=2, ensure_ascii=False), file=sys.stderr)
        return 2
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return code
    except Exception as exc:  # fail-closed: zero unhandled tracebacks
        print(
            json.dumps(
                {
                    "status": "error",
                    "error": "unexpected_error",
                    "message": str(exc),
                },
                indent=2,
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
