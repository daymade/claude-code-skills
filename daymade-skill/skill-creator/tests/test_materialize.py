"""KB-scale isolated Git fixtures; no user Git config, hooks, or network."""
import errno
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import signal
import time
import tempfile
import unittest
from unittest import mock

from scripts import materialize as m


class MaterializeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.repo = self.base / "source"
        self.repo.mkdir()
        self.home = self.base / "home"
        self.home.mkdir()
        self.env = {**os.environ, "HOME": str(self.home), "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_GUARD_OSASCRIPT": "/usr/bin/false",
                    "GIT_GUARD_TTY": os.devnull}
        self.g("init", "-q")
        self.g("config", "user.email", "fixture@example.invalid")
        self.g("config", "user.name", "Fixture")
        (self.repo / "selected").mkdir()
        (self.repo / "selected" / "input.txt").write_text("original\n")
        (self.repo / "excluded.bin").write_bytes(b"x" * 16384)
        self.ref = self.commit()
        self.root = self.base / "task"
        self.manifest = {"source_repo": str(self.repo), "source_ref": self.ref,
                         "paths": ["selected"], "arms": ["with", "baseline"],
                         "max_total_bytes": 512 * 1024, "minimum_free_bytes": 1,
                         "owner": "fixture-session"}

    def g(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], env=self.env).decode().strip()

    def commit(self):
        self.g("add", "--all")
        self.g("commit", "-qm", "fixture")
        return self.g("rev-parse", "HEAD")

    def prepare(self, **changes):
        return m.prepare({**self.manifest, **changes}, self.root)

    def run_python(self, code, **kwargs):
        return m.run(self.root, "fixture-session", "with", [sys.executable, "-c", code], **kwargs)

    def read(self):
        return json.loads((self.root / m.STATE).read_text())

    def cli(self, *args):
        return subprocess.run([sys.executable, str(Path(m.__file__).resolve()), *args],
                              cwd=self.base, env=self.env, capture_output=True)

    def test_prepare_summary_lists_arm_paths_and_exact_nested_skill_directories(self):
        skill_file = self.repo / "selected" / "nested skill" / "SKILL.md"
        skill_file.parent.mkdir()
        skill_file.write_text("# Fixture Skill\n")
        manifest = self.base / "manifest.json"
        manifest.write_text(json.dumps({**self.manifest, "source_ref": self.commit()}))
        args = ("prepare", "--manifest", str(manifest), "--summary")

        result = self.cli(*args, "--root", str(self.root))
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        expected_arms = {arm: self.root / "arms" / arm for arm in self.manifest["arms"]}
        self.assertEqual(summary["arm_paths"], {arm: str(path) for arm, path in expected_arms.items()})
        self.assertEqual(summary["skill_dirs"], [str(path / "selected" / "nested skill")
                                                 for path in expected_arms.values()])
        for directory in summary["skill_dirs"]:
            self.assertEqual((Path(directory) / "SKILL.md").read_text(), skill_file.read_text())
        self.assertNotIn("inputs", summary)

        missing = self.cli(*args, "--root", str(self.base / "rejected"),
                           "--capacity-config", str(self.base / "missing.json"))
        self.assertEqual(missing.returncode, 2, missing.stderr)
        self.assertEqual(missing.stdout, b"")
        self.assertEqual(json.loads(missing.stderr)["state"], "invalid_manifest")

    def test_cli_summary_preserves_complete_receipt_logs_and_lifecycle_outcomes(self):
        manifest = self.base / "manifest.json"
        manifest.write_text(json.dumps({**self.manifest, "max_total_bytes": 8 * 1024 * 1024}))
        result = self.cli("prepare", "--manifest", str(manifest), "--root", str(self.root), "--summary")
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        self.assertEqual(summary["state"], "prepared")
        self.assertEqual(Path(summary["receipt_path"]), self.root / m.STATE)
        self.assertNotIn("last_run", summary)
        self.assertEqual(summary["skill_dirs"], [])
        self.assertEqual(len(self.read()["inputs"]), 2)

        # Match a real receipt's growth in path inventories without copying its values.
        for number in range(500):
            (self.root / "artifacts" / f"synthetic-evidence-{number:03d}.txt").write_text("fixture")
        body = "SYNTHETIC-CHILD-OUTPUT\n" * 4096
        command = "import sys;sys.stdout.write('SYNTHETIC-CHILD-OUTPUT\\n'*4096)"
        result = self.cli("run", "--root", str(self.root), "--owner", "fixture-session",
                          "--arm", "with", "--summary", "--", sys.executable, "-c", command)
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        record = self.read()
        self.assertEqual(summary["state"], "run_succeeded")
        self.assertEqual(summary["last_run"], {"state": "run_succeeded", "returncode": 0})
        self.assertEqual(summary["charged_bytes"], record["charged_bytes"])
        self.assertEqual(summary["max_total_bytes"], record["max_total_bytes"])
        self.assertEqual(sum(name.startswith("artifacts/synthetic-evidence-")
                             for name in record["path_highwater"]), 500)
        self.assertGreater(len(json.dumps(record)), 12000)
        self.assertLess(len(result.stdout), 1500)
        self.assertNotIn(b"SYNTHETIC-CHILD-OUTPUT", result.stdout)
        self.assertNotIn("inputs", summary)
        self.assertNotIn("path_highwater", summary)
        self.assertEqual((self.root / "artifacts/run-0001/stdout.log").read_text(), body)

        result = self.cli("run", "--root", str(self.root), "--owner", "fixture-session",
                          "--arm", "with", "--summary", "--", sys.executable, "-c",
                          "import sys;print('stdout fixture');print('stderr fixture',file=sys.stderr);sys.exit(7)")
        self.assertEqual(result.returncode, 23, result.stderr)
        summary = json.loads(result.stdout)
        self.assertEqual(summary["state"], "child_failed")
        self.assertEqual(summary["last_run"], {"state": "child_failed", "returncode": 7})
        self.assertEqual(self.read()["runs"][-1]["returncode"], 7)
        self.assertEqual((self.root / "artifacts/run-0002/stdout.log").read_text(), "stdout fixture\n")
        self.assertEqual((self.root / "artifacts/run-0002/stderr.log").read_text(), "stderr fixture\n")

        result = self.cli("finish", "--root", str(self.root), "--owner", "fixture-session", "--summary")
        self.assertEqual(result.returncode, 24, result.stderr)
        summary = json.loads(result.stdout)
        self.assertEqual(summary["state"], "closeout_pending")
        self.assertEqual(summary["closeout"]["unclassified_count"], 500)
        self.assertEqual(summary["outcome_before_finish"], "child_failed")
        self.assertEqual(summary["last_run"]["returncode"], 7)
        record = self.read()
        self.assertTrue(record["cleanup"]["inventory_complete"])
        self.assertEqual(len(record["cleanup"]["removed"]), 2)
        # Intentional additive enhancement (was assertNotIn): the summary now
        # projects the declared-input cleanup scope and counts from the record.
        cleanup = summary["cleanup"]
        self.assertEqual(cleanup["scope"], "declared_inputs")
        self.assertIs(cleanup["inventory_complete"], True)
        self.assertEqual(cleanup["removed_count"], len(record["cleanup"]["removed"]))
        self.assertEqual(cleanup["retained_count"], len(record["cleanup"]["retained"]))
        self.assertNotIn("removed", cleanup)
        self.assertNotIn("retained", cleanup)

    def test_cli_summary_keeps_prelaunch_budget_failure_and_absent_returncode(self):
        self.prepare()
        record = self.read()
        record["max_total_bytes"] = 1
        m.save(self.root, record)
        result = self.cli("run", "--root", str(self.root), "--owner", "fixture-session",
                          "--arm", "with", "--summary", "--", sys.executable, "-c", "print('not launched')")
        self.assertEqual(result.returncode, 20, result.stderr)
        summary = json.loads(result.stdout)
        self.assertEqual(summary["state"], "budget_exceeded")
        self.assertEqual(summary["last_run"]["state"], "budget_exceeded")
        self.assertNotIn("returncode", summary["last_run"])
        self.assertFalse((self.root / "artifacts/run-0001").exists())

    def test_cli_summary_recover_preserves_full_record(self):
        self.prepare()
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait()
        (self.root / m.LOCK).write_text(json.dumps({"owner": "fixture-session", "pid": child.pid}))
        result = self.cli("recover", "--root", str(self.root), "--owner", "fixture-session", "--summary")
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        self.assertEqual(summary["state"], "recovered")
        self.assertEqual(self.read()["recovered_from"], "prepared")
        self.assertEqual(len(self.read()["inputs"]), 2)
        self.assertFalse((self.root / m.LOCK).exists())

    def test_cli_summary_errors_missing_and_empty_values_do_not_report_success(self):
        self.prepare()
        before = (self.root / m.STATE).read_bytes()
        cases = [
            ("prepare", "--root", str(self.base / "not-created"), "--summary"),
            ("prepare", "--manifest", "", "--root", str(self.base / "not-created"), "--summary"),
            ("run", "--root", str(self.root), "--arm", "with", "--summary"),
            ("finish", "--root", "", "--owner", "fixture-session", "--summary"),
            ("recover", "--root", str(self.base / "absent"), "--owner", "fixture-session", "--summary"),
            ("run", "--root", str(self.base / "absent"), "--owner", "fixture-session",
             "--arm", "with", "--summary", "--", sys.executable, "-c", "pass"),
        ]
        for operation in ("run", "finish", "recover"):
            child = ("--arm", "with", "--", sys.executable, "-c", "pass") if operation == "run" else ()
            cases.append((operation, "--root", str(self.root), "--owner", "", "--summary", *child))
            cases.append((operation, "--root", str(self.root), "--owner", "wrong", "--summary", *child))
        for args in cases:
            with self.subTest(args=args):
                result = self.cli(*args)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, b"")
                self.assertNotEqual(result.stderr, b"")
                self.assertEqual((self.root / m.STATE).read_bytes(), before)
        self.assertFalse((self.base / "not-created").exists())

    def test_cli_default_full_json_and_child_summary_argument_remain_compatible(self):
        manifest = self.base / "manifest.json"
        manifest.write_text(json.dumps(self.manifest))
        result = self.cli("prepare", "--manifest", str(manifest), "--root", str(self.root))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), self.read())
        self.assertEqual(result.stdout, (json.dumps(self.read(), sort_keys=True) + "\n").encode())
        result = self.cli("run", "--root", str(self.root), "--owner", "fixture-session",
                          "--arm", "with", "--", sys.executable, "-c", "import sys;print(sys.argv[1])", "--summary")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), self.read())
        self.assertEqual((self.root / "artifacts/run-0001/stdout.log").read_text(), "--summary\n")

    def test_summary_preserves_missing_null_and_empty_recorded_values_without_mutation(self):
        for latest in ({}, {"state": "", "returncode": None}, {"state": "child_failed", "returncode": 9}):
            record = {"root": "/synthetic/task", "state": "finished", "runs": [latest],
                      "outcome_before_finish": None, "inputs": ["synthetic"], "path_highwater": {"synthetic": 1}}
            before = json.dumps(record, sort_keys=True)
            summary = m.receipt_summary(record)
            self.assertEqual(summary["last_run"], latest)
            self.assertIsNone(summary["outcome_before_finish"])
            self.assertNotIn("charged_bytes", summary)
            self.assertNotIn("cleanup", summary)
            self.assertEqual(json.dumps(record, sort_keys=True), before)

    def test_summary_cleanup_projection_unknown_stays_unknown(self):
        complete = {"inventory_complete": True, "removed": ["arms/a/x", "arms/b/x"],
                    "retained": ["artifacts/keep.log"]}
        cases = [
            ({}, {"scope": "declared_inputs", "inventory_complete": None,
                  "removed_count": None, "retained_count": None}),
            ({"inventory_complete": None}, {"scope": "declared_inputs", "inventory_complete": None,
                                            "removed_count": None, "retained_count": None}),
            ({"inventory_complete": "yes"}, {"scope": "declared_inputs", "inventory_complete": None,
                                             "removed_count": None, "retained_count": None}),
            ({"inventory_complete": False, "removed": [], "retained": ["partial/entry"]},
             {"scope": "declared_inputs", "inventory_complete": False,
              "removed_count": None, "retained_count": None}),
            (complete, {"scope": "declared_inputs", "inventory_complete": True,
                        "removed_count": 2, "retained_count": 1}),
            ({"inventory_complete": True, "removed": [], "retained": []},
             {"scope": "declared_inputs", "inventory_complete": True,
              "removed_count": 0, "retained_count": 0}),
            ({"inventory_complete": True, "removed": None, "retained": []},
             {"scope": "declared_inputs", "inventory_complete": True,
              "removed_count": None, "retained_count": None}),
            ({"inventory_complete": True, "retained": ["c"]},
             {"scope": "declared_inputs", "inventory_complete": True,
              "removed_count": None, "retained_count": None}),
            ({"inventory_complete": True, "removed": "corrupt", "retained": ["c"]},
             {"scope": "declared_inputs", "inventory_complete": True,
              "removed_count": None, "retained_count": None}),
        ]
        for cleanup, expected in cases:
            with self.subTest(cleanup=cleanup):
                record = {"root": "/synthetic/task", "state": "finished", "cleanup": cleanup}
                before = json.dumps(record, sort_keys=True)
                summary = m.receipt_summary(record)
                self.assertEqual(summary["cleanup"], expected)
                # A finished state never invents a cleared directory: counts
                # follow the recorded inventory, not the lifecycle state.
                self.assertNotIn("removed", summary["cleanup"])
                self.assertNotIn("retained", summary["cleanup"])
                self.assertEqual(json.dumps(record, sort_keys=True), before)
        for cleanup in (None, "corrupt", ["not", "a", "dict"]):
            with self.subTest(cleanup=cleanup):
                record = {"root": "/synthetic/task", "state": "prepared", "cleanup": cleanup}
                self.assertNotIn("cleanup", m.receipt_summary(record))

    def test_failed_cleanup_inventory_summary_reports_unknown_counts(self):
        self.prepare()
        unknown = self.root / "artifacts" / "evidence-unique.txt"
        unknown.write_text("retained evidence")
        with mock.patch.object(m.os, "walk", side_effect=OSError("unreadable inventory")):
            with self.assertRaises(m.MaterializationError):
                m.finish(self.root, "fixture-session")
        self.assertEqual(self.read()["state"], "cleanup_failed")
        self.assertFalse(self.read()["cleanup"]["inventory_complete"])
        summary = m.receipt_summary(self.read())
        cleanup = summary["cleanup"]
        self.assertEqual(cleanup["scope"], "declared_inputs")
        self.assertIs(cleanup["inventory_complete"], False)
        self.assertIsNone(cleanup["removed_count"])
        self.assertIsNone(cleanup["retained_count"])
        self.assertNotIn("arms/with/selected/input.txt", json.dumps(cleanup))

    def test_scan_file_removed_between_walk_and_lstat_is_sampled_absent(self):
        self.root.mkdir()
        gone = self.root / ".next" / "export" / "transient.js"
        gone.parent.mkdir(parents=True)
        gone.write_bytes(b"temporary")
        (self.root / "kept.log").write_bytes(b"kept")
        original = Path.lstat
        removed = []

        def remove_then_lstat(path, *args, **kwargs):
            if path == gone:
                path.unlink()
                removed.append(path)
            return original(path, *args, **kwargs)

        with mock.patch.object(Path, "lstat", remove_then_lstat):
            sizes = m.scan(self.root)
        self.assertEqual(removed, [gone])
        self.assertIn("kept.log", sizes)
        self.assertNotIn(".next/export/transient.js", sizes)

    def test_scan_directory_removed_before_scandir_is_sampled_absent(self):
        self.root.mkdir()
        gone = self.root / ".next" / "export"
        gone.mkdir(parents=True)
        (self.root / "kept.log").write_bytes(b"kept")
        original = os.scandir
        removed = []

        def remove_then_scandir(path):
            if Path(path) == gone:
                gone.rmdir()
                removed.append(gone)
            return original(path)

        with mock.patch.object(m.os, "scandir", remove_then_scandir):
            sizes = m.scan(self.root)
        self.assertEqual(removed, [gone])
        self.assertIn("kept.log", sizes)
        self.assertFalse(gone.exists())

    def test_scan_root_missing_or_replaced_during_walk_remains_unknown(self):
        self.root.mkdir()
        with mock.patch.object(m.os, "walk", return_value=iter(())):
            self.assertIn(".", m.scan(self.root))
        for replace in (False, True):
            with self.subTest(replace=replace):
                root = self.base / ("replace-root" if replace else "missing-root")
                root.mkdir()

                def change_root(*args, **kwargs):
                    root.rename(root.with_name(root.name + "-old"))
                    if replace:
                        root.mkdir()
                    yield str(root), [], []

                with mock.patch.object(m.os, "walk", change_root):
                    with self.assertRaises(m.MaterializationError) as error:
                        m.scan(root)
                self.assertEqual(error.exception.reason, "measurement_unknown")
        with self.assertRaises(m.MaterializationError) as error:
            m.scan(self.base / "never-present-root")
        self.assertEqual(error.exception.reason, "measurement_unknown")

    def test_scan_child_permission_io_and_special_files_remain_unknown(self):
        self.root.mkdir()
        child = self.root / "child"
        child.write_bytes(b"kept")
        original = Path.lstat
        for number in (errno.EACCES, errno.EIO):
            with self.subTest(stage="lstat", errno=number):
                def fail_child(path, *args, **kwargs):
                    if path == child:
                        raise OSError(number, "synthetic measurement failure", str(child))
                    return original(path, *args, **kwargs)
                with mock.patch.object(Path, "lstat", fail_child):
                    with self.assertRaises(m.MaterializationError) as error:
                        m.scan(self.root)
                self.assertEqual(error.exception.reason, "measurement_unknown")
            with self.subTest(stage="walk", errno=number):
                def fail_walk(*args, **kwargs):
                    kwargs["onerror"](OSError(number, "synthetic walk failure", str(child)))
                    return iter(())
                with mock.patch.object(m.os, "walk", fail_walk):
                    with self.assertRaises(m.MaterializationError) as error:
                        m.scan(self.root)
                self.assertEqual(error.exception.reason, "measurement_unknown")
        os.mkfifo(self.root / "special")
        with self.assertRaises(m.MaterializationError) as error:
            m.scan(self.root)
        self.assertEqual(error.exception.reason, "measurement_unknown")

    def test_scan_walk_enoent_requires_a_named_strict_descendant(self):
        self.root.mkdir()
        for filename in (None, "", str(self.root), str(self.base / "outside")):
            with self.subTest(filename=filename):
                def fail_walk(*args, **kwargs):
                    kwargs["onerror"](FileNotFoundError(errno.ENOENT, "synthetic disappearance", filename))
                    return iter(())
                with mock.patch.object(m.os, "walk", fail_walk):
                    with self.assertRaises(m.MaterializationError) as error:
                        m.scan(self.root)
                self.assertEqual(error.exception.reason, "measurement_unknown")

    def test_scan_symlink_stays_accounted_without_following_target(self):
        self.root.mkdir()
        target = self.base / "link-target"
        target.mkdir()
        (target / "sentinel").write_bytes(b"outside sentinel")
        link = self.root / "link"
        link.symlink_to(target, target_is_directory=True)
        self.assertEqual((link / "sentinel").read_bytes(), b"outside sentinel")
        sizes = m.scan(self.root)
        self.assertIn("link", sizes)
        self.assertNotIn("link/sentinel", sizes)
        self.assertEqual(set(sizes), {".", "link"})

    def test_disappearing_sample_preserves_saved_highwater_and_budget_overage(self):
        self.prepare()
        gone = self.root / ".next" / "export" / "sampled.js"
        gone.parent.mkdir(parents=True)
        gone.write_bytes(b"x" * 4096)
        record = self.read()
        m.measure(record, self.root)
        previous = record["charged_bytes"]
        highwater = record["path_highwater"][".next/export/sampled.js"]
        original = Path.lstat
        removed = []

        def remove_then_lstat(path, *args, **kwargs):
            if path == gone:
                path.unlink()
                removed.append(path)
            return original(path, *args, **kwargs)

        with mock.patch.object(Path, "lstat", remove_then_lstat):
            m.measure(record, self.root)
        self.assertEqual(removed, [gone])
        self.assertGreaterEqual(record["charged_bytes"], previous)
        self.assertEqual(record["path_highwater"][".next/export/sampled.js"], highwater)
        m.save(self.root, record)
        self.assertEqual(self.read()["charged_bytes"], record["charged_bytes"])
        self.assertEqual(self.read()["path_highwater"][".next/export/sampled.js"], highwater)
        record["max_total_bytes"] = previous - 1
        with self.assertRaises(m.MaterializationError) as error:
            m.measure(record, self.root)
        self.assertEqual(error.exception.reason, "budget_exceeded")

    def test_small_selected_export_uses_immutable_ref_and_no_history(self):
        (self.repo / "selected" / "input.txt").write_text("HEAD changed\n")
        self.commit()
        record = self.prepare()
        self.assertEqual(record["state"], "prepared")
        for arm in self.manifest["arms"]:
            self.assertEqual((self.root / "arms" / arm / "selected" / "input.txt").read_text(), "original\n")
        self.assertFalse(any(p.name in (".git", "excluded.bin") for p in self.root.rglob("*")))
        self.assertEqual(self.read()["source_ref"], self.ref)
        with self.assertRaises(m.MaterializationError):
            self.prepare()

    def test_missing_promisor_blob_does_not_spawn_fetch(self):
        oid = self.g("rev-parse", f"{self.ref}:selected/input.txt")
        self.g("config", "remote.origin.promisor", "true")
        self.g("config", "remote.origin.url", str(self.base / "absent-remote"))
        self.g("config", "extensions.partialClone", "origin")
        (self.repo / ".git" / "objects" / oid[:2] / oid[2:]).unlink()
        trace = self.base / "git-trace.jsonl"
        with mock.patch.dict(os.environ, {"GIT_TRACE2_EVENT": str(trace)}):
            with self.assertRaises(m.MaterializationError):
                self.prepare()
        events = [json.loads(line) for line in trace.read_text().splitlines()]
        children = [e.get("argv", []) for e in events if e.get("event") == "child_start"]
        self.assertFalse(any("fetch" in arg for argv in children for arg in argv), children)
        self.assertFalse(self.root.exists())

    def test_permission_only_change_is_retained(self):
        self.prepare()
        path = self.root / "arms" / "with" / "selected" / "input.txt"
        path.chmod(0o755)
        record = m.finish(self.root, "fixture-session")
        self.assertTrue(path.exists())
        self.assertIn("arms/with/selected/input.txt", record["cleanup"]["retained"])

    def test_cli_sigterm_stops_own_child_and_retains_evidence(self):
        self.prepare()
        child_pgid = None
        p = subprocess.Popen([sys.executable, "-m", "scripts.materialize", "run", "--root", str(self.root),
                              "--owner", "fixture-session", "--arm", "with", "--", sys.executable,
                              "-c", "import time;time.sleep(30)"], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, start_new_session=True, env=self.env)
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                try:
                    record = self.read()
                except json.JSONDecodeError:
                    # Readiness can overlap a child write; the final receipt stays strict.
                    time.sleep(0.02)
                    continue
                if record.get("child_pgid"):
                    child_pgid = record["child_pgid"]
                    break
                time.sleep(0.02)
            self.assertIsNotNone(child_pgid)
            p.send_signal(signal.SIGTERM)
            out, err = p.communicate(timeout=5)
            self.assertEqual(p.returncode, 130, (out, err))
            self.assertEqual(self.read()["state"], "interrupted")
            self.assertFalse(m.alive(child_pgid, group=True))
            result = m.finish(self.root, "fixture-session")
            self.assertIn("artifacts/run-0001/stdout.log", result["cleanup"]["retained"])
        finally:
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGKILL)
                p.communicate()
            if child_pgid and m.alive(child_pgid, group=True):
                os.killpg(child_pgid, signal.SIGKILL)

    def test_missing_blank_null_and_nonpositive_required_keys(self):
        for key in self.manifest:
            for replacement in (None, "", [], 0):
                bad = dict(self.manifest)
                bad[key] = replacement
                with self.subTest(key=key, value=replacement), self.assertRaises((m.MaterializationError, OSError)):
                    m.validate_manifest(bad)
            bad = dict(self.manifest)
            del bad[key]
            with self.subTest(missing=key), self.assertRaises(m.MaterializationError):
                m.validate_manifest(bad)
        for value in (-1, False, 1.5):
            with self.assertRaises(m.MaterializationError):
                m.validate_manifest({**self.manifest, "max_total_bytes": value})

    def test_traversal_absolute_pathspec_and_whole_repository_rejected(self):
        for path in (".", "../source", "/tmp", "selected/../x", ":(glob)**", ".git", "selected/"):
            with self.subTest(path=path), self.assertRaises(m.MaterializationError):
                self.prepare(paths=[path])
        self.assertFalse(self.root.exists())

    def test_selected_git_symlink_and_submodule_rejected(self):
        (self.repo / "selected" / "escape").symlink_to("../../outside")
        ref = self.commit()
        with self.assertRaises(m.MaterializationError):
            self.prepare(source_ref=ref)
        self.assertFalse(self.root.exists())

    def test_all_arms_budget_checked_before_destination_creation(self):
        (self.repo / "selected" / "input.txt").write_bytes(b"z" * 12288)
        ref = self.commit()
        with self.assertRaises(m.MaterializationError) as error:
            self.prepare(source_ref=ref, max_total_bytes=20000)
        self.assertEqual(error.exception.reason, "budget_exceeded")
        self.assertFalse(self.root.exists())

    def test_old_large_blob_estimated_from_ref_not_small_HEAD(self):
        (self.repo / "selected" / "input.txt").write_bytes(b"z" * 65536)
        large_ref = self.commit()
        (self.repo / "selected" / "input.txt").write_text("small")
        self.commit()
        with self.assertRaises(m.MaterializationError) as error:
            self.prepare(source_ref=large_ref, max_total_bytes=32768)
        self.assertEqual(error.exception.reason, "budget_exceeded")
        self.assertFalse(self.root.exists())

    def test_lfs_pointer_default_and_local_only_hash_verification(self):
        body = b"local object" * 40
        oid = hashlib.sha256(body).hexdigest()
        pointer = f"version https://git-lfs.github.com/spec/v1\noid sha256:{oid}\nsize {len(body)}\n"
        (self.repo / "selected" / "lfs.dat").write_text(pointer)
        ref = self.commit()
        self.prepare(source_ref=ref)
        self.assertEqual((self.root / "arms" / "with" / "selected" / "lfs.dat").read_text(), pointer)
        self.root = self.base / "lfs-task"
        with self.assertRaises(m.MaterializationError):
            self.prepare(source_ref=ref, materialize_lfs=True)
        self.assertFalse(self.root.exists())
        obj = self.repo / ".git" / "lfs" / "objects" / oid[:2] / oid[2:4] / oid
        obj.parent.mkdir(parents=True)
        obj.write_bytes(body)
        self.prepare(source_ref=ref, materialize_lfs=True)
        self.assertEqual((self.root / "arms" / "with" / "selected" / "lfs.dat").read_bytes(), body)
        self.root = self.base / "bad-lfs-task"
        obj.write_bytes(b"bad")
        with self.assertRaises(m.MaterializationError):
            self.prepare(source_ref=ref, materialize_lfs=True)

    def test_free_space_and_unknown_measurement_preflight(self):
        with mock.patch.object(m, "free_bytes", return_value=1):
            with self.assertRaises(m.MaterializationError) as error:
                self.prepare(minimum_free_bytes=2)
        self.assertEqual(error.exception.reason, "free_space_low")
        self.assertFalse(self.root.exists())
        with mock.patch.object(m.os, "statvfs", side_effect=OSError("unknown")):
            with self.assertRaises(m.MaterializationError) as error:
                self.prepare()
        self.assertEqual(error.exception.reason, "measurement_unknown")
        self.assertFalse(self.root.exists())

    def test_success_and_child_failure_receipts_reopened_and_finish(self):
        self.prepare()
        record, code = self.run_python("print('process done')")
        self.assertEqual(code, 0)
        self.assertEqual(self.read()["state"], "run_succeeded")
        record, code = self.run_python("import sys; print('green'); sys.exit(7)")
        self.assertEqual(code, 23)
        self.assertEqual(self.read()["runs"][-1]["returncode"], 7)
        record = m.finish(self.root, "fixture-session")
        self.assertEqual(self.read()["outcome_before_finish"], "child_failed")
        self.assertEqual(len(record["cleanup"]["removed"]), 2)
        self.assertTrue((self.root / "artifacts" / "run-0001" / "stdout.log").exists())
        self.assertTrue((self.root / "artifacts" / "run-0002" / "stdout.log").exists())

    def test_child_budget_stops_own_group_and_retains_output(self):
        self.prepare(max_total_bytes=96 * 1024)
        record, code = self.run_python("import sys,time; sys.stdout.write('z'*131072); sys.stdout.flush(); time.sleep(30)", poll_interval=0.01)
        self.assertEqual(code, 20)
        self.assertEqual(self.read()["state"], "budget_exceeded")
        self.assertLess(record["runs"][-1]["returncode"], 0)
        self.assertIsNone(record["child_pgid"])
        done = m.finish(self.root, "fixture-session")
        self.assertIn("artifacts/run-0001/stdout.log", done["cleanup"]["retained"])

    def test_fast_child_budget_detected_after_exit(self):
        self.prepare(max_total_bytes=96 * 1024)
        _, code = self.run_python("print('z'*131072)", poll_interval=0.2)
        self.assertEqual(code, 20)

    def test_multiple_runs_share_budget_and_unique_evidence(self):
        self.prepare(max_total_bytes=96 * 1024)
        _, first = self.run_python("print('z'*24576)")
        self.assertEqual(first, 0)
        codes = [first]
        for _ in range(3):
            _, code = self.run_python("print('z'*24576)")
            codes.append(code)
            if code == 20:
                break
        self.assertIn(20, codes)
        self.assertTrue((self.root / "artifacts" / "run-0001" / "stdout.log").exists())
        self.assertGreater(self.read()["charged_bytes"], 96 * 1024)

    def test_run_free_low_and_unknown_measurement(self):
        self.prepare()
        with mock.patch.object(m, "free_bytes", return_value=0):
            _, code = self.run_python("print('never started')")
        self.assertEqual(code, 21)
        with mock.patch.object(m, "scan", side_effect=m.MaterializationError("unknown", "measurement_unknown")):
            _, code = self.run_python("print('never started')")
        self.assertEqual(code, 22)

    def test_keyboard_interrupt_stops_child_and_finish_records_outcome(self):
        self.prepare()
        with mock.patch.object(m.time, "sleep", side_effect=KeyboardInterrupt):
            _, code = self.run_python("import time; time.sleep(30)")
        self.assertEqual(code, 130)
        self.assertEqual(self.read()["state"], "interrupted")
        m.finish(self.root, "fixture-session")
        self.assertEqual(self.read()["outcome_before_finish"], "interrupted")

    def test_modified_unknown_evidence_and_symlink_escape_preserved(self):
        self.prepare()
        changed = self.root / "arms" / "with" / "selected" / "input.txt"
        changed.write_text("only working copy")
        unknown = self.root / "arms" / "baseline" / "new.txt"
        unknown.write_text("new work")
        evidence = self.root / "artifacts" / "proof.txt"
        evidence.write_text("evidence")
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "input.txt").write_text("original\n")
        baseline = self.root / "arms" / "baseline" / "selected"
        (baseline / "input.txt").unlink()
        baseline.rmdir()
        baseline.symlink_to(outside, target_is_directory=True)
        result = m.finish(self.root, "fixture-session")
        self.assertEqual(changed.read_text(), "only working copy")
        self.assertEqual((outside / "input.txt").read_text(), "original\n")
        self.assertIn("arms/with/selected/input.txt", result["cleanup"]["retained"])
        self.assertIn("arms/baseline/selected", result["cleanup"]["retained"])
        self.assertTrue(unknown.exists())
        self.assertTrue(evidence.exists())

    def test_owner_replaced_root_lock_and_active_child_refused(self):
        self.prepare()
        with self.assertRaises(m.MaterializationError):
            m.finish(self.root, "different-owner")
        record = self.read()
        record["child_pgid"] = os.getpgrp()
        m.save(self.root, record)
        with self.assertRaises(m.MaterializationError):
            m.finish(self.root, "fixture-session")
        record["child_pgid"] = None
        m.save(self.root, record)
        with m.lock_root(self.root, "fixture-session"):
            with self.assertRaises(m.MaterializationError):
                m.finish(self.root, "fixture-session")
        original = self.root
        self.root = self.base / "alias"
        self.root.symlink_to(original, target_is_directory=True)
        with self.assertRaises(m.MaterializationError):
            m.finish(self.root, "fixture-session")

    def test_deleted_data_does_not_reset_charged_budget(self):
        self.prepare()
        _, code = self.run_python("print('z'*4096)")
        self.assertEqual(code, 0)
        before = self.read()["charged_bytes"]
        m.finish(self.root, "fixture-session")
        self.assertGreaterEqual(self.read()["charged_bytes"], before)

    def test_success_finish_and_partial_prepare_failure_preserve_evidence(self):
        self.prepare()
        self.run_python("print('done')")
        result = m.finish(self.root, "fixture-session")
        self.assertEqual(result["outcome_before_finish"], "run_succeeded")
        self.assertEqual(len(result["cleanup"]["removed"]), 2)
        self.root = self.base / "partial"
        with mock.patch.object(m, "measure", side_effect=m.MaterializationError("unknown", "measurement_unknown")):
            with self.assertRaises(m.MaterializationError):
                self.prepare()
        self.assertEqual(self.read()["state"], "prepare_failed")
        m.finish(self.root, "fixture-session")
        self.assertEqual(self.read()["outcome_before_finish"], "prepare_failed")

    def test_stale_lock_recovery_and_file_symlink_never_deleted(self):
        self.prepare()
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait()
        (self.root / m.LOCK).write_text(json.dumps({"owner": "fixture-session", "pid": child.pid}))
        self.assertEqual(m.recover(self.root, "fixture-session")["state"], "recovered")
        self.assertFalse((self.root / m.LOCK).exists())
        input_path = self.root / "arms" / "with" / "selected" / "input.txt"
        outside = self.base / "unique-work"
        outside.write_text("original\n")
        input_path.unlink()
        input_path.symlink_to(outside)
        result = m.finish(self.root, "fixture-session")
        self.assertTrue(input_path.is_symlink())
        self.assertEqual(outside.read_text(), "original\n")
        self.assertIn("arms/with/selected/input.txt", result["cleanup"]["retained"])

    def output_manifest(self, path="artifacts/preview", **changes):
        return {"path": path, "kind": "rebuildable", "consumer": "preview-reader",
                "rebuild_from": "fixture source ref and deterministic preview command", **changes}

    def register(self, path="artifacts/preview", **changes):
        return m.register_output(self.root, "fixture-session", self.output_manifest(path, **changes))

    def retire(self, consumer="preview-reader", **changes):
        return m.retire(self.root, "fixture-session", consumer, consumed=True, **changes)

    def test_cli_registered_preview_and_transport_retire_after_finish_keep_evidence_and_budget(self):
        self.prepare()
        result, code = self.run_python(
            "from pathlib import Path; p=Path('../../artifacts/preview'); p.mkdir();"
            "(p/'page.html').write_text('rebuildable preview');"
            "Path('../../artifacts/upload.tar').write_bytes(b'transport'); print('build verified')")
        self.assertEqual(code, 0)
        original = self.read()
        for path, kind in (("artifacts/preview", "rebuildable"), ("artifacts/upload.tar", "transport")):
            manifest = self.base / "output.json"
            manifest.write_text(json.dumps(self.output_manifest(path, kind=kind)))
            result = self.cli("register-output", "--root", str(self.root), "--owner", "fixture-session",
                              "--manifest", str(manifest), "--summary")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(json.loads(result.stdout)["output_count"], (1, 2))
        unknown = self.root / "artifacts/unknown.txt"
        unknown.write_text("unique unclassified evidence")
        m.finish(self.root, "fixture-session")
        self.assertTrue((self.root / "artifacts/preview/page.html").exists())
        self.assertEqual(len(self.read()["outputs"]), 2)
        charged = self.read()["charged_bytes"]
        result = self.cli("retire", "--root", str(self.root), "--owner", "fixture-session",
                          "--consumer", "preview-reader", "--consumed", "--summary")
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        self.assertEqual(summary["state"], "closeout_pending")
        self.assertEqual(summary["closeout"]["unclassified_count"], 1)
        self.assertEqual(summary["closeout"]["pending_retirement_count"], 0)
        self.assertEqual(summary["output_retirement"], {"scope": "registered_outputs", "complete": True,
                         "removed_count": 2, "retained_count": 0, "missing_count": 0,
                         "directories_removed_count": 1})
        self.assertFalse((self.root / "artifacts/preview").exists())
        self.assertFalse((self.root / "artifacts/upload.tar").exists())
        self.assertEqual(unknown.read_text(), "unique unclassified evidence")
        self.assertEqual((self.root / "artifacts/run-0001/stdout.log").read_text(), "build verified\n")
        record = self.read()
        self.assertEqual(record["charged_bytes"], charged)
        self.assertGreaterEqual(charged, original["charged_bytes"])
        self.assertEqual(record["max_total_bytes"], original["max_total_bytes"])
        self.assertEqual(record["runs"], original["runs"])
        repeated = self.retire()["output_retirement"]
        self.assertTrue(repeated["complete"])
        self.assertEqual(repeated["removed"], [])
        self.assertEqual(len(repeated["missing"]), 2)

    def test_unique_evidence_and_unknown_outputs_never_retired(self):
        self.prepare()
        for kind in ("evidence", "unique"):
            path = f"artifacts/{kind}.txt"
            (self.root / path).write_text(kind)
            self.register(path, kind=kind)
        unknown = self.root / "artifacts/unknown.txt"
        unknown.write_text("unknown")
        result = self.retire()["output_retirement"]
        self.assertTrue(result["complete"])
        self.assertEqual(len(result["retained"]), 2)
        self.assertEqual(result["removed"], [])
        self.assertTrue(unknown.exists())
        for kind in ("evidence", "unique"):
            self.assertEqual((self.root / f"artifacts/{kind}.txt").read_text(), kind)

    def test_registered_output_changes_links_and_replacements_are_preserved(self):
        self.prepare()
        names = ("content", "mode", "replacement", "hardlink", "symlink", "restored")
        for name in names:
            path = f"artifacts/{name}.txt"
            (self.root / path).write_text("payload")
            self.register(path)
        (self.root / "artifacts/content.txt").write_text("later work")
        (self.root / "artifacts/mode.txt").chmod(0o600)
        replaced = self.root / "artifacts/replacement.txt"
        replacement = self.root / "artifacts/new.txt"
        replacement.write_text("payload")
        replacement.replace(replaced)
        os.link(self.root / "artifacts/hardlink.txt", self.base / "outside-link")
        symlink = self.root / "artifacts/symlink.txt"
        symlink.unlink()
        outside = self.base / "outside"
        outside.write_text("payload")
        symlink.symlink_to(outside)
        restored = self.root / "artifacts/restored.txt"
        restored.write_text("changed")
        restored.write_text("payload")
        result = self.retire()["output_retirement"]
        self.assertFalse(result["complete"])
        self.assertEqual(len(result["retained"]), len(names))
        self.assertEqual(result["removed"], [])
        for name in names:
            self.assertTrue((self.root / f"artifacts/{name}.txt").exists())
        self.assertTrue(symlink.is_symlink())
        self.assertEqual(outside.read_text(), "payload")

    def test_output_directory_symlink_escape_and_later_unknown_file_preserved(self):
        self.prepare()
        for name in ("escape", "unknown"):
            path = self.root / f"artifacts/{name}"
            path.mkdir()
            (path / "payload.txt").write_text("payload")
            self.register(f"artifacts/{name}")
        original = self.root / "artifacts/escape"
        moved = self.base / "original"
        original.rename(moved)
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "payload.txt").write_text("payload")
        original.symlink_to(outside, target_is_directory=True)
        unknown = self.root / "artifacts/unknown/later.txt"
        unknown.write_text("later unique work")
        result = self.retire()["output_retirement"]
        self.assertFalse(result["complete"])
        self.assertEqual(result["removed"], ["artifacts/unknown/payload.txt"])
        self.assertTrue(original.is_symlink())
        self.assertEqual((outside / "payload.txt").read_text(), "payload")
        self.assertEqual((moved / "payload.txt").read_text(), "payload")
        self.assertEqual(unknown.read_text(), "later unique work")

    def test_registration_rejects_symlinks_hardlinks_special_and_input_or_log_overlap(self):
        self.prepare()
        ordinary = self.root / "artifacts/original.txt"
        ordinary.write_text("payload")
        (self.root / "artifacts/symlink").symlink_to(ordinary)
        os.link(ordinary, self.root / "artifacts/hardlink")
        os.mkfifo(self.root / "artifacts/pipe")
        for path in ("artifacts/symlink", "artifacts/hardlink", "artifacts/pipe",
                     "arms/with/selected", "arms/with/selected/input.txt",
                     "artifacts/run-0001/stdout.log", "artifacts", "arms/with", "../outside",
                     "/tmp/output", "artifacts/.git/output"):
            with self.subTest(path=path), self.assertRaises(m.MaterializationError):
                self.register(path)
        self.assertNotIn("outputs", self.read())
        self.assertEqual(ordinary.read_text(), "payload")

    def test_output_manifest_missing_empty_and_null_are_separate_rejections(self):
        self.prepare()
        (self.root / "artifacts/preview").write_text("payload")
        baseline = (self.root / m.STATE).read_bytes()
        for key in ("path", "kind", "consumer", "rebuild_from"):
            for value in ("missing", "", None):
                data = self.output_manifest()
                if value == "missing":
                    del data[key]
                else:
                    data[key] = value
                with self.subTest(key=key, value=value), self.assertRaises(m.MaterializationError):
                    m.register_output(self.root, "fixture-session", data)
                self.assertEqual((self.root / m.STATE).read_bytes(), baseline)
        for value in (None, "", 0, -1, True):
            with self.subTest(consumer_pid=value), self.assertRaises(m.MaterializationError):
                self.register(consumer_pid=value)
        for value in ({}, [], None, ""):
            with self.subTest(manifest=value), self.assertRaises(m.MaterializationError):
                m.register_output(self.root, "fixture-session", value)

    def test_retirement_owner_lock_active_child_and_active_consumer_refuse_without_killing(self):
        self.prepare()
        path = self.root / "artifacts/preview"
        path.write_text("payload")
        self.register(consumer_pid=os.getpid())
        baseline = (self.root / m.STATE).read_bytes()
        with self.assertRaises(m.MaterializationError):
            self.retire()
        with self.assertRaises(m.MaterializationError):
            m.retire(self.root, "wrong", "preview-reader", consumed=True)
        with m.lock_root(self.root, "fixture-session"):
            with self.assertRaises(m.MaterializationError):
                self.retire()
        self.assertEqual((self.root / m.STATE).read_bytes(), baseline)
        record = self.read()
        record["outputs"][0].pop("consumer_pid")
        record["child_pgid"] = os.getpgrp()
        m.save(self.root, record)
        with mock.patch.object(m, "stop_group", side_effect=AssertionError("must never kill")):
            with self.assertRaises(m.MaterializationError):
                self.retire()
            with self.assertRaises(m.MaterializationError):
                self.register("artifacts/new")
        self.assertEqual(path.read_text(), "payload")

    def test_retire_requires_completion_and_exact_known_consumer(self):
        self.prepare()
        (self.root / "artifacts/preview").write_text("payload")
        self.register()
        for consumer, consumed in (("preview-reader", False), ("preview-reader", None),
                                   ("", True), (None, True), ("another-reader", True)):
            with self.subTest(consumer=consumer, consumed=consumed), self.assertRaises(m.MaterializationError):
                m.retire(self.root, "fixture-session", consumer, consumed=consumed)
        result = self.cli("retire", "--root", str(self.root), "--owner", "fixture-session",
                          "--consumer", "preview-reader")
        self.assertEqual(result.returncode, 2)
        self.assertTrue((self.root / "artifacts/preview").exists())

    def test_registration_on_finished_root_and_retirement_survive_capacity_failure(self):
        config = self.base / "capacity.json"
        config.write_text(json.dumps({"minimum_free_bytes": 1}))
        self.prepare(capacity_config=str(config))
        m.finish(self.root, "fixture-session")
        config.unlink()
        path = self.root / "artifacts/preview"
        path.write_text("payload")
        with mock.patch.object(m, "free_bytes", side_effect=AssertionError("cleanup must not read capacity")):
            self.register()
            charged = self.read()["charged_bytes"]
            result = self.retire()
        self.assertEqual(result["state"], "finished")
        self.assertEqual(result["charged_bytes"], charged)
        self.assertFalse(path.exists())

    def test_closeout_unknown_root_files_and_empty_directories_require_disposition(self):
        self.prepare()
        note = self.root / "caller-prompt.txt"
        note.write_text("retained request")
        (self.root / "empty-output").mkdir()
        result = self.cli("finish", "--root", str(self.root), "--owner", "fixture-session", "--summary")
        self.assertEqual(result.returncode, 24, result.stderr)
        self.assertEqual(self.read()["closeout"]["unclassified"], ["caller-prompt.txt", "empty-output"])
        self.assertTrue(note.exists())
        self.register("caller-prompt.txt", kind="evidence")
        self.register("empty-output", kind="unique")
        result = self.cli("finish", "--root", str(self.root), "--owner", "fixture-session", "--summary")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["closeout"]["complete"])
        self.assertEqual(note.read_text(), "retained request")

    def test_closeout_disposable_output_requires_explicit_consumption_and_retirement(self):
        self.prepare()
        path = self.root / "artifacts/preview"
        path.write_text("preview")
        self.register()
        result = m.finish(self.root, "fixture-session")
        self.assertEqual(result["state"], "closeout_pending")
        self.assertEqual(result["closeout"]["pending_retirement"], ["artifacts/preview"])
        self.assertEqual(result["closeout"]["unclassified"], [])
        self.assertTrue(path.exists())
        done = self.retire()
        self.assertEqual(done["state"], "finished")
        self.assertFalse(path.exists())
        self.assertTrue(done["closeout"]["complete"])

    def test_closeout_late_descendants_need_explicit_resnapshot(self):
        self.prepare()
        path = self.root / "artifacts/review"
        path.mkdir()
        (path / "first.txt").write_text("first")
        self.register("artifacts/review", kind="evidence")
        (path / "later.txt").write_text("later unique work")
        done = m.finish(self.root, "fixture-session")
        self.assertEqual(done["closeout"]["unclassified"], ["artifacts/review/later.txt"])
        declaration = self.output_manifest("artifacts/review", kind="evidence")
        m.register_output(self.root, "fixture-session", declaration, replace=True)
        self.assertEqual(m.finish(self.root, "fixture-session")["state"], "finished")
        self.assertEqual((path / "later.txt").read_text(), "later unique work")
        self.assertIn("replaces", self.read()["outputs"][0])

    def test_closeout_modified_or_explicitly_preserved_inputs_are_not_deleted(self):
        self.prepare()
        changed = self.root / "arms/with/selected/input.txt"
        changed.write_text("hand edited source")
        done = m.finish(self.root, "fixture-session")
        self.assertEqual(done["closeout"]["unclassified"], ["arms/with/selected/input.txt"])
        self.register("arms/with/selected/input.txt", kind="unique")
        self.assertEqual(m.finish(self.root, "fixture-session")["state"], "finished")
        self.assertEqual(changed.read_text(), "hand edited source")

    def test_closeout_explicit_retention_of_unchanged_input_survives_finish(self):
        self.prepare()
        self.register("arms/with/selected/input.txt", kind="evidence")
        done = m.finish(self.root, "fixture-session")
        self.assertEqual(done["state"], "finished")
        self.assertEqual((self.root / "arms/with/selected/input.txt").read_text(), "original\n")
        self.assertFalse((self.root / "arms/baseline/selected/input.txt").exists())

    def test_closeout_missing_preserved_output_is_not_complete(self):
        self.prepare()
        path = self.root / "artifacts/proof.json"
        path.write_text("proof")
        self.register("artifacts/proof.json", kind="evidence")
        path.unlink()
        done = m.finish(self.root, "fixture-session")
        self.assertEqual(done["state"], "closeout_pending")
        self.assertEqual(done["closeout"]["missing_preserved"], ["artifacts/proof.json"])

    def test_closeout_inventory_failure_cannot_persist_a_finished_receipt(self):
        self.prepare()
        with mock.patch.object(m, "scan", side_effect=m.MaterializationError("unreadable", "measurement_unknown")):
            with self.assertRaises(m.MaterializationError):
                m.finish(self.root, "fixture-session")
        done = self.read()
        self.assertEqual(done["state"], "closeout_pending")
        self.assertFalse(done["closeout"]["complete"])
        self.assertFalse(done["closeout"]["inventory_complete"])
        self.assertIsNone(m.receipt_summary(done)["closeout"]["unclassified_count"])

    def test_closeout_symlinked_arm_container_is_unknown_not_implicitly_retained(self):
        self.prepare()
        arm = self.root / "arms/with"
        arm.rename(self.base / "preserved-arm")
        arm.symlink_to(self.repo, target_is_directory=True)
        done = m.finish(self.root, "fixture-session")
        self.assertEqual(done["state"], "closeout_pending")
        self.assertIn("arms/with", done["closeout"]["unclassified"])
        self.assertEqual((self.repo / "selected/input.txt").read_text(), "original\n")

    def test_closeout_only_exact_runner_logs_have_automatic_evidence_disposition(self):
        self.prepare()
        self.run_python("print('proof')")
        extra = self.root / "artifacts/run-0001/new-build.tar"
        extra.write_bytes(b"unclassified build")
        done = m.finish(self.root, "fixture-session")
        self.assertEqual(done["closeout"]["unclassified"], ["artifacts/run-0001/new-build.tar"])
        self.assertEqual((self.root / "artifacts/run-0001/stdout.log").read_text(), "proof\n")

    def test_closeout_new_registration_revokes_finished_state_until_retirement(self):
        self.prepare()
        self.assertEqual(m.finish(self.root, "fixture-session")["state"], "finished")
        path = self.root / "artifacts/preview"
        path.write_text("later build")
        registered = self.register()
        self.assertEqual(registered["state"], "closeout_pending")
        with self.assertRaises(m.MaterializationError):
            self.run_python("print('cannot reopen a cleaned arm')")
        self.assertEqual(self.retire()["state"], "finished")

    def test_closeout_recreated_retired_payload_requires_replacement_and_consumption(self):
        self.prepare()
        path = self.root / "artifacts/preview"
        path.write_text("first build")
        self.register()
        m.finish(self.root, "fixture-session")
        self.retire()
        path.write_text("second build")
        done = m.finish(self.root, "fixture-session")
        self.assertEqual(done["closeout"]["pending_retirement"], ["artifacts/preview"])
        m.register_output(self.root, "fixture-session", self.output_manifest(), replace=True)
        self.assertEqual(self.retire()["state"], "finished")
        self.assertFalse(path.exists())

    def test_output_replacement_requires_exact_existing_path_and_inactive_consumer(self):
        self.prepare()
        path = self.root / "artifacts/preview"
        path.write_text("preview")
        with self.assertRaises(m.MaterializationError):
            m.register_output(self.root, "fixture-session", self.output_manifest(), replace=True)
        self.register(consumer_pid=os.getpid())
        with self.assertRaises(m.MaterializationError):
            m.register_output(self.root, "fixture-session", self.output_manifest(kind="unique"), replace=True)
        for value in (None, "", 1):
            with self.subTest(replace=value), self.assertRaises(m.MaterializationError):
                m.register_output(self.root, "fixture-session", self.output_manifest(), replace=value)

    def test_closeout_absent_empty_and_null_output_inventories_do_not_hide_unknown_work(self):
        self.prepare()
        path = self.root / "caller-prompt.txt"
        path.write_text("unclassified")
        original = self.read()
        for label, value in (("missing", None), ("empty", []), ("null", None)):
            record = dict(original)
            if label != "missing":
                record["outputs"] = value
            m.save(self.root, record)
            with self.subTest(inventory=label):
                if label == "null":
                    with self.assertRaises(m.MaterializationError):
                        m.finish(self.root, "fixture-session")
                else:
                    done = m.finish(self.root, "fixture-session")
                    self.assertEqual(done["state"], "closeout_pending")
                    self.assertIn("caller-prompt.txt", done["closeout"]["unclassified"])
                self.assertEqual(path.read_text(), "unclassified")

    def test_registration_measurement_failure_revokes_previous_closeout(self):
        self.prepare()
        m.finish(self.root, "fixture-session")
        (self.root / "artifacts/preview").write_text("new build")
        with mock.patch.object(m, "measure", side_effect=m.MaterializationError("unknown", "measurement_unknown")):
            with self.assertRaises(m.MaterializationError):
                self.register()
        record = self.read()
        self.assertEqual(record["state"], "closeout_pending")
        self.assertFalse(record["closeout"]["complete"])
        self.assertIsNone(m.receipt_summary(record)["closeout"]["unclassified_count"])

    def test_cli_replacement_updates_only_the_exact_registration(self):
        self.prepare()
        (self.root / "artifacts/preview").write_text("retain this output")
        self.register()
        m.finish(self.root, "fixture-session")
        manifest = self.base / "replacement.json"
        manifest.write_text(json.dumps(self.output_manifest(kind="unique")))
        result = self.cli("register-output", "--root", str(self.root), "--owner", "fixture-session",
                          "--manifest", str(manifest), "--replace", "--summary")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["closeout"]["complete"])
        self.assertEqual((self.root / "artifacts/preview").read_text(), "retain this output")
        self.assertEqual(self.read()["outputs"][0]["kind"], "unique")

    def test_retained_only_real_worktree_metadata_can_close_without_becoming_disposable(self):
        self.prepare()
        worktree = self.root / "arms/with/pro-worktree"
        self.g("worktree", "add", "--detach", str(worktree), self.ref)
        marker = (worktree / ".git").read_bytes()
        done = m.finish(self.root, "fixture-session")
        self.assertIn("arms/with/pro-worktree/.git", done["closeout"]["unclassified"])
        declaration = self.output_manifest("arms/with/pro-worktree", kind="unique")
        with self.assertRaises(m.MaterializationError):
            m.register_output(self.root, "fixture-session", declaration)
        declaration["retention_only"] = True
        done = m.register_output(self.root, "fixture-session", declaration)
        self.assertTrue(done["closeout"]["complete"])
        self.assertEqual((worktree / ".git").read_bytes(), marker)
        self.assertEqual(subprocess.check_output(["git", "-C", str(worktree), "rev-parse", "HEAD"],
                                                env=self.env).decode().strip(), self.ref)
        self.retire()
        self.assertTrue((worktree / "selected/input.txt").exists())
        later = worktree / "later.txt"
        later.write_text("later retained work")
        done = m.finish(self.root, "fixture-session")
        self.assertIn("arms/with/pro-worktree/later.txt", done["closeout"]["unclassified"])
        m.register_output(self.root, "fixture-session", declaration, replace=True)
        self.assertEqual(m.finish(self.root, "fixture-session")["state"], "finished")
        self.assertEqual(later.read_text(), "later retained work")

    def test_retained_only_links_and_fifo_are_never_opened_or_retired(self):
        self.prepare()
        directory = self.root / "artifacts/retained"
        directory.mkdir()
        original = directory / "original"
        original.write_text("unique")
        os.link(original, directory / "hardlink")
        outside = self.base / "outside.txt"
        outside.write_text("outside remains outside")
        (directory / "link").symlink_to(outside)
        os.mkfifo(directory / "pipe")
        declaration = self.output_manifest("artifacts/retained", kind="evidence", retention_only=True)
        with mock.patch.object(m, "digest_chunks", side_effect=AssertionError("retained-only paths must not be hashed/opened")):
            m.register_output(self.root, "fixture-session", declaration)
        done = m.finish(self.root, "fixture-session")
        self.assertEqual(done["state"], "finished")
        retired = self.retire()
        self.assertEqual(retired["output_retirement"]["removed"], [])
        self.assertEqual(retired["output_retirement"]["retained"], ["artifacts/retained"])
        self.assertTrue((directory / "pipe").exists())
        self.assertEqual((directory / "link").readlink(), outside)
        self.assertEqual(outside.read_text(), "outside remains outside")
        self.assertEqual(original.stat().st_nlink, 2)

    def test_retained_only_manifest_cannot_authorize_disposal_or_escape_root(self):
        self.prepare()
        (self.root / "artifacts/preview").write_text("payload")
        for kind in ("rebuildable", "transport"):
            with self.subTest(kind=kind), self.assertRaises(m.MaterializationError):
                self.register(kind=kind, retention_only=True)
        for value in (None, "", 1, "true"):
            with self.subTest(retention_only=value), self.assertRaises(m.MaterializationError):
                self.register(kind="unique", retention_only=value)
        for path in ("../outside", "/tmp/outside", ".", m.STATE, m.LOCK, "arms/foreign/work"):
            with self.subTest(path=path), self.assertRaises(m.MaterializationError):
                self.register(path, kind="unique", retention_only=True)
        self.assertNotIn("outputs", self.read())

    def test_persisted_retained_only_cannot_be_relabelled_as_disposable(self):
        self.prepare()
        (self.root / "artifacts/preview").write_text("unique")
        self.register(kind="unique", retention_only=True)
        record = self.read()
        record["outputs"][0]["kind"] = "rebuildable"
        m.save(self.root, record)
        with self.assertRaises(m.MaterializationError):
            self.retire()
        self.assertEqual((self.root / "artifacts/preview").read_text(), "unique")

    def test_registration_overlap_and_corrupt_persisted_inventory_fail_closed(self):
        self.prepare()
        path = self.root / "artifacts/preview"
        path.mkdir()
        (path / "payload.txt").write_text("payload")
        self.register()
        for registered in ("artifacts/preview", "artifacts/preview/payload.txt"):
            with self.subTest(path=registered), self.assertRaises(m.MaterializationError):
                self.register(registered)
        good = self.read()
        for outputs in (None, "", {}, [None], [{}]):
            record = {**good, "outputs": outputs}
            m.save(self.root, record)
            with self.subTest(outputs=outputs), self.assertRaises(m.MaterializationError):
                self.retire()
        for key, value in (("files", None), ("files", []), ("ancestors", None)):
            record = json.loads(json.dumps(good))
            record["outputs"][0][key] = value
            # Empty files are valid only for an actual directory inventory;
            # unsafe/missing evidence cannot authorize any file deletion.
            m.save(self.root, record)
            if value == []:
                result = self.retire()["output_retirement"]
                self.assertFalse(result["complete"])
            else:
                with self.subTest(key=key, value=value), self.assertRaises(m.MaterializationError):
                    self.retire()
            self.assertEqual((path / "payload.txt").read_text(), "payload")
        m.save(self.root, good)

    def test_finish_interruption_retains_unknown_work_and_records_cleanup(self):
        self.prepare()
        unknown = self.root / "artifacts" / "proof.txt"
        unknown.write_text("unique evidence")
        with mock.patch.object(m.os, "walk", side_effect=OSError("unreadable inventory")):
            with self.assertRaises(m.MaterializationError) as error:
                m.finish(self.root, "fixture-session")
        self.assertEqual(error.exception.reason, "measurement_unknown")
        self.assertEqual(self.read()["state"], "cleanup_failed")
        self.assertFalse(self.read()["cleanup"]["inventory_complete"])
        self.assertEqual(self.read()["cleanup"]["removed"], [])
        with mock.patch.object(m, "remove_unchanged", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                m.finish(self.root, "fixture-session")
        record = self.read()
        self.assertEqual(record["state"], "cleanup_interrupted")
        self.assertEqual(record["cleanup"]["removed"], [])
        self.assertIn("artifacts/proof.txt", record["cleanup"]["retained"])
        self.assertTrue(unknown.exists())
        m.finish(self.root, "fixture-session")


if __name__ == "__main__":
    unittest.main()
