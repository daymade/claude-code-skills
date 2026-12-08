#!/usr/bin/env python3
"""Helper utilities for rescuing wiped or at-risk GitHub repositories from forks.

Stdlib-only CLI with three subcommands:
  rank-forks       Evaluate candidate forks by multi-fork consensus, commit
                   recency/ancestry, divergence checks, and ref completeness.
                   Explicitly accounts for GitHub Cross-Fork Object Reference
                   (CFOR): HTTP 200 on repos/UPSTREAM/REPO/commits/<sha> proves
                   only shared fork-network membership, never upstream origin.
  audit-submodules Inspect .gitmodules (using native `git config --blob`),
                   160000 gitlinks, and LFS attributes on a specific immutable
                   Git ref, optionally verifying pinned SHAs against rescued
                   sibling repositories.
  verify-archive   Validate that --mirror is a bare Git repository, run
                   `git fsck --full`, run `git bundle verify` inside a fresh
                   empty bare repository, verify full mirror-vs-bundle ref
                   parity, hash the bundle, run an isolated fresh-clone check,
                   and verify or atomically merge schema_version 1 manifest.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
DEFAULT_GIT_TIMEOUT = 300
GH_TIMEOUT_SECONDS = 30


class RescueError(RuntimeError):
    """Fail-closed operational or input validation error (exit 2)."""


def _run(
    argv: list[str],
    *,
    cwd: Path | None = None,
    timeout: int = DEFAULT_GIT_TIMEOUT,
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            argv,
            cwd=str(cwd) if cwd is not None else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise RescueError(f"Required executable not found: {argv[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise RescueError(f"Command timed out after {timeout}s: {' '.join(argv[:4])}") from exc


def _git(repo: Path, *args: str, timeout: int = DEFAULT_GIT_TIMEOUT) -> subprocess.CompletedProcess[str]:
    return _run(["git", "-C", str(repo), *args], timeout=timeout)


def _git_bytes(
    repo: Path,
    *args: str,
    timeout: int = DEFAULT_GIT_TIMEOUT,
) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            check=False,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise RescueError("Required executable not found: git") from exc
    except subprocess.TimeoutExpired as exc:
        raise RescueError(f"git command timed out after {timeout}s") from exc


def _require_git_repo_root(path: Path, *, require_bare: bool = False, label: str = "repository") -> Path:
    """Resolve and verify that `path` itself is a Git repository root (never walking up)."""
    resolved = path.resolve()
    if not resolved.is_dir():
        raise RescueError(f"{label} path does not exist or is not a directory: {resolved}")

    is_bare_proc = _git(resolved, "rev-parse", "--is-bare-repository")
    if is_bare_proc.returncode != 0:
        raise RescueError(f"{label} is not a Git repository: {resolved}")
    is_bare = is_bare_proc.stdout.strip() == "true"

    git_dir_proc = _git(resolved, "rev-parse", "--path-format=absolute", "--git-dir")
    if git_dir_proc.returncode != 0:
        raise RescueError(f"Could not resolve git-dir for {label}: {resolved}")
    git_dir = Path(git_dir_proc.stdout.strip()).resolve()

    if is_bare:
        if git_dir != resolved:
            raise RescueError(
                f"{label} resolved to outer bare repo {git_dir} rather than {resolved}; refusing parent walk-up"
            )
    else:
        top_proc = _git(resolved, "rev-parse", "--path-format=absolute", "--show-toplevel")
        if top_proc.returncode != 0:
            raise RescueError(f"Could not resolve working tree root for {label}: {resolved}")
        top = Path(top_proc.stdout.strip()).resolve()
        if top != resolved:
            raise RescueError(
                f"{label} is a subdirectory of outer Git repository {top}, not a repository root: {resolved}"
            )

    if require_bare and not is_bare:
        raise RescueError(
            f"{label} must be a bare mirror created with `git clone --mirror` (got non-bare working tree): {resolved}"
        )
    return resolved


def _validate_slug(slug: str) -> str:
    if not SLUG_RE.fullmatch(slug):
        raise RescueError(f"Invalid GitHub repository slug (expected OWNER/REPO): {slug!r}")
    return slug


def _parse_non_negative_int(value: Any, field_name: str, *, allow_none: bool = False) -> int | None:
    if value is None:
        if allow_none:
            return None
        return 0
    if isinstance(value, bool) or not isinstance(value, int):
        raise RescueError(f"Field {field_name!r} must be a non-negative integer, got {value!r}")
    if value < 0:
        raise RescueError(f"Field {field_name!r} must be >= 0, got {value}")
    return value


def _parse_iso_timestamp(value: Any, field_name: str) -> tuple[float, str] | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise RescueError(f"Field {field_name!r} must be an ISO-8601 timestamp string, got {value!r}")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise RescueError(f"Invalid ISO-8601 timestamp in {field_name!r}: {value!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp(), dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
            total += len(chunk)
    return digest.hexdigest(), total


def _gh_json(endpoint: str, *, host: str = "github.com") -> tuple[int, Any, str]:
    proc = _run(["gh", "api", "--hostname", host, endpoint], timeout=GH_TIMEOUT_SECONDS)
    if proc.returncode != 0:
        return proc.returncode, None, (proc.stderr or proc.stdout).strip()
    try:
        return 0, json.loads(proc.stdout), ""
    except json.JSONDecodeError as exc:
        raise RescueError(f"Non-JSON response from gh api {endpoint}: {exc}") from exc


def _is_fatal_gh_error(err: str) -> bool:
    lowered = err.lower()
    return any(
        needle in lowered
        for needle in (
            "rate limit",
            "http 403",
            "http 401",
            "bad credentials",
            "authentication",
            "secondary rate limit",
        )
    )


def _probe_network_commit(upstream: str, sha: str, *, host: str = "github.com") -> bool | None:
    """Check whether `sha` exists in upstream's GitHub object network (CFOR-aware).

    NOTE: HTTP 200 proves shared fork-network membership ONLY (GitHub Cross-Fork
    Object Reference), NOT that upstream ever published `sha` on a branch.
    """
    if not HEX40_RE.fullmatch(sha):
        return None
    rc, data, err = _gh_json(f"repos/{upstream}/commits/{sha}", host=host)
    if rc == 0 and isinstance(data, dict) and data.get("sha") == sha:
        return True
    if _is_fatal_gh_error(err):
        raise RescueError(f"GitHub API error probing {upstream} commit {sha}: {err}")
    if "404" in err or "Not Found" in err or "No commit found" in err or "422" in err:
        return False
    return None


def _compare_network_shas(
    upstream: str,
    base_sha: str,
    head_sha: str,
    *,
    host: str = "github.com",
) -> dict[str, Any] | None:
    """Compare two SHAs in the upstream fork network via GitHub compare API."""
    if base_sha == head_sha:
        return {"status": "identical", "ahead_by": 0, "behind_by": 0}
    rc, data, err = _gh_json(f"repos/{upstream}/compare/{base_sha}...{head_sha}", host=host)
    if rc == 0 and isinstance(data, dict):
        return {
            "status": data.get("status"),
            "ahead_by": int(data.get("ahead_by") or 0),
            "behind_by": int(data.get("behind_by") or 0),
        }
    if _is_fatal_gh_error(err):
        raise RescueError(f"GitHub API error comparing {base_sha}...{head_sha} on {upstream}: {err}")
    return None


def _fetch_live_forks(
    upstream: str,
    limit: int,
    max_branch_probes: int,
    host: str,
    sort_mode: str,
) -> list[dict[str, Any]]:
    raw_items: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()

    if sort_mode == "mixed":
        per_bucket = max(1, (limit + 1) // 2)
        sorts = [("newest", per_bucket), ("stargazers", limit)]
    else:
        sorts = [(sort_mode, limit)]

    for sort_key, count in sorts:
        rc, forks_raw, err = _gh_json(
            f"repos/{upstream}/forks?sort={sort_key}&per_page={min(100, count)}",
            host=host,
        )
        if rc != 0 or not isinstance(forks_raw, list):
            raise RescueError(f"Failed to list forks ({sort_key}) for {upstream}: {err or 'unexpected response'}")
        for item in forks_raw:
            if not isinstance(item, dict):
                continue
            full_name = item.get("full_name")
            if not isinstance(full_name, str) or not SLUG_RE.fullmatch(full_name):
                continue
            if full_name in seen_slugs:
                continue
            seen_slugs.add(full_name)
            raw_items.append(item)
            if len(raw_items) >= limit:
                break
        if len(raw_items) >= limit:
            break

    candidates: list[dict[str, Any]] = []
    probed = 0
    for item in raw_items:
        full_name = item["full_name"]
        default_branch = str(item.get("default_branch") or "main")
        if item.get("size", 1) == 0:
            continue
        if probed >= max_branch_probes:
            break
        probed += 1

        # Fetch the default branch directly so forks with >100 branches are never dropped.
        encoded_branch = quote(default_branch, safe="")
        rc_def, def_raw, err_def = _gh_json(f"repos/{full_name}/branches/{encoded_branch}", host=host)
        if rc_def != 0:
            if _is_fatal_gh_error(err_def):
                raise RescueError(f"GitHub API error reading {full_name} branch {default_branch}: {err_def}")
            continue
        if not isinstance(def_raw, dict):
            continue
        commit_obj = def_raw.get("commit") if isinstance(def_raw.get("commit"), dict) else {}
        head_sha = commit_obj.get("sha")
        if not isinstance(head_sha, str) or not HEX40_RE.fullmatch(head_sha):
            continue
        commit_inner = commit_obj.get("commit") if isinstance(commit_obj.get("commit"), dict) else {}
        committer_inner = commit_inner.get("committer") if isinstance(commit_inner.get("committer"), dict) else {}
        author_inner = commit_inner.get("author") if isinstance(commit_inner.get("author"), dict) else {}
        commit_date = committer_inner.get("date") or author_inner.get("date")
        author_login = (commit_obj.get("author") or {}).get("login") if isinstance(commit_obj.get("author"), dict) else None
        committer_login = (commit_obj.get("committer") or {}).get("login") if isinstance(commit_obj.get("committer"), dict) else None

        rc_b, branches_raw, err_b = _gh_json(f"repos/{full_name}/branches?per_page=100", host=host)
        if rc_b != 0 or not isinstance(branches_raw, list):
            if _is_fatal_gh_error(err_b):
                raise RescueError(f"GitHub API error listing branches for {full_name}: {err_b}")
            continue
        branch_names = [br["name"] for br in branches_raw if isinstance(br, dict) and isinstance(br.get("name"), str)]

        rc_t, tags_raw, err_t = _gh_json(f"repos/{full_name}/tags?per_page=100", host=host)
        if rc_t != 0 or not isinstance(tags_raw, list):
            if _is_fatal_gh_error(err_t):
                raise RescueError(f"GitHub API error listing tags for {full_name}: {err_t}")
            tag_count = None
            tags_truncated = None
        else:
            tag_count = len(tags_raw)
            tags_truncated = len(tags_raw) == 100

        candidates.append(
            {
                "full_name": full_name,
                "default_branch": default_branch,
                "head_sha": head_sha,
                "commit_date": commit_date,
                "author_login": author_login,
                "committer_login": committer_login,
                "branch_count": len(branch_names),
                "branches_truncated": len(branch_names) == 100,
                "branches": branch_names,
                "tag_count": tag_count if tag_count is not None else 0,
                "tags_truncated": tags_truncated,
                "stargazers_count": int(item.get("stargazers_count") or 0),
                "pushed_at": item.get("pushed_at"),
                "third_party_commits_ahead": None,
            }
        )
    return candidates


def rank_fork_candidates(
    upstream: str,
    candidates: list[dict[str, Any]],
    *,
    network_map: dict[str, bool | None],
    ancestry_stale_shas: set[str] | None = None,
    inferred_ahead_by_sha: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Rank candidate forks by independent consensus, cleanliness, recency, and peer ref coverage.

    Never ranks by stargazers_count or pushed_at, and never treats CFOR HTTP 200
    (in_upstream_object_network == True) as proof that a commit came from upstream.
    """
    stale_shas = ancestry_stale_shas or set()
    inferred_ahead = inferred_ahead_by_sha or {}
    seen_names: set[str] = set()
    normalized: list[dict[str, Any]] = []

    for raw in candidates:
        if not isinstance(raw, dict):
            raise RescueError("Fork entry must be a JSON object")
        full_name = raw.get("full_name")
        head_sha = raw.get("head_sha")
        if not isinstance(full_name, str) or not SLUG_RE.fullmatch(full_name):
            raise RescueError(f"Invalid fork full_name: {full_name!r}")
        if full_name in seen_names:
            raise RescueError(f"Duplicate fork entry in candidate list: {full_name!r}")
        seen_names.add(full_name)
        if not isinstance(head_sha, str) or not HEX40_RE.fullmatch(head_sha):
            raise RescueError(f"Invalid 40-hex head_sha for {full_name}: {head_sha!r}")

        branch_count = _parse_non_negative_int(raw.get("branch_count"), "branch_count")
        tag_count = _parse_non_negative_int(raw.get("tag_count"), "tag_count")
        stars = _parse_non_negative_int(raw.get("stargazers_count"), "stargazers_count")
        ahead = _parse_non_negative_int(raw.get("third_party_commits_ahead"), "third_party_commits_ahead", allow_none=True)
        if ahead is None and head_sha in inferred_ahead:
            ahead = inferred_ahead[head_sha]

        ts_parsed = _parse_iso_timestamp(raw.get("commit_date"), "commit_date")
        commit_ts = ts_parsed[0] if ts_parsed else 0.0
        commit_iso = ts_parsed[1] if ts_parsed else None

        normalized.append(
            {
                "full_name": full_name,
                "default_branch": str(raw.get("default_branch") or "main"),
                "head_sha": head_sha,
                "commit_date": commit_iso,
                "_commit_ts": commit_ts,
                "author_login": raw.get("author_login"),
                "committer_login": raw.get("committer_login"),
                "branch_count": branch_count,
                "branches_truncated": bool(raw.get("branches_truncated", False)),
                "tag_count": tag_count,
                "tags_truncated": bool(raw.get("tags_truncated", False)),
                "stargazers_count": stars,
                "pushed_at": raw.get("pushed_at"),
                "third_party_commits_ahead": ahead,
            }
        )

    sha_counts = Counter(c["head_sha"] for c in normalized)

    # Compare branch/tag counts ONLY among peers sharing the same head_sha so a
    # diverged or stale fork with extra personal branches cannot penalize clean peers.
    peer_max_branches: dict[str, int] = {}
    peer_max_tags: dict[str, int] = {}
    for entry in normalized:
        sha = entry["head_sha"]
        peer_max_branches[sha] = max(peer_max_branches.get(sha, 0), entry["branch_count"])
        peer_max_tags[sha] = max(peer_max_tags.get(sha, 0), entry["tag_count"])

    ranked: list[dict[str, Any]] = []
    for entry in normalized:
        sha = entry["head_sha"]
        network_ok = network_map.get(sha)
        consensus = sha_counts[sha]
        ahead = entry["third_party_commits_ahead"]
        is_stale = sha in stale_shas
        warnings: list[str] = []

        if network_ok is False:
            warnings.append("head_sha_absent_from_upstream_object_network")
        if ahead is not None and ahead > 0:
            warnings.append(f"third_party_commits_ahead:{ahead}")
        if is_stale:
            warnings.append("stale_ancestor_of_newer_consensus")
        # Never suppress unique_uncorroborated_head_sha solely due to CFOR HTTP 200.
        if consensus == 1 and len(normalized) > 1:
            warnings.append("unique_uncorroborated_head_sha")
        if entry["branch_count"] < peer_max_branches[sha]:
            warnings.append(f"fewer_branches_than_same_sha_peer:{entry['branch_count']}/{peer_max_branches[sha]}")
        if entry["tag_count"] < peer_max_tags[sha]:
            warnings.append(f"fewer_tags_than_same_sha_peer:{entry['tag_count']}/{peer_max_tags[sha]}")
        if entry["branches_truncated"]:
            warnings.append("branch_list_truncated_at_100")
        if entry["tags_truncated"]:
            warnings.append("tag_list_truncated_at_100")

        not_diverged = 1 if (ahead is None or ahead == 0) else 0
        not_stale = 0 if is_stale else 1
        not_rejected = 0 if network_ok is False else 1
        has_multi_fork_consensus = 1 if consensus >= 2 else 0

        # Primary ordering:
        # 1. Not rejected by upstream network
        # 2. Not known-diverged (third_party_commits_ahead == 0/None)
        # 3. Not a stale strict ancestor of a newer consensus SHA
        # 4. Multi-fork consensus (>= 2 independent forks) strongly beats unique SHAs
        # 5. Higher consensus count
        # 6. Newer commit timestamp (when available)
        # 7. Higher branch_count and tag_count among equal-provenance peers
        sort_key = (
            not_rejected,
            not_diverged,
            not_stale,
            has_multi_fork_consensus,
            consensus,
            entry["_commit_ts"],
            entry["branch_count"],
            entry["tag_count"],
        )
        public_entry = {k: v for k, v in entry.items() if not k.startswith("_")}
        ranked.append(
            {
                **public_entry,
                "in_upstream_object_network": network_ok,
                "consensus_count": consensus,
                "is_stale_ancestor": is_stale,
                "warnings": warnings,
                "_sort_key": sort_key,
            }
        )

    ranked.sort(key=lambda r: (r["_sort_key"], r["full_name"]), reverse=True)
    for idx, row in enumerate(ranked, start=1):
        row.pop("_sort_key", None)
        row["rank"] = idx

    recommended = ranked[0]["full_name"] if ranked else None
    return {
        "upstream": upstream,
        "cfor_notice": (
            "in_upstream_object_network=true reflects GitHub Cross-Fork Object Reference "
            "(shared fork-network membership), NOT proof that upstream published the commit. "
            "Rely on multi-fork consensus, ancestry/recency, and author verification."
        ),
        "candidates_evaluated": len(ranked),
        "recommended_fork": recommended,
        "consensus_summary": dict(sha_counts.most_common()),
        "ranked_forks": ranked,
    }


def cmd_rank_forks(args: argparse.Namespace) -> int:
    upstream = _validate_slug(args.upstream)
    network_map: dict[str, bool | None] = {}
    ancestry_stale_shas: set[str] = set()
    inferred_ahead_by_sha: dict[str, int] = {}

    if args.forks_json:
        json_path = Path(args.forks_json)
        if not json_path.is_file():
            raise RescueError(f"Forks JSON file does not exist: {json_path}")
        try:
            payload = json.loads(json_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RescueError(f"Invalid JSON in {json_path}: {exc}") from exc
        if isinstance(payload, dict):
            candidates = payload.get("forks")
            pre_map = (
                payload.get("in_upstream_object_network")
                or payload.get("upstream_commits_recognized")
                or {}
            )
            if isinstance(pre_map, dict):
                for sha, val in pre_map.items():
                    if isinstance(sha, str) and (val is None or isinstance(val, bool)):
                        network_map[sha] = val
            pre_stale = payload.get("stale_ancestor_shas") or []
            if isinstance(pre_stale, list):
                ancestry_stale_shas.update(s for s in pre_stale if isinstance(s, str))
        elif isinstance(payload, list):
            candidates = payload
        else:
            raise RescueError("Forks JSON must be a list or an object with a 'forks' list")
        if not isinstance(candidates, list):
            raise RescueError("Forks JSON 'forks' field must be a list")
    else:
        if not 1 <= args.limit <= 100:
            raise RescueError("--limit must be between 1 and 100")
        if not 1 <= args.max_branch_probes <= 100:
            raise RescueError("--max-branch-probes must be between 1 and 100")
        candidates = _fetch_live_forks(upstream, args.limit, args.max_branch_probes, args.host, args.sort)

    if not args.no_upstream_probe and candidates:
        valid_shas = [
            c["head_sha"]
            for c in candidates
            if isinstance(c, dict) and isinstance(c.get("head_sha"), str) and HEX40_RE.fullmatch(c["head_sha"])
        ]
        sha_counts = Counter(valid_shas)
        for sha in sorted(sha_counts.keys()):
            if sha not in network_map:
                network_map[sha] = _probe_network_commit(upstream, sha, host=args.host)

        # Pairwise ancestry/divergence check against the strongest consensus SHA (if >= 2 forks agree).
        consensus_shas = [sha for sha, cnt in sha_counts.most_common() if cnt >= 2 and network_map.get(sha) is True]
        if consensus_shas:
            anchor = consensus_shas[0]
            for other_sha in sorted(sha_counts.keys()):
                if other_sha == anchor or network_map.get(other_sha) is not True:
                    continue
                cmp_res = _compare_network_shas(upstream, anchor, other_sha, host=args.host)
                if not cmp_res:
                    continue
                status = cmp_res.get("status")
                ahead_by = cmp_res.get("ahead_by", 0)
                behind_by = cmp_res.get("behind_by", 0)
                if status == "behind" and behind_by > 0 and ahead_by == 0:
                    ancestry_stale_shas.add(other_sha)
                elif status == "ahead" and ahead_by > 0 and sha_counts[other_sha] == 1:
                    inferred_ahead_by_sha[other_sha] = ahead_by
                elif status == "diverged" and ahead_by > 0 and sha_counts[other_sha] == 1:
                    inferred_ahead_by_sha[other_sha] = ahead_by

    result = rank_fork_candidates(
        upstream,
        candidates,
        network_map=network_map,
        ancestry_stale_shas=ancestry_stale_shas,
        inferred_ahead_by_sha=inferred_ahead_by_sha,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["candidates_evaluated"] > 0 else 1


def _parse_gitmodules_native(repo: Path, commit: str, *, timeout: int) -> dict[str, dict[str, str]]:
    """Parse .gitmodules at `<commit>:.gitmodules` using Git's native config parser."""
    exists = _git_bytes(repo, "cat-file", "-e", f"{commit}:.gitmodules", timeout=timeout)
    if exists.returncode != 0:
        return {}

    proc = _git_bytes(repo, "config", "--blob", f"{commit}:.gitmodules", "--list", "-z", timeout=timeout)
    if proc.returncode != 0:
        raise RescueError(
            f"Malformed .gitmodules at {commit}: {proc.stderr.decode('utf-8', 'replace').strip()}"
        )

    entries_by_name: dict[str, dict[str, str]] = {}
    for record in proc.stdout.split(b"\0"):
        if not record:
            continue
        key_bytes, sep, val_bytes = record.partition(b"\n")
        key = key_bytes.decode("utf-8", errors="surrogateescape")
        val = val_bytes.decode("utf-8", errors="surrogateescape") if sep else ""
        if not key.startswith("submodule."):
            continue
        rest = key[len("submodule."):]
        dot_idx = rest.rfind(".")
        if dot_idx <= 0:
            continue
        sub_name = rest[:dot_idx]
        attr = rest[dot_idx + 1:].lower()
        bucket = entries_by_name.setdefault(sub_name, {"name": sub_name, "path": "", "url": "", "branch": ""})
        if attr in ("path", "url", "branch"):
            bucket[attr] = val.strip()

    by_path: dict[str, dict[str, str]] = {}
    for info in entries_by_name.values():
        norm_path = info["path"].rstrip("/")
        if norm_path:
            info["path"] = norm_path
            by_path[norm_path] = info
    return by_path


def _parse_ls_tree_gitlinks(repo: Path, commit: str, *, timeout: int) -> dict[str, str]:
    proc = _git_bytes(repo, "ls-tree", "-r", "-z", commit, timeout=timeout)
    if proc.returncode != 0:
        raise RescueError(f"git ls-tree failed for {commit}: {proc.stderr.decode('utf-8', 'replace').strip()}")
    gitlinks: dict[str, str] = {}
    for entry in proc.stdout.split(b"\0"):
        if not entry:
            continue
        meta, sep, path_bytes = entry.partition(b"\t")
        if not sep:
            continue
        parts = meta.decode("ascii", errors="replace").split()
        if len(parts) == 3 and parts[0] == "160000" and parts[1] == "commit":
            gitlinks[path_bytes.decode("utf-8", errors="surrogateescape").rstrip("/")] = parts[2]
    return gitlinks


def _find_lfs_patterns(repo: Path, commit: str, *, timeout: int) -> list[dict[str, str]]:
    proc = _git_bytes(repo, "ls-tree", "-r", "-z", "--name-only", commit, timeout=timeout)
    if proc.returncode != 0:
        raise RescueError("git ls-tree --name-only failed")
    findings: list[dict[str, str]] = []
    for raw_path in proc.stdout.split(b"\0"):
        if not raw_path:
            continue
        rel = raw_path.decode("utf-8", errors="surrogateescape")
        if rel == ".gitattributes" or rel.endswith("/.gitattributes"):
            show = _git_bytes(repo, "show", f"{commit}:{rel}", timeout=timeout)
            if show.returncode != 0:
                continue
            decoded = show.stdout.decode("utf-8", errors="replace")
            for line in decoded.splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if "filter=lfs" in stripped:
                    findings.append({"file": rel, "rule": stripped})
    return findings


def cmd_audit_submodules(args: argparse.Namespace) -> int:
    timeout = _parse_non_negative_int(args.timeout, "timeout")
    if timeout < 1:
        raise RescueError("--timeout must be >= 1")
    repo = _require_git_repo_root(Path(args.repo), require_bare=False, label="target repository")
    rev = _git(repo, "rev-parse", "--verify", f"{args.ref}^{{commit}}", timeout=timeout)
    if rev.returncode != 0:
        raise RescueError(f"Could not resolve commit ref {args.ref!r} in {repo}: {rev.stderr.strip()}")
    commit = rev.stdout.strip()

    gitmodules = _parse_gitmodules_native(repo, commit, timeout=timeout)
    gitlinks = _parse_ls_tree_gitlinks(repo, commit, timeout=timeout)
    lfs_rules = _find_lfs_patterns(repo, commit, timeout=timeout)

    sibling_repos: list[Path] = []
    for raw_sib in args.sibling_repo or []:
        sib_root = _require_git_repo_root(Path(raw_sib), require_bare=False, label="sibling repository")
        sibling_repos.append(sib_root)

    submodules: list[dict[str, Any]] = []
    unresolved_count = 0
    all_paths = sorted(set(gitmodules.keys()) | set(gitlinks.keys()))
    for path in all_paths:
        gm_info = gitmodules.get(path, {})
        pinned_sha = gitlinks.get(path)
        resolvable_in: list[str] = []
        if pinned_sha:
            for sib in sibling_repos:
                check = _git(sib, "cat-file", "-t", pinned_sha, timeout=timeout)
                if check.returncode == 0 and check.stdout.strip() == "commit":
                    resolvable_in.append(str(sib))

        if pinned_sha and not gm_info:
            status = "unmapped_gitlink"
            if not resolvable_in:
                unresolved_count += 1
        elif gm_info and not pinned_sha:
            status = "orphaned_gitmodules_entry"
        elif sibling_repos and pinned_sha and not resolvable_in:
            status = "missing_in_siblings"
            unresolved_count += 1
        elif not sibling_repos and pinned_sha:
            status = "unchecked_external_dependency"
            unresolved_count += 1
        else:
            status = "ok"

        submodules.append(
            {
                "path": path,
                "name": gm_info.get("name"),
                "url": gm_info.get("url") or None,
                "branch": gm_info.get("branch") or None,
                "pinned_commit": pinned_sha,
                "resolvable_in_siblings": resolvable_in,
                "status": status,
            }
        )

    report = {
        "repo": str(repo),
        "ref": args.ref,
        "commit": commit,
        "submodule_count": len(submodules),
        "unresolved_submodule_count": unresolved_count,
        "submodules": submodules,
        "lfs_rule_count": len(lfs_rules),
        "lfs_rules": lfs_rules,
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if args.require_resolved and unresolved_count > 0:
        return 1
    return 0


def _collect_refs(repo: Path, *, timeout: int) -> tuple[dict[str, str], dict[str, str]]:
    proc = _git(repo, "show-ref", timeout=timeout)
    if proc.returncode != 0:
        return {}, {}
    branches: dict[str, str] = {}
    tags: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2:
            continue
        sha, ref = parts
        if ref.startswith("refs/heads/"):
            branches[ref[len("refs/heads/"):]] = sha
        elif ref.startswith("refs/tags/"):
            tags[ref[len("refs/tags/"):]] = sha
    return branches, tags


def _collect_bundle_refs(bundle: Path, *, timeout: int) -> tuple[bool, dict[str, str], dict[str, str], str]:
    proc = _run(["git", "bundle", "list-heads", str(bundle)], timeout=timeout)
    if proc.returncode != 0:
        return False, {}, {}, (proc.stderr or proc.stdout).strip()
    branches: dict[str, str] = {}
    tags: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2:
            continue
        sha, ref = parts
        if ref.startswith("refs/heads/"):
            branches[ref[len("refs/heads/"):]] = sha
        elif ref.startswith("refs/tags/"):
            tags[ref[len("refs/tags/"):]] = sha
    return True, branches, tags, ""


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rendered = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(rendered)
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def cmd_verify_archive(args: argparse.Namespace) -> int:
    timeout = _parse_non_negative_int(args.timeout, "timeout")
    if timeout < 1:
        raise RescueError("--timeout must be >= 1")
    mirror = _require_git_repo_root(Path(args.mirror), require_bare=True, label="bare mirror")
    bundle = Path(args.bundle).resolve()
    if not bundle.is_file():
        raise RescueError(f"Bundle file does not exist: {bundle}")
    if args.expected_sha and not HEX40_RE.fullmatch(args.expected_sha):
        raise RescueError(f"Invalid 40-hex --expected-sha: {args.expected_sha!r}")

    repo_key = args.repo_key or mirror.name.removesuffix(".git")
    if not repo_key:
        raise RescueError("Could not derive --repo-key from mirror path")

    failures: list[str] = []

    fsck = _git(mirror, "fsck", "--full", timeout=timeout)
    fsck_ok = fsck.returncode == 0
    if not fsck_ok:
        failures.append(f"git fsck --full failed: {(fsck.stderr or fsck.stdout).strip()}")

    # Verify the bundle inside a FRESH EMPTY bare repository so non-standalone
    # (incremental) bundles fail closed instead of inheriting mirror objects.
    with tempfile.TemporaryDirectory(prefix="rescue-bundle-verify-") as empty_tmp:
        empty_bare = Path(empty_tmp) / "empty.git"
        init_proc = _run(["git", "init", "--quiet", "--bare", str(empty_bare)], timeout=timeout)
        if init_proc.returncode != 0:
            raise RescueError(f"Failed to initialize empty bare repo: {init_proc.stderr.strip()}")
        bverify = _git(empty_bare, "bundle", "verify", str(bundle), timeout=timeout)
        bundle_verify_ok = bverify.returncode == 0
        if not bundle_verify_ok:
            failures.append(
                f"standalone git bundle verify failed: {(bverify.stderr or bverify.stdout).strip()}"
            )

    bundle_sha256, bundle_bytes = _sha256_file(bundle)
    mirror_branches, mirror_tags = _collect_refs(mirror, timeout=timeout)
    list_ok, bundle_branches, bundle_tags, list_err = _collect_bundle_refs(bundle, timeout=timeout)

    parity_ok = False
    if not list_ok:
        failures.append(f"git bundle list-heads failed: {list_err}")
    else:
        missing_branches = sorted(set(mirror_branches) - set(bundle_branches))
        mismatched_branches = sorted(
            b for b in (set(mirror_branches) & set(bundle_branches)) if mirror_branches[b] != bundle_branches[b]
        )
        missing_tags = sorted(set(mirror_tags) - set(bundle_tags))
        mismatched_tags = sorted(
            t for t in (set(mirror_tags) & set(bundle_tags)) if mirror_tags[t] != bundle_tags[t]
        )
        if missing_branches:
            failures.append(f"bundle missing mirror branch(es): {', '.join(missing_branches)}")
        if mismatched_branches:
            failures.append(f"bundle branch SHA mismatch with mirror: {', '.join(mismatched_branches)}")
        if missing_tags:
            failures.append(f"bundle missing mirror tag(s): {', '.join(missing_tags)}")
        if mismatched_tags:
            failures.append(f"bundle tag SHA mismatch with mirror: {', '.join(mismatched_tags)}")
        parity_ok = not (missing_branches or mismatched_branches or missing_tags or mismatched_tags)

    clone_summary: dict[str, Any] = {
        "clone_ok": False,
        "branch": args.expected_branch,
        "head_sha": None,
        "commit_count": None,
        "tracked_files": None,
        "tag_count": None,
    }
    if bundle_verify_ok:
        with tempfile.TemporaryDirectory(prefix="rescue-verify-") as tmpdir:
            check_dir = Path(tmpdir) / "repo"
            cl = _run(
                ["git", "clone", "--quiet", "--branch", args.expected_branch, str(bundle), str(check_dir)],
                timeout=timeout,
            )
            if cl.returncode != 0:
                failures.append(
                    f"fresh clone of branch {args.expected_branch!r} failed: {(cl.stderr or cl.stdout).strip()}"
                )
            else:
                head = _git(check_dir, "rev-parse", "HEAD", timeout=timeout).stdout.strip()
                count = int(_git(check_dir, "rev-list", "--count", "HEAD", timeout=timeout).stdout.strip())
                files_proc = _git_bytes(check_dir, "ls-files", "-z", timeout=timeout)
                tracked = len([p for p in files_proc.stdout.split(b"\0") if p])
                tag_lines = [t for t in _git(check_dir, "tag", "-l", timeout=timeout).stdout.splitlines() if t.strip()]
                clone_summary = {
                    "clone_ok": True,
                    "branch": args.expected_branch,
                    "head_sha": head,
                    "commit_count": count,
                    "tracked_files": tracked,
                    "tag_count": len(tag_lines),
                }
                if args.expected_sha and head != args.expected_sha:
                    failures.append(f"cloned HEAD {head} != expected SHA {args.expected_sha}")
                if list_ok and len(tag_lines) != len(bundle_tags):
                    failures.append(
                        f"fresh clone tag count ({len(tag_lines)}) != bundle tag count ({len(bundle_tags)})"
                    )

    manifest_check: dict[str, Any] | None = None
    if args.manifest:
        mpath = Path(args.manifest).resolve()
        if not mpath.is_file():
            raise RescueError(f"Manifest file does not exist: {mpath}")
        try:
            mdata = json.loads(mpath.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RescueError(f"Invalid manifest JSON {mpath}: {exc}") from exc
        if not isinstance(mdata, dict):
            raise RescueError(f"Manifest root must be a JSON object: {mpath}")

        repos_block = mdata.get("repositories")
        entry: dict[str, Any] | None = None
        if isinstance(repos_block, dict):
            if repo_key in repos_block and isinstance(repos_block[repo_key], dict):
                entry = repos_block[repo_key]
            else:
                for candidate_entry in repos_block.values():
                    if not isinstance(candidate_entry, dict):
                        continue
                    art = candidate_entry.get("artifacts")
                    if isinstance(art, dict) and Path(str(art.get("bundle") or "")).name == bundle.name:
                        entry = candidate_entry
                        break
        if entry is None:
            failures.append(f"manifest.json has no matching repository entry for {repo_key!r} / {bundle.name!r}")
            manifest_check = {"path": str(mpath), "entry_found": False, "bundle_sha256_matched": False}
        else:
            artifacts = entry.get("artifacts") if isinstance(entry.get("artifacts"), dict) else {}
            recorded_sha = artifacts.get("bundle_sha256")
            hash_matched = recorded_sha == bundle_sha256
            if not hash_matched:
                failures.append(
                    f"manifest bundle_sha256 mismatch: expected {bundle_sha256}, recorded {recorded_sha!r}"
                )
            recorded_head = entry.get("upstream_main_head")
            head_matched = True
            if isinstance(recorded_head, str) and clone_summary["head_sha"]:
                head_matched = recorded_head == clone_summary["head_sha"]
                if not head_matched:
                    failures.append(
                        f"manifest upstream_main_head mismatch: cloned {clone_summary['head_sha']}, recorded {recorded_head}"
                    )
            manifest_check = {
                "path": str(mpath),
                "entry_found": True,
                "bundle_sha256_matched": hash_matched,
                "head_sha_matched": head_matched,
            }

    manifest_written = False
    if args.write_manifest and not failures:
        out_path = Path(args.write_manifest).resolve()
        now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        if out_path.is_file():
            try:
                existing = json.loads(out_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise RescueError(f"Cannot merge into malformed existing manifest {out_path}: {exc}") from exc
            if not isinstance(existing, dict):
                raise RescueError(f"Existing manifest root must be a JSON object: {out_path}")
        else:
            existing = {"schema_version": 1, "rescued_at": now_iso, "repositories": {}}

        existing.setdefault("schema_version", 1)
        existing.setdefault("rescued_at", now_iso)
        repos_map = existing.setdefault("repositories", {})
        if not isinstance(repos_map, dict):
            raise RescueError(f"Existing manifest 'repositories' field must be an object: {out_path}")

        prior_entry = repos_map.get(repo_key)
        entry_out: dict[str, Any] = dict(prior_entry) if isinstance(prior_entry, dict) else {}
        prior_artifacts = entry_out.get("artifacts") if isinstance(entry_out.get("artifacts"), dict) else {}
        entry_out.update(
            {
                "verified_branch": args.expected_branch,
                "upstream_main_head": clone_summary["head_sha"],
                "upstream_main_commits": clone_summary["commit_count"],
                "tracked_files_at_main": clone_summary["tracked_files"],
                "branches_preserved": bundle_branches,
                "tags_preserved": sorted(bundle_tags.keys()),
                "verification": {
                    "verified_at": now_iso,
                    "fsck_ok": fsck_ok,
                    "bundle_verify_ok": bundle_verify_ok,
                    "bundle_mirror_parity_ok": parity_ok,
                    "fresh_clone_ok": clone_summary["clone_ok"],
                },
                "artifacts": {
                    **prior_artifacts,
                    "bare_mirror": mirror.name,
                    "bundle": bundle.name,
                    "bundle_sha256": bundle_sha256,
                    "bundle_bytes": bundle_bytes,
                },
            }
        )
        repos_map[repo_key] = entry_out
        _atomic_write_json(out_path, existing)
        manifest_written = True

    result = {
        "status": "passed" if not failures else "failed",
        "repo_key": repo_key,
        "mirror": str(mirror),
        "bundle": str(bundle),
        "bundle_sha256": bundle_sha256,
        "bundle_bytes": bundle_bytes,
        "fsck_ok": fsck_ok,
        "bundle_verify_ok": bundle_verify_ok,
        "bundle_mirror_parity_ok": parity_ok,
        "branch_count": len(bundle_branches),
        "tag_count": len(bundle_tags),
        "fresh_clone": clone_summary,
        "manifest_check": manifest_check,
        "manifest_written": manifest_written,
        "failures": failures,
    }
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if not failures else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Deterministic verification helpers for GitHub repository fork rescue.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_rank = sub.add_parser("rank-forks", help="Rank candidate forks by consensus, recency, and completeness.")
    p_rank.add_argument("--upstream", required=True, help="Upstream repository slug OWNER/REPO.")
    p_rank.add_argument("--limit", type=int, default=20, help="Max forks to fetch from GitHub API (1-100).")
    p_rank.add_argument(
        "--max-branch-probes",
        type=int,
        default=12,
        help="Max non-empty forks to probe for branches and tags (1-100).",
    )
    p_rank.add_argument(
        "--sort",
        choices=("mixed", "newest", "stargazers"),
        default="mixed",
        help="Fork sampling order: mixed samples both newest and stargazers (default: mixed).",
    )
    p_rank.add_argument("--host", default="github.com", help="GitHub host name for gh api calls.")
    p_rank.add_argument(
        "--forks-json",
        help="Optional JSON file with fork metadata for offline ranking or replay.",
    )
    p_rank.add_argument(
        "--no-upstream-probe",
        action="store_true",
        help="Skip probing upstream object network and compare API for candidate HEAD SHAs.",
    )
    p_rank.set_defaults(func=cmd_rank_forks)

    p_sub = sub.add_parser("audit-submodules", help="Audit .gitmodules gitlinks and Git LFS rules.")
    p_sub.add_argument("--repo", required=True, help="Path to local bare mirror or working repository root.")
    p_sub.add_argument("--ref", default="HEAD", help="Git ref or commit SHA to inspect (default: HEAD).")
    p_sub.add_argument(
        "--sibling-repo",
        action="append",
        default=[],
        help="Path to a rescued sibling Git repo root to verify pinned submodule SHAs (repeatable).",
    )
    p_sub.add_argument(
        "--require-resolved",
        action="store_true",
        help="Exit 1 if any pinned submodule commit (including unmapped gitlinks) is unresolved.",
    )
    p_sub.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_GIT_TIMEOUT,
        help="Timeout in seconds for git operations (default: 300).",
    )
    p_sub.set_defaults(func=cmd_audit_submodules)

    p_ver = sub.add_parser("verify-archive", help="Verify bare mirror, standalone bundle parity, and fresh clone.")
    p_ver.add_argument("--mirror", required=True, help="Path to bare mirror directory (git clone --mirror).")
    p_ver.add_argument("--bundle", required=True, help="Path to .bundle archive file.")
    p_ver.add_argument("--expected-branch", default="main", help="Branch to verify in fresh clone.")
    p_ver.add_argument("--expected-sha", help="Expected 40-hex commit SHA on --expected-branch.")
    p_ver.add_argument(
        "--repo-key",
        help="Key under repositories in schema_version 1 manifest.json (defaults to mirror name without .git).",
    )
    p_ver.add_argument("--manifest", help="Existing schema_version 1 manifest.json to verify against.")
    p_ver.add_argument(
        "--write-manifest",
        help="Atomically create or merge verified metadata into schema_version 1 manifest.json (only on pass).",
    )
    p_ver.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_GIT_TIMEOUT,
        help="Timeout in seconds for git operations (default: 300).",
    )
    p_ver.set_defaults(func=cmd_verify_archive)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except RescueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
