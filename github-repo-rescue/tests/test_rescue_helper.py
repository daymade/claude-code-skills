#!/usr/bin/env python3
"""Unit tests for github-repo-rescue/scripts/rescue_helper.py."""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = SKILL_ROOT / "scripts" / "rescue_helper.py"


def _load_helper_module():
    spec = importlib.util.spec_from_file_location("rescue_helper", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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
    def test_cfor_200_does_not_let_unique_modified_fork_beat_multi_fork_consensus(self) -> None:
        pristine_sha = "a" * 40
        modified_sha = "b" * 40
        # Under GitHub CFOR, both SHAs return HTTP 200 on repos/UPSTREAM/REPO/commits/<sha>.
        fixture = {
            "in_upstream_object_network": {
                pristine_sha: True,
                modified_sha: True,
            },
            "forks": [
                {
                    "full_name": "popular-modified/project",
                    "default_branch": "main",
                    "head_sha": modified_sha,
                    "commit_date": "2026-12-01T00:00:00Z",
                    "branch_count": 12,
                    "tag_count": 15,
                    "stargazers_count": 500,
                    "third_party_commits_ahead": None,
                },
                {
                    "full_name": "partial-clean/project",
                    "default_branch": "main",
                    "head_sha": pristine_sha,
                    "commit_date": "2026-11-20T00:00:00Z",
                    "branch_count": 1,
                    "tag_count": 0,
                    "stargazers_count": 50,
                    "third_party_commits_ahead": 0,
                },
                {
                    "full_name": "complete-clean/project",
                    "default_branch": "main",
                    "head_sha": pristine_sha,
                    "commit_date": "2026-11-20T00:00:00Z",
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
            self.assertEqual(out["recommended_fork"], "complete-clean/project")
            self.assertEqual(out["ranked_forks"][0]["warnings"], [])
            # Peer comparison is same-SHA only, so 12 personal branches on modified fork do not penalize clean peers.
            self.assertIn("fewer_branches_than_same_sha_peer:1/5", out["ranked_forks"][1]["warnings"])
            # CFOR HTTP 200 must NOT suppress unique_uncorroborated_head_sha.
            self.assertIn("unique_uncorroborated_head_sha", out["ranked_forks"][2]["warnings"])

    def test_newer_consensus_beats_stale_ancestor_with_more_branches(self) -> None:
        fresh_sha = "c" * 40
        stale_sha = "d" * 40
        fixture = {
            "in_upstream_object_network": {fresh_sha: True, stale_sha: True},
            "stale_ancestor_shas": [stale_sha],
            "forks": [
                {
                    "full_name": "old-2011-fork/project",
                    "head_sha": stale_sha,
                    "commit_date": "2011-05-01T00:00:00Z",
                    "branch_count": 7,
                    "tag_count": 3,
                },
                {
                    "full_name": "fresh-a/project",
                    "head_sha": fresh_sha,
                    "commit_date": "2026-11-25T00:00:00Z",
                    "branch_count": 1,
                    "tag_count": 0,
                },
                {
                    "full_name": "fresh-b/project",
                    "head_sha": fresh_sha,
                    "commit_date": "2026-11-25T00:00:00Z",
                    "branch_count": 2,
                    "tag_count": 0,
                },
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "forks.json"
            fp.write_text(json.dumps(fixture), encoding="utf-8")
            proc = _run_helper(
                "rank-forks", "--upstream", "upstream-org/project", "--forks-json", str(fp), "--no-upstream-probe"
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(out["recommended_fork"], "fresh-b/project")
            self.assertIn("stale_ancestor_of_newer_consensus", out["ranked_forks"][-1]["warnings"])

    def test_rejects_duplicate_fork_non_int_and_negative_ahead_fail_closed(self) -> None:
        bad_cases = [
            [{"full_name": "a/b", "head_sha": "a" * 40, "branch_count": "five"}],
            [{"full_name": "a/b", "head_sha": "a" * 40}, {"full_name": "a/b", "head_sha": "a" * 40}],
            [{"full_name": "A/b", "head_sha": "a" * 40}, {"full_name": "a/b", "head_sha": "a" * 40}],
            [{"full_name": "a/b", "head_sha": "a" * 40, "third_party_commits_ahead": -5}],
        ]
        with tempfile.TemporaryDirectory() as td:
            for idx, payload in enumerate(bad_cases):
                fp = Path(td) / f"bad_{idx}.json"
                fp.write_text(json.dumps(payload), encoding="utf-8")
                proc = _run_helper(
                    "rank-forks", "--upstream", "upstream-org/project", "--forks-json", str(fp), "--no-upstream-probe"
                )
                self.assertEqual(proc.returncode, 2, f"case {idx} stderr={proc.stderr}")
                self.assertIn("error:", proc.stderr)

    def test_mixed_sort_interleaves_newest_and_stargazers_under_low_probe_cap(self) -> None:
        mod = _load_helper_module()
        newest_bucket = [
            {"full_name": f"new{i}/repo", "default_branch": "main", "size": 10, "stargazers_count": 0}
            for i in range(25)
        ]
        # Include a case-variant duplicate of new0/repo plus distinct starred forks
        star_bucket = [
            {"full_name": "NEW0/repo", "default_branch": "main", "size": 10, "stargazers_count": 50},
            *[
                {"full_name": f"star{i}/repo", "default_branch": "main", "size": 10, "stargazers_count": 100 - i}
                for i in range(25)
            ],
        ]
        interleaved = mod._interleave_fork_buckets([newest_bucket, star_bucket], limit=25)
        self.assertEqual(len(interleaved), 25)
        first_12 = [item["full_name"] for item in interleaved[:12]]
        self.assertEqual(sum(1 for name in first_12 if name.startswith("new")), 6)
        self.assertEqual(sum(1 for name in first_12 if name.startswith("star")), 6)
        self.assertEqual(len({name.lower() for name in first_12}), 12)

    def test_pairwise_multi_consensus_eliminates_stale_ancestor_and_distinct_owner_consensus(self) -> None:
        mod = _load_helper_module()
        stale_sha = "1" * 40
        fresh_sha = "2" * 40
        mod_sha = "3" * 40
        sybil_sha = "4" * 40

        fixture = {
            "forks": [
                {"full_name": "stale1/repo", "head_sha": stale_sha, "commit_date": "2011-01-26T00:00:00Z", "branch_count": 2},
                {"full_name": "stale2/repo", "head_sha": stale_sha, "commit_date": "2011-01-26T00:00:00Z", "branch_count": 2},
                {"full_name": "stale3/repo", "head_sha": stale_sha, "commit_date": "2011-01-26T00:00:00Z", "branch_count": 2},
                {"full_name": "fresh1/repo", "head_sha": fresh_sha, "commit_date": "2012-03-06T00:00:00Z", "branch_count": 1},
                {"full_name": "fresh2/repo", "head_sha": fresh_sha, "commit_date": "2012-03-06T00:00:00Z", "branch_count": 3},
                {"full_name": "mod1/repo", "head_sha": mod_sha, "commit_date": "2026-12-08T00:00:00Z", "branch_count": 2},
                # Same account owning 4 forks must count as consensus_count=1, not 4.
                {"full_name": "bot-org/repo-1", "head_sha": sybil_sha, "commit_date": "2026-12-07T00:00:00Z", "branch_count": 1},
                {"full_name": "bot-org/repo-2", "head_sha": sybil_sha, "commit_date": "2026-12-07T00:00:00Z", "branch_count": 1},
                {"full_name": "bot-org/repo-3", "head_sha": sybil_sha, "commit_date": "2026-12-07T00:00:00Z", "branch_count": 1},
                {"full_name": "bot-org/repo-4", "head_sha": sybil_sha, "commit_date": "2026-12-07T00:00:00Z", "branch_count": 1},
            ]
        }

        def fake_compare(_upstream: str, base_sha: str, head_sha: str, *, host: str = "github.com"):
            if base_sha == fresh_sha and head_sha == stale_sha:
                return {"status": "behind", "ahead_by": 0, "behind_by": 2}
            if base_sha == stale_sha and head_sha == fresh_sha:
                return {"status": "ahead", "ahead_by": 2, "behind_by": 0}
            if base_sha == fresh_sha and head_sha == mod_sha:
                return {"status": "ahead", "ahead_by": 1, "behind_by": 0}
            if base_sha == fresh_sha and head_sha == sybil_sha:
                return {"status": "diverged", "ahead_by": 2, "behind_by": 1}
            return None

        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "multi.json"
            fp.write_text(json.dumps(fixture), encoding="utf-8")
            ns = argparse.Namespace(
                upstream="upstream-org/repo",
                forks_json=str(fp),
                limit=20,
                max_branch_probes=12,
                sort="mixed",
                host="github.com",
                no_upstream_probe=False,
            )
            buf = io.StringIO()
            with (
                mock.patch.object(mod, "_probe_network_commit", return_value=True),
                mock.patch.object(mod, "_compare_network_shas", side_effect=fake_compare),
                redirect_stdout(buf),
            ):
                rc = mod.cmd_rank_forks(ns)
            self.assertEqual(rc, 0)
            out = json.loads(buf.getvalue())
            self.assertEqual(out["recommended_fork"], "fresh2/repo")
            by_name = {r["full_name"]: r for r in out["ranked_forks"]}
            self.assertTrue(by_name["stale3/repo"]["is_stale_ancestor"])
            self.assertIn("stale_ancestor_of_newer_consensus", by_name["stale3/repo"]["warnings"])
            self.assertEqual(by_name["mod1/repo"]["third_party_commits_ahead"], 1)
            self.assertEqual(by_name["bot-org/repo-1"]["consensus_count"], 1)
            self.assertIn("unique_uncorroborated_head_sha", by_name["bot-org/repo-1"]["warnings"])

            # Even offline (--no-upstream-probe, simulating 404 deleted upstream), newer 2-owner
            # consensus beats older 3-owner consensus.
            proc_offline = _run_helper(
                "rank-forks", "--upstream", "upstream-org/repo", "--forks-json", str(fp), "--no-upstream-probe"
            )
            self.assertEqual(proc_offline.returncode, 0, proc_offline.stderr)
            self.assertEqual(json.loads(proc_offline.stdout)["recommended_fork"], "fresh2/repo")

    def test_empty_forks_returns_exit_1_and_invalid_slug_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "empty.json"
            fp.write_text("[]", encoding="utf-8")
            proc = _run_helper(
                "rank-forks", "--upstream", "upstream-org/project", "--forks-json", str(fp), "--no-upstream-probe"
            )
            self.assertEqual(proc.returncode, 1)
            self.assertIsNone(json.loads(proc.stdout)["recommended_fork"])

        proc2 = _run_helper("rank-forks", "--upstream", "not-a-valid-slug", "--no-upstream-probe")
        self.assertEqual(proc2.returncode, 2)


class TestAuditSubmodulesAndVerifyArchive(unittest.TestCase):
    def _create_sample_repos(self, base: Path) -> tuple[Path, Path, str, str, str]:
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
        # Include non-UTF-8 byte in .gitattributes comment to test binary-safe decode
        (main_src / ".gitattributes").write_bytes(b"# caf\xe9\n*.bin filter=lfs diff=lfs merge=lfs -text\n")
        # Include quoted path AND valueless boolean key valid in Git config
        (main_src / ".gitmodules").write_text(
            '[submodule "deps/sub"]\n\tpath = "deps/sub"\n\turl = https://github.com/upstream-org/sub.git\n\tshallow\n',
            encoding="utf-8",
        )
        _git(main_src, "add", "README.md", ".gitattributes", ".gitmodules")
        _git(main_src, "update-index", "--add", "--cacheinfo", f"160000,{sub_sha},deps/sub")
        _git(main_src, "commit", "-m", "init main with gitlink")
        first_sha = _git(main_src, "rev-parse", "HEAD")

        (main_src / "extra.txt").write_text("second commit\n", encoding="utf-8")
        _git(main_src, "add", "extra.txt")
        _git(main_src, "commit", "-m", "second commit")
        main_sha = _git(main_src, "rev-parse", "HEAD")
        _git(main_src, "tag", "v1.0.0")
        _git(main_src, "branch", "feature/demo")

        mirror = base / "sample.git"
        subprocess.run(
            ["git", "clone", "--quiet", "--mirror", str(main_src), str(mirror)],
            check=True,
            env=_isolated_git_env(),
        )
        return mirror, sub_src, first_sha, main_sha, sub_sha

    def test_audit_submodules_native_git_config_non_utf8_and_unmapped_gitlink(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            mirror, sub_src, _, _, sub_sha = self._create_sample_repos(base)

            # Quoted path + valueless boolean key + non-UTF-8 .gitattributes must succeed
            proc_unres = _run_helper(
                "audit-submodules", "--repo", str(mirror), "--ref", "main", "--require-resolved"
            )
            self.assertEqual(proc_unres.returncode, 1)
            unres = json.loads(proc_unres.stdout)
            self.assertEqual(unres["submodule_count"], 1)
            self.assertEqual(unres["submodules"][0]["path"], "deps/sub")
            self.assertEqual(unres["submodules"][0]["status"], "unchecked_external_dependency")
            self.assertEqual(unres["lfs_rule_count"], 1)

            # With rescued sibling repo -> exit 0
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
            self.assertEqual(json.loads(proc_ok.stdout)["submodules"][0]["status"], "ok")

            # Non-git directory as --sibling-repo must fail closed exit 2
            not_a_repo = base / "plain-dir"
            not_a_repo.mkdir()
            proc_nongit = _run_helper(
                "audit-submodules", "--repo", str(mirror), "--ref", "main", "--sibling-repo", str(not_a_repo)
            )
            self.assertEqual(proc_nongit.returncode, 2)

            # Unmapped 160000 gitlink without .gitmodules must fail --require-resolved with exit 1
            orphan_repo = base / "orphan-gitlink"
            orphan_repo.mkdir()
            _git(orphan_repo, "init", "-b", "main")
            _git(orphan_repo, "update-index", "--add", "--cacheinfo", f"160000,{sub_sha},vendor/unmapped")
            _git(orphan_repo, "commit", "-m", "unmapped gitlink")
            proc_orphan = _run_helper(
                "audit-submodules", "--repo", str(orphan_repo), "--ref", "main", "--require-resolved"
            )
            self.assertEqual(proc_orphan.returncode, 1)
            orphan_out = json.loads(proc_orphan.stdout)
            self.assertEqual(orphan_out["submodules"][0]["status"], "unmapped_gitlink")
            self.assertEqual(orphan_out["unresolved_submodule_count"], 1)

    def test_verify_archive_checks_standalone_parity_manifest_merge_and_bare_root(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            mirror, sub_src, first_sha, main_sha, _ = self._create_sample_repos(base)
            manifest = base / "manifest.json"
            # Pre-seed manifest with sibling entry and provenance fields to prove non-destructive merge
            manifest.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "rescued_at": "2026-12-08T00:00:00Z",
                        "repositories": {
                            "other-repo": {"upstream_repo": "org/other"},
                            "sample": {"upstream_repo": "upstream-org/sample", "selected_source_fork": "fork/sample"},
                        },
                    }
                ),
                encoding="utf-8",
            )

            # 1. Partial bundle (omits feature/demo & v1.0.0) must FAIL parity and NOT write manifest
            partial_bundle = base / "partial.bundle"
            _git(mirror, "bundle", "create", str(partial_bundle), "refs/heads/main")
            proc_partial = _run_helper(
                "verify-archive",
                "--mirror",
                str(mirror),
                "--bundle",
                str(partial_bundle),
                "--expected-branch",
                "main",
                "--write-manifest",
                str(manifest),
            )
            self.assertEqual(proc_partial.returncode, 1)
            partial_out = json.loads(proc_partial.stdout)
            self.assertFalse(partial_out["bundle_mirror_parity_ok"])
            self.assertFalse(partial_out["manifest_written"])
            # Pre-seeded manifest must remain untouched without artifacts
            self.assertNotIn("artifacts", json.loads(manifest.read_text(encoding="utf-8"))["repositories"]["sample"])

            # 2. Incremental bundle must FAIL standalone git bundle verify
            inc_bundle = base / "incremental.bundle"
            _git(mirror, "bundle", "create", str(inc_bundle), f"{first_sha}..refs/heads/main")
            proc_inc = _run_helper(
                "verify-archive", "--mirror", str(mirror), "--bundle", str(inc_bundle), "--expected-branch", "main"
            )
            self.assertEqual(proc_inc.returncode, 1)
            self.assertFalse(json.loads(proc_inc.stdout)["bundle_verify_ok"])

            # 3. Full bundle passes and merges cleanly into schema_version 1 manifest preserving provenance & siblings
            full_bundle = base / "sample-rescue.bundle"
            _git(mirror, "bundle", "create", str(full_bundle), "--all")
            proc_ok = _run_helper(
                "verify-archive",
                "--mirror",
                str(mirror),
                "--bundle",
                str(full_bundle),
                "--expected-branch",
                "main",
                "--expected-sha",
                main_sha,
                "--write-manifest",
                str(manifest),
            )
            self.assertEqual(proc_ok.returncode, 0, proc_ok.stderr)
            ok_out = json.loads(proc_ok.stdout)
            self.assertTrue(ok_out["bundle_mirror_parity_ok"])
            self.assertTrue(ok_out["manifest_written"])
            self.assertEqual(ok_out["branch_count"], 2)
            self.assertEqual(ok_out["tag_count"], 1)

            saved = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertIn("other-repo", saved["repositories"])
            self.assertEqual(saved["repositories"]["sample"]["selected_source_fork"], "fork/sample")
            self.assertEqual(saved["repositories"]["sample"]["artifacts"]["bundle_sha256"], ok_out["bundle_sha256"])

            # 4. Reading back manifest verifies both SHA-256 and head SHA
            proc_recheck = _run_helper(
                "verify-archive",
                "--mirror",
                str(mirror),
                "--bundle",
                str(full_bundle),
                "--expected-branch",
                "main",
                "--manifest",
                str(manifest),
            )
            self.assertEqual(proc_recheck.returncode, 0, proc_recheck.stderr)
            self.assertTrue(json.loads(proc_recheck.stdout)["manifest_check"]["head_sha_matched"])

            # 5. Bidirectional parity & fail-closed manifest head checks
            empty_bare = base / "empty.git"
            subprocess.run(
                ["git", "init", "--quiet", "--bare", str(empty_bare)],
                check=True,
                env=_isolated_git_env(),
            )
            proc_empty_mirror = _run_helper(
                "verify-archive", "--mirror", str(empty_bare), "--bundle", str(full_bundle), "--expected-branch", "main"
            )
            self.assertEqual(proc_empty_mirror.returncode, 1)
            self.assertFalse(json.loads(proc_empty_mirror.stdout)["bundle_mirror_parity_ok"])

            # Deleting a branch from mirror after bundling must fail parity (extra branch in bundle)
            _git(mirror, "branch", "-D", "feature/demo")
            proc_extra_branch = _run_helper(
                "verify-archive", "--mirror", str(mirror), "--bundle", str(full_bundle), "--expected-branch", "main"
            )
            self.assertEqual(proc_extra_branch.returncode, 1)
            extra_out = json.loads(proc_extra_branch.stdout)
            self.assertFalse(extra_out["bundle_mirror_parity_ok"])
            self.assertTrue(any("extra branch" in f for f in extra_out["failures"]))

            # Restore feature/demo and verify manifest with upstream_main_head=null fails closed
            _git(mirror, "branch", "feature/demo", main_sha)
            null_manifest = base / "null-head-manifest.json"
            null_data = json.loads(manifest.read_text(encoding="utf-8"))
            null_data["repositories"]["sample"]["upstream_main_head"] = None
            null_manifest.write_text(json.dumps(null_data), encoding="utf-8")
            proc_null_head = _run_helper(
                "verify-archive",
                "--mirror",
                str(mirror),
                "--bundle",
                str(full_bundle),
                "--expected-branch",
                "main",
                "--manifest",
                str(null_manifest),
            )
            self.assertEqual(proc_null_head.returncode, 1)
            self.assertFalse(json.loads(proc_null_head.stdout)["manifest_check"]["head_sha_matched"])

            # 6. Non-bare working repo or subdirectory must fail closed with exit 2
            proc_nonbare = _run_helper(
                "verify-archive", "--mirror", str(sub_src), "--bundle", str(full_bundle), "--expected-branch", "main"
            )
            self.assertEqual(proc_nonbare.returncode, 2)
            subdir = sub_src / "nested"
            subdir.mkdir()
            proc_walkup = _run_helper(
                "verify-archive", "--mirror", str(subdir), "--bundle", str(full_bundle), "--expected-branch", "main"
            )
            self.assertEqual(proc_walkup.returncode, 2)


if __name__ == "__main__":
    unittest.main()
