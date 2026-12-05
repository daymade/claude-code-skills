#!/usr/bin/env python3
"""Read-only Git baselines, worker diffs, and review reports."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import posixpath
import re
import subprocess
from typing import Any, Callable, Optional

from sol_store import (
    TERMINAL_STATUSES,
    _normalize_owned_path,
    _normalize_rel_for_match,
    _path_in_owned,
    _read_json,
    _run_dir,
    _safe_nonneg_float,
    _safe_nonneg_int,
    _sanitize_md_inline,
    _worker_dir,
    default_state_dir,
    validate_identifier,
)


GIT_EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


GIT_SHA1_RE = re.compile(r"[0-9a-f]{40}")


def _git_probe(workdir: Path) -> dict[str, Any]:
    """Read-only git baseline probe for a workdir."""
    try:
        res = subprocess.run(
            ["git", "-C", str(workdir), "rev-parse", "--is-inside-work-tree", "--show-toplevel", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode == 0:
            lines = [line.strip() for line in res.stdout.splitlines() if line.strip()]
            if len(lines) >= 3 and lines[0] == "true":
                return {
                    "is_git_repo": True,
                    "git_root": str(Path(lines[1]).resolve()),
                    "git_base_sha": lines[2],
                }
        res2 = subprocess.run(
            ["git", "-C", str(workdir), "rev-parse", "--is-inside-work-tree", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res2.returncode == 0:
            lines2 = [line.strip() for line in res2.stdout.splitlines() if line.strip()]
            if len(lines2) >= 2 and lines2[0] == "true":
                return {
                    "is_git_repo": True,
                    "git_root": str(Path(lines2[1]).resolve()),
                    "git_base_sha": None,
                }
    except Exception:
        pass
    return {"is_git_repo": False, "git_root": None, "git_base_sha": None}


_FINGERPRINT_HASH_MAX_BYTES = 262144


def _read_index_shas(git_root: Path) -> dict[str, str]:
    """Read staged index blob SHAs in one fast `git ls-files -s -z` call."""
    try:
        proc = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-C", str(git_root), "ls-files", "-s", "-z"],
            capture_output=True,
            timeout=10,
        )
        if proc.returncode != 0:
            return {}
        out: dict[str, str] = {}
        for tok in proc.stdout.split(b"\x00"):
            if not tok or b"\t" not in tok:
                continue
            meta, path_b = tok.split(b"\t", 1)
            parts = meta.decode("ascii", errors="ignore").split()
            if len(parts) >= 2:
                out[path_b.decode("utf-8", errors="replace")] = parts[1]
        return out
    except Exception:
        return {}


def _stat_fingerprint(
    git_root: Path,
    repo_rel: str,
    xy: str,
    index_shas: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    fp = git_root / repo_rel
    rec: dict[str, Any] = {"xy": xy}
    if index_shas is not None and repo_rel in index_shas:
        rec["index_sha"] = index_shas[repo_rel]
    try:
        st = os.lstat(fp)
        rec["ino"] = st.st_ino
        rec["mtime_ns"] = st.st_mtime_ns
        rec["size"] = st.st_size
        if fp.is_symlink():
            try:
                rec["symlink_target"] = os.readlink(fp)
            except OSError:
                pass
        elif fp.is_file():
            try:
                if st.st_size <= _FINGERPRINT_HASH_MAX_BYTES:
                    rec["sha256"] = hashlib.sha256(fp.read_bytes()).hexdigest()
                elif len(xy) == 2 and xy != "??" and xy[1] != " ":
                    # Git hashes large tracked worktree edits without loading them into Python.
                    blob = subprocess.run(
                        ["git", "-C", str(git_root), "hash-object", "--no-filters", "--", repo_rel],
                        capture_output=True, timeout=10,
                    )
                    if blob.returncode == 0:
                        rec["worktree_blob_sha"] = blob.stdout.decode("ascii").strip()
            except (OSError, subprocess.TimeoutExpired):
                pass
        return rec
    except OSError:
        rec["missing"] = True
        return rec


def _head_preserves_dirty_edit(
    git_root: Path, base_sha: Optional[str], head_sha: Optional[str], repo_rel: str, fingerprint: dict[str, Any],
) -> bool:
    """Verify that HEAD changed this path and retained its recorded dirty content."""
    xy = fingerprint["xy"]
    if not head_sha or head_sha == base_sha or not isinstance(xy, str) or len(xy) != 2:
        return False

    git = ["git", "-C", str(git_root), "--literal-pathspecs"]
    try:
        entry = subprocess.run(
            git + ["ls-tree", "--full-tree", "--long", "-z", head_sha, "--", repo_rel],
            capture_output=True, timeout=10,
        )
        meta, _, name = entry.stdout.partition(b"\t")
        fields = meta.split()
        if entry.returncode or name != os.fsencode(repo_rel) + b"\0" or len(fields) != 4 or fields[1] != b"blob":
            return False
        mode, _, oid, size = fields
        head_blob = oid.decode("ascii")
        if xy[0] != " " and head_blob != fingerprint.get("index_sha"):
            return False
        if xy[1] != " ":
            symlink_target = fingerprint.get("symlink_target")
            if (mode == b"120000") != isinstance(symlink_target, str):
                return False
            if "worktree_blob_sha" in fingerprint:
                if head_blob != fingerprint["worktree_blob_sha"]:
                    return False
            else:
                digest = fingerprint.get("sha256")
                if isinstance(symlink_target, str):
                    digest = hashlib.sha256(os.fsencode(symlink_target)).hexdigest()
                if not digest or int(size) > _FINGERPRINT_HASH_MAX_BYTES:
                    return False
                blob = subprocess.run(git + ["cat-file", "blob", head_blob], capture_output=True, timeout=10)
                if blob.returncode or hashlib.sha256(blob.stdout).hexdigest() != digest:
                    return False
        if base_sha:
            # The same bytes in the base tree are insufficient evidence of a commit of the edit.
            delta = subprocess.run(
                git + ["diff", "--quiet", "--no-ext-diff", "--no-textconv", base_sha, head_sha, "--", repo_rel],
                capture_output=True, timeout=10,
            )
            return delta.returncode == 1
        return True
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False


def _capture_dirty_snapshot(
    git_root: Path,
    max_entries: int = 5000,
    *,
    read_index_shas: Callable[[Path], dict[str, str]] = _read_index_shas,
    stat_fingerprint: Callable[..., dict[str, Any]] = _stat_fingerprint,
) -> dict[str, dict[str, Any]]:
    """Capture a tamper-evident snapshot of pre-existing dirty/untracked files at spawn time."""
    try:
        st_proc = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-C", str(git_root), "status", "--porcelain=v1", "-z", "--untracked-files=all"],
            capture_output=True,
            timeout=10,
        )
        if st_proc.returncode != 0:
            return {}
        tokens = st_proc.stdout.split(b"\x00")
        has_tracked_dirty = any(tok and len(tok) >= 4 and tok[:2] != b"??" for tok in tokens)
        index_shas = read_index_shas(git_root) if has_tracked_dirty else {}
        snap: dict[str, dict[str, Any]] = {}
        i = 0
        while i < len(tokens) and len(snap) < max_entries:
            tok = tokens[i]
            i += 1
            if not tok or len(tok) < 4:
                continue
            xy = tok[:2].decode("utf-8", errors="replace")
            path_a = tok[3:].decode("utf-8", errors="replace")
            if xy[0] in ("R", "C") or xy[1] in ("R", "C"):
                old_p = tokens[i].decode("utf-8", errors="replace") if i < len(tokens) else ""
                i += 1
                for p in (old_p, path_a):
                    if p and p not in snap:
                        snap[p] = stat_fingerprint(git_root, p, xy, index_shas)
            else:
                snap[path_a] = stat_fingerprint(git_root, path_a, xy, index_shas)
        return snap
    except Exception:
        return {}


def _parse_porcelain_z(raw: bytes) -> tuple[list[str], list[str], list[str], dict[str, str]]:
    """Parse `git status --porcelain=v1 -z --untracked-files=all` reliably.

    Handles UTF-8/non-ASCII names, spaces, and renames/copies (capturing BOTH old and new paths).
    Returns (changed_repo_paths, untracked_repo_paths, status_summary_lines, xy_by_repo_path).
    """
    changed: list[str] = []
    untracked: list[str] = []
    summary_lines: list[str] = []
    xy_map: dict[str, str] = {}
    tokens = raw.split(b"\x00")
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        i += 1
        if not tok:
            continue
        if len(tok) < 4:
            continue
        xy = tok[:2].decode("utf-8", errors="replace")
        path_a = tok[3:].decode("utf-8", errors="replace")
        if xy[0] in ("R", "C") or xy[1] in ("R", "C"):
            # Under -z, git emits `XY new_path\0old_path\0`
            old_path = tokens[i].decode("utf-8", errors="replace") if i < len(tokens) else ""
            i += 1
            summary_lines.append(f"{xy} {old_path} -> {path_a}")
            for p in (old_path, path_a):
                if p:
                    xy_map[p] = xy
                    if p not in changed:
                        changed.append(p)
        else:
            summary_lines.append(f"{xy} {path_a}")
            xy_map[path_a] = xy
            if xy == "??":
                untracked.append(path_a)
            if path_a not in changed:
                changed.append(path_a)
    return changed, untracked, summary_lines, xy_map


def _repo_rel_to_workdir_rel(repo_rel: str, subdir_prefix: str) -> tuple[str, bool]:
    """Convert a git_root-relative path to workdir-relative; return (path, inside_workdir)."""
    norm = _normalize_rel_for_match(repo_rel)
    if not subdir_prefix:
        return norm, True
    if norm == subdir_prefix:
        return "", True
    if norm.startswith(subdir_prefix + "/"):
        return norm[len(subdir_prefix) + 1 :], True
    return f"<outside-workdir>/{norm}", False


def _workdir_rel_to_repo_rel(wd_rel: str, subdir_prefix: str) -> str:
    """Convert a workdir-relative path (or `<outside-workdir>/<repo_rel>`) back to canonical git_root-relative path."""
    if wd_rel.startswith("<outside-workdir>/"):
        return _normalize_rel_for_match(wd_rel[len("<outside-workdir>/") :])
    norm = _normalize_rel_for_match(wd_rel)
    if not subdir_prefix:
        return norm
    return f"{subdir_prefix}/{norm}" if norm else subdir_prefix


def diff_worker(
    run_id: str,
    worker_name: str,
    max_chars: int = 16000,
    path_filter: Optional[str] = None,
    include_patch: bool = True,
    state_dir: Optional[Path] = None,
    _repo_cache: Optional[dict[str, dict[str, Any]]] = None,
    _reconciled_state: Optional[dict[str, Any]] = None,
    *,
    reconcile_worker: Callable[..., dict[str, Any]],
    format_worker_status: Callable[..., dict[str, Any]],
    git_probe: Callable[[Path], dict[str, Any]] = _git_probe,
    read_json: Callable[[Path], Optional[dict[str, Any]]] = _read_json,
    read_index_shas: Callable[[Path], dict[str, str]] = _read_index_shas,
    stat_fingerprint: Callable[..., dict[str, Any]] = _stat_fingerprint,
) -> dict[str, Any]:
    """Independently inspect git status, diff stat, diff patch, and out-of-scope edits."""
    sdir = state_dir or default_state_dir()
    rid = validate_identifier(run_id, "run_id")
    wname = validate_identifier(worker_name, "worker_name")
    state = _reconciled_state if _reconciled_state is not None else reconcile_worker(sdir, rid, wname)
    wd = Path(state["workdir"]).resolve()
    owned_paths = state.get("owned_paths") or []
    is_read_only = state.get("sandbox") == "read-only"
    max_chars = max(500, min(int(max_chars), 64000))

    wd_key = str(wd)
    cached_probe = _repo_cache.get(f"probe:{wd_key}") if _repo_cache is not None else None
    if cached_probe is not None:
        git_now = cached_probe
    else:
        git_now = git_probe(wd)
        if _repo_cache is not None:
            _repo_cache[f"probe:{wd_key}"] = git_now
    if not git_now["is_git_repo"]:
        return {
            "run_id": rid,
            "worker_name": wname,
            "backend": "codex-cli",
            "diff_available": False,
            "workdir": str(wd),
            "is_git_repo": False,
            "owned_paths": owned_paths,
            "note": "Workdir is not a git repository; inspect files directly.",
        }

    git_root = Path(git_now["git_root"]).resolve()
    try:
        rel_wd = wd.relative_to(git_root)
        subdir_prefix = "" if str(rel_wd) == "." else rel_wd.as_posix()
    except ValueError:
        subdir_prefix = ""

    base_sha = state.get("git_base_sha")
    head_sha = git_now.get("git_base_sha")
    base_sha_missing = False
    if base_sha:
        chk_key = f"cat:{git_root}:{base_sha}"
        if _repo_cache is not None and chk_key in _repo_cache:
            base_ok = bool(_repo_cache[chk_key]["ok"])
        else:
            chk_base = subprocess.run(
                ["git", "-C", str(git_root), "cat-file", "-e", f"{base_sha}^{{commit}}"],
                capture_output=True,
                timeout=10,
            )
            base_ok = chk_base.returncode == 0
            if _repo_cache is not None:
                _repo_cache[chk_key] = {"ok": base_ok}
        if not base_ok:
            base_sha_missing = True
            base_sha = None
    effective_base = base_sha or head_sha or GIT_EMPTY_TREE

    # Record post-completion HEAD drift when a terminal worker's checkout advanced later.
    # For completed read-only workers, pin committed diff to git_end_sha so later unrelated merges/deploys
    # on the same checkout never falsely trigger out_of_scope_detected; writable workers keep live HEAD
    # visibility (in case the orchestrator commits the worker's work) while flagging post_completion_head_drift.
    recorded_end_sha = state.get("git_end_sha") if state.get("status") in TERMINAL_STATUSES else None
    effective_head = head_sha
    post_completion_head_drift = False
    pin_committed_to_end_sha = False
    if recorded_end_sha:
        end_key = f"cat:{git_root}:{recorded_end_sha}"
        if _repo_cache is not None and end_key in _repo_cache:
            end_ok = bool(_repo_cache[end_key]["ok"])
        else:
            chk_end = subprocess.run(
                ["git", "-C", str(git_root), "cat-file", "-e", f"{recorded_end_sha}^{{commit}}"],
                capture_output=True,
                timeout=10,
            )
            end_ok = chk_end.returncode == 0
            if _repo_cache is not None:
                _repo_cache[end_key] = {"ok": end_ok}
        if end_ok and head_sha and head_sha != recorded_end_sha:
            post_completion_head_drift = True
            if is_read_only:
                effective_head = recorded_end_sha
                pin_committed_to_end_sha = True

    # 1. Working tree status using -z (lossless on UTF-8, spaces, renames); deduplicated across diff_run via _repo_cache
    st_key = f"status:{git_root}"
    if _repo_cache is not None and st_key in _repo_cache:
        st_cached = _repo_cache[st_key]
        changed_repo = list(st_cached["changed_repo"])
        untracked_repo = list(st_cached["untracked_repo"])
        porcelain_lines = list(st_cached["porcelain_lines"])
        xy_by_repo = dict(st_cached["xy_by_repo"])
    else:
        st_proc = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-C", str(git_root), "status", "--porcelain=v1", "-z", "--untracked-files=all"],
            capture_output=True,
            timeout=15,
        )
        if st_proc.returncode != 0:
            raise RuntimeError(f"git status failed (rc={st_proc.returncode}): {st_proc.stderr.decode('utf-8', errors='replace').strip()}")
        changed_repo, untracked_repo, porcelain_lines, xy_by_repo = _parse_porcelain_z(st_proc.stdout)
        if _repo_cache is not None:
            _repo_cache[st_key] = {
                "changed_repo": list(changed_repo),
                "untracked_repo": list(untracked_repo),
                "porcelain_lines": list(porcelain_lines),
                "xy_by_repo": dict(xy_by_repo),
            }

    # 2. Include committed changes since baseline up to effective_head (cached in _repo_cache for diff_run)
    committed_repo: set[str] = set()
    if effective_head and effective_head != effective_base:
        cm_key = f"committed:{git_root}:{effective_base}:{effective_head}"
        if _repo_cache is not None and cm_key in _repo_cache:
            committed_list = list(_repo_cache[cm_key]["paths"])
        else:
            nm_proc = subprocess.run(
                ["git", "-c", "core.fsmonitor=false", "-C", str(git_root), "diff", "--no-ext-diff", "--no-textconv", "--name-only", "--no-renames", "-z", effective_base, effective_head],
                capture_output=True,
                timeout=15,
            )
            if nm_proc.returncode != 0:
                raise RuntimeError(f"git diff --name-only failed (rc={nm_proc.returncode}): {nm_proc.stderr.decode('utf-8', errors='replace').strip()}")
            committed_list = [tok.decode("utf-8", errors="replace") for tok in nm_proc.stdout.split(b"\x00") if tok]
            if _repo_cache is not None:
                _repo_cache[cm_key] = {"paths": list(committed_list)}
        for p in committed_list:
            committed_repo.add(p)
            if p not in changed_repo:
                changed_repo.append(p)

    # 3. Clean status can mean a dirty path was committed or its spawn-time edits were lost.
    baseline_dirty = state.get("baseline_dirty_snapshot") if isinstance(state.get("baseline_dirty_snapshot"), dict) else {}
    deleted_untracked_repo: set[str] = set()
    vanished_tracked_repo: set[str] = set()
    preserved_tracked_repo: set[str] = set()
    for base_rp, base_fp in baseline_dirty.items():
        if not isinstance(base_fp, dict) or not base_fp.get("xy") or base_rp in xy_by_repo:
            continue
        if base_fp["xy"] == "??":
            if base_rp in committed_repo:
                continue
            deleted_untracked_repo.add(base_rp)
            porcelain_lines.append(f"D? {base_rp} (deleted pre-existing untracked)")
        elif _head_preserves_dirty_edit(git_root, base_sha, head_sha, base_rp, base_fp):
            preserved_tracked_repo.add(base_rp)
        else:
            vanished_tracked_repo.add(base_rp)
            porcelain_lines.append(f"!! {base_rp} (pre-existing tracked changes disappeared)")
        if base_rp not in changed_repo:
            changed_repo.append(base_rp)

    # Convert repo-relative paths to workdir-relative paths for ownership comparison
    changed_files: list[str] = []
    changed_inside_map: dict[str, tuple[str, bool]] = {}
    for rp in changed_repo:
        wd_rel, inside = _repo_rel_to_workdir_rel(rp, subdir_prefix)
        if wd_rel not in changed_inside_map:
            changed_inside_map[wd_rel] = (rp, inside)
            changed_files.append(wd_rel)

    untracked_pairs: list[tuple[str, str, bool]] = []
    untracked_files: list[str] = []
    untracked_repo_set = set(untracked_repo)
    for rp in untracked_repo:
        wd_rel, inside = _repo_rel_to_workdir_rel(rp, subdir_prefix)
        untracked_pairs.append((rp, wd_rel, inside))
        untracked_files.append(wd_rel)

    # Collect writable sibling workers' explicit (non-whole-repo) owned_paths across the same git_root
    sibling_repo_owned: list[str] = []
    rdir = _run_dir(sdir, rid)
    workers_root = rdir / "workers"
    if workers_root.is_dir():
        for other_dir in workers_root.iterdir():
            if other_dir.name == wname:
                continue
            ost = read_json(other_dir / "state.json")
            if (
                ost
                and ost.get("sandbox") != "read-only"
                and ost.get("git_root") == str(git_root)
                and ost.get("workdir")
            ):
                try:
                    owd = Path(ost["workdir"]).resolve()
                    orel = owd.relative_to(git_root)
                    oprefix = "" if str(orel) == "." else orel.as_posix()
                except (OSError, ValueError):
                    continue
                for op in ost.get("owned_paths") or []:
                    norm_op = _normalize_rel_for_match(op)
                    if not norm_op:
                        continue
                    repo_op = f"{oprefix}/{norm_op}" if oprefix else norm_op
                    if repo_op not in sibling_repo_owned:
                        sibling_repo_owned.append(repo_op)

    # Support explicit path_filter including `<outside-workdir>/<repo_rel>` for inspecting out-of-workdir drift
    filter_repo_rel: Optional[str] = None
    if path_filter is not None and path_filter.strip():
        if path_filter.startswith("<outside-workdir>/"):
            raw_outside = path_filter[len("<outside-workdir>/") :]
            if "\x00" in raw_outside:
                raise ValueError("path_filter must not contain NUL bytes")
            norm_out = posixpath.normpath(raw_outside)
            if norm_out == ".." or norm_out.startswith("../") or norm_out.startswith("/"):
                raise ValueError(f"path_filter outside-workdir path must stay repo-relative: {path_filter!r}")
            filter_repo_rel = "" if norm_out == "." else norm_out
        else:
            pf_raw = path_filter.strip()
            norm_filter_wd = _normalize_owned_path(pf_raw)
            filter_repo_rel = (
                f"{subdir_prefix}/{norm_filter_wd}" if (subdir_prefix and norm_filter_wd) else (norm_filter_wd or subdir_prefix)
            )

    # Separate untouched pre-existing dirty/untracked files BEFORE running git diff so they never leak into diff/diff_stat
    index_shas: Optional[dict[str, str]] = None
    if baseline_dirty:
        needs_index = any(
            isinstance(fp, dict) and ("index_sha" in fp or fp.get("xy") != "??")
            for fp in baseline_dirty.values()
        )
        if needs_index:
            idx_key = f"index:{git_root}"
            if _repo_cache is not None and idx_key in _repo_cache:
                index_shas = dict(_repo_cache[idx_key]["shas"])
            else:
                index_shas = read_index_shas(git_root)
                if _repo_cache is not None:
                    _repo_cache[idx_key] = {"shas": dict(index_shas)}

    preexisting_dirty: list[str] = []
    preexisting_repo_set: set[str] = set()
    owned_changed: list[str] = []
    sibling_owned: list[str] = []
    out_of_scope: list[str] = []
    for wd_rel in changed_files:
        repo_rel, inside = changed_inside_map[wd_rel]
        if repo_rel in vanished_tracked_repo:
            out_of_scope.append(wd_rel)
            continue
        if repo_rel in preserved_tracked_repo:
            preexisting_dirty.append(wd_rel)
            preexisting_repo_set.add(repo_rel)
            continue
        if repo_rel not in committed_repo and repo_rel not in deleted_untracked_repo and repo_rel in baseline_dirty:
            cur_xy = xy_by_repo.get(repo_rel, "")
            cur_fp = stat_fingerprint(git_root, repo_rel, cur_xy, index_shas)
            base_fp = baseline_dirty[repo_rel]
            if isinstance(base_fp, dict):
                if "worktree_blob_sha" not in base_fp:
                    cur_fp.pop("worktree_blob_sha", None)
                if cur_fp == base_fp:
                    preexisting_dirty.append(wd_rel)
                    preexisting_repo_set.add(repo_rel)
                    continue
        if is_read_only:
            if sibling_repo_owned and _path_in_owned(repo_rel, sibling_repo_owned):
                sibling_owned.append(wd_rel)
            else:
                out_of_scope.append(wd_rel)
        elif not owned_paths:
            if inside:
                owned_changed.append(wd_rel)
            else:
                out_of_scope.append(wd_rel)
        elif inside and _path_in_owned(wd_rel, owned_paths):
            owned_changed.append(wd_rel)
        elif sibling_repo_owned and _path_in_owned(repo_rel, sibling_repo_owned):
            sibling_owned.append(wd_rel)
        else:
            out_of_scope.append(wd_rel)

    def _wd_to_repo_pathspec(rel_p: str) -> str:
        norm = _normalize_rel_for_match(rel_p)
        if not subdir_prefix:
            return norm or "."
        return f"{subdir_prefix}/{norm}" if norm else subdir_prefix

    skip_tracked_diff = False
    if filter_repo_rel is not None:
        pathspec = ["--", filter_repo_rel or "."]
    elif preexisting_repo_set:
        # Exclude untouched pre-existing dirty tracked files by targeting only non-preexisting tracked paths in scope
        active_tracked: list[str] = []
        for wd_rel in changed_files:
            rp, inside = changed_inside_map[wd_rel]
            if rp in preexisting_repo_set or rp in untracked_repo_set or rp in deleted_untracked_repo:
                continue
            if owned_paths:
                if not (inside and _path_in_owned(wd_rel, owned_paths)):
                    continue
            elif subdir_prefix and not inside:
                continue
            if rp not in active_tracked:
                active_tracked.append(rp)
        if not active_tracked:
            skip_tracked_diff = True
            pathspec = []
        else:
            pathspec = ["--"] + active_tracked
    elif owned_paths:
        pathspec = ["--"] + [_wd_to_repo_pathspec(p) for p in owned_paths]
    elif subdir_prefix:
        pathspec = ["--", subdir_prefix]
    else:
        pathspec = []

    diff_stat_out = ""
    raw_patch = ""
    if not skip_tracked_diff:
        git_diff_base = ["git", "-c", "core.fsmonitor=false", "-C", str(git_root), "--literal-pathspecs", "-c", "core.quotepath=false", "diff", "--no-ext-diff", "--no-textconv"]
        if pin_committed_to_end_sha and effective_head:
            # Post-completion HEAD moved on a read-only worker: diff only [effective_base..effective_head],
            # plus any live uncommitted worktree delta against HEAD so later unrelated commits never leak in.
            if effective_head != effective_base:
                stat_cmd = git_diff_base + ["--stat", effective_base, effective_head] + pathspec
                stat_proc = subprocess.run(stat_cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=15)
                if stat_proc.returncode != 0:
                    raise RuntimeError(f"git diff --stat failed (rc={stat_proc.returncode}): {stat_proc.stderr.strip()}")
                diff_stat_out = stat_proc.stdout.strip()
                if include_patch:
                    patch_cmd = git_diff_base + [effective_base, effective_head] + pathspec
                    patch_proc = subprocess.run(patch_cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=20)
                    if patch_proc.returncode != 0:
                        raise RuntimeError(f"git diff failed (rc={patch_proc.returncode}): {patch_proc.stderr.strip()}")
                    raw_patch = patch_proc.stdout
            has_live_dirty = any(
                rp not in preexisting_repo_set and rp not in untracked_repo_set for rp in xy_by_repo
            )
            if has_live_dirty and head_sha:
                wt_stat = subprocess.run(git_diff_base + ["--stat", head_sha] + pathspec, capture_output=True, encoding="utf-8", errors="replace", timeout=15)
                if wt_stat.returncode == 0 and wt_stat.stdout.strip():
                    diff_stat_out = (diff_stat_out + "\n[live-worktree]\n" + wt_stat.stdout.strip()).strip()
                if include_patch:
                    wt_patch = subprocess.run(git_diff_base + [head_sha] + pathspec, capture_output=True, encoding="utf-8", errors="replace", timeout=20)
                    if wt_patch.returncode == 0 and wt_patch.stdout.strip():
                        raw_patch = (raw_patch + "\n# [live-worktree diff]\n" + wt_patch.stdout).lstrip("\n")
        else:
            stat_cmd = git_diff_base + ["--stat", effective_base] + pathspec
            stat_proc = subprocess.run(stat_cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=15)
            if stat_proc.returncode != 0:
                raise RuntimeError(f"git diff --stat failed (rc={stat_proc.returncode}): {stat_proc.stderr.strip()}")
            diff_stat_out = stat_proc.stdout.strip()

            if include_patch:
                patch_cmd = git_diff_base + [effective_base] + pathspec
                patch_proc = subprocess.run(patch_cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=20)
                if patch_proc.returncode != 0:
                    raise RuntimeError(f"git diff failed (rc={patch_proc.returncode}): {patch_proc.stderr.strip()}")
                raw_patch = patch_proc.stdout

        # Also surface staged-index diffs when porcelain shows index-vs-worktree divergence (e.g. MM or AD)
        has_staged_divergence = any(len(ln) >= 2 and ln[0] in "AMDRCU" and ln[1] != " " for ln in porcelain_lines)
        if has_staged_divergence:
            cached_base = head_sha if (pin_committed_to_end_sha and head_sha) else effective_base
            c_stat_cmd = git_diff_base + ["--cached", "--stat", cached_base] + pathspec
            c_stat = subprocess.run(c_stat_cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=15)
            if c_stat.returncode == 0 and c_stat.stdout.strip():
                diff_stat_out = (diff_stat_out + "\n[staged-in-index]\n" + c_stat.stdout.strip()).strip()
            if include_patch:
                c_patch_cmd = git_diff_base + ["--cached", cached_base] + pathspec
                c_patch = subprocess.run(c_patch_cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=20)
                if c_patch.returncode == 0 and c_patch.stdout.strip():
                    raw_patch = (raw_patch + "\n# [staged-in-index diff]\n" + c_patch.stdout).lstrip("\n")

    # Append bounded previews for newly created untracked files (only when include_patch=True)
    untracked_sections: list[str] = []
    max_preview_bytes = max_chars * 4
    if include_patch:
        for repo_rel, wd_rel, inside in untracked_pairs:
            if filter_repo_rel is not None:
                if not _path_in_owned(repo_rel, [filter_repo_rel]):
                    continue
            else:
                if wd_rel in preexisting_dirty or is_read_only or not inside or (owned_paths and not _path_in_owned(wd_rel, owned_paths)):
                    continue
            fp = git_root / repo_rel
            if fp.is_symlink():
                untracked_sections.append(f"--- /dev/null\n+++ b/{wd_rel}\n[symlink -> {os.readlink(fp)}]\n")
                continue
            if fp.is_dir() and (fp / ".git").exists():
                untracked_sections.append(f"--- /dev/null\n+++ b/{wd_rel}\n[nested git repository]\n")
                continue
            if not fp.is_file():
                continue
            try:
                fsize = fp.stat().st_size
                with fp.open("rb") as fh:
                    raw_bytes = fh.read(max_preview_bytes)
                if b"\x00" in raw_bytes:
                    untracked_sections.append(f"--- /dev/null\n+++ b/{wd_rel}\n[binary file, {fsize} bytes]\n")
                    continue
                text = raw_bytes.decode("utf-8", errors="replace")
                if fsize > max_preview_bytes:
                    text += f"\n...[file truncated at {max_preview_bytes}/{fsize} bytes]"
                untracked_sections.append(f"--- /dev/null\n+++ b/{wd_rel}\n{text}\n")
            except OSError:
                continue

    combined_diff = raw_patch
    if untracked_sections:
        prefix = "\n" if combined_diff and not combined_diff.endswith("\n") else ""
        combined_diff = combined_diff + prefix + "\n".join(untracked_sections)

    truncated = len(combined_diff) > max_chars
    patch_out = combined_diff[:max_chars] + ("\n...[diff truncated; narrow with path_filter]" if truncated else "")

    res_diff: dict[str, Any] = {
        "run_id": rid,
        "worker_name": wname,
        "backend": "codex-cli",
        "diff_available": True,
        "workdir": str(wd),
        "git_root": str(git_root),
        "subdir_prefix": subdir_prefix,
        "is_git_repo": True,
        "git_base_sha": base_sha,
        "git_end_sha": recorded_end_sha,
        "git_head_sha": head_sha,
        "post_completion_head_drift": post_completion_head_drift,
        "commits_added": bool(effective_head and base_sha and effective_head != base_sha),
        "owned_paths": owned_paths,
        "owned_changed_files": owned_changed,
        "sibling_owned_files": sibling_owned,
        "preexisting_dirty_files": preexisting_dirty,
        "changed_files": changed_files,
        "untracked_files": untracked_files,
        "out_of_scope_files": out_of_scope,
        "status_porcelain": porcelain_lines,
        "diff_stat": diff_stat_out,
        "diff_truncated": truncated if include_patch else False,
        "diff": patch_out if include_patch else "",
    }
    if base_sha_missing:
        res_diff["base_sha_missing"] = True
        res_diff["note"] = "Original spawn git_base_sha was pruned/rewritten; diff fell back to current HEAD."
    elif pin_committed_to_end_sha:
        res_diff["note"] = (
            "Repository HEAD moved after read-only worker completion; committed diff is pinned to recorded git_end_sha "
            "so post-completion commits are excluded."
        )
    elif post_completion_head_drift:
        res_diff["note"] = (
            "Repository HEAD moved after worker completion (git_end_sha != git_head_sha); diff reflects commits through current HEAD."
        )
    return res_diff


def diff_run(
    run_id: str,
    max_chars: int = 16000,
    path_filter: Optional[str] = None,
    include_patches: bool = True,
    state_dir: Optional[Path] = None,
    *,
    reconcile_worker: Callable[..., dict[str, Any]],
    inspect_worker: Callable[..., dict[str, Any]],
    run_context: Callable[..., dict[str, Any]],
    read_json: Callable[[Path], Optional[dict[str, Any]]] = _read_json,
) -> dict[str, Any]:
    """Aggregate independent diffs, out-of-scope edits, and shared-file overlaps across all workers in a run."""
    sdir = state_dir or default_state_dir()
    rid = validate_identifier(run_id, "run_id")
    rdir = _run_dir(sdir, rid)
    run_meta = read_json(rdir / "run.json")
    if not run_meta:
        raise FileNotFoundError(f"Run not found: {rid}")

    worker_names = list(run_meta.get("workers") or [])
    total_budget = max(500, min(int(max_chars), 64000))
    per_worker_budget = max(500, total_budget // max(1, len(worker_names)))

    status_counts: dict[str, int] = {}
    per_worker_entries: list[dict[str, Any]] = []
    all_changed: list[str] = []
    out_of_scope_by_worker: dict[str, list[str]] = {}
    unverified_workers: list[str] = []
    external_probe_workers: list[str] = []
    # Canonical repository roots distinguish workers in different worktrees.
    root_path_writers: dict[tuple[str, str], list[str]] = {}
    distinct_roots: set[str] = set()

    raw_diffs: list[tuple[str, dict[str, Any], dict[str, Any], str]] = []
    repo_cache: dict[str, dict[str, Any]] = {}
    for wname in worker_names:
        st = reconcile_worker(sdir, rid, wname)
        status_counts[st["status"]] = status_counts.get(st["status"], 0) + 1
        if st.get("verification_mode") == "external_probe":
            external_probe_workers.append(wname)
            raw_diffs.append((wname, st, {"workdir": st.get("workdir"), "owned_paths": st.get("owned_paths")}, ""))
            continue
        dw = inspect_worker(
            run_id=rid,
            worker_name=wname,
            max_chars=per_worker_budget,
            path_filter=path_filter,
            include_patch=include_patches,
            state_dir=sdir,
            _repo_cache=repo_cache,
            _reconciled_state=st,
        )
        root_key = str(dw.get("git_root") or dw.get("workdir") or "")
        if root_key:
            distinct_roots.add(root_key)
        raw_diffs.append((wname, st, dw, root_key))

    preexisting_dirty_union: list[str] = []
    multi_root = len(distinct_roots) > 1

    def _fmt_label(root_key: str, repo_rel: str) -> str:
        return f"{root_key}:{repo_rel}" if multi_root and root_key else repo_rel

    for wname, st, dw, root_key in raw_diffs:
        diff_avail = bool(dw.get("diff_available"))
        subdir_prefix = str(dw.get("subdir_prefix") or "")
        verification_mode = st.get("verification_mode", "git")
        if not diff_avail and verification_mode == "git":
            unverified_workers.append(wname)

        oos = list(dw.get("out_of_scope_files") or [])
        if oos:
            out_of_scope_by_worker[wname] = oos

        pre_dirty = list(dw.get("preexisting_dirty_files") or [])
        pre_dirty_set = set(pre_dirty)
        for wd_rel in pre_dirty:
            repo_rel = _workdir_rel_to_repo_rel(wd_rel, subdir_prefix)
            label = _fmt_label(root_key, repo_rel)
            if label not in preexisting_dirty_union:
                preexisting_dirty_union.append(label)

        owned_changed = list(dw.get("owned_changed_files") or [])
        for wd_rel in dw.get("changed_files") or []:
            if wd_rel in pre_dirty_set:
                continue
            repo_rel = _workdir_rel_to_repo_rel(wd_rel, subdir_prefix)
            label = _fmt_label(root_key, repo_rel)
            if label not in all_changed:
                all_changed.append(label)

        if st.get("sandbox") != "read-only" and diff_avail:
            for wd_rel in owned_changed:
                repo_rel = _workdir_rel_to_repo_rel(wd_rel, subdir_prefix)
                key = (root_key, repo_rel)
                owners = root_path_writers.setdefault(key, [])
                if wname not in owners:
                    owners.append(wname)

        entry: dict[str, Any] = {
            "worker_name": wname,
            "role": st.get("role"),
            "backend": "codex-cli",
            "status": st.get("status"),
            "sandbox": st.get("sandbox"),
            "verification_mode": verification_mode,
            "workdir": dw.get("workdir"),
            "diff_available": diff_avail,
            "owned_paths": dw.get("owned_paths") or [],
            "owned_changed_files": owned_changed,
            "sibling_owned_files": list(dw.get("sibling_owned_files") or []),
            "preexisting_dirty_files": pre_dirty,
            "out_of_scope_files": oos,
            "commits_added": bool(dw.get("commits_added")),
            "post_completion_head_drift": bool(dw.get("post_completion_head_drift")),
            "diff_stat": dw.get("diff_stat") or "",
        }
        if include_patches and diff_avail:
            entry["diff_truncated"] = bool(dw.get("diff_truncated"))
            entry["diff"] = dw.get("diff") or ""
        per_worker_entries.append(entry)

    shared_touched_files: dict[str, list[str]] = {}
    for (rk, repo_rel), writers in sorted(root_path_writers.items()):
        if len(writers) > 1:
            shared_touched_files[_fmt_label(rk, repo_rel)] = writers

    active_statuses = {"running"}
    failure_statuses = {"failed", "timeout", "cancelled"}
    if any(k in active_statuses for k in status_counts):
        verdict = "in_progress"
    elif any(k in failure_statuses for k in status_counts):
        verdict = "has_failures"
    elif out_of_scope_by_worker:
        verdict = "out_of_scope_detected"
    elif shared_touched_files:
        verdict = "shared_file_overlap"
    elif unverified_workers:
        verdict = "diff_unverified"
    elif external_probe_workers:
        verdict = "external_probe_required"
    else:
        verdict = "clean_to_accept"

    return {
        "run_id": rid,
        **run_context(rdir, run_meta),
        "scope": "run",
        "worker_count": len(worker_names),
        "summary": status_counts,
        "verdict": verdict,
        "all_changed_files": all_changed,
        "preexisting_dirty_files": preexisting_dirty_union,
        "out_of_scope_by_worker": out_of_scope_by_worker,
        "shared_touched_files": shared_touched_files,
        "unverified_workers": unverified_workers,
        "external_probe_workers": external_probe_workers,
        "workers": per_worker_entries,
    }


def review_manifest(
    run_id: str,
    state_dir: Optional[Path] = None,
    *,
    read_json: Callable[[Path], Optional[dict[str, Any]]] = _read_json,
    local_review_commits: Optional[Callable[[str, str], dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Read committed changes from each writable Git worker's saved base and live HEAD."""
    sdir = state_dir or default_state_dir()
    rid = validate_identifier(run_id, "run_id")
    run_meta = read_json(_run_dir(sdir, rid) / "run.json")
    if not run_meta:
        raise FileNotFoundError(f"Run not found: {rid}")

    workers = []
    unavailable = []
    for name in run_meta.get("workers") or []:
        state = read_json(_worker_dir(sdir, rid, name) / "state.json")
        if state is None:
            unavailable.append({"worker_name": name, "error": "Worker state is unavailable."})
            continue
        if (state.get("sandbox") == "read-only" or state.get("is_git_repo") is False
                or state.get("verification_mode") == "external_probe"):
            continue
        base = state.get("git_base_sha")
        workdir = state.get("workdir")
        entry = {"worker_name": name, "workdir": workdir}
        try:
            if not workdir or not GIT_SHA1_RE.fullmatch(str(base or "")):
                raise ValueError("Workdir or recorded 40-character spawn base SHA is unavailable.")
            probe = (local_review_commits or _local_review_commits)(workdir, base)
            head = probe.get("git_head_sha")
            if not isinstance(head, str) or not GIT_SHA1_RE.fullmatch(head):
                raise ValueError("HEAD is not a 40-character commit SHA.")
            workers.append({
                **entry,
                "git_base_sha": base,
                "git_head_sha": head,
                "branch": probe.get("branch"),
                "changed_files": probe["changed_files"],
            })
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            unavailable.append({**entry, "error": str(exc)})
    return {"run_id": rid, "workers": workers, "unavailable": unavailable}


def _local_review_commits(workdir: str, base_sha: str) -> dict[str, Any]:
    git = ["git", "-c", "core.fsmonitor=false", "-C", workdir]
    head = subprocess.run(
        git + ["rev-parse", "--verify", "HEAD^{commit}"], capture_output=True, timeout=10, check=True,
    ).stdout.decode("ascii").strip()
    if not GIT_SHA1_RE.fullmatch(head):
        raise ValueError("HEAD is not a 40-character commit SHA.")
    subprocess.run(git + ["cat-file", "-e", f"{base_sha}^{{commit}}"], capture_output=True, timeout=10, check=True)
    branch = subprocess.run(
        git + ["symbolic-ref", "--quiet", "--short", "HEAD"], capture_output=True, timeout=10,
    )
    if branch.returncode not in (0, 1):
        branch.check_returncode()
    paths = subprocess.run(
        git + ["diff", "--name-only", "-z", "--no-renames", "--no-ext-diff", "--no-textconv",
               "--no-relative", base_sha, head, "--"],
        capture_output=True, timeout=10, check=True,
    ).stdout
    return {
        "git_head_sha": head,
        "branch": os.fsdecode(branch.stdout).rstrip("\n") or None,
        "changed_files": [os.fsdecode(path) for path in paths.split(b"\0") if path],
    }


def format_review_manifest_markdown(doc: dict[str, Any]) -> str:
    lines = [f"### Commit Review Manifest `{_sanitize_md_inline(doc['run_id'])}`"]
    for worker in doc["workers"]:
        lines.extend([
            "",
            f"#### `{_sanitize_md_inline(worker['worker_name'])}`",
            f"- Workdir: `{_sanitize_md_inline(worker['workdir'])}`",
            f"- Branch: `{_sanitize_md_inline(worker['branch']) or '(detached HEAD)'}`",
            f"- Base: `{worker['git_base_sha']}`",
            f"- Head: `{worker['git_head_sha']}`",
        ])
        if worker.get("node"):
            lines.append(f"- Node: `{_sanitize_md_inline(worker['node'])}`")
        lines.append("- Changed files:")
        lines.extend(f"  - `{_sanitize_md_inline(path)}`" for path in worker["changed_files"] or ["(none)"])
    for worker in doc["unavailable"]:
        lines.append(f"- Unavailable for `{_sanitize_md_inline(worker['worker_name'])}`: {_sanitize_md_inline(worker['error'])}")
    return "\n".join(lines)


def format_run_summary_markdown(doc: dict[str, Any]) -> str:
    """Format a `summarize_run` payload as a concise Markdown scorecard."""
    m = doc.get("metrics") if isinstance(doc.get("metrics"), dict) else {}
    wall = _safe_nonneg_float(m.get("wall_clock_seconds"))
    sum_el = _safe_nonneg_float(m.get("sum_worker_elapsed_seconds"))
    speedup = _safe_nonneg_float(m.get("parallel_speedup"))
    speedup_str = f"{speedup}x" if speedup is not None else "n/a"
    active_wall = _safe_nonneg_float(m.get("active_wall_seconds"))
    active_speedup = _safe_nonneg_float(m.get("active_parallel_speedup"))
    active_str = f"{active_speedup}x" if active_speedup is not None else "n/a"
    tot_in = _safe_nonneg_int(m.get("total_input_tokens"))
    tot_cached = _safe_nonneg_int(m.get("total_cached_input_tokens"))
    tot_out = _safe_nonneg_int(m.get("total_output_tokens"))
    ch_val = _safe_nonneg_float(m.get("cache_hit_pct"))
    ch_str = f"{ch_val}%" if ch_val is not None else "n/a"

    goal_clean = _sanitize_md_inline(doc.get("run_goal", doc.get("goal"))) or "(none)"
    verdict = doc.get("verdict")
    diff_label = f"**Verdict**: `{_sanitize_md_inline(verdict)}`" if verdict is not None else "Diff: skipped (--no-diff)"
    lines = [
        f"### Sol Run `{_sanitize_md_inline(doc.get('run_id'))}`",
        f"- **Goal**: {goal_clean}",
        f"- {diff_label} | **Status**: `{_sanitize_md_inline(doc.get('summary'))}`",
        (
            f"- **Timing**: wall `{wall if wall is not None else 0}s` | "
            f"sum `{sum_el if sum_el is not None else 0}s` | "
            f"speedup `{speedup_str}` | active wall `{active_wall or 0}s` | active speedup `{active_str}`"
        ),
        (
            f"- **Tokens**: in `{tot_in:,}` | "
            f"cached `{tot_cached:,}` (`{ch_str}`) | "
            f"out `{tot_out:,}`"
        ),
    ]
    if doc.get("workspace"):
        lines.insert(2, f"- **Workspace**: {_sanitize_md_inline(doc['workspace'])}")
    pre_dirty = doc.get("preexisting_dirty_files") or []
    if pre_dirty:
        lines.append(f"- **Pre-existing dirty files (isolated)**: {len(pre_dirty)}")
    oos = doc.get("out_of_scope_by_worker") or {}
    if oos:
        lines.append(f"- **Out-of-scope workers**: {', '.join(_sanitize_md_inline(k) for k in oos)}")
    shared = doc.get("shared_touched_files") or {}
    if shared:
        lines.append(f"- **Shared file overlaps**: {', '.join(_sanitize_md_inline(k) for k in shared)}")
    unverified = doc.get("unverified_workers") or []
    if unverified:
        lines.append(f"- **Unverified workers**: {', '.join(_sanitize_md_inline(k) for k in unverified)}")
    external = doc.get("external_probe_workers") or []
    if external:
        lines.append(f"- **Coordinator live probe required**: {', '.join(_sanitize_md_inline(k) for k in external)}")

    lines.extend(
        [
            "",
            "| Worker | Backend | Status | Turns | Elapsed | Cache Hit |" + (" Owned / OOS |" if verdict is not None else ""),
            "|---|---|---|---:|---:|---:|" + ("---|" if verdict is not None else ""),
        ]
    )
    for row in doc.get("workers") or []:
        rch = _safe_nonneg_float(row.get("cache_hit_pct"))
        ch = f"{rch}%" if rch is not None else "n/a"
        files = (
            f"{row.get('owned_changed_count')} / {row.get('out_of_scope_count')}"
            if row.get("owned_changed_count") is not None
            else "n/a"
        )
        st_label = _sanitize_md_inline(row.get("status"))
        ec = _sanitize_md_inline(row.get("error_class"))
        if ec:
            st_label = f"{st_label} ({ec})"
        line = (
            f"| `{_sanitize_md_inline(row.get('worker_name'))}` | `{_sanitize_md_inline(row.get('backend'))}` | "
            f"`{st_label}` | {_safe_nonneg_int(row.get('turns'))} | "
            f"{_safe_nonneg_float(row.get('elapsed_seconds')) or 0}s | {ch} |"
        )
        lines.append(line + (f" {files} |" if verdict is not None else ""))
    return "\n".join(lines)
