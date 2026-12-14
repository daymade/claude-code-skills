#!/usr/bin/env python3
"""Checkpoint recovery evidence for one clean linked worktree; never remove it.

Python 3.10+ and Git are required. See references/worktree-retirement-helper.md.
Exit 0: evidence verified; 1: unsafe/changed state; 2: invalid input or Git failure.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import uuid


class Unsafe(Exception):
    """A preservation or concurrency gate did not pass."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise Unsafe(message)


def git_command(path: Path, *args: str) -> list[str]:
    return ["git", "--no-pager", "-c", "core.fsmonitor=false", "-c",
            "core.untrackedCache=false", "-C", str(path), *args]


def git_environment() -> dict[str, str]:
    env = dict(os.environ)
    for key in list(env):
        if key.startswith("GIT_"):
            del env[key]
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1")
    return env


def git(path: Path, *args: str, data: bytes | None = None,
        ok_codes: tuple[int, ...] = (0,)) -> bytes:
    result = subprocess.run(
        git_command(path, *args), input=data, capture_output=True, env=git_environment(), check=False,
    )
    if result.returncode not in ok_codes:
        raise RuntimeError(f"Git {args[0]} failed (exit {result.returncode})")
    return result.stdout


def text_git(path: Path, *args: str) -> str:
    return git(path, *args).decode("utf-8", "surrogateescape").strip()


FULL_SHA = re.compile(r"[0-9a-f]{40}\Z")


def withdrawal_arguments(values: list[str]) -> dict[str, str]:
    result = {}
    for value in values:
        pair = value.split("=")
        require(len(pair) == 2 and all(FULL_SHA.fullmatch(item) for item in pair)
                and pair[0] != pair[1] and pair[0] not in result,
                "Known withdrawal requires distinct full OLD=RETAINED commit IDs, once per OLD")
        result[pair[0]] = pair[1]
    return result


def commit_patch_ids(path: Path, commit: str) -> dict[str, str]:
    parents = text_git(path, "rev-list", "--parents", "-n", "1", commit).split()
    require(len(parents) == 2 and parents[0] == commit,
            "Known withdrawal requires ordinary single-parent commits")
    patch = git(path, "diff-tree", "--no-commit-id", "--binary", "--full-index", "--no-renames",
                "--no-ext-diff", "--no-textconv", "--no-color", "-p", parents[1], commit)
    result = {}
    for mode in ("stable", "verbatim"):
        rows = git(path, "patch-id", "--" + mode, data=patch).splitlines()
        require(len(rows) == 1 and len(rows[0].split()) == 2
                and FULL_SHA.fullmatch(rows[0].split()[0].decode()),
                "Known withdrawal patch must be nonempty and have a complete patch ID")
        result[mode] = rows[0].split()[0].decode()
    return result


def withdrawal_proof(primary: Path, root: dict, retained: set[str], declared: dict) -> dict:
    require(isinstance(declared, dict), "Known withdrawals must be explicit commit pairs")
    if not declared:
        return {}
    require(root["head"] in retained, "Known withdrawal requires the exact current tip in retained base history")
    require(set(declared).issubset(set(root["seeds"]) - retained),
            "Known withdrawal OLD is not an unretained root reflog commit")
    proof = {}
    for old, replacement in declared.items():
        require(isinstance(old, str) and FULL_SHA.fullmatch(old)
                and isinstance(replacement, str) and FULL_SHA.fullmatch(replacement)
                and old != replacement and replacement in retained,
                "Known withdrawal RETAINED must be a full commit ID in retained base history")
        original = commit_patch_ids(primary, old)
        kept = commit_patch_ids(primary, replacement)
        # Stable patch IDs ignore whitespace; verbatim IDs protect that work too.
        require(original == kept, "Known withdrawal patches differ (including whitespace)")
        parent = text_git(primary, "rev-parse", old + "^")
        proof[old] = {"retained": replacement, "parent": parent, **kept}
    return proof


def retained_history_covers(root: dict, retained: set[str], proof: dict) -> bool:
    covered = set(retained)
    pending = set(proof)
    while pending:
        ready = {old for old in pending if proof[old]["parent"] in covered}
        if not ready:
            return False
        covered.update(ready)
        pending.difference_update(ready)
    return root["head"] in retained and set(root["seeds"]).issubset(covered)


def frozen_withdrawals(snapshot: dict) -> dict[str, str]:
    if "known_withdrawals" not in snapshot:
        return {}
    proof = snapshot["known_withdrawals"]
    require(isinstance(proof, dict) and bool(proof), "Frozen known withdrawals are missing or empty")
    for old, row in proof.items():
        require(isinstance(old, str) and FULL_SHA.fullmatch(old) and isinstance(row, dict)
                and set(row) == {"retained", "parent", "stable", "verbatim"}
                and all(isinstance(value, str) and FULL_SHA.fullmatch(value) for value in row.values())
                and old != row["retained"], "Frozen known withdrawal proof is invalid")
    return {old: row["retained"] for old, row in proof.items()}


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def encoded(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=True, indent=2).encode() + b"\n"


def fingerprint(value: object) -> str:
    return hashlib.sha256(encoded(value)).hexdigest()


def atomic_json(path: Path, value: object) -> None:
    temp = path.with_name(path.name + ".writing-" + uuid.uuid4().hex)
    with temp.open("xb") as stream:
        stream.write(encoded(value))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def beneath(path: Path, parent: Path) -> bool:
    return path == parent or parent in path.parents


def entry(path: Path) -> dict:
    mode = path.lstat().st_mode
    item = {"mode": stat.S_IMODE(mode)}
    if stat.S_ISREG(mode):
        item.update(type="file", bytes=path.stat().st_size, sha256=digest(path))
    elif stat.S_ISLNK(mode):
        item.update(type="symlink", target=os.readlink(path))
    elif stat.S_ISDIR(mode):
        item.update(type="directory")
    else:
        raise Unsafe("Unsupported special file in inventory")
    return item


def matches_survivor(path: Path, expected: dict) -> bool:
    try:
        info = path.lstat()
    except OSError:
        # Keep the previous pathlib behavior for missing or indirect ancestors.
        if not (path.exists() or path.is_symlink()):
            return False
        raise
    require(stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode),
            "Unsupported special file in inventory")
    if stat.S_IMODE(info.st_mode) != expected["mode"]:
        return False
    kind = expected["type"]
    if kind == "file":
        return stat.S_ISREG(info.st_mode) and info.st_size == expected["bytes"] and entry(path) == expected
    if kind == "directory":
        return stat.S_ISDIR(info.st_mode)
    return stat.S_ISLNK(info.st_mode) and os.readlink(path) == expected["target"]


def inventory(root: Path, excluded: tuple[str, ...] = ()) -> dict:
    result = {}
    for base, dirs, files in os.walk(root, followlinks=False):
        here = Path(base)
        if here == root:
            dirs[:] = [d for d in dirs if d not in excluded]
            files = [f for f in files if f not in excluded]
        for name in sorted(dirs + files):
            path = here / name
            result[path.relative_to(root).as_posix()] = entry(path)
    return dict(sorted(result.items()))


def copy_inventory(source: Path, destination: Path, manifest: dict) -> None:
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    for relative, item in manifest.items():
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if item["type"] == "directory":
            target.mkdir(exist_ok=True)
        elif item["type"] == "symlink":
            target.symlink_to(item["target"])
        else:
            shutil.copy2(source / relative, target, follow_symlinks=False)
    for relative, item in reversed(list(manifest.items())):
        if item["type"] != "symlink":
            (destination / relative).chmod(item["mode"])
    # The completed-stage verifier checks these bytes against the frozen source
    # manifest together with the carrier; do not hash the same copy here too.


def clean(path: Path) -> None:
    # Filters can execute programs during status/content comparison.
    attributes = git(path, "ls-files", "-z")
    if attributes:
        values = git(path, "check-attr", "--stdin", "-z", "filter", data=attributes).split(b"\0")
        filtered = [values[i - 2] for i in range(2, len(values) - 1, 3)
                    if values[i] not in (b"unspecified", b"unset")]
        if filtered:
            # A sparse omission has no physical payload to retire. Never use the
            # flag alone: skipped files can still exist, including dangling links.
            config = git(path, "config", "--null", "--list")
            sparse = b"core.sparsecheckout\ntrue" in config.split(b"\0")
            skipped = {row[2:] for row in git(path, "ls-files", "-t", "-z").split(b"\0")
                       if row.startswith(b"S ")}
            for raw in filtered:
                relative = Path(os.fsdecode(raw))
                require(sparse and raw in skipped and not relative.is_absolute()
                        and ".." not in relative.parts, "Tracked content filters need manual handling")
                for candidate in [relative, *relative.parents]:
                    if candidate == Path("."):
                        continue
                    location = path / candidate
                    require(not location.is_symlink(), "Indirect sparse filtered path needs manual handling")
                require(not os.path.lexists(path / relative), "Materialized content filters need manual handling")
    # Each initialized child is checked separately after its attribute preflight;
    # recursive status here could execute a child's filter before that check.
    require(not git(path, "status", "--porcelain=v1", "--untracked-files=all",
                    "--ignore-submodules=all"), "Target or module has tracked/untracked changes")


def object_ids(store: Path) -> list[str]:
    """Enumerate physically owned objects only, never batch-all-objects/alternates."""
    require(store.is_dir() and not store.is_symlink(), "Object store is absent or indirect")
    ids = set()
    for prefix in sorted(store.iterdir()):
        require(not prefix.is_symlink(), "Indirect object-store entry")
        if re.fullmatch(r"[0-9a-f]{2}", prefix.name):
            require(prefix.is_dir(), "Invalid loose-object directory")
            for leaf in prefix.iterdir():
                require(leaf.is_file() and not leaf.is_symlink(), "Invalid loose object")
                require(bool(re.fullmatch(r"[0-9a-f]{38}", leaf.name)), "Invalid loose-object identity")
                ids.add(prefix.name + leaf.name)
        elif prefix.name == "pack":
            for pack in sorted(prefix.glob("*.pack")):
                require(pack.is_file() and not pack.is_symlink(), "Indirect pack")
                idx = pack.with_suffix(".idx")
                require(idx.is_file() and not idx.is_symlink(), "Pack index missing or indirect")
                rows = git(store.parent, "verify-pack", "-v", str(idx)).splitlines()
                ids.update(row.split()[0].decode() for row in rows
                           if re.match(rb"^[0-9a-f]{40} ", row))
    return sorted(ids)


def object_metadata(store: Path) -> dict:
    """Keep alternate mappings and pack-management sidecars outside active Git."""
    result = {}
    for base, dirs, files in os.walk(store, followlinks=False):
        here = Path(base)
        if here == store:
            dirs[:] = [name for name in dirs if not re.fullmatch(r"[0-9a-f]{2}", name)]
        for name in sorted(dirs + files):
            path = here / name
            require(not path.is_symlink(), "Indirect object metadata")
            if here == store / "pack" and path.suffix in (".pack", ".idx"):
                continue
            item = entry(path)
            require(item["type"] in ("file", "directory"), "Unsupported object metadata")
            result[path.relative_to(store).as_posix()] = item
    return dict(sorted(result.items()))


def repo_snapshot(path: Path, admin: Path, module: bool) -> dict:
    clean(path)
    require(text_git(path, "rev-parse", "--show-object-format") == "sha1", "Only SHA-1 repositories are supported")
    config = text_git(path, "config", "--local", "--list").lower().splitlines()
    worktree_config = "missing"
    if any(line.partition("=")[0] == "extensions.worktreeconfig" for line in config):
        value = text_git(path, "config", "--local", "--type=bool", "--get", "extensions.worktreeConfig")
        require(value in ("true", "false"), "Invalid native worktree-config flag")
        worktree_config = "enabled" if value == "true" else "disabled"
    if worktree_config == "enabled" and (admin / "config.worktree").exists():
        config += text_git(path, "config", "--worktree", "--list").lower().splitlines()
    require(not any((line.startswith("extensions.")
                     and line.partition("=")[0] != "extensions.worktreeconfig") or "promisor=" in line
                    or line.startswith("include.") or line.startswith("includeif.")
                    for line in config), "Partial/extended/included Git configuration needs manual handling")
    require(not (admin / "shallow").exists(), "Shallow repository needs manual handling")
    lfs = admin / "lfs"
    if os.path.lexists(lfs):
        require(stat.S_ISDIR(lfs.lstat().st_mode) and not any(lfs.iterdir()),
                f"Nonempty, indirect or special LFS store needs manual handling: {lfs}")
    require(not os.path.lexists(admin / "annex"), "Extension object store needs manual handling")
    require(not (admin / "worktrees").exists(), "Shared module Git store needs manual handling")
    metadata = inventory(admin, ("objects", "modules"))
    require(not any(name.startswith("lfs/") for name in metadata), "LFS store changed during inventory")
    require(all(item["type"] != "symlink" for item in metadata.values()),
            "Indirect Git/admin metadata needs manual preservation")
    require(not any(name.endswith(".lock") or name in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD")
                    for name in metadata), "Repository operation/lock is present")
    head = text_git(path, "rev-parse", "HEAD^{commit}")
    refs = text_git(path, "for-each-ref", "--format=%(refname) %(objectname) %(symref)").splitlines() if module else []
    head_name = git(path, "rev-parse", "--symbolic-full-name", "HEAD").decode().strip()
    logs = set()
    for name, item in metadata.items():
        if name.startswith("logs/") and item["type"] == "file":
            for row in (admin / name).read_bytes().splitlines():
                pair = row.split(b" ", 2)
                require(len(pair) == 3 and all(re.fullmatch(rb"[0-9a-f]{40}", x) for x in pair[:2]), "Malformed reflog")
                logs.update(x.decode() for x in pair[:2] if x != b"0" * 40)
    seeds = {head, *logs}
    seeds.update(row.split()[1] for row in refs)
    alternates = []
    owned = []
    object_meta = {}
    if module:
        owned = object_ids(admin / "objects")
        object_meta = object_metadata(admin / "objects")
        seeds.update(owned)
        alternate_file = admin / "objects/info/alternates"
        if alternate_file.exists():
            require(not alternate_file.is_symlink(), "Indirect alternates file")
            for line in alternate_file.read_text().splitlines():
                require(bool(line) and not line.startswith('"'), "Unsupported alternate path")
                other = (admin / "objects" / line).resolve()
                require(other.is_dir() and not beneath(other, admin), "Unresolved or cyclic alternate")
                alternates.append(str(other))
    data = ("\n".join(sorted(seeds)) + "\n").encode()
    closure = sorted(set(git(path, "rev-list", "--objects", "--no-object-names", "--stdin", data=data).decode().splitlines()))
    require(bool(closure), "Empty recovery closure")
    return {"path": str(path), "admin": str(admin), "head": head, "head_name": head_name,
            "refs": refs, "metadata": metadata, "owned_objects": owned,
            "seeds": sorted(seeds), "closure": closure, "alternates": alternates,
            "object_metadata": object_meta, "worktree_config": worktree_config}


def ignored_roots(path: Path) -> list[str]:
    paths = git(path, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z")
    return [os.fsdecode(raw).rstrip("/") for raw in paths.split(b"\0") if raw]


def ignored(path: Path) -> dict:
    result = {}
    for relative in ignored_roots(path):
        candidate = path / relative
        require(beneath(candidate.absolute(), path), "Invalid ignored path")
        item = entry(candidate)
        result[relative] = item
        if item["type"] == "directory":
            result.update({relative + "/" + name: value for name, value in inventory(candidate).items()})
    # Git may list an ignored leaf beneath tracked directories without listing
    # those structural parents. Freeze their real modes/types before copying.
    for relative in list(result):
        for parent in Path(relative).parents:
            if parent == Path("."):
                break
            item = entry(path / parent)
            require(item["type"] == "directory", "Ignored ancestor is indirect or not a directory")
            result[parent.as_posix()] = item
    return dict(sorted(result.items()))


def module_stores(container: Path) -> set[str]:
    """Discover retained stores only below this target's private module boundary."""
    found = set()
    if not container.exists():
        return found
    require(container.is_dir() and not container.is_symlink(), "Indirect module-store container")
    for base, dirs, files in os.walk(container, followlinks=False):
        here = Path(base)
        require(all(not (here / name).is_symlink() for name in dirs + files), "Indirect module-store entry")
        if (here / "HEAD").is_file() and (here / "objects").is_dir():
            found.add(str(here.resolve()))
            dirs[:] = [name for name in dirs if name == "modules"]
        else:
            require(not files, "Unresolved retained module-store metadata")
    return found


def preflight_recipes(target: Path, scopes: list[dict], recipes: dict) -> None:
    """Match names without hashing ignored content or scanning Git object stores."""
    used = set()
    for scope in scopes:
        for relative in ignored_roots(Path(scope["repo"]["path"])):
            top = (Path(scope["relative"]) / relative).as_posix()
            for recipe in recipes:
                if top == recipe or top.startswith(recipe + "/"):
                    used.add(recipe)
                elif recipe.startswith(top + "/"):
                    # Git collapsed a fully ignored directory. Its descendants
                    # count only through real directories, never through aliases.
                    parents = (target / recipe).relative_to(target / top).parents
                    if all(stat.S_ISDIR((target / top / p).lstat().st_mode) for p in parents):
                        used.add(recipe)
    unused = sorted(set(recipes) - used)
    require(not unused, "Rebuildable declaration matches no ignored entry: " + ", ".join(unused))


def scope_snapshot(target: Path, base_ref: str, recipes: dict, known_withdrawals: dict | None = None) -> dict:
    for path in recipes:
        require(os.path.lexists(target / path), "Rebuildable path does not exist: " + path)
        require(not any(path != other and path.startswith(other + "/") for other in recipes),
                "Overlapping rebuildable declarations: " + path)
    records = git(target, "worktree", "list", "--porcelain", "-z").split(b"\0\0")
    worktrees = []
    for record in records:
        fields = [os.fsdecode(x) for x in record.split(b"\0") if x]
        if fields:
            worktrees.append(fields)
    require(bool(worktrees), "No worktree inventory")
    primary = Path(worktrees[0][0].removeprefix("worktree ")).resolve()
    require(primary != target, "Primary checkout cannot be retired by this helper")
    matches = [r for r in worktrees if r[0] == "worktree " + str(target)]
    require(len(matches) == 1 and not any(x.startswith(("locked", "prunable")) for x in matches[0]), "Target absent, locked or prunable")
    admin = Path(text_git(target, "rev-parse", "--absolute-git-dir")).resolve()
    common = Path(text_git(target, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    require(admin.parent == common / "worktrees", "Target is not an ordinary linked worktree")
    require(not beneath(target, primary) and not beneath(primary, target), "Nested primary/target path")
    scopes = [{"name": "root", "relative": "", "repo": {"path": str(target), "admin": str(admin)}}]
    pending = [scopes[0]]
    uninitialized = []
    while pending:
        parent = pending.pop()
        for row in git(Path(parent["repo"]["path"]), "ls-files", "--stage", "-z").split(b"\0"):
            if not row:
                continue
            left, raw_path = row.split(b"\t", 1)
            mode, oid, stage = left.split()
            require(stage == b"0", "Unmerged index entry")
            if mode != b"160000":
                continue
            relative = (Path(parent["relative"]) / os.fsdecode(raw_path)).as_posix()
            path = target / relative
            require(not path.is_symlink() and beneath(path.resolve(), target), "Indirect module path")
            if not (path / ".git").exists():
                # A retained uninitialized module store cannot be silently skipped.
                require(not (Path(parent["repo"]["admin"]) / "modules" / os.fsdecode(raw_path)).exists(), "Uninitialized module has retained Git store")
                require(not path.exists() or (path.is_dir() and not any(path.iterdir())), "Uninitialized module contains unclassified files")
                uninitialized.append({"relative": relative, "gitlink": oid.decode()})
                continue
            module_admin = Path(text_git(path, "rev-parse", "--absolute-git-dir")).resolve()
            module_common = Path(text_git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
            require(beneath(module_admin, admin / "modules") and module_admin == module_common, "Module store is shared or outside target admin")
            item = {"name": "module-" + hashlib.sha256(relative.encode()).hexdigest()[:16],
                    "relative": relative, "gitlink": oid.decode(),
                    "repo": {"path": str(path), "admin": str(module_admin)}}
            scopes.append(item)
            pending.append(item)
    if recipes:
        preflight_recipes(target, scopes, recipes)
    for scope in scopes:
        scope["repo"] = repo_snapshot(Path(scope["repo"]["path"]), Path(scope["repo"]["admin"]), scope["name"] != "root")
        if scope["name"] != "root":
            require(scope["repo"]["head"] == scope["gitlink"], "Module HEAD differs from gitlink")
    require(module_stores(admin / "modules") == {s["repo"]["admin"] for s in scopes[1:]},
            "Orphan or unresolved module Git store needs manual preservation")
    used = set()
    for scope in scopes:
        raw = ignored(Path(scope["repo"]["path"]))
        classified = {}
        for relative, item in raw.items():
            top_relative = (Path(scope["relative"]) / relative).as_posix()
            matches = [p for p in recipes if top_relative == p or top_relative.startswith(p + "/")]
            value = dict(item)
            if matches:
                require(len(matches) == 1, "Overlapping rebuildable declarations")
                used.add(matches[0])
                value.update(disposition="rebuildable", recipe=recipes[matches[0]])
            else:
                counterpart = primary / top_relative
                if matches_survivor(counterpart, item):
                    value.update(disposition="retained", survivor=str(counterpart))
                else:
                    value.update(disposition="copy")
            classified[relative] = value
        scope["ignored"] = classified
    require(used == set(recipes), "Rebuildable declaration matches no ignored entry: " + ", ".join(sorted(set(recipes) - used)))
    require(base_ref.startswith("refs/"), "Base must be a fully qualified retained ref")
    root_head_name = scopes[0]["repo"]["head_name"]
    require(base_ref != root_head_name, "Target branch is not a retained recovery carrier")
    base_oid = text_git(primary, "rev-parse", "--verify", base_ref + "^{commit}")
    # The linked admin's reflog may retain an older detached commit too. All
    # those exact commits need the carrier, not just the current HEAD.
    retained = set(git(primary, "rev-list", base_oid).decode().splitlines())
    proof = withdrawal_proof(primary, scopes[0]["repo"], retained,
                             {} if known_withdrawals is None else known_withdrawals)
    contained = retained_history_covers(scopes[0]["repo"], retained, proof)
    snapshot = {"target": str(target), "primary": str(primary), "common": str(common),
            "base_ref": base_ref, "base_oid": base_oid, "root_carrier": "retained-ref" if contained else "pack",
            "recipes": recipes, "scopes": scopes, "uninitialized": sorted(uninitialized, key=lambda x: x["relative"])}
    if proof:
        snapshot["known_withdrawals"] = proof
    return snapshot


def copy_ignored(scope: dict, dest: Path) -> None:
    selected = {name: {k: v for k, v in item.items() if k not in ("disposition", "survivor", "recipe")}
                for name, item in scope["ignored"].items() if item["disposition"] == "copy"}
    for name in list(selected):
        for parent in Path(name).parents:
            if parent == Path("."):
                break
            key = parent.as_posix()
            selected[key] = {k: v for k, v in scope["ignored"][key].items()
                             if k not in ("disposition", "survivor", "recipe")}
    selected = dict(sorted(selected.items()))
    copy_inventory(Path(scope["repo"]["path"]), dest, selected)


def transfer_pack(source: Path, destination: Path, seeds: list[str]) -> None:
    # A filename prefix can make Git rename a source-side temporary pack across
    # filesystems. Let index-pack create and finalize the pack in the recovery store.
    env = git_environment()
    with subprocess.Popen(git_command(destination, "index-pack", "--stdin"), env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as receiver:
        sender = subprocess.run(
            git_command(source, "pack-objects", "--stdout", "--revs"), env=env,
            input=("\n".join(seeds) + "\n").encode(), stdout=receiver.stdin, stderr=subprocess.DEVNULL,
        )
        # Close our copy of the pipe and collect only the receiver's short receipt.
        receipt, _ = receiver.communicate()
    if sender.returncode or receiver.returncode:
        raise RuntimeError(f"Git recovery transfer failed (pack-objects exit {sender.returncode}, "
                           f"index-pack exit {receiver.returncode})")
    require(bool(re.fullmatch(rb"pack\t[0-9a-f]{40}\n", receipt)), "Pack creation did not return an identity")


def carrier(scope: dict, destination: Path) -> None:
    source = Path(scope["repo"]["path"])
    destination.mkdir(mode=0o700)
    git(destination, "init", "--bare", "-q")
    transfer_pack(source, destination, scope["repo"]["seeds"])
    for row in scope["repo"]["refs"]:
        fields = row.split()
        git(destination, "update-ref", fields[0], fields[1])
    for row in scope["repo"]["refs"]:
        fields = row.split()
        if len(fields) == 3:
            git(destination, "symbolic-ref", fields[0], fields[2])
    if scope["repo"]["head_name"].startswith("refs/"):
        if not scope["repo"]["refs"]:
            git(destination, "update-ref", scope["repo"]["head_name"], scope["repo"]["head"])
        git(destination, "symbolic-ref", "HEAD", scope["repo"]["head_name"])
    else:
        git(destination, "update-ref", "--no-deref", "HEAD", scope["repo"]["head"])


def verify_stage(scope: dict, directory: Path, packed: bool, known_files: dict | None = None) -> None:
    require(directory.is_dir() and not directory.is_symlink(), "Recovery stage missing/indirect")
    marker = json.loads((directory / "stage.json").read_text())
    require(isinstance(marker, dict), "Invalid recovery stage manifest")
    require(marker.get("scope_digest") == fingerprint(scope), "Recovery stage belongs to a different frozen scope")
    actual = known_files if known_files is not None else inventory(directory, ("stage.json",))
    require(actual == marker.get("files") and bool(actual), "Recovery stage bytes/types/modes changed")
    def section(prefix: str) -> dict:
        return {name[len(prefix) + 1:]: value for name, value in actual.items() if name.startswith(prefix + "/")}
    require(section("metadata") == scope["repo"]["metadata"], "Module/admin metadata recovery incomplete")
    require(section("object-metadata") == scope["repo"]["object_metadata"], "Object metadata recovery incomplete")
    if packed:
        recovered = directory / "recovery.git"
        require(not (recovered / "objects/info/alternates").exists(), "Recovery still borrows source objects")
        require(text_git(recovered, "rev-parse", "HEAD^{commit}") == scope["repo"]["head"], "Recovery HEAD mismatch")
        rows = git(recovered, "cat-file", "--batch-check=%(objectname) %(objecttype)",
                   data=("\n".join(scope["repo"]["closure"]) + "\n").encode()).splitlines()
        require(len(rows) == len(scope["repo"]["closure"]) and all(not row.endswith(b" missing") for row in rows), "Recovery object closure incomplete")
        git(recovered, "fsck", "--full", "--no-reflogs")
        if scope["repo"]["refs"]:
            require(text_git(recovered, "for-each-ref", "--format=%(refname) %(objectname) %(symref)").splitlines() == scope["repo"]["refs"], "Recovery refs mismatch")
    for name, item in scope["ignored"].items():
        plain = {k: v for k, v in item.items() if k not in ("disposition", "survivor", "recipe")}
        if item["disposition"] == "copy":
            require(actual.get("ignored/" + name) == plain, "Ignored recovery mismatch")
        elif item["disposition"] == "retained":
            require(entry(Path(item["survivor"])) == plain, "Retained ignored carrier changed")


def validate_state(out: Path) -> dict:
    require(out.is_dir() and not out.is_symlink(), "Evidence directory is absent/indirect")
    checkpoint = out / "state.json"
    require(checkpoint.is_file() and not checkpoint.is_symlink(), "Checkpoint is missing or indirect")
    state = json.loads(checkpoint.read_text())
    require(isinstance(state, dict) and type(state.get("version")) is int
            and state["version"] in (1, 2), "Unsupported checkpoint version")
    snapshot = state.get("snapshot")
    require(isinstance(snapshot, dict) and bool(snapshot.get("scopes")), "Missing/empty frozen scope")
    declared = frozen_withdrawals(snapshot)
    require(bool(declared) == (state["version"] == 2), "Checkpoint withdrawal version/proof mismatch")
    require(state.get("snapshot_digest") == fingerprint(snapshot), "Frozen checkpoint digest mismatch")
    require(isinstance(snapshot["scopes"], list)
            and all(isinstance(scope, dict) and isinstance(scope.get("name"), str)
                    and re.fullmatch(r"root|module-[0-9a-f]{16}", scope["name"])
                    for scope in snapshot["scopes"]), "Invalid frozen scope identity")
    names = [scope["name"] for scope in snapshot["scopes"]]
    require(names[0] == "root" and len(set(names)) == len(names), "Missing/duplicate root or module scope")
    require(isinstance(state.get("completed"), list), "Missing/invalid completed-stage list")
    require(all(isinstance(name, str) for name in state["completed"]) and len(set(state["completed"])) == len(state["completed"]), "Invalid completed-stage identity")
    require(set(state["completed"]).issubset({s["name"] for s in snapshot["scopes"]}), "Unknown completed stage")
    require(not beneath(out.resolve(), Path(snapshot["target"])) and not beneath(out.resolve(), Path(snapshot["common"])), "Evidence must be outside target/common store")
    return state


def verify(out: Path, current: bool) -> dict:
    state = validate_state(out)
    snapshot = state["snapshot"]
    require(set(state["completed"]) == {s["name"] for s in snapshot["scopes"]}, "Preparation is incomplete; resume prepare")
    for scope in snapshot["scopes"]:
        verify_stage(scope, out / scope["name"], scope["name"] != "root" or snapshot["root_carrier"] == "pack")
    if snapshot["root_carrier"] == "retained-ref":
        primary = Path(snapshot["primary"])
        require(text_git(primary, "rev-parse", "--verify", snapshot["base_ref"] + "^{commit}") == snapshot["base_oid"], "Retained base ref moved")
        retained = set(git(primary, "rev-list", snapshot["base_oid"]).decode().splitlines())
        root = snapshot["scopes"][0]["repo"]
        declared = frozen_withdrawals(snapshot)
        require(retained_history_covers(root, retained, snapshot.get("known_withdrawals", {})),
                "Retained base does not cover root history or its known withdrawals")
        for old, replacement in declared.items():
            require(old in root["seeds"] and old not in retained and replacement in retained,
                    "Frozen known withdrawal is outside retained root history")
            kept = commit_patch_ids(primary, replacement)
            require(kept == {key: snapshot["known_withdrawals"][old][key] for key in ("stable", "verbatim")},
                    "Retained known withdrawal patch changed")
    if current:
        now = scope_snapshot(Path(snapshot["target"]), snapshot["base_ref"], snapshot["recipes"], frozen_withdrawals(snapshot))
        require(now == snapshot, "Target/ref/module/ignored inventory changed; do not remove")
    return {"status": "verified", "mode": "current" if current else "recovery", "stages": len(snapshot["scopes"]),
            "next": "Now run the final standalone occupancy check and reconfirm ownership/locks/scheduler use; if clear, make the already-authorized normal removal the next operation with no intervening command" if current else "Recovery carriers readable; removal itself has not been verified"}


def prepare(target: Path, out: Path, base_ref: str, recipes: dict, resume: bool,
            known_withdrawals: dict | None = None) -> dict:
    declared = {} if known_withdrawals is None else known_withdrawals
    if resume:
        state = validate_state(out)
        frozen = state["snapshot"]
        require(str(target) == frozen["target"] and base_ref == frozen["base_ref"] and recipes == frozen["recipes"]
                and declared == frozen_withdrawals(frozen), "Resume target/base/recipes/withdrawals differ from checkpoint")
        require(scope_snapshot(target, base_ref, recipes, declared) == frozen, "Target changed since checkpoint; preserve changes and start new evidence")
    else:
        require(not out.exists(), "Evidence directory already exists; use --resume for its exact checkpoint")
        snapshot = scope_snapshot(target, base_ref, recipes, declared)
        require(not beneath(out, target) and not beneath(out, Path(snapshot["common"])), "Evidence must be outside target/common store")
        out.mkdir(mode=0o700, parents=True, exist_ok=False)
        state = {"version": 2 if declared else 1, "snapshot": snapshot,
                 "snapshot_digest": fingerprint(snapshot), "completed": []}
        atomic_json(out / "state.json", state)
    for scope in state["snapshot"]["scopes"]:
        name = scope["name"]
        final = out / name
        packed = name != "root" or state["snapshot"]["root_carrier"] == "pack"
        if final.exists():
            verify_stage(scope, final, packed)
        else:
            require(name not in state["completed"], "Completed recovery stage is missing")
            temp = out / (name + ".building-" + uuid.uuid4().hex)
            temp.mkdir(mode=0o700)
            copy_inventory(Path(scope["repo"]["admin"]), temp / "metadata", scope["repo"]["metadata"])
            copy_inventory(Path(scope["repo"]["admin"]) / "objects", temp / "object-metadata", scope["repo"]["object_metadata"])
            copy_ignored(scope, temp / "ignored")
            if packed:
                carrier(scope, temp / "recovery.git")
            files = inventory(temp)
            atomic_json(temp / "stage.json", {"scope_digest": fingerprint(scope), "files": files})
            verify_stage(scope, temp, packed, known_files=files)
            temp.rename(final)
        if name not in state["completed"]:
            state["completed"].append(name)
            atomic_json(out / "state.json", state)
        print(json.dumps({"stage_complete": name}), flush=True)
    # Recheck source CAS, not another full carrier hashing pass in the same run.
    require(scope_snapshot(target, base_ref, recipes, declared) == state["snapshot"], "Target changed during preparation")
    return {"status": "prepared", "stages": len(state["completed"]), "next": "Run verify-current before authorized removal; preparation is not removal authority"}


LFS_POINTER = re.compile(
    rb"version https://git-lfs.github.com/spec/v1\noid sha256:([0-9a-f]{64})\nsize ([0-9]+)\n"
)


def verify_lfs_retention(worktree: Path, base_ref: str) -> dict:
    """Prove that each materialized LFS file has its bytes outside this worktree."""
    require(Path(text_git(worktree, "rev-parse", "--show-toplevel")) == worktree,
            "Use the exact worktree root")
    common = Path(text_git(worktree, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    admin = Path(text_git(worktree, "rev-parse", "--absolute-git-dir"))
    require(admin != common and admin.parent == common / "worktrees", "A linked worktree is required")
    branch = text_git(worktree, "branch", "--show-current")
    require(base_ref.startswith("refs/") and base_ref != f"refs/heads/{branch}",
            "Select a retained ref outside the retiring branch")
    git(worktree, "check-ref-format", base_ref)

    def retained_commit() -> str:
        rows = git(worktree, f"--git-dir={common}", "for-each-ref",
                   "--format=%(refname)%00%(symref)%00%(objectname)", base_ref).splitlines()
        for row in rows:
            name, symbolic, oid = row.decode("utf-8", "surrogateescape").split("\0")
            if name == base_ref:
                require(not symbolic, "Select a direct retained ref in the Git common directory")
                return text_git(worktree, "rev-parse", "--verify", oid + "^{commit}")
        raise Unsafe("Select a direct retained ref in the Git common directory")

    head = text_git(worktree, "rev-parse", "HEAD^{commit}")
    retained = retained_commit()
    git(worktree, "merge-base", "--is-ancestor", head, retained)

    def regular_file(root: Path, relative: Path) -> Path:
        require(not relative.is_absolute() and ".." not in relative.parts, "Invalid tracked path")
        require(not any((root / part).is_symlink() for part in (relative, *relative.parents)),
                "Indirect LFS path needs manual handling")
        target = root / relative
        require(target.is_file(), "Missing or nonregular LFS file")
        return target

    tracked = git(worktree, "ls-files", "-z")
    require(tracked, "Worktree index has no tracked files")
    # A workspace or info attribute can hide a physically materialized pointer.
    # Search the immutable tree as well as querying active filters on the index.
    pointer_paths = set()
    for row in git(worktree, "grep", "-alz", "--no-textconv", "-e",
                   r"^version https://git-lfs\.github\.com/spec/v1$", head, "--",
                   ok_codes=(0, 1)).split(b"\0"):
        if row:
            pointer_paths.add(row.split(b":", 1)[1])
    paths = set(tracked.split(b"\0")) - {b""}
    flags = git(worktree, "ls-files", "-t", "-z").split(b"\0")
    skipped = {row[2:] for row in flags if row.startswith(b"S ")}
    config = git(worktree, "config", "--null", "--list").split(b"\0")
    sparse = b"core.sparsecheckout\ntrue" in config
    attrs = git(worktree, "check-attr", "--stdin", "-z", "filter",
                data=b"\0".join(sorted(paths | pointer_paths)) + b"\0").split(b"\0")
    checked = pointers = payloads = 0
    for i in range(0, len(attrs) - 1, 3):
        raw, _, driver = attrs[i:i + 3]
        if driver in (b"unspecified", b"unset") and raw not in pointer_paths:
            continue
        relative = Path(os.fsdecode(raw))
        require(not relative.is_absolute() and ".." not in relative.parts, "Invalid tracked path")
        pointer = None
        if driver in (b"unspecified", b"unset"):
            pointer = git(worktree, "show", f"{head}:{relative.as_posix()}")
            if LFS_POINTER.fullmatch(pointer) is None:
                continue
        try:
            (worktree / relative).lstat()
        except FileNotFoundError:
            require(sparse and raw in skipped
                    and not any((worktree / part).is_symlink() for part in relative.parents),
                    "Missing or indirect filtered file is not a verified sparse omission")
            continue
        require(pointer is not None or driver == b"lfs", "Materialized non-LFS filter needs manual handling")
        source = regular_file(worktree, relative)
        if pointer is None:
            pointer = git(worktree, "show", f"{head}:{relative.as_posix()}")
        match = LFS_POINTER.fullmatch(pointer)
        require(match is not None and pointer == git(worktree, "show", f"{retained}:{relative.as_posix()}"),
                "LFS pointer is missing, unsupported, or different at the retained ref")
        checked += 1
        if source.stat().st_size == len(pointer) and source.read_bytes() == pointer:
            pointers += 1
            continue
        oid = match[1].decode("ascii")
        payload = regular_file(common, Path("lfs/objects") / oid[:2] / oid[2:4] / oid)
        size = int(match[2])
        require(all(p.stat().st_size == size and digest(p) == oid for p in (source, payload)),
                "LFS payload differs from the retained pointer or common storage")
        payloads += 1

    require(checked > 0, "No materialized LFS files were examined")
    require(text_git(worktree, "rev-parse", "HEAD^{commit}") == head
            and text_git(worktree, "branch", "--show-current") == branch
            and retained_commit() == retained,
            "Worktree head or retained ref moved")
    return {"status": "lfs_retained", "worktree": str(worktree), "head": head,
            "base_ref": base_ref, "base_commit": retained, "examined": checked,
            "identical_pointers": pointers, "shared_payloads": payloads}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "verify-current", "verify-recovery", "verify-lfs-retention"))
    parser.add_argument("--out", type=Path, help="checkpoint directory for prepare and checkpoint verification")
    parser.add_argument("--worktree", type=Path)
    parser.add_argument("--base-ref", default="refs/heads/main")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--rebuildable", action="append", default=[], metavar="PATH=RECIPE",
                        help="existing target-relative ignored path and explicit reproduction recipe; checked before content scanning")
    parser.add_argument("--known-withdrawal", action="append", default=[], metavar="OLD=RETAINED",
                        help="explicit withdrawn rebase commit pair; full IDs, exact tip retained and matching nonempty patches required")
    args = parser.parse_args()
    if args.mode != "verify-lfs-retention" and args.out is None:
        parser.error("--out is required for checkpoint preparation and verification")
    try:
        if args.mode == "verify-lfs-retention":
            require(args.worktree is not None and args.out is None and not args.resume
                    and not args.rebuildable and not args.known_withdrawal,
                    "verify-lfs-retention takes only --worktree and --base-ref")
            print(json.dumps(verify_lfs_retention(args.worktree.resolve(), args.base_ref), sort_keys=True))
            return 0
        withdrawals = withdrawal_arguments(args.known_withdrawal)
        recipes = {}
        for value in args.rebuildable:
            path, recipe = value.split("=", 1)
            require(bool(path) and bool(recipe.strip()) and not Path(path).is_absolute()
                    and ".." not in Path(path).parts and path not in recipes
                    and path == Path(path).as_posix() and path != ".", "Invalid rebuildable path/recipe")
            recipes[path] = recipe.strip()
        if args.mode == "prepare":
            require(args.worktree is not None, "prepare requires --worktree")
            result = prepare(args.worktree.resolve(), args.out.resolve(), args.base_ref, recipes, args.resume, withdrawals)
        else:
            require(args.worktree is None and not args.resume and not recipes and not withdrawals, "Verification reads only the frozen checkpoint")
            result = verify(args.out.resolve(), args.mode == "verify-current")
        print(json.dumps(result, sort_keys=True))
        return 0
    except Unsafe as error:
        print(f"unsafe: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
