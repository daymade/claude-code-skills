#!/usr/bin/env python3
"""prune-source-sync-backups.py — remove only the sync backups git can reproduce.

Cache sync can leave timestamped `.source-sync-backups/` buckets. A
bucket can contain local edits, so compare each file by Git blob identity.
Remove a bucket only when every file is already reproducible from the
repositories under review. Preserve buckets with unverified files.

Dry-run by default, matching `sync-local-skill-sources.py`. `--apply` removes only
the buckets proven redundant; everything else is reported and left alone.
"""

from __future__ import annotations

import argparse
from contextlib import nullcontext
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys


HOME = Path.home()
AGENTS_SKILLS = Path(os.environ.get("AGENTS_SKILLS_DIR", str(HOME / ".agents" / "skills")))
CLAUDE_DIR = Path(os.environ.get("CLAUDE_BASE_DIR", str(HOME / ".claude")))
CLAUDE_PLUGIN_CACHE = Path(
    os.environ.get("CLAUDE_PLUGIN_CACHE_DIR", str(CLAUDE_DIR / "plugins" / "cache"))
)
BACKUP_DIR_NAME = ".source-sync-backups"
REGISTRY_REPOS = [("daymade-skills", HOME / "workspace" / "md" / "claude-code-skills")]
IGNORED_NAMES = {".DS_Store", ".orphaned_at"}
SYNC_OWNER = runpy.run_path(str(Path(__file__).with_name("sync-local-skill-sources.py")))


def blob_is_known(repo: Path, path: Path) -> bool:
    """Prove byte-for-byte content using the selected local object store."""
    git = SYNC_OWNER["source_git"]
    try:
        lookup = git(repo, "rev-parse", "--path-format=absolute", "--git-path", "objects")
        if lookup.returncode:
            return False
        objects = Path(lookup.stdout.rstrip("\n"))
        if any((objects / "info" / name).exists() for name in ("alternates", "http-alternates")):
            return False
        if any((objects / "pack").glob("*.promisor")):
            return False
        hashed = git(repo, "hash-object", "--no-filters", "--", str(path))
        if hashed.returncode:
            return False
        found = git(repo, "cat-file", "-t", hashed.stdout.strip())
        return found.returncode == 0 and found.stdout.strip() == "blob"
    except (OSError, subprocess.SubprocessError):
        return False


def link_is_reproducible(path: Path, bucket: Path, sources, cache_key: str | None) -> bool:
    relative = path.relative_to(bucket)
    name = path.name
    if cache_key is not None:
        expected = {
            plugin.source_dir for source in sources for plugin in source.plugins.values()
            if plugin.plugin_id == cache_key and plugin.version == name
        }
        if len(relative.parts) != 1:
            return False
    else:
        if len(relative.parts) == 2 and name == "entry":
            match = re.fullmatch(r"(.+)\.[0-9]+\.[0-9]+", relative.parts[0])
            if match is None:
                return False
            name = match.group(1)
        elif len(relative.parts) != 1:
            return False
        expected = {source.skills[name].source_dir for source in sources if name in source.skills}
    raw = os.readlink(path)
    for target in expected:
        if raw == str(target) and target.is_dir():
            try:
                return target.resolve(strict=True) == target
            except (OSError, RuntimeError):
                return False
    return False


def classify(bucket: Path, repos: list[Path], sources=(), cache_key: str | None = None) -> dict:
    """Keep the whole bucket whenever an entry has no positive reproduction proof."""
    unique: list[str] = []
    entries = 0
    for path in sorted(bucket.rglob("*")):
        relative = path.relative_to(bucket)
        if path.is_symlink():
            entries += 1
            if not link_is_reproducible(path, bucket, sources, cache_key):
                unique.append(f"{relative} (link has no matching source entry)")
            continue
        if path.is_dir():
            continue
        if path.is_file() and (path.name in IGNORED_NAMES or "__pycache__" in relative.parts):
            continue
        entries += 1
        if not path.is_file() or not any(blob_is_known(repo, path) for repo in repos):
            unique.append(str(relative))
    return {
        "bucket": str(bucket),
        "files": entries,
        "unique": unique,
        "redundant": entries > 0 and not unique,
    }


def cleanup_scope() -> tuple[Path, Path, tuple[int, int] | None]:
    base = CLAUDE_DIR.resolve()
    cache = base / "plugins" / "cache"
    if cache.resolve() != cache or CLAUDE_PLUGIN_CACHE.resolve() != cache:
        raise SYNC_OWNER["ManagedSourceError"]("cleanup cache must belong to the same Claude configuration as its registry and lock")
    try:
        info = base.stat()
        identity = (info.st_dev, info.st_ino)
    except FileNotFoundError:
        identity = None
    return base, cache, identity


def find_backup_roots(cache: Path) -> list[Path]:
    roots: list[Path] = []
    agents = AGENTS_SKILLS / BACKUP_DIR_NAME
    if agents.is_dir():
        roots.append(agents)
    if cache.is_dir():
        roots.extend(sorted(cache.glob(f"*/*/{BACKUP_DIR_NAME}")))
    return [root for root in roots if root.is_dir() and root.resolve() == root.absolute()]


def plan_backups(sources, cache: Path) -> list[dict]:
    results = []
    for root in find_backup_roots(cache):
        candidate_sources = sources
        cache_key = None
        if root != AGENTS_SKILLS / BACKUP_DIR_NAME:
            plugin, market = root.parent.name, root.parent.parent.name
            cache_key = f"{plugin}@{market}"
            candidate_sources = [source for source in sources if cache_key in source.plugins]
        repos = [source.repo for source in candidate_sources]
        for bucket in sorted(p for p in root.iterdir() if p.is_dir() and not p.is_symlink()):
            results.append(classify(bucket, repos, candidate_sources, cache_key))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Prune only reproducible sync backups")
    parser.add_argument(
        "--apply", action="store_true", help="delete the buckets proven redundant"
    )
    parser.add_argument("--json", action="store_true", help="emit JSON instead of a report")
    args = parser.parse_args()

    try:
        scope = cleanup_scope()
        base, cache, identity = scope
        if args.apply and (identity is None or not base.is_dir()):
            raise SYNC_OWNER["ManagedSourceError"]("cleanup requires an existing Claude configuration for the writer lock")
        managed = SYNC_OWNER["managed_source_snapshot"](base, require_enrolled=args.apply)
        repos = managed.repos if managed else [
            repo for _, repo in REGISTRY_REPOS if (repo / ".git").exists()
        ]
        if not repos:
            raise SYNC_OWNER["ManagedSourceError"]("no registry repositories found; refusing to judge anything")
        sources = [SYNC_OWNER["load_marketplace"](repo) for repo in repos]
        if managed is not None and tuple(src.name for src in sources) != managed.marketplaces:
            raise SYNC_OWNER["ManagedSourceError"]("managed marketplace identity changed while loading cleanup sources")
        guard = SYNC_OWNER["sync_lock"](base) if args.apply else nullcontext()
        with guard:
            SYNC_OWNER["recheck_managed_sources"](managed, base, require_enrolled=args.apply)
            if cleanup_scope() != scope:
                raise SYNC_OWNER["ManagedSourceError"]("cleanup configuration or cache changed while waiting for the lock")
            if args.apply and [SYNC_OWNER["load_marketplace"](repo) for repo in repos] != sources:
                raise SYNC_OWNER["ManagedSourceError"]("marketplace inventory changed before backup cleanup")
            results = plan_backups(sources, cache)
            redundant = [entry for entry in results if entry["redundant"]]
            kept = [entry for entry in results if not entry["redundant"]]
            removed = []
            if args.apply:
                SYNC_OWNER["recheck_managed_sources"](managed, base, require_enrolled=True)
                if cleanup_scope() != scope:
                    raise SYNC_OWNER["ManagedSourceError"]("cleanup configuration or cache changed before removal")
                for entry in redundant:
                    shutil.rmtree(entry["bucket"])
                    removed.append(entry["bucket"])
    except SYNC_OWNER["ManagedSourceError"] as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2

    if args.json:
        json.dump(
            {"redundant": redundant, "kept": kept, "removed": removed},
            sys.stdout,
            ensure_ascii=False,
            indent=2,
        )
        sys.stdout.write("\n")
        return 0

    print(f"== source-sync backups ({len(results)} bucket(s))")
    for entry in kept:
        print(f"\n[KEEP] {entry['bucket']}")
        print(f"  {len(entry['unique'])} of {entry['files']} entry or entries lack a source proof:")
        for name in entry["unique"][:5]:
            print(f"    {name}")
        if len(entry["unique"]) > 5:
            print(f"    … and {len(entry['unique']) - 5} more")
    for entry in redundant:
        verb = "removed" if args.apply else "reproducible"
        print(f"\n[{verb.upper()}] {entry['bucket']}  ({entry['files']} file(s))")
    if redundant and not args.apply:
        print("\nDry-run only. Re-run with --apply to delete the reproducible buckets.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
