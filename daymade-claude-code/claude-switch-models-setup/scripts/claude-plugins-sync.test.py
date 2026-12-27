#!/usr/bin/env python3
"""Fixture tests for claude-plugins-sync.py — enabledPlugins adoption + mirror.

Runs the real script via subprocess against synthetic main/profile dirs in a tmp root
(CLAUDE_BASE_DIR / CLAUDE_PROFILES_DIR), never touching real ~/.claude. Exit 0 = green.

Covers a synthetic profile-local install: `claude plugin install` writes the new enabledPlugins
key into the ACTIVE profile only; the replace-style mirror then wiped it from every
profile. The fix adopts profile-only keys back into main before mirroring.

  python3 scripts/claude-plugins-sync.test.py
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).with_name("claude-plugins-sync.py")

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  PASS {name}")
    else:
        FAILURES.append(name)
        print(f"  FAIL {name}  {detail}")


def make_world(
    main_enabled,
    profiles_enabled,
    extra_main_settings=None,
    installed_plugins=None,
    raw_installed_plugins=None,
):
    """Build tmp main + profiles dirs. Returns (root, run, read_json) helpers.

    installed_plugins: dict mapping plugin_id -> list/dict value to write into
    <main>/plugins/installed_plugins.json (inside {"version": 2, "plugins": ...}).
    When None and raw_installed_plugins is None, installed_plugins.json is omitted
    to exercise the fresh-setup fallback.
    """
    root = Path(tempfile.mkdtemp(prefix="plugins-sync-test-"))
    base = root / "main"
    profiles = root / "profiles"
    (base / "plugins" / "marketplaces").mkdir(parents=True)
    profiles.mkdir(parents=True)

    main_settings = {"model": "opus", "hooks": {"SessionStart": [{"hooks": [{"type": "command"}]}]}}
    if extra_main_settings:
        main_settings.update(extra_main_settings)
    main_settings["enabledPlugins"] = main_enabled
    (base / "settings.json").write_text(json.dumps(main_settings))
    (base / "plugins" / "known_marketplaces.json").write_text(json.dumps({"m1": {"source": {"source": "github", "repo": "a/b"}, "installLocation": str(base / "plugins" / "marketplaces" / "m1")}}))
    if raw_installed_plugins is not None:
        (base / "plugins" / "installed_plugins.json").write_text(raw_installed_plugins)
    elif installed_plugins is not None:
        (base / "plugins" / "installed_plugins.json").write_text(
            json.dumps({"version": 2, "plugins": installed_plugins})
        )

    for name, enabled in profiles_enabled.items():
        pd = profiles / name
        (pd / "plugins").mkdir(parents=True)
        (pd / "settings.json").write_text(json.dumps({"model": "glm", "enabledPlugins": enabled}))

    def run(*args):
        env = dict(os.environ)
        for key in ("CLAUDE_CONFIG_DIR", "CLAUDE_MAIN_CONFIG_DIR", "CLAUDE_PROFILES_ROOT"):
            env.pop(key, None)
        env["CLAUDE_BASE_DIR"] = str(base)
        env["CLAUDE_PROFILES_DIR"] = str(profiles)
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            env=env, capture_output=True, text=True,
        )

    def read_json(p):
        return json.loads(Path(p).read_text())

    return root, run, read_json


def test_noop_when_no_extras():
    """Healthy input: profile already equals main -> no adoption, main file byte-stable."""
    root, run, read_json = make_world({"a@x": True}, {"kimi": {"a@x": True}})
    before = (root / "main" / "settings.json").read_text()
    r = run()
    check("noop: exit 0", r.returncode == 0, r.stderr)
    check("noop: no adoption log", "adopt" not in r.stdout, r.stdout)
    check("noop: main settings untouched", (root / "main" / "settings.json").read_text() == before)
    check("noop: profile still matches main", read_json(root / "profiles" / "kimi" / "settings.json")["enabledPlugins"] == {"a@x": True})


def test_adopt_true_survives_mirror_everywhere():
    """Install ran in the fixture's active profile. The key is absent from main."""
    root, run, read_json = make_world(
        {"a@x": True},
        {"kimi": {"a@x": True, "daymade-audio@daymade-skills": True}, "deepseek": {"a@x": True}},
    )
    r = run()
    check("adopt: exit 0", r.returncode == 0, r.stderr)
    check("adopt: main gained the key", read_json(root / "main" / "settings.json")["enabledPlugins"].get("daymade-audio@daymade-skills") is True)
    check("adopt: main kept unrelated keys", read_json(root / "main" / "settings.json")["model"] == "opus")
    for prof in ("kimi", "deepseek"):
        ep = read_json(root / "profiles" / prof / "settings.json")["enabledPlugins"]
        check(f"adopt: {prof} sees the installed plugin", ep.get("daymade-audio@daymade-skills") is True, str(ep))


def test_adopt_false_consistent():
    """An explicit disable done in a profile is adopted as false globally."""
    root, run, read_json = make_world(
        {"a@x": True},
        {"kimi": {"a@x": True, "b@x": False}},
    )
    r = run()
    check("adopt-false: main gained b@x=false", read_json(root / "main" / "settings.json")["enabledPlugins"].get("b@x") is False)
    check("adopt-false: kimi keeps b@x=false", read_json(root / "profiles" / "kimi" / "settings.json")["enabledPlugins"].get("b@x") is False)


def test_conflict_kept_per_profile_and_warned():
    """Same key, different values across profiles: never adopted, never overwritten."""
    root, run, read_json = make_world(
        {"a@x": True},
        {"kimi": {"a@x": True, "d@x": True}, "deepseek": {"a@x": True, "d@x": False}},
    )
    r = run()
    check("conflict: exit 0", r.returncode == 0, r.stderr)
    check("conflict: warned", "conflicting values" in r.stderr, r.stderr)
    check("conflict: not adopted into main", "d@x" not in read_json(root / "main" / "settings.json")["enabledPlugins"])
    check("conflict: kimi kept true", read_json(root / "profiles" / "kimi" / "settings.json")["enabledPlugins"].get("d@x") is True)
    check("conflict: deepseek kept false", read_json(root / "profiles" / "deepseek" / "settings.json")["enabledPlugins"].get("d@x") is False)


def test_main_authoritative_on_existing_keys():
    """Existing merge rule unchanged: main's value wins for keys main already has."""
    root, run, read_json = make_world(
        {"a@x": False},
        {"kimi": {"a@x": True}},
    )
    r = run()
    check("authority: profile conformed to main", read_json(root / "profiles" / "kimi" / "settings.json")["enabledPlugins"] == {"a@x": False})


def test_broken_profile_settings_skipped():
    """Unreadable profile settings must not crash the pass nor block other profiles."""
    root, run, read_json = make_world(
        {"a@x": True},
        {"kimi": {"a@x": True, "e@x": True}},
    )
    (root / "profiles" / "deepseek").mkdir()
    (root / "profiles" / "deepseek" / "settings.json").write_text("{not json")
    r = run()
    check("broken: exit 0", r.returncode == 0, r.stderr)
    check("broken: warned", "unreadable" in r.stderr, r.stderr)
    check("broken: adoption still happened", read_json(root / "main" / "settings.json")["enabledPlugins"].get("e@x") is True)


def test_dry_run_writes_nothing():
    root, run, read_json = make_world(
        {"a@x": True},
        {"kimi": {"a@x": True, "f@x": True}},
    )
    before = (root / "main" / "settings.json").read_text()
    r = run("--dry-run")
    check("dry: exit 0", r.returncode == 0, r.stderr)
    check("dry: main untouched", (root / "main" / "settings.json").read_text() == before)
    check("dry: profile untouched", read_json(root / "profiles" / "kimi" / "settings.json")["enabledPlugins"] == {"a@x": True, "f@x": True})


def test_profile_flag_scopes_adoption():
    """--profile <name>: adoption scans only that profile; other profiles' extras untouched."""
    root, run, read_json = make_world(
        {"a@x": True},
        {"kimi": {"a@x": True, "g@x": True}, "deepseek": {"a@x": True, "h@x": True}},
    )
    r = run("--profile", "kimi")
    check("scoped: main adopted only kimi's key", read_json(root / "main" / "settings.json")["enabledPlugins"].get("g@x") is True)
    check("scoped: deepseek's key NOT adopted", "h@x" not in read_json(root / "main" / "settings.json")["enabledPlugins"])
    check("scoped: deepseek profile untouched", read_json(root / "profiles" / "deepseek" / "settings.json")["enabledPlugins"] == {"a@x": True, "h@x": True})


def test_uninstall_not_resurrected_and_pruned_from_siblings():
    """Uninstalling a plugin on main must not be resurrected from sibling profiles."""
    root, run, read_json = make_world(
        {"a@x": True},
        {
            "kimi": {"a@x": True, "z@x": True},
            "deepseek": {"a@x": True, "z@x": True},
        },
        installed_plugins={"a@x": [{"scope": "user", "installPath": "/synthetic/a"}]},
    )
    before_main = (root / "main" / "settings.json").read_text()
    r = run()
    check("uninstall: exit 0", r.returncode == 0, r.stderr)
    check("uninstall: logged skip", "skipped 1 uninstalled" in r.stdout, r.stdout)
    check("uninstall: main untouched", (root / "main" / "settings.json").read_text() == before_main)
    check("uninstall: z@x not in main", "z@x" not in read_json(root / "main" / "settings.json")["enabledPlugins"])
    for prof in ("kimi", "deepseek"):
        ep = read_json(root / "profiles" / prof / "settings.json")["enabledPlugins"]
        check(f"uninstall: z@x pruned from {prof}", ep == {"a@x": True}, str(ep))


def test_installed_profile_only_key_still_adopted():
    """A plugin actually registered in installed_plugins.json still adopts from a profile."""
    root, run, read_json = make_world(
        {"a@x": True},
        {
            "kimi": {"a@x": True, "new@x": True},
            "deepseek": {"a@x": True},
        },
        installed_plugins={
            "a@x": [{"scope": "user"}],
            "new@x": [{"scope": "user"}],
        },
    )
    r = run()
    check("installed-adopt: exit 0", r.returncode == 0, r.stderr)
    check("installed-adopt: main gained new@x", read_json(root / "main" / "settings.json")["enabledPlugins"].get("new@x") is True)
    for prof in ("kimi", "deepseek"):
        ep = read_json(root / "profiles" / prof / "settings.json")["enabledPlugins"]
        check(f"installed-adopt: {prof} sees new@x", ep.get("new@x") is True, str(ep))


def test_empty_records_and_empty_registry_treat_as_uninstalled():
    """Empty install-record list [] or empty plugins: {} treats keys as uninstalled."""
    root, run, read_json = make_world(
        {"a@x": True},
        {"kimi": {"a@x": True, "empty-list@x": True, "v1-legacy@x": True}},
        installed_plugins={
            "a@x": [{"scope": "user"}],
            "empty-list@x": [],
            "v1-legacy@x": {"version": "1.0.0"},
        },
    )
    r = run()
    check("empty-list: exit 0", r.returncode == 0, r.stderr)
    main_ep = read_json(root / "main" / "settings.json")["enabledPlugins"]
    kimi_ep = read_json(root / "profiles" / "kimi" / "settings.json")["enabledPlugins"]
    check("empty-list: empty-list@x not adopted", "empty-list@x" not in main_ep, str(main_ep))
    check("empty-list: empty-list@x pruned from kimi", "empty-list@x" not in kimi_ep, str(kimi_ep))
    check("empty-list: v1-legacy@x adopted", main_ep.get("v1-legacy@x") is True, str(main_ep))

    root2, run2, read_json2 = make_world(
        {},
        {"kimi": {"orphan@x": True}},
        installed_plugins={},
    )
    r2 = run2()
    check("empty-registry: exit 0", r2.returncode == 0, r2.stderr)
    check("empty-registry: main stays empty", read_json2(root2 / "main" / "settings.json")["enabledPlugins"] == {})
    check("empty-registry: kimi pruned to empty", read_json2(root2 / "profiles" / "kimi" / "settings.json")["enabledPlugins"] == {})


def test_main_owned_uninstalled_key_stays_authoritative():
    """Explicit main-owned key (e.g. disabled false) is preserved even if absent from installed_plugins.json."""
    root, run, read_json = make_world(
        {"a@x": True, "explicit-off@x": False},
        {"kimi": {"a@x": True, "explicit-off@x": True}},
        installed_plugins={"a@x": [{"scope": "user"}]},
    )
    r = run()
    check("main-owned: exit 0", r.returncode == 0, r.stderr)
    check("main-owned: main keeps explicit-off=false", read_json(root / "main" / "settings.json")["enabledPlugins"] == {"a@x": True, "explicit-off@x": False})
    check("main-owned: kimi conforms to main", read_json(root / "profiles" / "kimi" / "settings.json")["enabledPlugins"] == {"a@x": True, "explicit-off@x": False})


def test_conflict_installed_kept_while_uninstalled_conflict_pruned():
    """Installed conflicting keys warn and stay per-profile; uninstalled conflicting keys are silently pruned."""
    root, run, read_json = make_world(
        {"a@x": True},
        {
            "kimi": {"a@x": True, "inst-conflict@x": True, "dead-conflict@x": True},
            "deepseek": {"a@x": True, "inst-conflict@x": False, "dead-conflict@x": False},
        },
        installed_plugins={
            "a@x": [{"scope": "user"}],
            "inst-conflict@x": [{"scope": "user"}],
        },
    )
    r = run()
    check("conflict-split: exit 0", r.returncode == 0, r.stderr)
    check("conflict-split: warned on installed conflict", "inst-conflict@x" in r.stderr, r.stderr)
    check("conflict-split: no conflict warning for uninstalled", "dead-conflict@x" not in r.stderr, r.stderr)
    main_ep = read_json(root / "main" / "settings.json")["enabledPlugins"]
    check("conflict-split: neither adopted into main", main_ep == {"a@x": True}, str(main_ep))
    kimi_ep = read_json(root / "profiles" / "kimi" / "settings.json")["enabledPlugins"]
    ds_ep = read_json(root / "profiles" / "deepseek" / "settings.json")["enabledPlugins"]
    check("conflict-split: kimi kept installed conflict, pruned dead", kimi_ep == {"a@x": True, "inst-conflict@x": True}, str(kimi_ep))
    check("conflict-split: deepseek kept installed conflict, pruned dead", ds_ep == {"a@x": True, "inst-conflict@x": False}, str(ds_ep))


def test_corrupt_installed_plugins_fails_closed():
    """Corrupt or schema-invalid installed_plugins.json exits 2 without writing main or profiles."""
    for label, raw in (
        ("bad-json", "{broken"),
        ("null-root", "null"),
        ("missing-plugins", '{"version": 2}'),
        ("non-dict-plugins", '{"version": 2, "plugins": []}'),
        ("bad-entry", '{"version": 2, "plugins": {"a@x": "oops"}}'),
        ("bad-record-item", '{"version": 2, "plugins": {"a@x": [123]}}'),
    ):
        root, run, _ = make_world(
            {"a@x": True},
            {"kimi": {"a@x": True, "z@x": True}},
            raw_installed_plugins=raw,
        )
        before_main = (root / "main" / "settings.json").read_text()
        before_kimi = (root / "profiles" / "kimi" / "settings.json").read_text()
        r = run()
        check(f"corrupt-installed ({label}): exit 2", r.returncode == 2, f"rc={r.returncode} stderr={r.stderr}")
        check(f"corrupt-installed ({label}): error message", "refusing to sync" in r.stderr, r.stderr)
        check(f"corrupt-installed ({label}): main unchanged", (root / "main" / "settings.json").read_text() == before_main)
        check(f"corrupt-installed ({label}): kimi unchanged", (root / "profiles" / "kimi" / "settings.json").read_text() == before_kimi)

    # Dangling symlink at installed_plugins.json must also fail closed, not fall back to None.
    root, run, _ = make_world(
        {"a@x": True},
        {"kimi": {"a@x": True, "z@x": True}},
    )
    (root / "main" / "plugins" / "installed_plugins.json").symlink_to(root / "missing-target.json")
    before_main = (root / "main" / "settings.json").read_text()
    r = run()
    check("corrupt-installed (dangling-symlink): exit 2", r.returncode == 2, f"rc={r.returncode} stderr={r.stderr}")
    check("corrupt-installed (dangling-symlink): main unchanged", (root / "main" / "settings.json").read_text() == before_main)


def test_dry_run_previews_skip_and_prune_without_writing():
    """--dry-run logs skipped/pruned uninstalled keys and writes nothing."""
    root, run, read_json = make_world(
        {"a@x": True},
        {"kimi": {"a@x": True, "z@x": True}},
        installed_plugins={"a@x": [{"scope": "user"}]},
    )
    before_main = (root / "main" / "settings.json").read_text()
    before_kimi = (root / "profiles" / "kimi" / "settings.json").read_text()
    r = run("--dry-run")
    check("dry-uninstall: exit 0", r.returncode == 0, r.stderr)
    check("dry-uninstall: previews skip", "would skip 1 uninstalled" in r.stdout, r.stdout)
    check("dry-uninstall: previews prune", "pruned 1 uninstalled: z@x" in r.stdout, r.stdout)
    check("dry-uninstall: main untouched", (root / "main" / "settings.json").read_text() == before_main)
    check("dry-uninstall: kimi untouched", (root / "profiles" / "kimi" / "settings.json").read_text() == before_kimi)
    check("dry-uninstall: kimi still has z@x", read_json(root / "profiles" / "kimi" / "settings.json")["enabledPlugins"].get("z@x") is True)


def test_hidden_dot_directories_ignored():
    """Dot-prefixed dirs like .archived-profiles are ignored for marketplaces, adoption, and writes."""
    root, run, read_json = make_world(
        {"a@x": True},
        {"kimi": {"a@x": True}},
        installed_plugins={
            "a@x": [{"scope": "user"}],
            "archived-only@x": [{"scope": "user"}],
        },
    )
    archived = root / "profiles" / ".archived-profiles"
    (archived / "plugins").mkdir(parents=True)
    archived_settings = json.dumps({"model": "old", "enabledPlugins": {"a@x": True, "archived-only@x": True}})
    archived_km = json.dumps({"m-archived": {"source": {"source": "github", "repo": "c/d"}, "installLocation": str(archived / "plugins" / "marketplaces" / "m-archived")}})
    (archived / "settings.json").write_text(archived_settings)
    (archived / "plugins" / "known_marketplaces.json").write_text(archived_km)

    r = run()
    check("dot-dir: exit 0", r.returncode == 0, r.stderr)
    check("dot-dir: archived plugin NOT adopted into main", "archived-only@x" not in read_json(root / "main" / "settings.json")["enabledPlugins"])
    check("dot-dir: archived marketplace NOT merged into main", "m-archived" not in read_json(root / "main" / "plugins" / "known_marketplaces.json"))
    check("dot-dir: archived settings untouched", (archived / "settings.json").read_text() == archived_settings)
    check("dot-dir: archived known_marketplaces untouched", (archived / "plugins" / "known_marketplaces.json").read_text() == archived_km)
    check("dot-dir: archived plugins not symlink-migrated", not (archived / "plugins" / "marketplaces").exists())


def test_profile_flag_prunes_target_without_resurrecting():
    """--profile kimi prunes uninstalled z@x from kimi while leaving deepseek untouched."""
    root, run, read_json = make_world(
        {"a@x": True},
        {
            "kimi": {"a@x": True, "z@x": True},
            "deepseek": {"a@x": True, "z@x": True},
        },
        installed_plugins={"a@x": [{"scope": "user"}]},
    )
    r = run("--profile", "kimi")
    check("scoped-uninstall: exit 0", r.returncode == 0, r.stderr)
    check("scoped-uninstall: main did not resurrect z@x", "z@x" not in read_json(root / "main" / "settings.json")["enabledPlugins"])
    check("scoped-uninstall: kimi pruned z@x", read_json(root / "profiles" / "kimi" / "settings.json")["enabledPlugins"] == {"a@x": True})
    check("scoped-uninstall: deepseek untouched", read_json(root / "profiles" / "deepseek" / "settings.json")["enabledPlugins"] == {"a@x": True, "z@x": True})


def main():
    tests = [
        test_noop_when_no_extras,
        test_adopt_true_survives_mirror_everywhere,
        test_adopt_false_consistent,
        test_conflict_kept_per_profile_and_warned,
        test_main_authoritative_on_existing_keys,
        test_broken_profile_settings_skipped,
        test_dry_run_writes_nothing,
        test_profile_flag_scopes_adoption,
        test_uninstall_not_resurrected_and_pruned_from_siblings,
        test_installed_profile_only_key_still_adopted,
        test_empty_records_and_empty_registry_treat_as_uninstalled,
        test_main_owned_uninstalled_key_stays_authoritative,
        test_conflict_installed_kept_while_uninstalled_conflict_pruned,
        test_corrupt_installed_plugins_fails_closed,
        test_dry_run_previews_skip_and_prune_without_writing,
        test_hidden_dot_directories_ignored,
        test_profile_flag_prunes_target_without_resurrecting,
    ]
    for t in tests:
        print(t.__name__)
        t()
    print()
    if FAILURES:
        print(f"FAILED ({len(FAILURES)}): {FAILURES}")
        return 1
    print("ALL GREEN")
    return 0


if __name__ == "__main__":
    sys.exit(main())
