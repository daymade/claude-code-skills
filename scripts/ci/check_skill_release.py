"""Local pre-push check; private review evidence is deliberately not required in CI."""
import argparse
import json
import sys
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
SKILL_CREATOR_SCRIPTS = ROOT / "daymade-skill/skill-creator/scripts"
REQUIRED_HELPERS = ("release_readiness.py", "release_distribution.py", "packaging_policy.py")
_missing_helpers = [name for name in REQUIRED_HELPERS if not (SKILL_CREATOR_SCRIPTS / name).is_file()]
if _missing_helpers:
    sys.stderr.write(
        "skill release blocked: missing Skill Creator helper(s) "
        f"({', '.join(_missing_helpers)}) under {SKILL_CREATOR_SCRIPTS}; "
        "in a sparse worktree, materialize the hook closure with "
        "'git sparse-checkout add daymade-skill/skill-creator'\n"
    )
    raise SystemExit(3)

sys.path.insert(0, str(SKILL_CREATOR_SCRIPTS))
from release_readiness import git, verify, receipt_path, scope
from packaging_policy import should_exclude_skill_relative, inclusion_policy_metadata


def raw_changes(repo, base, candidate):
    """Return path/status/mode tuples without discarding type or mode changes."""
    output = git(repo, "diff", "--no-ext-diff", "--no-renames", "--raw", "-z", base, candidate)
    if not output:
        return []
    parts = output.split("\0")
    if parts[-1] or (len(parts) - 1) % 2:
        raise ValueError("malformed raw Git diff")
    changes = []
    for index in range(0, len(parts) - 1, 2):
        fields = parts[index].split()
        if len(fields) != 5 or not fields[0].startswith(":"):
            raise ValueError("malformed raw Git diff entry")
        changes.append((parts[index + 1], fields[4], fields[0][1:], fields[1]))
    return changes


def documentation_only_change(change):
    """Admit only regular Markdown additions, edits and deletions; fail closed otherwise."""
    if not isinstance(change, tuple) or len(change) != 4:
        return False
    path, status, old_mode, new_mode = change
    expected_modes = {"A": ("000000", "100644"), "M": ("100644", "100644"), "D": ("100644", "000000")}
    return (isinstance(path, str) and path.endswith(".md")
            and expected_modes.get(status) == (old_mode, new_mode))


def affected(repo, base, candidate):
    """Return roots whose shipped delta still requires exact-candidate review evidence."""
    roots = set()
    for ref in (base, candidate):
        manifest = json.loads(git(repo, "show", ref + ":.claude-plugin/marketplace.json"))
        files = set(git(repo, "ls-tree", "-r", "--name-only", "-z", ref).split("\0"))
        for plugin in manifest["plugins"]:
            source = plugin["source"].removeprefix("./").rstrip("/")
            for child in plugin.get("skills") or [""]:
                root = source + ("/" + child.removeprefix("./").rstrip("/") if child else "")
                if root + "/SKILL.md" in files:
                    roots.add(root)
    policy = inclusion_policy_metadata()
    changes = raw_changes(repo, base, candidate)
    return sorted(root for root in roots if any(
        change[0].startswith(root + "/")
        and not should_exclude_skill_relative(Path(change[0][len(root) + 1:]), policy=policy)
        and not documentation_only_change(change)
        for change in changes))


def integrated_base(repo, base, candidate):
    """Diagnose integration drift before it looks like somebody else's review gap.

    Keep affected() two-point: it describes the actual publication tree. Once
    current main is an ancestor, that scope is also the candidate's own change.
    """
    base_commit = git(repo, "rev-parse", base + "^{commit}")
    candidate_commit = git(repo, "rev-parse", candidate + "^{commit}")
    common = git(repo, "merge-base", base_commit, candidate_commit)
    if common != base_commit:
        raise ValueError(
            f"candidate does not include current base {base_commit}; integrate the "
            "current main tree and rerun version progression before binding review "
            "evidence to the resulting exact candidate (this is integration drift, "
            "not a request to review main's unrelated Skills)"
        )



def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", required=True, type=Path)
    p.add_argument("--base", required=True)
    p.add_argument("--candidate", required=True)
    p.add_argument("--projected-merge", action="store_true")
    a = p.parse_args()
    try:
        if a.projected_merge:
            from git_projection import projected_merge
            base, candidate, projected = projected_merge(a.repo, a.base, a.candidate)
            paths = affected(a.repo, base, projected)
            if paths:
                record = json.loads(receipt_path(a.repo, candidate).read_text())
                if not isinstance(record, dict):
                    raise ValueError("exact source receipt must be an object")
                declared = scope(record.get("skill_paths"))
                verified = verify(a.repo, candidate, declared)
                if not set(paths).issubset(scope(verified.get("skill_paths"))):
                    raise ValueError("exact source review does not cover all projected shipped Skill changes")
            label = f"branch projection {projected} onto {base}; exact source {candidate}; "
        else:
            integrated_base(a.repo, a.base, a.candidate)
            paths = affected(a.repo, a.base, a.candidate)
            if paths:
                verify(a.repo, a.candidate, paths)
            label = ""
        print("skill release check OK: " + label + (", ".join(paths) or "no Skill changes requiring review evidence"))
    except (ValueError, OSError, TypeError, IndexError, ImportError) as e:
        p.exit(2, f"skill release blocked: {e}; use skill-creator/scripts/release_readiness.py attest for this exact head\n")


if __name__ == "__main__":
    main()
