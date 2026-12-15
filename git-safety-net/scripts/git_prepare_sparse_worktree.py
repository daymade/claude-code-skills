#!/usr/bin/env python3
"""Initialize a new sparse linked worktree, or read-only check its change scope.

Requires Python 3.10+ and Git with sparse-checkout --no-sparse-index support.
Exit 0: verified; 1: unsafe state/scope; 2: invalid arguments or Git failure.
Never repair an existing index, remove a failed worktree, fetch, or publish.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys


class Unsafe(Exception):
    """Preserve the encountered state and stop."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise Unsafe(message)


def git(repo: Path, *args: str, data: bytes | None = None) -> bytes:
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1",
               GIT_NO_REPLACE_OBJECTS="1")
    result = subprocess.run(
        ["git", "--no-pager", "-c", "core.fsmonitor=false", "-c",
         "core.untrackedCache=false", "-C", str(repo), *args],
        input=data, capture_output=True, env=env, check=False,
    )
    if result.returncode:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(f"git {args[0]} exited {result.returncode}: {detail}")
    return result.stdout


def text(repo: Path, *args: str) -> str:
    return git(repo, *args).decode("utf-8", "surrogateescape").strip()


LFS_POINTER_PREFIXES = (
    b"version https://git-lfs.github.com/spec/v1\n",
    b"version https://git-lfs.github.com/spec/v1\r\n",
)
MAX_ROOT_DOTFILE_BYTES = 262144


def escape_sparse_pattern(path: str, is_tree: bool = False) -> str:
    escaped = "".join("\\" + char if char in "\\*?[]!#" else char for char in path)
    if not is_tree and escaped.endswith(" "):
        escaped = escaped[:-1] + "\\ "
    return "/" + escaped + ("/" if is_tree else "")


def root_control_dotfiles(repo: Path, base: str) -> list[str]:
    """Return small, non-LFS tracked root regular dotfiles (e.g. .gitattributes, .lfsconfig)."""
    raw = git(repo, "ls-tree", "-z", base)
    found: list[str] = []
    for entry in raw.split(b"\x00"):
        if not entry:
            continue
        meta, sep, name_bytes = entry.partition(b"\t")
        if not sep:
            continue
        parts = meta.decode("ascii", "replace").split()
        if len(parts) != 3:
            continue
        mode, kind, oid = parts
        try:
            name = name_bytes.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if kind != "blob" or mode not in ("100644", "100755"):
            continue
        if not name.startswith(".") or name in (".", "..", ".git"):
            continue
        if any(char in name for char in "\n\r\x00"):
            continue
        size = int(text(repo, "cat-file", "-s", oid))
        if size > MAX_ROOT_DOTFILE_BYTES:
            continue
        if git(repo, "cat-file", "blob", oid).startswith(LFS_POINTER_PREFIXES):
            continue
        found.append(name)
    return sorted(found)


def scope_paths(values: list[str]) -> list[str]:
    paths = []
    for value in values:
        path = PurePosixPath(value)
        require(bool(value) and not path.is_absolute()
                and value == path.as_posix() and value != "."
                and not any(part in ("..", ".git") for part in path.parts)
                and not any(char in value for char in "\n\r\x00"),
                "Paths must be nonempty literal repository-relative paths")
        paths.append(value)
    return sorted(set(paths))


def commit(repo: Path, base: str) -> str:
    require(re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", base) is not None,
            "--base must be a full immutable commit ID")
    require(text(repo, "rev-parse", "--verify", base + "^{commit}") == base,
            "--base must name a commit, not another object")
    return base


def in_scope(path: str, allowed: list[str]) -> bool:
    return any(path == item or path.startswith(item + "/") for item in allowed)


def changes(repo: Path, args: list[str]) -> list[dict[str, str]]:
    fields = git(repo, "diff", "--no-ext-diff", "--no-textconv",
                 "--no-renames", "--name-status", "-z", *args).split(b"\x00")
    require(fields[-1] == b"", "Malformed Git diff record")
    fields.pop()
    require(len(fields) % 2 == 0, "Malformed Git diff fields")
    return [{"status": fields[i].decode("ascii"),
             "path": os.fsdecode(fields[i + 1])}
            for i in range(0, len(fields), 2)]


def check_worktree_config(repo: Path) -> None:
    # Sparse checkout may enable worktreeConfig. A previously main-only
    # core.worktree in the common config can then redirect a linked checkout.
    fields = git(repo, "config", "--includes", "--show-scope", "--name-only",
                 "--null", "--list").split(b"\0")
    require(fields.pop() == b"" and len(fields) % 2 == 0,
            "Cannot determine Git configuration scopes")
    for scope, key in zip(fields[::2], fields[1::2]):
        require(key != b"core.worktree" or scope == b"worktree",
                "Shared core.worktree can redirect a linked checkout. "
                "Resolve its scope in the owning repository before initialization.")


def linked_write(target: Path, common: Path, *args: str,
                 data: bytes | None = None) -> None:
    # A correct branch, private index and -C directory do not prove where
    # Git will write files. Recheck after each change to the checkout state.
    raw = git(target, "rev-parse", "--path-format=absolute", "--show-toplevel",
              "--absolute-git-dir", "--git-common-dir", "--git-path", "index")
    rows = raw.removesuffix(b"\n").split(b"\n")
    require(len(rows) == 4 and all(os.path.isabs(row) for row in rows),
            "Cannot establish linked worktree paths")
    root, admin, shared, index = (Path(os.fsdecode(row)) for row in rows)
    require(root.samefile(target) and target.resolve(strict=True) == target,
            "Git's worktree root differs from the new destination")
    registrations = common / "worktrees"
    require(shared.samefile(common) and not registrations.is_symlink()
            and not admin.is_symlink() and admin.resolve(strict=True).parent.samefile(registrations)
            and index.name == "index" and index.parent.samefile(admin) and not index.is_symlink(),
            "Expected a private linked worktree and index in the source repository")
    link = target / ".git"
    backlink = (admin / "gitdir").read_bytes().removesuffix(b"\n")
    recorded = (admin / os.fsdecode(backlink)).resolve()
    require(link.is_file() and not link.is_symlink() and recorded.name == ".git"
            and recorded.parent.samefile(target),
            "Linked worktree registration does not point back to the new destination")
    if args[0] == "read-tree":
        require(not index.exists(), "New worktree already has an index; initialization stopped")
    else:
        require(index.is_file(), "Linked worktree index disappeared")
    # Pin both paths on the write itself, even if configuration changes
    # between the preceding query and this invocation.
    git(target, "--git-dir=" + str(admin), "--work-tree=" + str(target),
        *args, data=data)


def verify(repo: Path, base: str, allowed: list[str]) -> dict:
    repo = repo.resolve(strict=True)
    top = git(repo, "rev-parse", "--show-toplevel").removesuffix(b"\n")
    require(os.path.isabs(top) and Path(os.fsdecode(top)).samefile(repo),
            "--repo must be the worktree root")
    commit(repo, base)
    # Without an index, Git interprets the baseline as staged deletions. Do not
    # run a write command to make that apparent deletion set disappear.
    index = Path(text(repo, "rev-parse", "--git-path", "index"))
    if not index.is_absolute():
        index = repo / index
    require(index.is_file(), "Index is missing; preserve this worktree and create a new one")
    require(text(repo, "rev-parse", "HEAD") == base,
            "HEAD moved from --base; supply the intended current commit")
    require(not git(repo, "ls-files", "--unmerged", "-z"),
            "Index has unresolved merge entries")
    entries = git(repo, "ls-files", "--stage", "-z").split(b"\x00")[:-1]
    baseline = git(repo, "ls-tree", "-r", "-z", base).split(b"\x00")[:-1]
    require(bool(entries) or not baseline,
            "Index is empty for a nonempty baseline; initialization is incomplete")
    staged = changes(repo, ["--cached", base, "--"])
    unstaged = changes(repo, ["--"])
    untracked = [os.fsdecode(item) for item in
                 git(repo, "ls-files", "--others", "--exclude-standard", "-z")
                 .split(b"\x00") if item]
    unexpected = [item for item in staged + unstaged
                  if not in_scope(item["path"], allowed)]
    unexpected += [{"status": "?", "path": item} for item in untracked
                   if not in_scope(item, allowed)]
    require(not unexpected,
            f"{len(unexpected)} changes outside allowed paths (first 20): "
            + json.dumps(unexpected[:20], ensure_ascii=True))
    return {"status": "verified", "base": base, "worktree": str(repo),
            "baseline_entries": len(baseline), "index_entries": len(entries),
            "allowed_paths": allowed, "staged_count": len(staged),
            "unstaged_count": len(unstaged), "untracked_count": len(untracked),
            "staged": staged[:20], "unstaged": unstaged[:20],
            "untracked": untracked[:20], "report_limit": 20}


def initialize(args: argparse.Namespace) -> dict:
    source = args.repo.resolve(strict=True)
    target = args.worktree.absolute()
    paths = scope_paths(args.path)
    commit(source, args.base)
    require(not target.exists() and not target.is_symlink(),
            "Worktree destination already exists; leave its files and index untouched")
    require(target.parent.is_dir(), "Create the persistent parent directory first")
    target = target.parent.resolve(strict=True) / target.name
    common = Path(text(source, "rev-parse", "--git-common-dir"))
    if not common.is_absolute():
        common = source / common
    common = common.resolve(strict=True)
    require(not (common / "worktrees").is_symlink(),
            "Refusing redirected Git worktree registration storage")
    # resolve() can retain caller spelling on case-insensitive filesystems.
    require(not any(parent.samefile(common) for parent in target.parents),
            "Do not place a worktree inside Git administrative storage")
    check_worktree_config(source)
    git(source, "check-ref-format", "--branch", args.branch)
    refs = text(source, "for-each-ref", "--format=%(refname)",
                "refs/heads/" + args.branch).splitlines()
    require("refs/heads/" + args.branch not in refs,
            "Branch already exists; choose an unused task branch")
    patterns = []
    seen_patterns: set[str] = set()
    for path in paths:
        kind = text(source, "cat-file", "-t", args.base + ":" + path)
        require(kind in ("tree", "blob"), "Select tracked files/directories, not submodules")
        pattern = escape_sparse_pattern(path, is_tree=(kind == "tree"))
        if pattern not in seen_patterns:
            seen_patterns.add(pattern)
            patterns.append(pattern)

    root_dotfiles = root_control_dotfiles(source, args.base)
    for dotfile in root_dotfiles:
        pattern = escape_sparse_pattern(dotfile, is_tree=False)
        if pattern not in seen_patterns:
            seen_patterns.add(pattern)
            patterns.append(pattern)

    # All operations below target only the worktree just created by this call.
    # A failure intentionally leaves it registered for inspection, never retries
    # read-tree on an existing destination or automatically discards its state.
    git(source, "worktree", "add", "--no-checkout", "-b", args.branch,
        str(target), args.base)
    require(not any(item.name != ".git" for item in target.iterdir()),
            "New worktree unexpectedly contains files; initialization stopped")
    linked_write(target, common, "read-tree", args.base)
    require(not changes(target, ["--cached", args.base, "--"]),
            "Seeded index differs from the complete baseline")
    linked_write(target, common, "sparse-checkout", "set", "--no-cone",
                 "--no-sparse-index", "--stdin", data=("\n".join(patterns) + "\n").encode())
    linked_write(target, common, "checkout-index", "--all")
    result = verify(target, args.base, [])
    for path in paths:
        require((target / path).exists() or (target / path).is_symlink(),
                "Selected path was not materialized: " + path)
    for dotfile in root_dotfiles:
        require((target / dotfile).is_file(),
                "Root control dotfile was not materialized: " + dotfile)
    result["selected_paths"] = paths
    result["root_dotfiles"] = root_dotfiles
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    init = sub.add_parser("init", help="Create a new owned sparse linked worktree")
    check = sub.add_parser("verify", help="Read-only check index and explicit change scope")
    for item in (init, check):
        item.add_argument("--repo", type=Path, required=True)
        item.add_argument("--base", required=True)
    init.add_argument("--worktree", type=Path, required=True)
    init.add_argument("--branch", required=True)
    init.add_argument("--path", action="append", required=True)
    check.add_argument("--allow-path", action="append", default=[])
    args = parser.parse_args()
    try:
        result = (initialize(args) if args.action == "init" else
                  verify(args.repo, args.base, scope_paths(args.allow_path)))
        print(json.dumps(result, ensure_ascii=True))
        return 0
    except Unsafe as exc:
        print(json.dumps({"status": "refused", "reason": str(exc)}))
        return 1
    except (OSError, RuntimeError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)}))
        return 2


if __name__ == "__main__":
    sys.exit(main())
