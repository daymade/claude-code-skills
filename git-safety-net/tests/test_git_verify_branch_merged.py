#!/usr/bin/env python3
"""Regression tests for the content-level merged/unmerged verdict.

This script is the Skill's deletion-grade authority: Mode E rung 1 and the six
load-bearing rules both name it as the one check that judges by content instead of
by commit count, and Mode C routes "is everything merged?" to it. Every expectation
below was calibrated by running the script against the fixture first and recording
what it actually said — not inferred from the prose.

The safety bias is the property under test: the script may only claim MERGED when it
can prove containment, because a false MERGED loses work while a false UNMERGED costs
a second look. Several cases below therefore pin an UNMERGED verdict that a textual
"are the branch's lines present?" shortcut would wrongly call MERGED.
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path


SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPT = SKILL_DIR / "scripts" / "git_verify_branch_merged.sh"


def _git_version() -> tuple[int, int]:
    out = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout
    match = re.search(r"(\d+)\.(\d+)", out)
    return (int(match.group(1)), int(match.group(2))) if match else (0, 0)


# `git merge-tree --write-tree` — the trial merge that produces the "content contained"
# verdict — landed in git 2.38. On older git the script deliberately falls through to a
# conservative NEEDS REVIEW, so the containment expectations do not hold there. Skipping
# beats failing a healthy runner: a check that misfires on good input trains people to
# bypass it.
HAS_WRITE_TREE = _git_version() >= (2, 38)


def isolated_merge_recipe() -> str:
    reference = (SKILL_DIR / "references" / "merge_verification.md").read_text(
        encoding="utf-8"
    )
    section = reference.split("### Run a trial merge without writing to the repository", 1)[1]
    return section.split("```bash\n", 1)[1].split("\n```", 1)[0]


class VerifyBranchMergedTests(unittest.TestCase):
    def setUp(self) -> None:
        temp_parent = "/tmp" if Path("/tmp").is_dir() else None
        self.temp_dir = tempfile.TemporaryDirectory(
            prefix="git-verify-branch-merged-", dir=temp_parent
        )
        self.root = Path(self.temp_dir.name)
        self.remote = self.root / "remote.git"
        self.repo = self.root / "repo"
        self.git("init", "-q", "-b", "main", "--bare", str(self.remote))
        self.git("init", "-q", "-b", "main", str(self.repo))
        # Detached maintenance can keep writing objects after a Git command returns,
        # racing TemporaryDirectory cleanup. Only these disposable repos are affected.
        for repo in (self.repo, self.remote):
            self.git("-C", str(repo), "config", "maintenance.auto", "false")
            self.git("-C", str(repo), "config", "gc.auto", "0")
        self.in_repo("config", "user.email", "fixture@example.invalid")
        self.in_repo("config", "user.name", "Fixture")
        self.in_repo("remote", "add", "origin", str(self.remote))

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    # ---- helpers -------------------------------------------------------------

    def git(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", *args], capture_output=True, text=True, check=True
        )

    def in_repo(self, *args: str) -> subprocess.CompletedProcess:
        return self.git("-C", str(self.repo), *args)

    def write(self, relative: str, text: str) -> None:
        path = self.repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self, message: str) -> None:
        self.in_repo("add", "-A")
        self.in_repo("commit", "-q", "-m", message)

    def run_script(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(SCRIPT), *args],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
        )

    def seed_base(self) -> None:
        """One commit on main, pushed, so `origin/main` resolves."""
        self.write("a.txt", "a\n")
        self.commit("base")
        self.in_repo("push", "-q", "origin", "main")

    @unittest.skipUnless(HAS_WRITE_TREE, "git merge-tree --write-tree needs git >= 2.38")
    def test_isolated_trial_merge_preserves_source_objects_and_indexes(self) -> None:
        self.repo = self.repo.rename(self.root / 'repo "source": scratch')
        original = "top\nfirst\nmiddle-a\nmiddle-b\nmiddle-c\nlast\nbottom\n"
        self.write("layout.txt", original)
        self.commit("base")
        self.in_repo("switch", "-qc", "feature")
        self.write("layout.txt", original.replace("first", "feature line"))
        self.commit("feature changes the first line")
        self.in_repo("switch", "-q", "main")
        self.write("layout.txt", original.replace("last", "base line"))
        self.commit("main changes the last line")
        base = self.in_repo("rev-parse", "main").stdout.strip()
        branch = self.in_repo("rev-parse", "feature").stdout.strip()

        linked = self.root / "linked"
        self.in_repo("worktree", "add", "-q", "--detach", str(linked), base)
        git_dir = self.repo / ".git"
        objects = git_dir / "objects"
        alternate = self.root / "alternate:objects"
        alternate.mkdir()
        (objects / "info/alternates").write_text(
            f"{os.path.relpath(alternate, objects)}\n", encoding="utf-8",
        )
        linked_index = Path(
            self.git("-C", str(linked), "rev-parse", "--git-path", "index").stdout.strip()
        )

        def source_snapshot() -> tuple[dict[Path, bytes], list[tuple[bytes, int]]]:
            return (
                {path.relative_to(objects): path.read_bytes()
                 for path in objects.rglob("*") if path.is_file()},
                [(index.read_bytes(), index.stat().st_mtime_ns)
                 for index in (git_dir / "index", linked_index)],
            )

        before = source_snapshot()
        self.assertTrue(before[0])
        control = self.root / "writable-control"
        self.git("clone", "-q", "--no-local", "--no-checkout", str(self.repo), str(control))
        expected_tree = self.git(
            "-C", str(control), "merge-tree", "--write-tree", base, branch
        ).stdout.strip()
        self.assertIn(
            "feature line\nmiddle-a\nmiddle-b\nmiddle-c\nbase line",
            self.git("-C", str(control), "show", f"{expected_tree}:layout.txt").stdout,
        )
        self.assertNotIn(Path(expected_tree[:2], expected_tree[2:]), before[0])

        scratch = self.root / "trial-scratch"
        scratch.mkdir()
        env = {**os.environ, "BASE_SHA": base, "BRANCH_SHA": branch, "TMPDIR": str(scratch)}
        result = subprocess.run(
            ["bash", "-c", isolated_merge_recipe()],
            cwd=linked, env=env, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [expected_tree, "Base-to-result changed paths:", "M\tlayout.txt"],
        )
        self.assertEqual(source_snapshot(), before)
        self.assertEqual(list(scratch.glob("git-trial-objects.*")), [])

        result = subprocess.run(
            ["bash", str(SCRIPT), branch, base, "--no-fetch"],
            cwd=linked, env=env, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("UNMERGED / NEEDS REVIEW", result.stdout)
        self.assertNotIn("cannot prove content", result.stderr)
        self.assertEqual(source_snapshot(), before)
        self.assertEqual(list(scratch.glob("git-trial-objects.*")), [])

    def test_trial_merge_rejects_scratch_inside_protected_directories(self) -> None:
        self.write("base.txt", "base\n")
        self.commit("base")
        self.in_repo("switch", "-qc", "feature")
        self.write("feature.txt", "feature\n")
        self.commit("feature")
        self.in_repo("switch", "-q", "main")
        self.write("main.txt", "main\n")
        self.commit("main diverges")
        base = self.in_repo("rev-parse", "main").stdout.strip()
        branch = self.in_repo("rev-parse", "feature").stdout.strip()
        linked = self.root / "linked"
        self.in_repo("worktree", "add", "-q", "--detach", str(linked), base)
        common = self.repo / ".git"
        objects = common / "objects"
        alias = self.root / "scratch-alias"
        alias.symlink_to(objects, target_is_directory=True)
        external_objects = self.root / "external-objects"
        external_scratch = external_objects / "scratch"
        external_scratch.mkdir(parents=True)
        override_store = {
            "GIT_OBJECT_DIRECTORY": str(external_objects),
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(objects),
        }
        file_alternate = self.root / "file alternate"
        file_scratch = file_alternate / "scratch"
        file_scratch.mkdir(parents=True)
        (objects / "info/alternates").write_text(
            f"# comment\n{os.path.relpath(file_alternate, objects)}\n", encoding="utf-8",
        )
        startup = self.root / "record-mktemp.sh"
        startup.write_text(
            "mktemp() { printf 'mktemp invoked\\n' >&2; command mktemp \"$@\"; }\n",
            encoding="utf-8",
        )

        commands = (
            ["bash", str(SCRIPT), branch, base],
            ["bash", "-c", isolated_merge_recipe()],
            ["/bin/bash", "-c", isolated_merge_recipe()],
        )
        cases = (
            (objects, objects, {}),
            (alias, objects, {}),
            (common, common, {}),
            (linked, linked, {}),
            (external_scratch, external_objects, override_store),
            (external_scratch, external_objects,
             {"GIT_ALTERNATE_OBJECT_DIRECTORIES": str(external_objects)}),
            (file_scratch, file_alternate, {}),
        )
        for scratch, protected, overrides in cases:
            for command in commands:
                with self.subTest(scratch=scratch, bash=command[0], entry=command[1]):
                    before = set(protected.rglob("*"))
                    env = {
                        **os.environ, **overrides, "BASE_SHA": base, "BRANCH_SHA": branch,
                        "TMPDIR": str(scratch), "BASH_ENV": str(startup),
                    }
                    result = subprocess.run(
                        command, cwd=linked, env=env, capture_output=True, text=True
                    )
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertIn("TMPDIR must be outside", result.stderr)
                    self.assertNotIn("mktemp invoked", result.stderr)
                    self.assertEqual(set(protected.rglob("*")), before)

    def test_relative_tmpdir_from_subdirectory_rejects_worktree_root(self) -> None:
        self.write("base.txt", "base\n")
        self.commit("base")
        self.in_repo("switch", "-qc", "feature")
        self.write("feature.txt", "feature\n")
        self.commit("feature")
        subdirectory = self.repo / "nested"
        subdirectory.mkdir()
        startup = self.root / "record-mktemp.sh"
        startup.write_text(
            "mktemp() { printf 'mktemp invoked\\n' >&2; return 42; }\n",
            encoding="utf-8",
        )
        before = set(self.repo.rglob("*"))

        result = subprocess.run(
            ["bash", str(SCRIPT), "feature", "main", "--no-fetch"],
            cwd=subdirectory,
            env={**os.environ, "TMPDIR": "..", "BASH_ENV": str(startup)},
            capture_output=True, text=True,
        )

        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn("mktemp invoked", result.stderr)
        self.assertIn("TMPDIR must be outside", result.stderr)
        self.assertEqual(set(self.repo.rglob("*")), before)

    @unittest.skipUnless(HAS_WRITE_TREE, "git merge-tree --write-tree needs git >= 2.38")
    def test_cleanup_failure_preserves_verdict_and_bash_env_exit_trap(self) -> None:
        self.write("base.txt", "base\n")
        self.commit("base")
        self.in_repo("switch", "-qc", "feature")
        self.write("feature.txt", "feature\n")
        self.commit("feature")
        self.in_repo("switch", "-qc", "pending")
        self.write("pending.txt", "pending\n")
        self.commit("pending")
        self.in_repo("switch", "-q", "main")
        self.in_repo("merge", "-q", "--squash", "feature")
        self.in_repo("commit", "-qm", "squash feature")

        startup = self.root / "caller-startup.sh"
        startup.write_text(
            "trap 'printf \"caller EXIT: %s\\n\" \"$?\" >&2' EXIT\n"
            "rm() { return 42; }\n",
            encoding="utf-8",
        )
        cases = (("feature", 0, "MERGED (content contained)"),
                 ("pending", 1, "UNMERGED / NEEDS REVIEW"))
        for branch, expected, verdict in cases:
            with self.subTest(branch=branch):
                scratch = self.root / f"scratch-{branch}"
                scratch.mkdir()
                env = {**os.environ, "TMPDIR": str(scratch), "BASH_ENV": str(startup)}
                result = subprocess.run(
                    ["bash", str(SCRIPT), branch, "main", "--no-fetch"],
                    cwd=self.repo, env=env, capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                self.assertIn(verdict, result.stdout)
                self.assertIn("warning: could not remove trial-merge object directory", result.stderr)
                self.assertEqual(result.stderr.count(f"caller EXIT: {expected}\n"), 1)
                self.assertEqual(len(list(scratch.glob("git-trial-objects.*"))), 1)

    # ---- MERGED verdicts -----------------------------------------------------

    def test_ancestor_branch_is_merged(self) -> None:
        self.seed_base()
        self.in_repo("branch", "feat")
        result = self.run_script("feat", "origin/main")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("MERGED (ancestor)", result.stdout)
        self.assertIn("Preservation before retirement", result.stdout)
        self.assertNotIn("Safe to delete", result.stdout)

    @unittest.skipUnless(HAS_WRITE_TREE, "git merge-tree --write-tree needs git >= 2.38")
    def test_squash_merged_branch_is_content_contained(self) -> None:
        """The case the script exists for: the count says ahead, the content is upstream."""
        self.seed_base()
        self.in_repo("switch", "-qc", "feat")
        self.write("f.txt", "feature\n")
        self.commit("feature work")
        self.in_repo("switch", "-q", "main")
        self.in_repo("merge", "-q", "--squash", "feat")
        self.in_repo("commit", "-q", "-m", "squash of feat")
        self.in_repo("push", "-q", "origin", "main")

        # The commit count still calls the branch unmerged; the verdict must not.
        ahead = self.in_repo("rev-list", "--count", "origin/main..feat").stdout.strip()
        self.assertNotEqual(ahead, "0", "fixture no longer reproduces the squash illusion")

        result = self.run_script("feat", "origin/main")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("MERGED (content contained)", result.stdout)
        self.assertIn("Preservation before retirement", result.stdout)
        self.assertNotIn("Safe to delete", result.stdout)

    # ---- UNMERGED verdicts (the safety-biased direction) ---------------------

    def test_genuinely_unmerged_branch_needs_review(self) -> None:
        self.seed_base()
        self.in_repo("switch", "-qc", "feat")
        self.write("f.txt", "unmerged\n")
        self.commit("unmerged work")
        self.in_repo("switch", "-q", "main")
        result = self.run_script("feat", "origin/main")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("UNMERGED / NEEDS REVIEW", result.stdout)
        # The contribution listing is what makes the verdict actionable.
        self.assertIn("f.txt", result.stdout)

    def test_conflicting_branch_reports_review_instead_of_aborting(self) -> None:
        """A conflict makes `merge-tree` exit 1 under `set -e`.

        The script captures that status inside an `if` for exactly this reason. If that
        guard regresses, the script dies before printing any verdict — so assert both the
        exit code and that the verdict text was actually reached.
        """
        self.write("shared.txt", "v1\n")
        self.commit("base")
        self.in_repo("switch", "-qc", "feat")
        self.write("shared.txt", "branch version\n")
        self.commit("branch edit")
        self.in_repo("switch", "-q", "main")
        self.write("shared.txt", "main version\n")
        self.commit("main edit")
        self.in_repo("push", "-q", "origin", "main")

        result = self.run_script("feat", "origin/main")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("UNMERGED / NEEDS REVIEW", result.stdout)

    def test_large_conflict_output_does_not_crash_with_sigpipe(self) -> None:
        """A conflict big enough to overflow a pipe buffer must not crash the script.

        `test_conflicting_branch_reports_review_instead_of_aborting` above covers a
        single-file conflict, whose `git merge-tree` output is a handful of lines — far
        short of a pipe buffer. This fixture reproduces a failure actually measured on a
        real branch pair: hundreds of conflicting files make `git merge-tree
        --write-tree`'s output large enough (real case: 869 lines / 248KB) that piping it
        through `head -1` lets `head` close its read end as soon as it has one line,
        before `printf` finishes writing the rest — `printf` gets SIGPIPE, and the
        unguarded assignment exits the script with 141 under `set -e`, before any verdict
        is printed.
        """
        self.seed_base()
        self.in_repo("switch", "-qc", "ours")
        file_count = 450
        for i in range(file_count):
            self.write(f"files/f{i}.txt", f"ours version of file {i}, padding padding padding\n")
        self.commit("ours edits every file")
        self.in_repo("switch", "-q", "main")
        for i in range(file_count):
            self.write(f"files/f{i}.txt", f"main version of file {i}, padding padding padding\n")
        self.commit("main edits every file too")
        self.in_repo("push", "-q", "origin", "main")

        # Self-check: confirm the fixture still produces output bigger than a pipe
        # buffer, so a future git version that shrinks the conflict-report format can't
        # make this test silently stop exercising the SIGPIPE path.
        raw = subprocess.run(
            ["git", "-C", str(self.repo), "merge-tree", "--write-tree", "origin/main", "ours"],
            capture_output=True,
            text=True,
        )
        self.assertGreater(
            len(raw.stdout) + len(raw.stderr),
            65536,
            "fixture's merge-tree output no longer exceeds a pipe buffer; "
            "raise file_count so this test still reproduces the SIGPIPE case",
        )

        result = self.run_script("ours", "origin/main")
        self.assertNotEqual(
            result.returncode,
            141,
            "script crashed with SIGPIPE (141) instead of reporting a verdict: "
            + result.stdout
            + result.stderr,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("UNMERGED / NEEDS REVIEW", result.stdout)

    def test_branch_deleting_a_file_the_base_keeps_is_unmerged(self) -> None:
        """Proves the verdict is a real merge, not an "are the additions present?" scan.

        The branch adds nothing at all; it removes a file. Merging it would change base,
        so containment is false even though every line the branch touched exists upstream.
        """
        self.write("a.txt", "a\n")
        self.write("keep.txt", "keep\n")
        self.commit("base")
        self.in_repo("push", "-q", "origin", "main")
        self.in_repo("switch", "-qc", "feat")
        self.in_repo("rm", "-q", "keep.txt")
        self.in_repo("commit", "-q", "-m", "branch deletes keep.txt")
        self.in_repo("switch", "-q", "main")

        result = self.run_script("feat", "origin/main")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("UNMERGED / NEEDS REVIEW", result.stdout)

    def test_textual_subset_of_base_is_still_unmerged(self) -> None:
        """Base's final file is a superset of the branch's, yet the verdict stays UNMERGED.

        Calibrated against the script, not assumed: containment is decided by a three-way
        merge, and both sides edited the same region, so merging still changes base. A
        future "the branch's lines are all present upstream" shortcut would flip this to
        MERGED and delete real work — this test is what would catch that.
        """
        self.write("a.txt", "l1\n")
        self.commit("base")
        self.in_repo("switch", "-qc", "feat")
        self.write("a.txt", "l1\nl2\n")
        self.commit("branch adds l2")
        self.in_repo("switch", "-q", "main")
        self.write("a.txt", "l1\nl2\nl3\n")
        self.commit("base has l2 and more")
        self.in_repo("push", "-q", "origin", "main")

        result = self.run_script("feat", "origin/main")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("UNMERGED / NEEDS REVIEW", result.stdout)

    # ---- ref resolution ------------------------------------------------------

    def test_local_branch_outranks_remote_and_the_output_says_so(self) -> None:
        """The local branch is the superset (it may hold unpushed commits) and is what
        `git branch -D` would delete, so it must be the one judged — and the divergence
        must be announced, or the verdict is silently about the wrong ref."""
        self.seed_base()
        self.in_repo("switch", "-qc", "feat")
        self.write("f.txt", "pushed\n")
        self.commit("pushed part")
        self.in_repo("push", "-q", "origin", "feat")
        self.write("f.txt", "pushed\nlocal only\n")
        self.commit("local-only extra")
        self.in_repo("switch", "-q", "main")

        result = self.run_script("feat", "origin/main")
        self.assertIn("judging the LOCAL branch", result.stdout)
        self.assertIn("refs/heads/feat", result.stdout)

    def test_branch_named_like_a_directory_resolves_as_a_ref(self) -> None:
        """A branch called `docs` in a repo that also has `docs/` must resolve as a ref.

        Scope, stated because the obvious wider claim is false: this does NOT exercise the
        `--` pathspec guard on the step-3 diff. Removing that guard was measured to leave
        every test here green, because the script resolves the argument to a fully
        qualified `refs/heads/docs` before the diff runs, so no ambiguity reaches it. The
        guard is defensive depth, not a behaviour this suite covers.
        """
        self.write("docs/x.md", "doc\n")
        self.commit("base")
        self.in_repo("push", "-q", "origin", "main")
        self.in_repo("switch", "-qc", "docs")
        self.write("docs/x.md", "doc\nmore\n")
        self.commit("docs work")
        self.in_repo("switch", "-q", "main")

        result = self.run_script("docs", "origin/main")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("refs/heads/docs", result.stdout)
        self.assertNotIn("fatal:", result.stderr)

    # ---- refusals and degraded modes ----------------------------------------

    def test_base_ref_itself_is_refused(self) -> None:
        self.seed_base()
        result = self.run_script("main", "main")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("is the base ref itself", result.stderr)

    def test_unresolvable_branch_is_a_usage_error(self) -> None:
        self.seed_base()
        result = self.run_script("no-such-branch", "origin/main")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("cannot resolve branch ref", result.stderr)

    def test_unresolvable_base_is_a_usage_error(self) -> None:
        self.seed_base()
        self.in_repo("branch", "feat")
        result = self.run_script("feat", "no-such-base")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("cannot resolve base ref", result.stderr)

    def test_missing_argument_is_a_usage_error(self) -> None:
        result = self.run_script()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("usage:", result.stderr)

    def test_outside_a_repository_is_an_error(self) -> None:
        outside = self.root / "not-a-repo"
        outside.mkdir()
        result = subprocess.run(
            ["bash", str(SCRIPT), "feat"],
            cwd=str(outside),
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("not inside a Git repository", result.stderr)

    def test_unreachable_remote_still_yields_a_verdict_from_cached_refs(self) -> None:
        """Offline must degrade to a verdict plus a warning, not to no verdict."""
        self.seed_base()
        self.in_repo("switch", "-qc", "feat")
        self.write("f.txt", "work\n")
        self.commit("work")
        self.in_repo("switch", "-q", "main")
        self.in_repo("remote", "set-url", "origin", str(self.root / "gone.git"))

        result = self.run_script("feat", "origin/main")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("fetch failed", result.stderr)
        self.assertIn("UNMERGED / NEEDS REVIEW", result.stdout)


if __name__ == "__main__":
    unittest.main()
