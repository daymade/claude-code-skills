from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "git_preserve_shared_wip.py"


class GitPreserveSharedWipTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.backup = self.root / "backup"
        self.git("init", "-q", "-b", "topic")
        self.git("config", "user.name", "Preserve Control")
        self.git("config", "user.email", "preserve@example.test")
        (self.repo / "base.txt").write_text("base\n", encoding="utf-8")
        self.git("add", "base.txt")
        self.git("commit", "-qm", "base")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(self.repo), *args],
            check=check,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    def preserve(self, *operation: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--repo",
                str(self.repo),
                "--backup",
                str(self.backup),
                "--",
                *operation,
            ],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    def load_preserver_module(self):
        spec = importlib.util.spec_from_file_location("git_preserve_shared_wip", SCRIPT)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def assert_wip_restored(self) -> None:
        self.assertEqual(self.git("branch", "--show-current").stdout.strip(), "topic")
        self.assertEqual((self.repo / "base.txt").read_text(encoding="utf-8"), "staged\nunstaged\n")
        self.assertIn("staged", self.git("diff", "--cached").stdout)
        self.assertIn("unstaged", self.git("diff").stdout)

    def make_staged_and_unstaged_wip(self) -> None:
        (self.repo / "base.txt").write_text("staged\n", encoding="utf-8")
        self.git("add", "base.txt")
        (self.repo / "base.txt").write_text("staged\nunstaged\n", encoding="utf-8")

    def test_success_restores_staged_and_unstaged_boundary(self) -> None:
        self.make_staged_and_unstaged_wip()
        result = self.preserve(sys.executable, "-c", "pass")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_wip_restored()

    def test_operation_failure_still_restores(self) -> None:
        self.make_staged_and_unstaged_wip()
        result = self.preserve(sys.executable, "-c", "raise SystemExit(7)")
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assert_wip_restored()

    def test_staged_new_with_unstaged_edit_round_trips(self) -> None:
        (self.repo / "new.txt").write_text("staged\n", encoding="utf-8")
        self.git("add", "new.txt")
        (self.repo / "new.txt").write_text("staged\nunstaged\n", encoding="utf-8")
        result = self.preserve(sys.executable, "-c", "pass")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.repo / "new.txt").read_text(encoding="utf-8"), "staged\nunstaged\n")
        self.assertIn("A", self.git("status", "--porcelain=v1").stdout)

    def test_rename_with_unstaged_edit_round_trips(self) -> None:
        self.git("mv", "base.txt", "renamed.txt")
        (self.repo / "renamed.txt").write_text("base\nunstaged\n", encoding="utf-8")
        result = self.preserve(sys.executable, "-c", "pass")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.repo / "base.txt").exists())
        self.assertEqual((self.repo / "renamed.txt").read_text(encoding="utf-8"), "base\nunstaged\n")

    def test_staged_deletion_with_untracked_replacement_round_trips(self) -> None:
        self.git("rm", "-q", "base.txt")
        (self.repo / "base.txt").write_text("untracked-replacement\n", encoding="utf-8")
        before_status = self.git("status", "--porcelain=v1").stdout
        result = self.preserve(sys.executable, "-c", "pass")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git("status", "--porcelain=v1").stdout, before_status)
        self.assertEqual((self.repo / "base.txt").read_text(encoding="utf-8"), "untracked-replacement\n")

    def test_assume_unchanged_hidden_wip_is_rejected_before_mutation(self) -> None:
        self.git("update-index", "--assume-unchanged", "base.txt")
        (self.repo / "base.txt").write_text("hidden-wip\n", encoding="utf-8")
        result = self.preserve(sys.executable, "-c", "pass")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("assume-unchanged/skip-worktree", result.stderr)
        self.assertEqual((self.repo / "base.txt").read_text(encoding="utf-8"), "hidden-wip\n")

    def test_skip_worktree_hidden_wip_is_rejected_before_mutation(self) -> None:
        self.git("update-index", "--skip-worktree", "base.txt")
        (self.repo / "base.txt").write_text("hidden-wip\n", encoding="utf-8")
        result = self.preserve(sys.executable, "-c", "pass")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("assume-unchanged/skip-worktree", result.stderr)
        self.assertEqual((self.repo / "base.txt").read_text(encoding="utf-8"), "hidden-wip\n")

    def test_intent_to_add_is_rejected_before_mutation(self) -> None:
        (self.repo / "intent.txt").write_text("intent\n", encoding="utf-8")
        self.git("add", "-N", "intent.txt")
        result = self.preserve(sys.executable, "-c", "pass")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("intent-to-add", result.stderr)
        self.assertEqual((self.repo / "intent.txt").read_text(encoding="utf-8"), "intent\n")

    def test_restore_collision_fails_closed_and_retains_backup(self) -> None:
        self.make_staged_and_unstaged_wip()
        (self.repo / "keep.txt").write_text("original-untracked\n", encoding="utf-8")
        operation = (
            "from pathlib import Path; "
            "Path('keep.txt').write_text('operation-collision\\n', encoding='utf-8')"
        )
        result = self.preserve(sys.executable, "-c", operation)
        self.assertEqual(result.returncode, 125, result.stderr)
        self.assertIn("refusing to overwrite untracked path", result.stderr)
        self.assertEqual(
            (self.backup / "untracked" / "keep.txt").read_text(encoding="utf-8"),
            "original-untracked\n",
        )

    def test_head_move_is_rejected_and_backup_retained(self) -> None:
        self.make_staged_and_unstaged_wip()
        result = self.preserve("git", "commit", "--allow-empty", "-qm", "operation-moved-head")
        self.assertEqual(result.returncode, 125, result.stderr)
        self.assertIn("original HEAD changed", result.stderr)
        self.assertTrue((self.backup / "staged.patch").is_file())

    def test_unstaged_reversal_failure_restores_snapshots(self) -> None:
        self.make_staged_and_unstaged_wip()
        (self.repo / "keep.txt").write_text("untracked\n", encoding="utf-8")
        module = self.load_preserver_module()
        original_run_git = module.run_git

        def injected(repo, *args, **kwargs):
            if args[:3] == ("apply", "-R", "--binary"):
                raise module.PreservationError("injected unstaged reversal failure")
            return original_run_git(repo, *args, **kwargs)

        module.run_git = injected
        preserver = module.SharedWipPreserver(self.repo, self.backup)
        self.assertEqual(preserver.run([sys.executable, "-c", "pass"]), 1)
        self.assert_wip_restored()
        self.assertEqual((self.repo / "keep.txt").read_text(encoding="utf-8"), "untracked\n")

    def test_staged_reversal_failure_before_apply_restores_snapshots(self) -> None:
        self.make_staged_and_unstaged_wip()
        (self.repo / "keep.txt").write_text("untracked\n", encoding="utf-8")
        module = self.load_preserver_module()
        original_run_git = module.run_git

        def injected(repo, *args, **kwargs):
            if args[:3] == ("apply", "--index", "-R"):
                raise module.PreservationError("injected staged reversal failure")
            return original_run_git(repo, *args, **kwargs)

        module.run_git = injected
        preserver = module.SharedWipPreserver(self.repo, self.backup)
        self.assertEqual(preserver.run([sys.executable, "-c", "pass"]), 1)
        self.assert_wip_restored()
        self.assertEqual((self.repo / "keep.txt").read_text(encoding="utf-8"), "untracked\n")

    def test_staged_reversal_failure_after_apply_restores_snapshots(self) -> None:
        self.make_staged_and_unstaged_wip()
        (self.repo / "keep.txt").write_text("untracked\n", encoding="utf-8")
        module = self.load_preserver_module()
        original_run_git = module.run_git

        def injected(repo, *args, **kwargs):
            result = original_run_git(repo, *args, **kwargs)
            if args[:3] == ("apply", "--index", "-R"):
                raise module.PreservationError("injected post-apply staged reversal failure")
            return result

        module.run_git = injected
        preserver = module.SharedWipPreserver(self.repo, self.backup)
        self.assertEqual(preserver.run([sys.executable, "-c", "pass"]), 1)
        self.assert_wip_restored()
        self.assertEqual((self.repo / "keep.txt").read_text(encoding="utf-8"), "untracked\n")

    def test_tracked_restore_failure_still_restores_untracked(self) -> None:
        self.make_staged_and_unstaged_wip()
        (self.repo / "keep.txt").write_text("untracked\n", encoding="utf-8")
        module = self.load_preserver_module()
        preserver = module.SharedWipPreserver(self.repo, self.backup)

        def fail_tracked_restore():
            raise module.PreservationError("injected tracked restore failure")

        preserver.restore_tracked = fail_tracked_restore
        self.assertEqual(preserver.run([sys.executable, "-c", "pass"]), 125)
        self.assertEqual((self.repo / "keep.txt").read_text(encoding="utf-8"), "untracked\n")


if __name__ == "__main__":
    unittest.main()
