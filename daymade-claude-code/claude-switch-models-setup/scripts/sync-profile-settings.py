#!/usr/bin/env python3
"""Converge Claude Code profile settings.json onto the main profile's.

Goal (2026-07-18, user directive): except for the model/provider, every
profile supports the same functionality as the main (official) profile —
same hooks, marketplaces, plugin set, env feature flags, permissions and
behavior preferences. The plugin STATE is already shared via symlinks
(plugins/{cache,data,installed_plugins.json}); this script converges the
CONFIG layer (settings.json), which is per-profile by design and had fully
drifted (9/9 profiles had zero hooks, 7/9 had zero marketplaces, all had
no env feature flags).

Two denylists define the identity boundary — these are NEVER synced:

1. DENYLIST top-level keys: the profile's provider identity (`model`).
2. ENV_KEY_DENYLIST env vars: provider-routing and Anthropic-native
   isolation flags. Provider routing lives in ~/.claude/settings/<name>.json
   (ANTHROPIC_MODEL / BASE_URL / AUTH_TOKEN per window), and third-party
   profiles deliberately run ENABLE_TOOL_SEARCH=false plus DISABLE_* flags
   because those features are Anthropic-native and fail with 400s against
   third-party endpoints. Syncing main's values over them breaks the
   isolation the profiles were built for — parity means "everything that
   CAN work there", not "smear Anthropic-only flags everywhere".

Merge rule: every key present in main's settings.json overwrites the
profile's, except denylisted ones; `env` converges both ways for non-identity
keys — main's keys overwrite the profile's, and a non-identity key main no
longer carries is DELETED from the profile. Identity keys are exempt: main
never carries them, so their absence from main is not evidence of deletion.
Deletion propagation landed 2026-09-24 — before it, `env` was additive-only,
so three tokens removed from main's env survived in all 15 profile files and
had to be cleared by hand (sync's own merge would never converge them).
Profile-only TOP-LEVEL keys (absent from main) are
PRESERVED — sync is additive at the top level and never deletes them;
--check lists them so drift stays visible. Nested collections inside a
key main also has (permissions.allow, enabledPlugins, ...) are NOT
preserved item-by-item: the whole key converges to main's value, and any
profile-only nested entries dropped that way are listed (detail under
--check, count on write) so the loss is visible, never silent.

--- Layer 2: per-profile `.claude.json` behavior keys (added 2026-08-17) ---

settings.json is not the only per-profile config layer. Claude Code also
keeps a `<config-dir>/.claude.json` per profile (`~/.claude.json` for the
main one), and a handful of BEHAVIOR settings live only there — e.g.
`workflowSizeGuideline`. On 2026-08-17 that key was set to "small" on the
main profile while 10/11 third-party profiles had no copy at all; a Kimi
session then fanned a Dynamic Workflow out to 30+ agents with no size
guidance in its system prompt. So this script ALSO converges the behavior
slice of each profile's `.claude.json`.

That file mixes three kinds of keys, and the classifier — not a hand
maintained full list — is the safety mechanism, because new keys appear
with every Claude Code release and a whitelist of "known behavior keys"
alone would silently miss the next one:

1. BEHAVIOR_KEYS (explicit allowlist) — synced main -> profile.
2. State keys (is_state_key(): prefixes/substrings/exact names) — per-
   profile runtime state, caches, counters, migration flags, identity and
   credentials. NEVER synced; syncing them would smear one profile's
   session state or account identity onto another.
3. Everything else is GRAY: if main and a profile differ on a gray key,
   the drift is REPORTED (never auto-written) — one line per drifted key
   per run, until a human classifies it: move it into BEHAVIOR_KEYS,
   teach is_state_key() its pattern, or park it in GRAY_ACKNOWLEDGED
   with a reason. This is the tripwire that surfaces the next
   `workflowSizeGuideline` the day it appears, instead of after the
   next incident.

Write-safety for this layer, measured before shipping (2026-08-17): a
marker key written into an ACTIVE profile's `.claude.json` survived 30+
minutes of the running harness rewriting the file — writes are merged,
not full-file clobbers, and SessionStart re-runs make the sync convergent
regardless. Backup + atomic replace + post-write validation apply here
too; the main profile's own `.claude.json` is never written (it is the
SSOT), and a profile missing `.claude.json` is skipped, never created.

Modes — the flag set selects write-vs-audit and strict-vs-lenient, and nothing
else. Scope is EVERY profile in all of them:
  (no args)   SessionStart mode — converge every profile under
              ~/.claude-profiles/* plus $CLAUDE_CONFIG_DIR. Silent when
              converged; one line per profile per layer when it synced.
              Never blocks the session: a corrupt main aborts convergence
              with exit 0, an unreadable profile is reported and skipped, and
              an unexpected exception prints a traceback and still exits 0.
  --all       same scope, same writes; human-run, so it is strict — a corrupt
              main exits 2, and so does a profile that could not be read (a
              strict mode exits 2 so an audit cannot claim to have covered
              profiles it never reached). Kept as the explicit form the docs
              tell you to run after a manual settings edit — it is no longer
              what makes a run cover every profile.
  --check     audit every profile, write nothing; exit 1 when drifted, exit 2
              when a main file is corrupt (a corrupt main reads as empty and
              would otherwise fake-green the audit) or a profile could not be
              read. `--check --all` is the same audit.

Scope used to mean "the profile this session happens to live in" for the
argument-free call, and nothing ran `--all` on a schedule — so a hook added to
the main profile only reached the profiles that had started a session since.
Measured 2026-09-19: `llm-entry-guard` registered on 4/14 profiles, three more
hooks on 5-6/14, and no output anywhere naming the gap. The default is
therefore "converge everything": the next profile to start a session carries
the backlog for every profile that had not.

Three things make that default safe to have, and each one used to be derived
from `interactive = bool(args)` or from the single-profile scope:
1. Scope is not a flag. Adding a scope flag can never again silently widen or
   narrow what a SessionStart run touches.
2. Strictness is not a flag count. `--all` — a human asking for wider coverage
   — also used to switch on "exit 2 on a corrupt main", which is exactly why
   "just add `--all` to the hook command" is not the fix: it would turn a
   corrupt main file into a blocked session. Each mode now declares its own
   strictness, and an unlisted flag set is refused rather than falling through.
3. The two blast radii a single-profile scope had kept local are closed: one
   malformed profile can no longer cancel the run for the others, and
   $CLAUDE_CONFIG_DIR is unioned in only when it already looks like a profile
   (an unset value resolves to the cwd, and the settings layer creates files).

Asymmetry worth knowing when maintaining this: the settings.json layer
CREATES a profile's settings.json if missing (pure config, harmless), while
the .claude.json layer SKIPS a missing file (the harness creates it on first
launch, and it carries identity/session state a sync must not fabricate).
Also, every mode converges every profile under PROFILES_ROOT and unions in
$CLAUDE_CONFIG_DIR when it already carries a config file — that file is what
keeps an unset variable from resolving to the cwd and having a settings.json
fabricated into it.

⚠️ NEVER run this script with a synthetic CLAUDE_MAIN_CONFIG_DIR while
CLAUDE_PROFILES_ROOT or $CLAUDE_CONFIG_DIR still reaches a real profile. The
union scope then converges that real profile toward the fake main: its whole
`hooks` object is replaced by whatever the fake main holds and its `env` gains
the fake main's keys, so every guard registered there stops firing. The run does
name `hooks` among the keys it synced (and, when the overwrite drops
profile-only entries, reports how many), so it reads as routine convergence —
nothing says guards are gone.
All three variables must point at synthetic, disposable directories together;
a synthetic main alone is not safe.

Before a manual run, `echo "$CLAUDE_MAIN_CONFIG_DIR" "$CLAUDE_PROFILES_ROOT"
"$CLAUDE_CONFIG_DIR"`. An unset CLAUDE_PROFILES_ROOT is not a green light: it
defaults to the real ~/.claude-profiles, so every real profile converges. Test
fixtures must build the subprocess env from a scrubbed base, not from the live
one: `env -u CLAUDE_CONFIG_DIR -u CLAUDE_MAIN_CONFIG_DIR
-u CLAUDE_PROFILES_ROOT …`. A shell profile sets these variables, and `unset`
inside a script does not reliably reach a child process.

To decide whether a run wrote anything, compare the target profile's
settings.json SIZE AND BYTES. `.sync-backup` is written with shutil.copy2,
which preserves the source mtime — an old backup timestamp therefore proves
nothing about whether a write happened.

Backup: before each write, target is copied to <file>.sync-backup
(single rolling file, chmod 600 regardless of source permissions); writes
are atomic (tmp + os.replace) and validated.
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HOME = Path.home()
MAIN_DIR = Path(os.environ.get("CLAUDE_MAIN_CONFIG_DIR", str(HOME / ".claude")))
PROFILES_ROOT = Path(os.environ.get("CLAUDE_PROFILES_ROOT", str(HOME / ".claude-profiles")))
# Profile identity keys: `model` is the whole point of profiles; `advisorModel`
# is Anthropic-model routing — third-party endpoints don't serve its literal
# value (e.g. "fable"), same isolation class as CLAUDE_CODE_SUBAGENT_MODEL.
DENYLIST = {"model", "advisorModel"}
BACKUP_SUFFIX = ".sync-backup"

# The harness's per-config state file lives at an ASYMMETRIC path (verified
# on disk 2026-08-17): the main profile's is `~/.claude.json` (sibling of
# the config dir), while each third-party profile's is INSIDE its config
# dir (`~/.claude-profiles/<name>/.claude.json`). A stale pre-migration
# copy at `~/.claude/.claude.json` (April) is NOT the live file.
MAIN_JSON = MAIN_DIR.parent / f"{MAIN_DIR.name}.json"

# ---------------------------------------------------------------------------
# Layer 2: `.claude.json` behavior-key convergence.
#
# BEHAVIOR_KEYS is an ALLOWLIST of confirmed behavior settings — keys whose
# value a user sets once and expects everywhere. Each entry must carry a
# one-line reason so future classifiers can re-derive the intent.
# Calibrated against the live key census on 2026-08-17: main's file held
# 102 keys, classified 7 behavior / 91 state / 4 acknowledged-gray /
# 0 unclassified (reproduce: classify every top-level key of ~/.claude.json
# with BEHAVIOR_KEYS + is_state_key() + GRAY_ACKNOWLEDGED).
# ---------------------------------------------------------------------------
BEHAVIOR_KEYS = {
    # Workflow fan-out scale guidance injected into the system prompt; absent
    # in 10/11 profiles on 2026-08-17 and a Kimi session fanned one Dynamic
    # Workflow out to 30+ agents with no constraint.
    "workflowSizeGuideline",
    # Pure UI / interaction preferences with identical meaning per profile:
    "agentPushNotifEnabled",   # push notification when an agent needs input
    "preferredNotifChannel",   # notification sink (e.g. ghostty)
    "showSpinnerTree",         # spinner rendering style
    "fleetViewGroupMode",      # agent fleet view grouping
    "prStatusFooterEnabled",   # PR status in the footer
    "deepLinkTerminal",        # terminal for deep links
    "showExpandedTodos",       # todo list expanded/collapsed display (bool, 2026-09-13)
    # MCP server registry. Tooling, not identity: the 2026-07-18 directive
    # ("same functionality as main except model/provider") covers it, and a
    # server registered once should be callable from every profile. It sat in
    # STATE_EXACT beside userID/oauthAccount until 2026-09-18, which was a
    # category error -- those name WHO a profile is, this names what it can
    # call. All profiles live under one $HOME as one OS user, so propagating a
    # server's env keys crosses no trust boundary. Merged, not replaced: see
    # MERGE_KEYS.
    "mcpServers",
}

# Behavior keys whose value is a MAPPING of independent entries. Main's entries
# propagate, but an entry only this profile has is KEPT. Plain replacement would
# silently delete a server registered in one profile only -- and unlike Layer 1,
# Layer 2 has no "dropped nested entries" report to make that loss visible.
MERGE_KEYS = {"mcpServers"}

# Keys a sync must NEVER touch: per-profile runtime state, caches, counters,
# migration/one-shot flags, identity and credentials. Patterns first, exact
# names for the irregular ones. Syncing these would smear one profile's
# session state — or the main profile's account identity — onto another.
#
# Known blind spot (accepted, fail-safe direction): the substring patterns
# (last/tip/count/seen/usage/token/...) can also match a FUTURE behavior key
# whose name happens to contain one (e.g. a hypothetical `showUsageFooter`).
# Such a key is then silently never synced AND never tripwire-reported. The
# failure direction is safe (no state smearing), and the backstop is a
# periodic manual census — classify every top-level key of ~/.claude.json
# with the three buckets and eyeball the state bucket for preference-looking
# names. Widening the tripwire to cover these would fire on healthy state
# keys constantly (hasUsedStash et al.) and train the report into noise.
STATE_EXACT = {
    "projects", "userID", "machineID", "oauthAccount",
    "companion", "chromeExtension", "githubRepoPaths", "replBridgePlaceholders",
    "claudeAiMcpEverConnected", "claudeCodeFirstTokenDate", "firstStartTime",
    # Which MCP servers this profile has already shown the "needs authentication"
    # notice for. Same family as seenNotifications: syncing it would mark the
    # notice as delivered in a profile that never showed it, suppressing the one
    # prompt that tells you an OAuth server is unauthorized (2026-09-18).
    "mcpNeedsAuthNoticed",
    "installMethod", "officialMarketplaceAutoInstallAttempted",
    "officialMarketplaceAutoInstalled", "autoUpdatesProtectedForNative",
    "penguinModeOrgEnabled", "agentLastUsed", "skillUsage", "pluginUsage",
    "seenNotifications", "tipsHistory", "tipLifetimeShownCounts",
    "announcementImpressions", "clientDataCacheSlots", "groveConfigCache",
    "fotwUpsellFulfilled",
    # 按 profile 记的「自动模式环境设置」拒绝计数器（{"denials": N}），同步会把
    # main 的计数抹到别的 profile（2026-09-13 分类）。
    "autoModeEnvSetup",
    # diff 侧栏开/合状态，纯瞬态 UI 状态（2026-09-13 分类）。
    "diffSidebarOpen",
}
STATE_PREFIX = ("cached", "has", "num", "unpin", "remotecontrol")
STATE_SUBSTR = (
    "cache", "count", "seen", "dismissed", "fulfilled", "impressions",
    "watermark", "upsell", "nudge", "usage", "oauth", "apikey", "last",
    "tip", "token", "credential", "secret", "migration", "declin",
    # 「已回答某一次性提示」的时间戳家族（XxxAnsweredAt），永不同步（2026-09-13）。
    "answeredat",
    # 「已看过某一次性链接/提示」的时间戳标记（grantLinksNoted：main-only 毫秒
    # 时间戳，8 个第三方 profile 全缺；同步即把 main 的「已看过」抹到没看过的
    # profile 并吞掉其首见提示）。与 answeredat 同族（2026-12-20 分类）。
    "noted",
)

# Gray keys a human already classified as "deliberately not synced", with the
# reason — they stay silent. A gray key NOT in this set gets reported once
# per profile until someone classifies it; that report is the tripwire.
GRAY_ACKNOWLEDGED = {
    # settings.json carries the same name with a CONFLICTING value; which
    # layer actually wins is unverified, so auto-writing it is a guess.
    "autoCompactEnabled",
    # Per-profile updater policy (optional DISABLE_AUTOUPDATER=1 when version-pinned;
    # native auto-update uses public release URLs without Anthropic account login).
    "autoUpdates",
    # Model routing is provider identity (same boundary as ANTHROPIC_MODEL).
    "teammateDefaultModel",
    # Chrome-extension pairing is an Anthropic-account feature, meaningless
    # against third-party endpoints.
    "claudeInChromeDefaultEnabled",
}


# Provider-routing and Anthropic-native isolation env vars — the complete
# list docs refer to. Third-party profiles set these differently on purpose
# (see module docstring), so main's values must never overwrite them.
ENV_KEY_DENYLIST = {
    "CLAUDE_CODE_SUBAGENT_MODEL",
    "ENABLE_TOOL_SEARCH",
    "DISABLE_GROWTHBOOK",
    "DISABLE_TELEMETRY",
    "DISABLE_AUTOUPDATER",
}


def _env_key_is_identity(key: str) -> bool:
    """Provider-routing and Anthropic-native isolation flags."""
    if key.startswith("ANTHROPIC_"):
        return True
    return key in ENV_KEY_DENYLIST


# ---------------------------------------------------------------------------
# Modes: resolved from the EXACT flag set through a total table.
#
# (writes, strict) per mode:
#   writes  — profiles are modified (False = audit only)
#   strict  — a corrupt MAIN file exits 2 instead of 0
#
# Scope is deliberately absent: every mode converges every profile. When scope
# and strictness were both derived from `interactive = bool(args)`, the flag a
# human typed to widen SCOPE (`--all`) also switched on the exit-code
# semantics, and any flag added later would have inherited strictness from
# nothing more than "an argument was passed" — turning the argument-free
# SessionStart hook into a session blocker. Declaring both fields per mode,
# and refusing a flag set with no row, removes that coupling.
# ---------------------------------------------------------------------------
SESSION_START, WRITE_ALL, CHECK_ONLY = "session-start", "write-all", "check"

MODES = {
    SESSION_START: (True, False),
    WRITE_ALL: (True, True),
    CHECK_ONLY: (False, True),
}

FLAG_SET_TO_MODE = {
    frozenset(): SESSION_START,
    frozenset({"--all"}): WRITE_ALL,
    frozenset({"--check"}): CHECK_ONLY,
    # The documented audit form; identical to `--check` alone.
    frozenset({"--check", "--all"}): CHECK_ONLY,
}


def merge_env(main_env: dict) -> dict:
    """Env keys main propagates: everything except identity env vars."""
    return {k: v for k, v in main_env.items() if not _env_key_is_identity(k)}


def is_state_key(key: str) -> bool:
    """True if a `.claude.json` key is per-profile state (never synced)."""
    if key in STATE_EXACT:
        return True
    kl = key.lower()
    if any(kl.startswith(p) for p in STATE_PREFIX):
        return True
    return any(s in kl for s in STATE_SUBSTR)


def load(p: Path) -> dict:
    try:
        return json.loads(p.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def file_corrupt(p: Path) -> bool:
    """Exists but not valid JSON (distinct from missing, which is fine)."""
    try:
        json.loads(p.read_text())
        return False
    except json.JSONDecodeError:
        return True
    except FileNotFoundError:
        return False


def _nested_profile_only(main_v, prof_v):
    """Items present in the profile's nested collection but absent from
    main's — they are lost when the top-level key is overwritten with
    main's value. dict → key difference, recursing one level into shared
    keys (so permissions.allow's list elements are seen); list → element
    difference; scalars don't count as nested loss."""
    if isinstance(main_v, dict) and isinstance(prof_v, dict):
        lost = sorted(k for k in prof_v if k not in main_v)
        for k in sorted(prof_v.keys() & main_v.keys()):
            sub = _nested_profile_only(main_v[k], prof_v[k])
            if sub:
                lost.append({k: sub})
        return lost
    if isinstance(main_v, list) and isinstance(prof_v, list):
        return [x for x in prof_v if x not in main_v]
    return []


def write_json_atomic(target: Path, data: dict):
    """Backup + atomic replace + validate, for either config layer."""
    if target.exists():
        bak = target.with_suffix(target.suffix + BACKUP_SUFFIX)
        shutil.copy2(target, bak)
        # copy2 preserves the source's permissions; these files can hold
        # credentials-adjacent state, so a loose source must not yield a
        # loose backup.
        os.chmod(bak, 0o600)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".sync-", suffix=".json")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, target)
    json.loads(target.read_text())  # validate the file we just wrote


def main_files_corrupt() -> list:
    """Main-layer files that exist but are not valid JSON.

    A corrupt main file reads as {} via load(), which makes every profile
    look converged — a false-green audit. Distinct from a MISSING main file
    (load() -> {} is then correct: nothing to propagate yet).
    """
    bad = []
    for p in (MAIN_DIR / "settings.json", MAIN_JSON):
        try:
            json.loads(p.read_text())
        except json.JSONDecodeError:
            bad.append(p)
        except FileNotFoundError:
            pass
    return bad


def sync_profile(profile_dir: Path, write: bool):
    """Returns (changed_keys, profile_only_keys, nested_overwritten, env_removed).

    nested_overwritten maps a top-level key to the profile-only nested
    entries the overwrite drops (dict keys or list elements) — the
    convergence is intentional, but it must be VISIBLE, not silent.

    env_removed lists the profile's non-identity env keys deleted because
    main no longer carries them. Before deletion propagation (2026-09-24)
    the env merge was additive-only, so a token removed from main's env
    survived in every profile forever.
    """
    target = profile_dir / "settings.json"
    main = load(MAIN_DIR / "settings.json")
    prof = load(target)
    changed = {}
    nested_lost = {}
    # env convergence runs whether or not main carries an `env` key at all:
    # inside the `for k in main.items()` loop below, a main that dropped
    # `env` entirely could never propagate that deletion either.
    main_env = main.get("env")
    filtered = merge_env(main_env) if isinstance(main_env, dict) else {}
    # A profile whose `env` is valid JSON but not an object must not raise
    # here: `{**"oops", **filtered}` is a TypeError, and under "converge
    # every profile" one malformed file used to abort the whole run. Treat a
    # non-dict as empty and let main's env replace it — the same
    # rebuild-from-main semantic as a corrupt file.
    raw_env = prof.get("env")
    cur_env = raw_env if isinstance(raw_env, dict) else {}
    merged = {**cur_env, **filtered}
    # Deletion propagation. Identity keys are the profile's provider self:
    # main never carries them, so their absence from `filtered` is not
    # evidence of deletion — deleting them would strip provider routing
    # (ANTHROPIC_BASE_URL) or an isolation flag (ENABLE_TOOL_SEARCH=false)
    # from every third-party profile on the next session start.
    env_removed = sorted(
        k for k in cur_env
        if k not in filtered and not _env_key_is_identity(k)
    )
    for rk in env_removed:
        del merged[rk]
    if merged != cur_env:
        changed["env"] = merged
    for k, v in main.items():
        if k in DENYLIST or k == "env":
            continue
        if prof.get(k) != v:
            changed[k] = v
            lost = _nested_profile_only(v, prof.get(k))
            if lost:
                nested_lost[k] = lost
    extra = sorted(set(prof) - set(main))
    if changed and write:
        write_json_atomic(target, {**prof, **changed})
    return sorted(changed), extra, nested_lost, env_removed


def sync_claude_json(profile_dir: Path, write: bool):
    """Converge the behavior slice of <profile>/.claude.json from main's.

    Returns (synced_keys, gray_drifted). Behavior keys overwrite the
    profile's value (main is SSOT); state keys are never touched; gray keys
    are only REPORTED. A missing profile .claude.json is skipped, never
    created — the harness creates it on first launch. A CORRUPT profile
    file reads as {} and will be overwritten with main's behavior keys
    (the pre-write backup retains the original bytes) — this rebuild-from-
    main semantic matches the settings.json layer.
    """
    target = profile_dir / ".claude.json"
    if not target.exists():
        return [], []
    main = load(MAIN_JSON)
    if not main:
        return [], []  # nothing to propagate; a CORRUPT main is alarmed on in run()
    prof = load(target)  # an empty object {} is valid content, not a load failure
    changed = {}
    for k in BEHAVIOR_KEYS:
        if k not in main:
            continue
        cur = prof.get(k)
        if k in MERGE_KEYS and isinstance(main[k], dict):
            # Union: main wins on a shared name, profile-only entries survive.
            merged = {**(cur if isinstance(cur, dict) else {}), **main[k]}
            if merged != cur:
                changed[k] = merged
        elif cur != main[k]:
            changed[k] = main[k]
    gray = sorted(
        k for k in main
        if k not in BEHAVIOR_KEYS
        and k not in GRAY_ACKNOWLEDGED
        and not is_state_key(k)
        and prof.get(k) != main[k]
    )
    if changed and write:
        write_json_atomic(target, {**prof, **changed})
    return sorted(changed), gray


def _iter_profile_dirs():
    """Real profile dirs only — no dot-prefixed archive dirs, and never the
    main config dir itself through a symlink. A missing PROFILES_ROOT is an
    empty set, not an error: a machine with no third-party profiles has
    nothing to converge and must not raise on every session start."""
    if not PROFILES_ROOT.is_dir():
        return []
    return sorted(
        p for p in PROFILES_ROOT.iterdir()
        if p.is_dir() and not p.name.startswith(".")
        and p.resolve() != MAIN_DIR.resolve()
    )


def _looks_like_profile(p: Path) -> bool:
    """True if the dir already carries a config file, i.e. is really a profile.

    The membership test exists because $CLAUDE_CONFIG_DIR is UNIONED into the
    scope. `Path(os.environ.get("CLAUDE_CONFIG_DIR", ""))` is `Path('.')` when
    the variable is unset or empty, and `Path('.').is_dir()` is unconditionally
    true — so without this test an unset variable makes the CWD a profile, and
    the settings layer creates a settings.json there, fabricating a profile in
    whatever directory the session happened to start in and then reporting it
    as converged forever. A genuine profile always has at least one of the two
    config files by the time a SessionStart hook runs (the harness writes
    `.claude.json` at launch); a project directory has neither.

    Applied to the unioned dir ONLY. A directory under PROFILES_ROOT is a
    profile by construction, and creating its settings.json when absent is the
    documented, harmless behaviour of the settings layer.
    """
    return (p / "settings.json").exists() or (p / ".claude.json").exists()


def _profile_dirs_to_converge():
    """Every profile that must converge — all of them, in every mode.

    Scope used to mean "the profile this session happens to live in" for the
    argument-free SessionStart call, and nothing ran `--all` on a schedule, so
    a hook added to the main profile only reached profiles that had started a
    session since (2026-09-19: `llm-entry-guard` on 4/14 profiles, three more
    hooks on 5-6/14, no output naming the gap). Converging everything means
    the next profile to start a session carries the backlog for every profile
    that has not.

    $CLAUDE_CONFIG_DIR is unioned in rather than replacing the enumeration: a
    profile may live outside PROFILES_ROOT, and it must not be skipped for
    being unconventional — see _looks_like_profile() for how that union is
    kept from admitting a non-profile directory.
    """
    dirs, seen = [], set()

    def add(p: Path):
        key = p.resolve()
        if key not in seen:
            seen.add(key)
            dirs.append(p)

    for p in _iter_profile_dirs():
        add(p)
    active_raw = os.environ.get("CLAUDE_CONFIG_DIR", "")
    if active_raw:
        active = Path(active_raw)
        if active.is_dir() and active.resolve() != MAIN_DIR.resolve() and _looks_like_profile(active):
            add(active)
    return sorted(dirs, key=lambda p: p.name)


def _converge_one(profile_dir: Path, write: bool) -> bool:
    """Converge both config layers of one profile. Returns True when drifted."""
    drifted = False
    for layer in ("settings.json", ".claude.json"):
        if file_corrupt(profile_dir / layer):
            print(f"[{profile_dir.name}] WARNING: {layer} is corrupt — "
                  "rebuilding from main (original retained in .sync-backup)")
    changed, extra, nested_lost, env_removed = sync_profile(profile_dir, write=write)
    if changed:
        drifted = True
        verb = "drift" if not write else "synced"
        suffix = "" if not write else " (applies next session)"
        print(f"[{profile_dir.name}] {verb} {len(changed)} key(s): {', '.join(changed)}{suffix}")
    for k, items in sorted(nested_lost.items()):
        if not write:
            print(f"[{profile_dir.name}] {k}: {len(items)} profile-only nested entr(y/ies) "
                  f"main would overwrite: {items!r}")
        else:
            print(f"[{profile_dir.name}] note: {k} overwrite dropped {len(items)} "
                  "profile-only nested entr(y/ies) (rerun --check to list them)")
    if env_removed:
        verb = "would remove" if not write else "removed"
        print(f"[{profile_dir.name}] env {verb} residue key(s) main no longer carries: "
              f"{', '.join(env_removed)}")
    if extra and not write:
        print(f"[{profile_dir.name}] profile-only keys (preserved): {', '.join(extra)}")
    cj_changed, gray = sync_claude_json(profile_dir, write=write)
    if cj_changed:
        drifted = True
        verb = "drift" if not write else "synced"
        suffix = "" if not write else " (applies next session)"
        print(f"[{profile_dir.name}] .claude.json {verb} {len(cj_changed)} behavior key(s): {', '.join(cj_changed)}{suffix}")
    for k in gray:
        print(
            f"[{profile_dir.name}] .claude.json UNCLASSIFIED drift: {k!r} — "
            "classify in sync-profile-settings.py: BEHAVIOR_KEYS (sync it) / "
            "is_state_key pattern (never sync) / GRAY_ACKNOWLEDGED (snooze with reason)"
        )
    return drifted


def run() -> int:
    mode = FLAG_SET_TO_MODE.get(frozenset(sys.argv[1:]))
    if mode is None:
        unknown = set(sys.argv[1:]) - {"--check", "--all"}
        print(f"[sync-profile-settings] unknown arg(s): {', '.join(sorted(unknown))} "
              "(usage: [--check] [--all]) — refusing to guess the mode")
        return 2
    write, strict = MODES[mode]
    bad = main_files_corrupt()
    if bad:
        for p in bad:
            print(f"[sync-profile-settings] WARNING: main file is not valid JSON: {p} — "
                  "skipping convergence (a corrupt main reads as empty and would fake-green the audit)")
        # Convergence is abandoned in EVERY mode: a corrupt main reads as {},
        # so proceeding would converge every profile toward empty. Only the
        # exit code differs — a human audit says 2, SessionStart says 0
        # (starting a session is never this script's business to block).
        return 2 if strict else 0
    drifted = failed = False
    for d in _profile_dirs_to_converge():
        try:
            drifted |= _converge_one(d, write=write)
        except Exception as exc:
            # "Converge every profile" gives one malformed profile the power to
            # cancel convergence for all the rest: an unguarded loop would
            # abandon every profile after the broken one, and the lenient
            # SessionStart mode would leave a traceback line as the only
            # signal. Report this profile and keep going — the others are the
            # point of the run. A strict mode returns 2 so an audit cannot
            # claim to have covered profiles it never reached.
            failed = True
            print(f"[{d.name}] ERROR: convergence aborted for this profile: "
                  f"{type(exc).__name__}: {exc} — continuing with the others")
    if not write:
        return 2 if failed else (1 if drifted else 0)
    return 2 if (failed and strict) else 0


if __name__ == "__main__":
    try:
        sys.exit(run())
    except Exception:
        import traceback
        traceback.print_exc()
        # Only the argument-free SessionStart invocation may swallow an
        # unexpected failure; every other mode (and any unrecognized flag set)
        # exits 2 so a traceback cannot masquerade as a clean audit. Resolved
        # through the same mode table, so this cannot drift from run()'s own
        # strictness decision the way `len(sys.argv) == 1` could.
        sys.exit(0 if FLAG_SET_TO_MODE.get(frozenset(sys.argv[1:])) == SESSION_START else 2)
