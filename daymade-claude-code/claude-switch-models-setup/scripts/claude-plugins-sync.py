#!/usr/bin/env python3
"""
Claude Code multi-profile plugin sync (replaces the old fix-marketplace-paths.py).

WHY THIS EXISTS
---------------
Claude Code validates a marketplace's installLocation with `path.resolve()`, which
normalises a path string but does NOT resolve symlinks. The check is roughly:

    c = path.resolve(<CURRENT_CONFIG_DIR>/plugins/marketplaces)
    u = path.resolve(installLocation)
    if (u !== c && !u.startsWith(c + sep)) -> "corrupted installLocation"

Each profile runs with its own CLAUDE_CONFIG_DIR, so `c` is a DIFFERENT literal string
per profile (~/.claude/... vs ~/.claude-profiles/kimi/... vs ~/.claude-profiles/deepseek/...),
and none is a prefix of another. Therefore a single SHARED known_marketplaces.json can
never satisfy more than one profile at a time.

If you symlink the whole plugins/ dir across profiles (the naive "install once, share
everywhere" approach), every profile ends up pointing at ONE physical
known_marketplaces.json, and whichever profile last wrote it wins — every OTHER profile
plus the default config then reports "corrupted installLocation". (The old
fix-marketplace-paths.py made this worse, not better: it rewrote that shared file to one
profile's prefix on every launch.)

THE FIX (idempotent)
--------------------
- Marketplace CONTENT stays shared (plugins/marketplaces, cache, data, ...): one copy on
  disk, symlinked into each profile -> still "install once, all profiles see it".
- known_marketplaces.json becomes PER-PROFILE and independent: each profile's copy stores
  installLocation with ITS OWN config-dir prefix, so each profile validates against itself
  and never corrupts.

Each ~/.claude-profiles/<p>/plugins becomes a REAL directory:
    marketplaces -> symlink ~/.claude/plugins/marketplaces   (shared content)
    cache        -> symlink ~/.claude/plugins/cache          (shared content)
    installed_plugins.json -> symlink ~/.claude/plugins/installed_plugins.json
    ... every other item -> symlink ~/.claude/plugins/<item>
    known_marketplaces.json  = independent real file (this profile's prefix)

~/.claude (the default profile / real plugins store) is never restructured; only its
known_marketplaces.json is canonicalised to the ~/.claude prefix.

The same launch-time sync also mirrors `enabledPlugins` from ~/.claude/settings.json
into every profile's settings.json. Claude Code treats enabled plugin state as
config-dir-local, so sharing the cache is not enough: without this mirror, Kimi/GLM/etc.
see the files but silently don't load most skills.

ADOPTION (the write-back half of the mirror; added after the 2026-09-03 loss incident)
------------------------
`claude plugin install/enable` writes enabledPlugins keys into the ACTIVE profile's
settings.json only — main never learns the key, so the replace-style mirror above then
wipes it from every profile (and eventually from the active one too). Every "my skills
disappeared" report traced back to this. The sync therefore ADOPTS first: before
mirroring, each active profile's enabledPlugins is scanned for keys main lacks; keys whose
value is consistent across profiles are written back into main's settings.json (atomic,
other keys preserved), then mirrored everywhere. Keys whose value CONFLICTS across
profiles are not adopted and are preserved per-profile until resolved manually —
never silently overwritten.

UNINSTALL & ARCHIVE SAFETY
--------------------------
When <base>/plugins/installed_plugins.json exists, adoption and per-profile conflict
preservation are gated on it: only keys currently installed in the shared registry are
eligible to be adopted back into main or preserved per-profile. Keys absent from both
main's enabledPlugins and installed_plugins.json (for example after `claude plugin
uninstall` on main, or a ghost-enable in a profile) are NOT adopted back into main and
are pruned from sibling profiles instead of resurrecting the uninstalled plugin. Main-
owned keys in <base>/settings.json remain authoritative. If installed_plugins.json does
not exist yet (fresh setup), legacy adoption/preservation applies; if it exists but is
unreadable or malformed, the sync fails closed (exit 2) without writing. Dot-prefixed
directories under PROFILES_DIR (such as .archived-profiles) are skipped everywhere,
matching sync-profile-settings.py.

Usage:
    python3 claude-plugins-sync.py            # apply
    python3 claude-plugins-sync.py --dry-run  # preview

Run automatically by claude-profile() at init and launch. Safe to run any time.

Env overrides (match claude-profiles.sh):
    CLAUDE_BASE_DIR       default ~/.claude
    CLAUDE_PROFILES_DIR   default ~/.claude-profiles
"""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import stat
import sys
import time
from contextlib import contextmanager
from pathlib import Path

BASE = Path(os.environ.get("CLAUDE_BASE_DIR", str(Path.home() / ".claude")))
BASE_PLUGINS = BASE / "plugins"
PROFILES_DIR = Path(os.environ.get("CLAUDE_PROFILES_DIR", str(Path.home() / ".claude-profiles")))
KM = "known_marketplaces.json"
INSTALLED_PLUGINS = "installed_plugins.json"
SETTINGS = "settings.json"
MARKER = "/plugins/marketplaces/"
MIGRATE_REAL_SHARED_ITEMS = {"installed_plugins.json", "plugin-catalog-cache.json"}
SYNC_LOCK_NAME = ".daymade-skill-sync.lock"
SYNC_LOCK_TIMEOUT_SECONDS = 120

DRY = "--dry-run" in sys.argv or "-n" in sys.argv


def log(*a):
    print(*a)


def err(*a):
    print(*a, file=sys.stderr)


def process_alive(pid: int) -> bool | None:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return None


def lock_owner(lock_dir: Path):
    """Return a stable directory/PID binding; missing or unreadable is unknown."""
    try:
        before = lock_dir.lstat()
        marker = lock_dir / "pid"
        proof = marker.lstat()
        if (not stat.S_ISDIR(before.st_mode) or before.st_uid != os.getuid()
                or set(p.name for p in lock_dir.iterdir()) != {"pid"}
                or not stat.S_ISREG(proof.st_mode) or proof.st_nlink != 1
                or proof.st_uid != os.getuid()):
            return None
        text = marker.read_text(encoding="utf-8").strip()
        after = lock_dir.lstat()
        if ((before.st_dev, before.st_ino) != (after.st_dev, after.st_ino)
                or not text.isascii() or not text.isdecimal() or int(text) <= 0):
            return None
        return (before.st_dev, before.st_ino), int(text)
    except (OSError, UnicodeError, ValueError):
        return None


@contextmanager
def sync_lock():
    # Retain the directory/PID marker for older helpers. The stable kernel lock
    # serializes recovery and release between the current pair of sync helpers.
    lock_dir = BASE / SYNC_LOCK_NAME
    guard = BASE / (SYNC_LOCK_NAME + ".guard")
    start = time.monotonic()
    fd = os.open(guard, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    acquired = None
    try:
        proof = os.fstat(fd)
        if (not stat.S_ISREG(proof.st_mode) or proof.st_nlink != 1
                or proof.st_uid != os.getuid() or proof.st_mode & 0o077):
            raise RuntimeError(f"sync guard must be a private regular file: {guard}")
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() - start >= SYNC_LOCK_TIMEOUT_SECONDS:
                    raise TimeoutError(f"timed out waiting for sync lock: {lock_dir}")
                time.sleep(0.2)
        visible = guard.lstat()
        if (visible.st_dev, visible.st_ino) != (proof.st_dev, proof.st_ino):
            raise RuntimeError(f"sync guard changed while waiting: {guard}")
        while True:
            try:
                lock_dir.mkdir(mode=0o700)
                (lock_dir / "pid").write_text(str(os.getpid()), encoding="utf-8")
                acquired = lock_owner(lock_dir)
                if acquired is None:
                    raise RuntimeError(f"sync lock identity unavailable: {lock_dir}")
                break
            except FileExistsError:
                owner = lock_owner(lock_dir)
                if owner is not None and process_alive(owner[1]) is False:
                    if lock_owner(lock_dir) == owner:
                        shutil.rmtree(lock_dir)
                        continue
                if time.monotonic() - start >= SYNC_LOCK_TIMEOUT_SECONDS:
                    raise TimeoutError(f"timed out waiting for sync lock: {lock_dir}")
                time.sleep(0.2)
        yield
    finally:
        try:
            if acquired is not None:
                if lock_owner(lock_dir) != acquired or set(p.name for p in lock_dir.iterdir()) != {"pid"}:
                    raise RuntimeError(f"sync lock changed; retained: {lock_dir}")
                shutil.rmtree(lock_dir)
        finally:
            os.close(fd)

def shared_item_names():
    """Items under <base>/plugins to share (symlink) into each profile.
    Excludes the per-profile known_marketplaces.json and any *.bak* / pre-sync backups."""
    names = []
    for entry in os.scandir(BASE_PLUGINS):
        if entry.name == KM:
            continue
        if ".bak" in entry.name or entry.name.startswith("plugins.pre-sync-"):
            continue
        if entry.name == SYNC_LOCK_NAME:  # legacy lock residue from older versions
            continue
        names.append(entry.name)
    return names


def _iter_profile_dirs(target: str | None = None):
    """Yield active profile directories under PROFILES_DIR.

    Skips non-directories, hidden dot-prefixed entries (such as .archived-profiles,
    matching sync-profile-settings.py), and BASE itself. When target is set
    (--profile <name>), yields only that active profile directory.
    """
    if not PROFILES_DIR.is_dir():
        return
    for profile_dir in sorted(PROFILES_DIR.iterdir()):
        if not profile_dir.is_dir() or profile_dir.name.startswith(".") or profile_dir == BASE:
            continue
        if target and profile_dir.name != target:
            continue
        yield profile_dir


def _merge_entries(entries: dict, d):
    if isinstance(d, dict):
        for name, entry in d.items():
            if name not in entries and isinstance(entry, dict):
                entries[name] = entry


def collect_canonical():
    """Union of marketplace entries across default + all profiles (default wins on conflict).
    Captured BEFORE any restructuring so independent profile JSONs aren't lost.
    installLocation in the templates is irrelevant: it is rewritten per target below.

    BY DESIGN the marketplace SET is unified across profiles (install once -> every profile
    sees it). A consequence: a marketplace removed from one profile is re-added from the
    union on the next sync. Per-profile *different* marketplace sets are intentionally not
    supported — that matches the "install once, shared everywhere" goal of this setup.

    The default (~/.claude) KM is AUTHORITATIVE and REQUIRED to parse — a read/parse error
    propagates (NO silent fallback). Otherwise we would build a partial union and then
    overwrite the default file with it, silently dropping the user's marketplaces. Profile
    KMs are only supplementary, so an unreadable one is tolerated."""
    entries = {}
    # default: let JSONDecodeError/OSError propagate (caller refuses to write on failure)
    with open(BASE_PLUGINS / KM, encoding="utf-8") as fh:
        canonical = json.load(fh)
    if (not isinstance(canonical, dict)
            or any(not isinstance(entry, dict) for entry in canonical.values())):
        raise ValueError(f"{BASE_PLUGINS / KM}: expected a marketplace object with object entries")
    _merge_entries(entries, canonical)
    # profiles: supplementary — tolerate unreadable ones
    for pd in _iter_profile_dirs():
        f = pd / "plugins" / KM
        if not f.exists():
            continue
        try:
            with open(f, encoding="utf-8") as fh:
                _merge_entries(entries, json.load(fh))
        except (json.JSONDecodeError, OSError):
            continue
    return entries


def is_new_structure(plugins: Path) -> bool:
    """True if plugins is already the per-profile structure: a REAL dir (not a symlink)
    holding a REAL per-profile known_marketplaces.json. We deliberately do NOT require a
    `marketplaces` symlink: a user with no installed marketplaces has no marketplaces/ in
    the base store, so requiring it would mis-classify an already-migrated profile as 'old'
    on every launch and re-rename it into a fresh pre-sync backup forever (unbounded growth)."""
    if plugins.is_symlink() or not plugins.is_dir():
        return False
    km = plugins / KM
    return km.is_file() and not km.is_symlink()


def ensure_structure(profile_dir: Path):
    """Make profile_dir/plugins the per-profile structure. Safe & idempotent.
    NEVER touches <base> (the real store)."""
    plugins = profile_dir / "plugins"
    name = profile_dir.name

    if plugins.is_symlink():
        # Old whole-dir symlink -> remove the LINK only (never the target / real store).
        tgt = os.readlink(plugins)
        log(f"  [{name}] migrate: old symlink plugins -> {tgt} (removing link)")
        if not DRY:
            plugins.unlink()
    elif plugins.is_dir() and not is_new_structure(plugins):
        # Old real dir residue -> rename to backup, never delete.
        bak = profile_dir / f"plugins.pre-sync-{time.strftime('%Y%m%d-%H%M%S')}"
        log(f"  [{name}] migrate: old real plugins dir -> backup {bak.name}")
        if not DRY:
            plugins.rename(bak)
    elif is_new_structure(plugins):
        log(f"  [{name}] already new structure (refreshing content symlinks)")

    if not DRY:
        plugins.mkdir(parents=True, exist_ok=True)

    for item in shared_item_names():
        link = plugins / item
        src = BASE_PLUGINS / item
        if DRY:
            if not (link.is_symlink() or link.exists()):
                log(f"      + symlink {item}")
            elif link.exists() and not link.is_symlink() and item in MIGRATE_REAL_SHARED_ITEMS:
                log(f"      ~ would migrate real {item} -> backup, then symlink")
            continue
        if link.is_symlink():
            if os.readlink(link) != str(src):
                link.unlink()
                link.symlink_to(src)
        elif link.exists():
            if item in MIGRATE_REAL_SHARED_ITEMS:
                bak = plugins / f"{item}.pre-sync-{time.strftime('%Y%m%d-%H%M%S')}"
                log(f"      ~ migrate real {item} -> {bak.name}")
                link.rename(bak)
                link.symlink_to(src)
            else:
                log(f"      ! {item} is a real file/dir (unexpected) — left as-is for manual review")
        else:
            link.symlink_to(src)

    # Prune stale links whose base-store source disappeared (e.g. a marketplace removed
    # from ~/.claude/plugins): an orphaned symlink into the base store would otherwise
    # linger in every profile and trip claude-profiles-doctor's broken-symlink check.
    if not DRY:
        for entry in os.scandir(plugins):
            if entry.name == KM:
                continue
            if entry.is_symlink() and not os.path.exists(entry.path):  # dangling (target gone)
                if os.readlink(entry.path).startswith(str(BASE_PLUGINS)):
                    os.unlink(entry.path)
                    log(f"      - pruned dangling symlink {entry.name}")


def rewrite_loc(loc: str, target_marketplaces: str) -> str:
    """Repoint a .../plugins/marketplaces/<suffix> installLocation to this target.
    Directory-source marketplaces (no /plugins/marketplaces/ segment) are returned unchanged."""
    i = loc.find(MARKER)
    if i == -1:
        return loc
    suffix = loc[i + len(MARKER):]
    return f"{target_marketplaces}/{suffix}"


def write_profile_json(config_dir: Path, canonical: dict):
    """Write config_dir/plugins/known_marketplaces.json with this config dir's own prefix."""
    plugins = config_dir / "plugins"
    target_mk = str(plugins / "marketplaces")
    data = {}
    for name, entry in canonical.items():
        e = json.loads(json.dumps(entry))  # deep copy
        if "installLocation" in e:
            e["installLocation"] = rewrite_loc(e["installLocation"], target_mk)
        data[name] = e
    out = plugins / KM
    if DRY:
        log(f"  [{config_dir.name}] would write {len(data)} marketplaces -> {out}")
        return
    tmp = out.with_name(f"{out.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, out)  # atomic — concurrent launches never see a half-written file


def read_default_enabled_plugins():
    """Read the default profile's enabledPlugins map.

    This is required state, not a best-effort convenience. If the default settings file
    is unreadable or malformed, refuse to sync rather than partially rewriting profile
    settings and making plugin visibility drift harder to reason about.
    """
    settings_path = BASE / SETTINGS
    with open(settings_path, encoding="utf-8") as fh:
        settings = json.load(fh)
    if not isinstance(settings, dict):
        raise ValueError(f"{settings_path}: settings root must be an object")
    enabled = settings.get("enabledPlugins")
    if enabled is None:
        enabled = {}
    if not isinstance(enabled, dict):
        raise ValueError(f"{settings_path}: enabledPlugins must be an object")
    return enabled


def read_installed_plugin_ids() -> set[str] | None:
    """Read currently installed plugin IDs from <base>/plugins/installed_plugins.json.

    Returns None only when the registry file genuinely does not exist (fresh setup with
    no installed plugins), preserving legacy adoption/preservation behavior. If the path
    exists (including as a dangling symlink) but cannot be read or violates the expected
    schema, raises OSError / JSONDecodeError / ValueError so the caller fails closed
    rather than pruning or resurrecting enabledPlugins from partial state.
    """
    installed_path = BASE_PLUGINS / INSTALLED_PLUGINS
    try:
        os.lstat(installed_path)
    except FileNotFoundError:
        return None
    with open(installed_path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"{installed_path}: root must be an object")
    plugins = data.get("plugins")
    if not isinstance(plugins, dict):
        raise ValueError(f"{installed_path}: plugins must be an object")
    installed: set[str] = set()
    for plugin_id, records in plugins.items():
        if not isinstance(plugin_id, str):
            raise ValueError(f"{installed_path}: plugin key must be a string")
        if isinstance(records, list):
            if any(not isinstance(item, dict) for item in records):
                raise ValueError(f"{installed_path}: plugin {plugin_id!r} records must be objects")
            if records:
                installed.add(plugin_id)
        elif isinstance(records, dict):
            if records:
                installed.add(plugin_id)
        else:
            raise ValueError(f"{installed_path}: plugin {plugin_id!r} must be a list or object")
    return installed


def _iter_profile_settings(skip: str | None):
    """Yield (profile_dir, parsed settings.json) for every readable active profile.

    Malformed/unreadable profile settings are tolerated (skip + warn) — same posture as
    collect_canonical() toward profile known_marketplaces.json. Hidden dot-directories
    and the default profile are excluded via _iter_profile_dirs(); `skip` optionally
    narrows to one profile name (--profile)."""
    for profile_dir in _iter_profile_dirs(skip):
        f = profile_dir / SETTINGS
        if not f.exists():
            continue
        try:
            with open(f, encoding="utf-8") as fh:
                settings = json.load(fh)
        except (json.JSONDecodeError, OSError) as e:
            err(f"WARNING: {f} unreadable ({e}); skipping it for adoption scan")
            continue
        if not isinstance(settings, dict):
            err(f"WARNING: {f}: settings root is not an object; skipping it for adoption scan")
            continue
        yield profile_dir, settings


def adopt_profile_only_enabled_keys(
    default_enabled: dict,
    skip: str | None,
    installed_ids: set[str] | None = None,
) -> bool:
    """Write back enabledPlugins keys that only profile settings contain (main lacks).

    `claude plugin install/enable` writes into the ACTIVE profile's settings.json only;
    the replace-style mirror would then erase those keys from every profile. Adoption
    closes that hole. When `installed_ids` is provided (from installed_plugins.json),
    only currently installed plugin IDs are eligible — uninstalled orphan keys are
    skipped rather than resurrected into main (and pruned from sibling profiles by
    write_profile_settings). A key is adopted only when its value is IDENTICAL in every
    profile that has it; conflicting keys are left alone (and preserved per-profile by
    write_profile_settings) so an explicit enable/disable is never silently overwritten.
    Returns True when main's settings.json was rewritten. No-ops in --dry-run."""
    observed = {}  # key -> {value: [profile names]}  (value order-independent)
    skipped_uninstalled: set[str] = set()
    for _pd, settings in _iter_profile_settings(skip):
        enabled = settings.get("enabledPlugins")
        if enabled is None:
            continue
        if not isinstance(enabled, dict):
            err(f"WARNING: {_pd / SETTINGS}: enabledPlugins is not an object; adoption scan skipped for it")
            continue
        for key, value in enabled.items():
            if key in default_enabled:
                continue  # main already owns the key; main wins (existing merge rule)
            if installed_ids is not None and key not in installed_ids:
                skipped_uninstalled.add(key)
                continue  # uninstalled/ghost plugin -> do not resurrect into main
            observed.setdefault(key, {}).setdefault(bool(value), []).append(_pd.name)

    if skipped_uninstalled:
        verb = "would skip" if DRY else "skipped"
        log(
            f"  [default] {verb} {len(skipped_uninstalled)} uninstalled profile-only "
            f"enabledPlugins key(s): {', '.join(sorted(skipped_uninstalled))}"
        )

    adopted, conflicts = [], []
    for key, by_value in observed.items():
        if len(by_value) == 1:
            value = next(iter(by_value))
            default_enabled[key] = value
            adopted.append(f"{key}={value}")
        else:
            conflicts.append(key)
            err(
                f"WARNING: enabledPlugins key {key!r} has conflicting values across profiles "
                f"({ {v: names for v, names in by_value.items()} }); NOT adopted — resolve by "
                "setting it in the default settings.json, then re-run."
            )
    if DRY:
        for a in adopted:
            log(f"  [default] would adopt profile-only key {a}")
        return False
    if not adopted:
        return False
    return _write_default_enabled_plugins(default_enabled, adopted)


def _write_default_enabled_plugins(default_enabled: dict, adopted: list) -> bool:
    """Atomically rewrite <base>/settings.json with the adopted enabledPlugins map,
    preserving every other key. Caller guarantees something actually changed."""
    settings_path = BASE / SETTINGS
    with open(settings_path, encoding="utf-8") as fh:
        settings = json.load(fh)
    if not isinstance(settings, dict):
        raise ValueError(f"{settings_path}: settings root must be an object")
    settings["enabledPlugins"] = json.loads(json.dumps(default_enabled))
    tmp = settings_path.with_name(f"{settings_path.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(settings, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, settings_path)
    log(f"  [default] adopted {len(adopted)} profile-only enabledPlugins key(s): {', '.join(adopted)}")
    return True


def write_profile_settings(
    config_dir: Path,
    default_enabled: dict,
    installed_ids: set[str] | None = None,
):
    """Mirror default enabledPlugins into a profile settings.json, preserving other keys.

    Key-level semantics: the default map is the BASE, and this profile's own enabledPlugins
    keys that main lacks are PRESERVED only when they remain installed (or when
    `installed_ids` is None because installed_plugins.json does not exist yet). Those
    survivors are the installed keys whose values conflict across profiles
    (adopt_profile_only_enabled_keys skips them with a warning), so an explicit per-profile
    enable/disable is never silently overwritten — the profile keeps its value and the
    conflict warning keeps firing every run until the key is resolved into main's
    settings.json. Keys absent from both main and `installed_ids` are pruned so an
    uninstalled plugin cannot linger in sibling profiles and trigger reinstall on launch."""
    if config_dir == BASE:
        return
    out = config_dir / SETTINGS
    if out.exists():
        try:
            with open(out, encoding="utf-8") as fh:
                settings = json.load(fh)
        except (json.JSONDecodeError, OSError) as e:
            # Same posture as the adoption scan: skip the broken profile with a warning
            # instead of letting one bad file crash the whole sync pass.
            err(f"WARNING: {out} unreadable ({e}); skipping enabledPlugins mirror for this profile")
            return
    else:
        settings = {}
    if not isinstance(settings, dict):
        raise ValueError(f"{out}: settings root must be an object")

    current = settings.get("enabledPlugins")
    if not isinstance(current, dict):
        current = {}
    merged = dict(default_enabled)
    pruned = []
    for key, value in current.items():
        if key not in merged:
            if installed_ids is None or key in installed_ids:
                merged[key] = value  # profile-only survivor (conflicting key): keep per-profile value
            else:
                pruned.append(key)

    if current == merged:
        return

    settings["enabledPlugins"] = merged
    prune_note = f", pruned {len(pruned)} uninstalled: {', '.join(sorted(pruned))}" if pruned else ""
    if DRY:
        log(f"  [{config_dir.name}] would mirror enabledPlugins ({len(merged)} entries{prune_note})")
        return

    tmp = out.with_name(f"{out.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(settings, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, out)
    log(f"  [{config_dir.name}] mirrored enabledPlugins ({len(merged)} entries{prune_note})")


def _target_profile():
    """Optional `--profile <name>` limits structure+write to that ONE profile (used at
    launch — only the profile being started needs syncing, which also shrinks the
    concurrent-write surface). Without it, all profiles are synced (init)."""
    argv = sys.argv
    for i, a in enumerate(argv):
        if a == "--profile" and i + 1 < len(argv):
            return argv[i + 1]
    return None


def main():
    with sync_lock():
        return _main_locked()


def _main_locked():
    if not (BASE_PLUGINS / KM).exists():
        log(f"No canonical {KM} at {BASE_PLUGINS}; nothing to do.")
        return 0

    try:
        canonical = collect_canonical()
    except (json.JSONDecodeError, OSError, ValueError) as e:
        # NO FALLBACK: refuse to sync rather than overwrite the default KM with a partial set.
        err(f"ERROR: default {KM} unreadable ({e}); refusing to sync. Fix/restore it first.")
        return 2
    try:
        default_enabled = read_default_enabled_plugins()
    except (json.JSONDecodeError, OSError, ValueError) as e:
        err(f"ERROR: default {SETTINGS} unreadable ({e}); refusing to sync. Fix/restore it first.")
        return 2
    try:
        installed_ids = read_installed_plugin_ids()
    except (json.JSONDecodeError, OSError, ValueError) as e:
        err(f"ERROR: default {INSTALLED_PLUGINS} unreadable ({e}); refusing to sync. Fix/restore it first.")
        return 2
    log(f"canonical: {len(canonical)} marketplace(s) (union of default + profiles)")

    # 0) adoption: bring installed profile-only enabledPlugins keys back into main BEFORE
    #    mirroring, so a `claude plugin install` done inside any profile survives the mirror
    #    instead of being wiped from every profile, while uninstalled orphan keys are skipped
    #    here and pruned from sibling profiles below. Mutates default_enabled in place.
    target = _target_profile()
    adopt_profile_only_enabled_keys(default_enabled, target, installed_ids)

    # 1) default (~/.claude): canonicalise its JSON only, never restructure the real store.
    write_profile_json(BASE, canonical)
    log(f"  [default] synced {BASE_PLUGINS / KM}")

    # 2) profiles: ensure structure + write own JSON (one if --profile given, else all).
    for profile_dir in _iter_profile_dirs(target):
        ensure_structure(profile_dir)
        write_profile_json(profile_dir, canonical)
        write_profile_settings(profile_dir, default_enabled, installed_ids)

    log("Done." + (" (dry-run)" if DRY else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
