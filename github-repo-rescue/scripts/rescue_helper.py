#!/usr/bin/env python3
"""Helper utilities for rescuing wiped or at-risk GitHub repositories from forks.

Stdlib-only CLI with three subcommands:
  rank-forks       Evaluate candidate forks by upstream SHA recognition,
                   multi-fork consensus, third-party divergence, and ref counts.
  audit-submodules Inspect .gitmodules, 160000 gitlinks, and LFS attributes on a
                   specific immutable Git ref, optionally verifying pinned SHAs
                   against rescued sibling repositories.
  verify-archive   Run git fsck --full, git bundle verify, SHA-256 hashing,
                   isolated fresh-clone verification, and optional manifest check
                   or generation.
"""

from __future__ import annotations

import argparse
import configparser
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
GIT_TIMEOUT_SECONDS = 120
GH_TIMEOUT_SECONDS = 30


class RescueError(RuntimeError):
    """Fail-closed operational or input validation error (exit 2)."""


def _run(
    argv: list[str],
    *,
    cwd: Path | None = None,
    timeout: int = GIT_TIMEOUT_SECONDS,
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            argv,
            cwd=str(cwd) if cwd is not None else None,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise RescueError(f"Required executable not found: {argv[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise RescueError(f"Command timed out after {timeout}s: {' '.join(argv[:4])}") from exc


def _git(repo: Path, *args: str, timeout: int = GIT_TIMEOUT_SECONDS) -> subprocess.CompletedProcess[str]:
    return _run(["git", "-C", str(repo), *args], timeout=timeout)


def _git_bytes(repo: Path, *args: str, timeout: int = GIT_TIMEOUT_SECONDS) -> subprocess.CompletedProcess[bytes]:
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


def _validate_slug(slug: str) -> str:
    if not SLUG_RE.fullmatch(slug):
        raise RescueError(f"Invalid GitHub repository slug (expected OWNER/REPO): {slug!r}")
    return slug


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


def _probe_upstream_commit(upstream: str, sha: str, *, host: str = "github.com") -> bool | None:
    if not HEX40_RE.fullmatch(sha):
        return None
    rc, data, err = _gh_json(f"repos/{upstream}/commits/{sha}", host=host)
    if rc == 0 and isinstance(data, dict) and data.get("sha") == sha:
        return True
    if "404" in err or "Not Found" in err or "No commit found" in err:
        return False
    return None


def _fetch_live_forks(upstream: str, limit: int, max_branch_probes: int, host: str) -> list[dict[str, Any]]:
    rc, forks_raw, err = _gh_json(
        f"repos/{upstream}/forks?sort=stargazers&per_page={limit}",
        host=host,
    )
    if rc != 0 or not isinstance(forks_raw, list):
        raise RescueError(f"Failed to list forks for {upstream}: {err or 'unexpected response'}")

    candidates: list[dict[str, Any]] = []
    probed = 0
    for item in forks_raw:
        if not isinstance(item, dict):
            continue
        full_name = item.get("full_name")
        default_branch = item.get("default_branch") or "main"
        if not isinstance(full_name, str) or not SLUG_RE.fullmatch(full_name):
            continue
        if item.get("size", 1) == 0:
            continue
        if probed >= max_branch_probes:
            break
        probed += 1

        rc_b, branches_raw, _ = _gh_json(f"repos/{full_name}/branches?per_page=100", host=host)
        if rc_b != 0 or not isinstance(branches_raw, list):
            continue
        head_sha = ""
        branch_names: list[str] = []
        for br in branches_raw:
            if not isinstance(br, dict):
                continue
            bname = br.get("name")
            if isinstance(bname, str):
                branch_names.append(bname)
            if bname == default_branch:
                commit = br.get("commit")
                if isinstance(commit, dict) and isinstance(commit.get("sha"), str):
                    head_sha = commit["sha"]
        if not HEX40_RE.fullmatch(head_sha):
            continue

        rc_t, tags_raw, _ = _gh_json(f"repos/{full_name}/tags?per_page=100", host=host)
        tag_count = len(tags_raw) if rc_t == 0 and isinstance(tags_raw, list) else 0

        candidates.append(
            {
                "full_name": full_name,
                "default_branch": default_branch,
                "head_sha": head_sha,
                "branch_count": len(branch_names),
                "branches": branch_names,
                "tag_count": tag_count,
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
    recognized_map: dict[str, bool | None],
) -> dict[str, Any]:
    """Rank candidate forks purely by provenance, consensus, cleanliness, and ref coverage."""
    normalized: list[dict[str, Any]] = []
    for raw in candidates:
        if not isinstance(raw, dict):
            raise RescueError("Fork entry must be a JSON object")
        full_name = raw.get("full_name")
        head_sha = raw.get("head_sha")
        if not isinstance(full_name, str) or not SLUG_RE.fullmatch(full_name):
            raise RescueError(f"Invalid fork full_name: {full_name!r}")
        if not isinstance(head_sha, str) or not HEX40_RE.fullmatch(head_sha):
            raise RescueError(f"Invalid 40-hex head_sha for {full_name}: {head_sha!r}")
        branch_count = int(raw.get("branch_count") or 0)
        tag_count = int(raw.get("tag_count") or 0)
        ahead_raw = raw.get("third_party_commits_ahead")
        ahead = int(ahead_raw) if ahead_raw is not None else None
        normalized.append(
            {
                "full_name": full_name,
                "default_branch": str(raw.get("default_branch") or "main"),
                "head_sha": head_sha,
                "branch_count": branch_count,
                "tag_count": tag_count,
                "stargazers_count": int(raw.get("stargazers_count") or 0),
                "pushed_at": raw.get("pushed_at"),
                "third_party_commits_ahead": ahead,
            }
        )

    sha_counts = Counter(c["head_sha"] for c in normalized)
    max_branches = max((c["branch_count"] for c in normalized), default=0)
    max_tags = max((c["tag_count"] for c in normalized), default=0)

    ranked: list[dict[str, Any]] = []
    for entry in normalized:
        sha = entry["head_sha"]
        upstream_ok = recognized_map.get(sha)
        consensus = sha_counts[sha]
        ahead = entry["third_party_commits_ahead"]
        warnings: list[str] = []
        if upstream_ok is False:
            warnings.append("head_sha_not_recognized_by_upstream_api")
        if ahead is not None and ahead > 0:
            warnings.append(f"third_party_commits_ahead:{ahead}")
        if consensus == 1 and len(normalized) > 1 and upstream_ok is not True:
            warnings.append("unique_uncorroborated_head_sha")
        if entry["branch_count"] < max_branches:
            warnings.append(f"fewer_branches_than_peer_max:{entry['branch_count']}/{max_branches}")
        if entry["tag_count"] < max_tags:
            warnings.append(f"fewer_tags_than_peer_max:{entry['tag_count']}/{max_tags}")

        # Higher sort tuple wins. Deliberately ignores stargazers_count and pushed_at.
        clean_flag = 1 if (ahead is None or ahead == 0) else 0
        upstream_tier = 2 if upstream_ok is True else (1 if upstream_ok is None else 0)
        sort_key = (
            upstream_tier,
            clean_flag,
            consensus,
            entry["branch_count"],
            entry["tag_count"],
            -(ahead or 0),
        )
        ranked.append(
            {
                **entry,
                "upstream_recognized": upstream_ok,
                "consensus_count": consensus,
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
        "candidates_evaluated": len(ranked),
        "recommended_fork": recommended,
        "consensus_summary": dict(sha_counts.most_common()),
        "max_observed_branches": max_branches,
        "max_observed_tags": max_tags,
        "ranked_forks": ranked,
    }


def cmd_rank_forks(args: argparse.Namespace) -> int:
    upstream = _validate_slug(args.upstream)
    recognized_map: dict[str, bool | None] = {}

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
            pre_recognized = payload.get("upstream_commits_recognized") or {}
            if isinstance(pre_recognized, dict):
                for sha, val in pre_recognized.items():
                    if isinstance(sha, str) and (val is None or isinstance(val, bool)):
                        recognized_map[sha] = val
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
        candidates = _fetch_live_forks(upstream, args.limit, args.max_branch_probes, args.host)

    if not args.no_upstream_probe:
        unique_shas = {
            c["head_sha"]
            for c in candidates
            if isinstance(c, dict) and isinstance(c.get("head_sha"), str) and HEX40_RE.fullmatch(c["head_sha"])
        }
        for sha in sorted(unique_shas):
            if sha not in recognized_map:
                recognized_map[sha] = _probe_upstream_commit(upstream, sha, host=args.host)

    result = rank_fork_candidates(upstream, candidates, recognized_map=recognized_map)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["candidates_evaluated"] > 0 else 1


def _parse_gitmodules_text(text: str) -> dict[str, dict[str, str]]:
    parser = configparser.RawConfigParser()
    try:
        parser.read_string(text)
    except configparser.Error as exc:
        raise RescueError(f"Malformed .gitmodules content: {exc}") from exc
    by_path: dict[str, dict[str, str]] = {}
    for section in parser.sections():
        match = re.fullmatch(r'submodule\s+"(.+)"', section.strip())
        if not match:
            continue
        sub_path = parser.get(section, "path", fallback="").strip()
        sub_url = parser.get(section, "url", fallback="").strip()
        sub_branch = parser.get(section, "branch", fallback="").strip()
        if sub_path:
            by_path[sub_path] = {
                "name": match.group(1),
                "path": sub_path,
                "url": sub_url,
                "branch": sub_branch,
            }
    return by_path


def _parse_ls_tree_gitlinks(repo: Path, commit: str) -> dict[str, str]:
    proc = _git_bytes(repo, "ls-tree", "-r", "-z", commit)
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
            gitlinks[path_bytes.decode("utf-8", errors="surrogateescape")] = parts[2]
    return gitlinks


def _find_lfs_patterns(repo: Path, commit: str) -> list[dict[str, str]]:
    proc = _git_bytes(repo, "ls-tree", "-r", "-z", "--name-only", commit)
    if proc.returncode != 0:
        raise RescueError("git ls-tree --name-only failed")
    findings: list[dict[str, str]] = []
    for raw_path in proc.stdout.split(b"\0"):
        if not raw_path:
            continue
        rel = raw_path.decode("utf-8", errors="surrogateescape")
        if rel == ".gitattributes" or rel.endswith("/.gitattributes"):
            show = _git(repo, "show", f"{commit}:{rel}")
            if show.returncode != 0:
                continue
            for line in show.stdout.splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if "filter=lfs" in stripped:
                    findings.append({"file": rel, "rule": stripped})
    return findings


def cmd_audit_submodules(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    if not repo.exists():
        raise RescueError(f"Repository path does not exist: {repo}")
    rev = _git(repo, "rev-parse", "--verify", f"{args.ref}^{{commit}}")
    if rev.returncode != 0:
        raise RescueError(f"Could not resolve commit ref {args.ref!r} in {repo}: {rev.stderr.strip()}")
    commit = rev.stdout.strip()

    show_gm = _git(repo, "show", f"{commit}:.gitmodules")
    gitmodules = _parse_gitmodules_text(show_gm.stdout) if show_gm.returncode == 0 else {}
    gitlinks = _parse_ls_tree_gitlinks(repo, commit)
    lfs_rules = _find_lfs_patterns(repo, commit)

    sibling_repos: list[Path] = []
    for raw_sib in args.sibling_repo or []:
        sib_path = Path(raw_sib).resolve()
        if not sib_path.exists():
            raise RescueError(f"Sibling repository path does not exist: {sib_path}")
        sibling_repos.append(sib_path)

    submodules: list[dict[str, Any]] = []
    unresolved_count = 0
    all_paths = sorted(set(gitmodules.keys()) | set(gitlinks.keys()))
    for path in all_paths:
        gm_info = gitmodules.get(path, {})
        pinned_sha = gitlinks.get(path)
        resolvable_in: list[str] = []
        if pinned_sha:
            for sib in sibling_repos:
                check = _git(sib, "cat-file", "-t", pinned_sha)
                if check.returncode == 0 and check.stdout.strip() == "commit":
                    resolvable_in.append(str(sib))
        status = "ok"
        if pinned_sha and not gm_info:
            status = "unmapped_gitlink"
        elif gm_info and not pinned_sha:
            status = "orphaned_gitmodules_entry"
        elif sibling_repos and pinned_sha and not resolvable_in:
            status = "missing_in_siblings"
            unresolved_count += 1
        elif not sibling_repos and pinned_sha:
            status = "unchecked_external_dependency"
            unresolved_count += 1

        submodules.append(
            {
                "path": path,
                "name": gm_info.get("name"),
                "url": gm_info.get("url"),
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
        "submodules": submodules,
        "lfs_rule_count": len(lfs_rules),
        "lfs_rules": lfs_rules,
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if args.require_resolved and unresolved_count > 0:
        return 1
    return 0


def _collect_refs(repo: Path) -> tuple[dict[str, str], dict[str, str]]:
    proc = _git(repo, "show-ref")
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


def cmd_verify_archive(args: argparse.Namespace) -> int:
    mirror = Path(args.mirror).resolve()
    bundle = Path(args.bundle).resolve()
    if not mirror.exists():
        raise RescueError(f"Mirror directory does not exist: {mirror}")
    if not bundle.is_file():
        raise RescueError(f"Bundle file does not exist: {bundle}")
    if args.expected_sha and not HEX40_RE.fullmatch(args.expected_sha):
        raise RescueError(f"Invalid 40-hex --expected-sha: {args.expected_sha!r}")

    failures: list[str] = []

    fsck = _git(mirror, "fsck", "--full")
    fsck_ok = fsck.returncode == 0
    if not fsck_ok:
        failures.append(f"git fsck --full failed: {(fsck.stderr or fsck.stdout).strip()}")

    bverify = _git(mirror, "bundle", "verify", str(bundle))
    bundle_verify_ok = bverify.returncode == 0
    if not bundle_verify_ok:
        failures.append(f"git bundle verify failed: {(bverify.stderr or bverify.stdout).strip()}")

    bundle_sha256, bundle_bytes = _sha256_file(bundle)
    branches, tags = _collect_refs(mirror)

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
            cl = _run(["git", "clone", "--quiet", "--branch", args.expected_branch, str(bundle), str(check_dir)])
            if cl.returncode != 0:
                failures.append(
                    f"fresh clone of branch {args.expected_branch!r} failed: {(cl.stderr or cl.stdout).strip()}"
                )
            else:
                head = _git(check_dir, "rev-parse", "HEAD").stdout.strip()
                count = int(_git(check_dir, "rev-list", "--count", "HEAD").stdout.strip())
                files_proc = _git_bytes(check_dir, "ls-files", "-z")
                tracked = len([p for p in files_proc.stdout.split(b"\0") if p])
                tag_lines = [t for t in _git(check_dir, "tag", "-l").stdout.splitlines() if t.strip()]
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

    manifest_check: dict[str, Any] | None = None
    if args.manifest:
        mpath = Path(args.manifest).resolve()
        if not mpath.is_file():
            raise RescueError(f"Manifest file does not exist: {mpath}")
        try:
            mdata = json.loads(mpath.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RescueError(f"Invalid manifest JSON {mpath}: {exc}") from exc
        recorded_hashes: list[str] = []
        repos_block = mdata.get("repositories") if isinstance(mdata, dict) else None
        if isinstance(repos_block, dict):
            for entry in repos_block.values():
                if isinstance(entry, dict):
                    artifacts = entry.get("artifacts")
                    if isinstance(artifacts, dict) and isinstance(artifacts.get("bundle_sha256"), str):
                        recorded_hashes.append(artifacts["bundle_sha256"])
        elif isinstance(mdata, dict) and isinstance(mdata.get("bundle_sha256"), str):
            recorded_hashes.append(mdata["bundle_sha256"])
        hash_matched = bundle_sha256 in recorded_hashes
        if not hash_matched:
            failures.append("manifest.json does not record matching bundle_sha256")
        manifest_check = {"path": str(mpath), "bundle_sha256_matched": hash_matched}

    if args.write_manifest:
        out_path = Path(args.write_manifest).resolve()
        manifest_obj = {
            "schema_version": 1,
            "verified_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "bundle_name": bundle.name,
            "bundle_sha256": bundle_sha256,
            "bundle_bytes": bundle_bytes,
            "expected_branch": args.expected_branch,
            "head_sha": clone_summary["head_sha"],
            "commit_count": clone_summary["commit_count"],
            "tracked_files": clone_summary["tracked_files"],
            "branches_preserved": branches,
            "tags_preserved": sorted(tags.keys()),
            "fsck_ok": fsck_ok,
            "bundle_verify_ok": bundle_verify_ok,
            "fresh_clone_ok": clone_summary["clone_ok"],
        }
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(manifest_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    result = {
        "status": "passed" if not failures else "failed",
        "mirror": str(mirror),
        "bundle": str(bundle),
        "bundle_sha256": bundle_sha256,
        "bundle_bytes": bundle_bytes,
        "fsck_ok": fsck_ok,
        "bundle_verify_ok": bundle_verify_ok,
        "branch_count": len(branches),
        "tag_count": len(tags),
        "fresh_clone": clone_summary,
        "manifest_check": manifest_check,
        "failures": failures,
    }
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if not failures else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Deterministic verification helpers for GitHub repository fork rescue.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_rank = sub.add_parser("rank-forks", help="Rank candidate forks by provenance and completeness.")
    p_rank.add_argument("--upstream", required=True, help="Upstream repository slug OWNER/REPO.")
    p_rank.add_argument("--limit", type=int, default=20, help="Max forks to fetch from GitHub API (1-100).")
    p_rank.add_argument(
        "--max-branch-probes",
        type=int,
        default=10,
        help="Max non-empty forks to probe for branches and tags (1-100).",
    )
    p_rank.add_argument("--host", default="github.com", help="GitHub host name for gh api calls.")
    p_rank.add_argument(
        "--forks-json",
        help="Optional JSON file with fork metadata for offline ranking or replay.",
    )
    p_rank.add_argument(
        "--no-upstream-probe",
        action="store_true",
        help="Skip probing upstream commit API for candidate HEAD SHAs.",
    )
    p_rank.set_defaults(func=cmd_rank_forks)

    p_sub = sub.add_parser("audit-submodules", help="Audit .gitmodules gitlinks and Git LFS rules.")
    p_sub.add_argument("--repo", required=True, help="Path to local bare mirror or working repository.")
    p_sub.add_argument("--ref", default="HEAD", help="Git ref or commit SHA to inspect (default: HEAD).")
    p_sub.add_argument(
        "--sibling-repo",
        action="append",
        default=[],
        help="Path to a rescued sibling Git repo to verify pinned submodule SHAs (repeatable).",
    )
    p_sub.add_argument(
        "--require-resolved",
        action="store_true",
        help="Exit 1 if any pinned submodule commit is unresolved in supplied sibling repositories.",
    )
    p_sub.set_defaults(func=cmd_audit_submodules)

    p_ver = sub.add_parser("verify-archive", help="Verify bare mirror, offline bundle, and fresh clone.")
    p_ver.add_argument("--mirror", required=True, help="Path to bare mirror directory.")
    p_ver.add_argument("--bundle", required=True, help="Path to .bundle archive file.")
    p_ver.add_argument("--expected-branch", default="main", help="Branch to verify in fresh clone.")
    p_ver.add_argument("--expected-sha", help="Expected 40-hex commit SHA on --expected-branch.")
    p_ver.add_argument("--manifest", help="Existing manifest.json to verify bundle SHA-256 against.")
    p_ver.add_argument("--write-manifest", help="Write verified archive metadata JSON to this path.")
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
