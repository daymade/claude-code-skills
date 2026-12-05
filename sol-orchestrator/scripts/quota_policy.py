#!/usr/bin/env python3
"""Resolve Sol dispatch preferences without launching a worker or quota probe."""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import stat
from typing import Any, Optional

WORKER_ROLES = ("implementer", "reviewer", "ops_lander")
ROLES = ("orchestrator", *WORKER_ROLES)
SOL_BACKENDS = ("codex-cli",)
WORKER_BACKENDS = (*SOL_BACKENDS, "native-subagent")
RESOLVE_BACKENDS = (*WORKER_BACKENDS, "current-host", "auto")
PROFILES = {
    "legacy": "legacy",
    "preserve-orchestrator": "preserve-orchestrator",
    "gpt-first": "preserve-orchestrator",
    "balanced": "balanced",
    "auto": "balanced",
}
MAX_POLICY_BYTES = 32 * 1024


def _unique_fields(fields: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in fields:
        if key in result:
            raise ValueError("Duplicate JSON field in quota input")
        result[key] = value
    return result


def _read_object(path: Path, limit: int) -> dict[str, Any]:
    # Opening nonblocking prevents a named pipe from stalling dispatch.
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Expected a regular JSON file")
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError(f"JSON exceeds {limit} bytes")
    data = json.loads(raw, object_pairs_hook=_unique_fields)
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


def _backend_order(value: Any, allowed: tuple[str, ...]) -> tuple[str, ...]:
    if not isinstance(value, list) or not value or any(
        not isinstance(item, str) or item not in allowed for item in value
    ):
        raise ValueError(f"Expected a non-empty backend list drawn from {allowed}")
    if len(value) != len(set(value)):
        raise ValueError("Backend order contains duplicates")
    return tuple(value)


@dataclass(frozen=True)
class Policy:
    path: Path
    profile: str
    orders: dict[str, tuple[str, ...]]
    configured: bool = False

    @property
    def strict(self) -> bool:
        return self.profile == "preserve-orchestrator"

    @property
    def wait_strategy(self) -> str:
        return "background-cli" if self.strict else "standard"

    def show(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "path": str(self.path),
            "configured": self.configured,
            "profile": self.profile,
            "roles": {role: list(order) for role, order in self.orders.items()},
            "wait_strategy": self.wait_strategy,
        }


def _verify_default_path_absent(path: Path) -> None:
    """Allow an absent optional file only through ordinary missing path components."""
    for parent in reversed(path.parents):
        try:
            mode = parent.lstat().st_mode
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise ValueError("Cannot inspect a default quota policy parent") from exc
        if stat.S_ISLNK(mode):
            try:
                mode = parent.stat().st_mode
            except OSError as exc:
                raise ValueError("Cannot resolve a default quota policy parent symlink") from exc
        if not stat.S_ISDIR(mode):
            raise ValueError("A default quota policy parent is not a directory")

    try:
        path.lstat()
    except FileNotFoundError:
        return
    except OSError as exc:
        raise ValueError("Cannot inspect the default quota policy file") from exc
    raise ValueError("The default quota policy path exists but could not be opened")


def load(path: Optional[Path] = None) -> Policy:
    """Load CLI path, environment path, or the optional user policy, in that order."""
    env_path = os.environ.get("SOL_ORCH_QUOTA_POLICY") if path is None else None
    if path is not None:
        config_path = path
    elif env_path is not None:
        env_path = env_path.strip()
        if not env_path:
            raise ValueError("SOL_ORCH_QUOTA_POLICY must not be blank")
        config_path = Path(env_path)
    else:
        config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        config_path = config_home / "sol-orchestrator" / "quota-policy.json"
    config_path = config_path.expanduser().absolute()
    try:
        doc = _read_object(config_path, MAX_POLICY_BYTES)
    except FileNotFoundError as exc:
        if path is not None or env_path is not None:
            raise ValueError(f"Quota policy file does not exist: {config_path}") from exc
        _verify_default_path_absent(config_path)
        return Policy(config_path, "legacy", _orders("legacy", {}))
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError(f"Cannot load quota policy {config_path}: {exc}") from exc

    if doc.keys() - {"schema_version", "profile", "default_order", "roles"}:
        raise ValueError("Unknown quota policy fields")
    if type(doc.get("schema_version")) is not int or doc["schema_version"] != 1:
        raise ValueError("Quota policy schema_version must be 1")
    profile = doc.get("profile")
    if not isinstance(profile, str) or profile not in PROFILES:
        raise ValueError(f"Quota policy profile must be one of {tuple(PROFILES)}")
    canonical = PROFILES[profile]
    orders = _orders(canonical, doc)
    return Policy(config_path, canonical, orders, configured=True)


def _orders(profile: str, doc: dict[str, Any]) -> dict[str, tuple[str, ...]]:
    worker_order = SOL_BACKENDS
    if "default_order" in doc:
        worker_order = _backend_order(doc["default_order"], WORKER_BACKENDS)
    result = {"orchestrator": ("current-host",), **dict.fromkeys(WORKER_ROLES, worker_order)}
    roles = doc.get("roles", {})
    if not isinstance(roles, dict) or roles.keys() - set(ROLES):
        raise ValueError(f"roles must map only these roles: {ROLES}")
    for role, order in roles.items():
        allowed = (*WORKER_BACKENDS, "current-host") if role == "orchestrator" else WORKER_BACKENDS
        result[role] = _backend_order(order, allowed)
    if profile == "preserve-orchestrator" and (
        worker_order != ("codex-cli",)
        or result["orchestrator"] != ("current-host",)
        or any(result[role] != ("codex-cli",) for role in WORKER_ROLES)
    ):
        raise ValueError("preserve-orchestrator requires current-host orchestration and codex-cli workers")
    return result


def worker_role(quota_role: Optional[str], role: Optional[str]) -> str:
    if quota_role is not None:
        if quota_role not in ROLES:
            raise ValueError(f"quota_role must be one of {ROLES}")
        return quota_role
    return role if role in WORKER_ROLES else "implementer"


def resolve(policy: Policy, role: str, backend: Optional[str] = None) -> dict[str, Any]:
    if role not in ROLES:
        raise ValueError(f"Quota policy role must be one of {ROLES}")
    order = policy.orders[role]
    eligible = list(order)
    selected = backend if backend is not None and backend != "auto" else next(iter(eligible), None)
    if selected not in eligible:
        selected = None
    return {
        "profile": policy.profile,
        "role": role,
        "order": list(order),
        "eligible": eligible,
        "selected": selected,
        "dispatch": "sol_spawn" if selected in SOL_BACKENDS else ("host" if selected else "blocked"),
        "wait_strategy": policy.wait_strategy,
    }


def validate_resume(policy: Policy, role: str) -> None:
    """Recheck whether the worker's role still permits using Codex CLI."""
    if resolve(policy, role, "codex-cli")["dispatch"] != "sol_spawn":
        raise ValueError(f"quota_policy_blocked: {policy.profile} disallows resuming {role} with Codex CLI.")
