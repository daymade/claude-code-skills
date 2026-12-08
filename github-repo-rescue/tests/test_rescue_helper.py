#!/usr/bin/env python3
"""Unit tests for github-repo-rescue/scripts/rescue_helper.py."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = SKILL_ROOT / "scripts" / "rescue_helper.py"


def _isolated_git_env() -> dict[str, str]:
    env = os.environ.copy()
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_SYSTEM"] = os.devnull
    env["GIT_AUTHOR_NAME"] = "Test User"
    env["GIT_AUTHOR_EMAIL"] = "test@example.com"
    env["GIT_COMMITTER_NAME"] = "Test User"
    env["GIT_COMMITTER_EMAIL"] = "test@example.com"
    return env


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        check=True,
        env=_isolated_git_env(),
    )
    return proc.stdout.strip()


def _run_helper(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
        env=_isolated_git_env(),
    )


class TestRankForks(unittest.TestCase):
    def test_prefers_upstream_recognized_clean_complete_fork_over_high_star_diverged_fork(self) -> None:
        pristine_sha = "a" * 40
        diverged_sha = "b" * 40
        fixture = {
            "upstream_commits_recognized": {
                pristine_sha: True,
                diverged_sha: False,
            },
            "forks": [
                {
                    "full_name": "popular/project",
                    "default_branch": "main",
                    "head_sha": diverged_sha,
                    "branch_count": 5,
                    "tag_count": 9,
                    "stargazers_count": 500,
                    "third_party_commits_ahead": 3,
                },
                {
                    "full_name": "partial/project",
                    "default_branch": "main",
                    "head_sha": pristine_sha,
                    "branch_count": 1,
                    "tag_count": 0,
                    "stargazers_count": 50,
                    "third_party_commits_ahead": 0,
                },
                {
                    "full_name": "complete/project",
                    "default_branch": "main",
                    "head_sha": pristine_sha,
                    "branch_count": 5,
                    "tag_count": 9,
                    "stargazers_count": 0,
                    "third_party_commits_ahead": 0,
                },
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            fixture_path = Path(td) / "forks.json"
            fixture_path.write_text(json.dumps(fixture), encoding="utf-8")
            proc = _run_helper(
                "rank-forks",
                "--upstream",
                "upstream-org/project",
                "--forks-json",
                str(fixture_path),
                "--no-upstream-probe",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(out["recommended_fork"], "complete/project")
            self.assertEqual(out["ranked_forks"][0]["full_name"], "complete/project")
            self.assertEqual(out["ranked_forks"][0]["warnings"], [])
            self.assertIn("fewer_branches_than_peer_max:1/5", out["ranked_forks"][1]["warnings"])
            self.assertIn("head_sha_not_recognized_by_upstream_api", out["ranked_forks"][2]["warnings"])
            self.assertIn("third_party_commits_ahead:3", out["ranked_forks"][2]["warnings"])

    def test_empty_forks_returns_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fixture_path = Path(td) / "empty.json"
            fixture_path.write_text("[]", encoding="utf-8")
            proc = _run_helper(
                "rank-forks",
                "--upstream",
                "upstream-org/project",
                "--forks-json",
                str(fixture_path),
                "--no-upstream-probe",
            )
            self.assertEqual(proc.returncode, 1)
            out = json.loads(proc.stdout)
            self.assertIsNone(out["recommended_fork"])

    def test_invalid_slug_fails_closed_exit_2(self) -> None:
        proc = _run_helper("rank-forks", "--upstream", "not-a-valid-slug", "--no-upstream-probe")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("Invalid GitHub repository slug", proc.stderr)


class TestAuditSubmodulesAndVerifyArchive(unittest.TestCase):
    def _create_sample_repos(self, base: Path) -> tuple[Path, Path, str, str]:
        sub_src = base / "sub-src"
        sub_src.mkdir()
        _git(sub_src, "init", "-b", "main")
        (sub_src / "lib.py").write_text("VALUE = 1\n", encoding="utf-8")
        _git(sub_src, "add", "lib.py")
        _git(sub_src, "commit", "-m", "init sub")
        sub_sha = _git(sub_src, "rev-parse", "HEAD")

        main_src = base / "main-src"
        main_src.mkdir()
        _git(main_src, "init", "-b", "main")
        (main_src / "README.md").write_text("# Sample\n", encoding="utf-8")
        (main_src / ".gitattributes").write_text("*.bin filter=lfs diff=lfs merge=lfs -text\n", encoding="utf-8")
        (main_src / ".gitmodules").write_text(
            '[submodule "deps/sub"]\n\tpath = deps/sub\n\turl = https://github.com/upstream-org/sub.git\n',
            encoding="utf-8",
        )
        _git(main_src, "add", "README.md", ".gitattributes", ".gitmodules")
        _git(main_src, "update-index", "--add", "--cacheinfo", f"160000,{sub_sha},deps/sub")
        _git(main_src, "commit", "-m", "init main with gitlink")
        _git(main_src, "tag", "v1.0.0")
        main_sha = _git(main_src, "rev-parse", "HEAD")

        mirror = base / "main.git"
        subprocess.run(
            ["git", "clone", "--quiet", "--mirror", str(main_src), str(mirror)],
            check=True,
            env=_isolated_git_env(),
        )
        return mirror, sub_src, main_sha, sub_sha

    def test_audit_submodules_detects_gitlink_lfs_and_sibling_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            mirror, sub_src, _, sub_sha = self._create_sample_repos(base)

            # Without sibling repo + --require-resolved -> exit 1
            proc_unres = _run_helper(
                "audit-submodules",
                "--repo",
                str(mirror),
                "--ref",
                "main",
                "--require-resolved",
            )
            self.assertEqual(proc_unres.returncode, 1)
            unres = json.loads(proc_unres.stdout)
            self.assertEqual(unres["submodule_count"], 1)
            self.assertEqual(unres["submodules"][0]["pinned_commit"], sub_sha)
            self.assertEqual(unres["submodules"][0]["status"], "unchecked_external_dependency")
            self.assertEqual(unres["lfs_rule_count"], 1)

            # With rescued sibling repo -> exit 0 and status ok
            proc_ok = _run_helper(
                "audit-submodules",
                "--repo",
                str(mirror),
                "--ref",
                "main",
                "--sibling-repo",
                str(sub_src),
                "--require-resolved",
            )
            self.assertEqual(proc_ok.returncode, 0, proc_ok.stderr)
            resolved = json.loads(proc_ok.stdout)
            self.assertEqual(resolved["submodules"][0]["status"], "ok")
            self.assertEqual(len(resolved["submodules"][0]["resolvable_in_siblings"]), 1)

    def test_verify_archive_end_to_end_and_rejects_corruption(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            mirror, _, main_sha, _ = self._create_sample_repos(base)
            bundle = base / "sample-rescue.bundle"
            manifest = base / "manifest.json"
            _git(mirror, "bundle", "create", str(bundle), "--all")

            proc_ok = _run_helper(
                "verify-archive",
                "--mirror",
                str(mirror),
                "--bundle",
                str(bundle),
                "--expected-branch",
                "main",
                "--expected-sha",
                main_sha,
                "--write-manifest",
                str(manifest),
            )
            self.assertEqual(proc_ok.returncode, 0, proc_ok.stderr)
            out = json.loads(proc_ok.stdout)
            self.assertEqual(out["status"], "passed")
            self.assertTrue(out["fsck_ok"])
            self.assertTrue(out["bundle_verify_ok"])
            self.assertTrue(out["fresh_clone"]["clone_ok"])
            self.assertEqual(out["fresh_clone"]["head_sha"], main_sha)
            self.assertEqual(out["fresh_clone"]["tag_count"], 1)

            # Verify reading back written manifest succeeds
            proc_check = _run_helper(
                "verify-archive",
                "--mirror",
                str(mirror),
                "--bundle",
                str(bundle),
                "--expected-branch",
                "main",
                "--manifest",
                str(manifest),
            )
            self.assertEqual(proc_check.returncode, 0, proc_check.stderr)
            self.assertTrue(json.loads(proc_check.stdout)["manifest_check"]["bundle_sha256_matched"])

            # Corrupt bundle must fail closed with exit 1
            bad_bundle = base / "corrupt.bundle"
            bad_bundle.write_bytes(b"not a valid git bundle")
            proc_bad = _run_helper(
                "verify-archive",
                "--mirror",
                str(mirror),
                "--bundle",
                str(bad_bundle),
                "--expected-branch",
                "main",
            )
            self.assertEqual(proc_bad.returncode, 1)
            bad_out = json.loads(proc_bad.stdout)
            self.assertEqual(bad_out["status"], "failed")
            self.assertFalse(bad_out["bundle_verify_ok"])


if __name__ == "__main__":
    unittest.main()
