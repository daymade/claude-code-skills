"""Hermetic env -i tests for the deterministic-engine escalation probe contract."""

import ast
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


SKILL_DIR = Path(__file__).resolve().parents[1]
REFERENCE_DOC = SKILL_DIR / "references" / "deterministic-engine-escalation.md"
MINIMAL_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"


def _extract_reference_probe_source() -> str:
    text = REFERENCE_DOC.read_text(encoding="utf-8")
    blocks = re.findall(
        r"^```python\n(.*?)\n^```$", text, flags=re.DOTALL | re.MULTILINE
    )
    matches = [block for block in blocks if "def evaluate_escalation(" in block]
    if len(matches) != 1:
        raise AssertionError(
            "expected exactly 1 reference probe code block in %s, found %d"
            % (REFERENCE_DOC, len(matches))
        )
    return matches[0]


def _select_python_bin() -> str:
    sys_python = "/usr/bin/python3"
    if os.path.isfile(sys_python) and os.access(sys_python, os.X_OK):
        return sys_python
    return sys.executable


class DeterministicEngineProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probe_source = _extract_reference_probe_source()
        cls.python_bin = _select_python_bin()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.state_dir = self.root / "state"
        self.state_dir.mkdir()
        self.probe_script = self.root / "escalation_check.py"
        self.probe_script.write_text(self.probe_source + "\n", encoding="utf-8")
        self.health_path = self.state_dir / "health.json"
        self.state_path = self.state_dir / "escalation_state.json"

    def _write_health(self, overrides=None):
        payload = {
            "schema_version": 1,
            "job_label": "com.example.sync-engine",
            "status": "ok",
            "checked_at": "2026-01-15T08:00:00Z",
            "last_success_at": "2026-01-15T08:00:00Z",
            "consecutive_failures": 0,
            "quarantine_pending": 0,
            "quarantine_ids": [],
            "safety_fuses_tripped": 0,
            "safety_fuse_ids": [],
            "active_faults": [],
            "tail_lane": {
                "queued": 0,
                "dead_letter": 0,
                "circuit_open": False,
            },
            "active_window_sla_seconds": 3600,
            "last_error": None,
        }
        if overrides:
            payload.update(overrides)
        self.health_path.write_text(json.dumps(payload), encoding="utf-8")
        return payload

    def _run_probe(self, *args):
        cmd = [
            "/usr/bin/env",
            "-i",
            "HOME=" + str(self.home),
            "PATH=" + MINIMAL_PATH,
            self.python_bin,
            str(self.probe_script),
        ] + list(args)
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    def _parse_json(self, res):
        self.assertTrue(res.stdout.strip(), "expected JSON stdout, stderr=%r" % res.stderr)
        return json.loads(res.stdout)

    def test_reference_probe_is_valid_python_and_help_runs_under_env_i(self):
        tree = ast.parse(self.probe_source)
        self.assertGreater(len(tree.body), 5)
        res = self._run_probe("--help")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("--state-file", res.stdout)
        self.assertIn("--reminder-sla", res.stdout)

    def test_healthy_control_is_silent_and_leaves_files_untouched(self):
        self._write_health()
        before_mtime = self.health_path.stat().st_mtime_ns
        res = self._run_probe(
            str(self.health_path),
            "3",
            "3600",
            "--state-file",
            str(self.state_path),
            "--reminder-sla",
            "21600",
            "--now",
            "2026-01-15T08:10:00Z",
        )
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertEqual(res.stdout, "")
        self.assertEqual(res.stderr, "")
        self.assertEqual(self.health_path.stat().st_mtime_ns, before_mtime)
        self.assertFalse(self.state_path.exists())

    def test_full_signature_lifecycle_onset_suppress_reorder_worsen_sla_recovery_recurrence(self):
        # 1. Onset with unsorted quarantine_ids and active_faults -> exit 0
        self._write_health(
            {
                "status": "degraded",
                "quarantine_pending": 2,
                "quarantine_ids": ["item-b", "item-a"],
                "active_faults": ["upstream_502", "db_lock"],
            }
        )
        r1 = self._run_probe(
            str(self.health_path),
            "3",
            "3600",
            "--state-file",
            str(self.state_path),
            "--reminder-sla",
            "21600",
            "--now",
            "2026-01-15T08:05:00Z",
        )
        self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
        d1 = self._parse_json(r1)
        self.assertTrue(d1["escalate"])
        self.assertEqual(d1["transition"], "onset")
        self.assertFalse(d1["suppressed_unchanged"])
        sig1 = d1["escalation_signature"]
        self.assertEqual(len(sig1), 64)

        state1 = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(state1["last_notified_signature"], sig1)
        self.assertEqual(state1["last_notified_at"], "2026-01-15T08:05:00Z")
        self.assertIsNone(state1["last_acked_signature"])
        self.assertIsNone(state1["last_acked_at"])

        # 2. Unchanged repeat within 6h reminder SLA -> exit 1 (suppressed_unchanged)
        r2 = self._run_probe(
            str(self.health_path),
            "3",
            "3600",
            "--state-file",
            str(self.state_path),
            "--reminder-sla",
            "21600",
            "--now",
            "2026-01-15T08:35:00Z",
        )
        self.assertEqual(r2.returncode, 1, r2.stdout + r2.stderr)
        d2 = self._parse_json(r2)
        self.assertFalse(d2["escalate"])
        self.assertTrue(d2["suppressed_unchanged"])
        self.assertEqual(d2["transition"], "suppressed_unchanged")
        self.assertEqual(d2["escalation_signature"], sig1)
        self.assertEqual(
            json.loads(self.state_path.read_text(encoding="utf-8"))["last_notified_at"],
            "2026-01-15T08:05:00Z",
        )

        # 3. Reordered lists produce IDENTICAL canonical signature -> exit 1 (suppressed)
        self._write_health(
            {
                "status": "degraded",
                "checked_at": "2026-01-15T08:55:00Z",
                "quarantine_pending": 2,
                "quarantine_ids": ["item-a", "item-b"],
                "active_faults": ["db_lock", "upstream_502"],
            }
        )
        r3 = self._run_probe(
            str(self.health_path),
            "3",
            "3600",
            "--state-file",
            str(self.state_path),
            "--reminder-sla",
            "21600",
            "--now",
            "2026-01-15T09:00:00Z",
        )
        self.assertEqual(r3.returncode, 1, r3.stdout + r3.stderr)
        d3 = self._parse_json(r3)
        self.assertTrue(d3["suppressed_unchanged"])
        self.assertEqual(d3["escalation_signature"], sig1)

        # 4. New / worsened fault (3rd quarantine item) -> exit 0 (new_or_worsened)
        self._write_health(
            {
                "status": "degraded",
                "checked_at": "2026-01-15T09:10:00Z",
                "quarantine_pending": 3,
                "quarantine_ids": ["item-c", "item-a", "item-b"],
                "active_faults": ["db_lock", "upstream_502"],
            }
        )
        r4 = self._run_probe(
            str(self.health_path),
            "3",
            "3600",
            "--state-file",
            str(self.state_path),
            "--reminder-sla",
            "21600",
            "--now",
            "2026-01-15T09:15:00Z",
        )
        self.assertEqual(r4.returncode, 0, r4.stdout + r4.stderr)
        d4 = self._parse_json(r4)
        self.assertTrue(d4["escalate"])
        self.assertEqual(d4["transition"], "new_or_worsened")
        self.assertFalse(d4["suppressed_unchanged"])
        sig2 = d4["escalation_signature"]
        self.assertNotEqual(sig2, sig1)

        # 5. Unchanged past 6h reminder SLA (+6h from 09:15 -> 15:15) -> exit 0 (reminder_sla)
        self._write_health(
            {
                "status": "degraded",
                "checked_at": "2026-01-15T15:10:00Z",
                "quarantine_pending": 3,
                "quarantine_ids": ["item-a", "item-b", "item-c"],
                "active_faults": ["upstream_502", "db_lock"],
            }
        )
        r5 = self._run_probe(
            str(self.health_path),
            "3",
            "3600",
            "--state-file",
            str(self.state_path),
            "--reminder-sla",
            "21600",
            "--now",
            "2026-01-15T15:15:00Z",
        )
        self.assertEqual(r5.returncode, 0, r5.stdout + r5.stderr)
        d5 = self._parse_json(r5)
        self.assertTrue(d5["escalate"])
        self.assertEqual(d5["transition"], "reminder_sla")
        self.assertFalse(d5["suppressed_unchanged"])
        self.assertEqual(d5["escalation_signature"], sig2)
        self.assertEqual(
            json.loads(self.state_path.read_text(encoding="utf-8"))["last_notified_at"],
            "2026-01-15T15:15:00Z",
        )

        # 5b. Immediately after reminder SLA refresh, next tick suppresses again -> exit 1
        r5b = self._run_probe(
            str(self.health_path),
            "3",
            "3600",
            "--state-file",
            str(self.state_path),
            "--reminder-sla",
            "21600",
            "--now",
            "2026-01-15T15:30:00Z",
        )
        self.assertEqual(r5b.returncode, 1, r5b.stdout + r5b.stderr)
        self.assertTrue(self._parse_json(r5b)["suppressed_unchanged"])

        # 6. Healthy recovery resets state -> exit 1
        self._write_health({"checked_at": "2026-01-15T15:40:00Z"})
        r6 = self._run_probe(
            str(self.health_path),
            "3",
            "3600",
            "--state-file",
            str(self.state_path),
            "--reminder-sla",
            "21600",
            "--now",
            "2026-01-15T15:45:00Z",
        )
        self.assertEqual(r6.returncode, 1, r6.stdout + r6.stderr)
        self.assertEqual(r6.stdout, "")
        reset_state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertIsNone(reset_state["last_notified_signature"])
        self.assertIsNone(reset_state["last_notified_at"])
        self.assertIsNone(reset_state["last_acked_signature"])
        self.assertIsNone(reset_state["last_acked_at"])

        # 7. Recurrence of the exact same sig2 minutes later -> exit 0 (onset, not suppressed)
        self._write_health(
            {
                "status": "degraded",
                "checked_at": "2026-01-15T15:50:00Z",
                "quarantine_pending": 3,
                "quarantine_ids": ["item-a", "item-b", "item-c"],
                "active_faults": ["db_lock", "upstream_502"],
            }
        )
        r7 = self._run_probe(
            str(self.health_path),
            "3",
            "3600",
            "--state-file",
            str(self.state_path),
            "--reminder-sla",
            "21600",
            "--now",
            "2026-01-15T15:55:00Z",
        )
        self.assertEqual(r7.returncode, 0, r7.stdout + r7.stderr)
        d7 = self._parse_json(r7)
        self.assertTrue(d7["escalate"])
        self.assertEqual(d7["transition"], "onset")
        self.assertEqual(d7["escalation_signature"], sig2)

    def test_volatile_counters_above_threshold_do_not_churn_signature(self):
        self._write_health(
            {
                "status": "failed",
                "checked_at": "2026-01-15T06:00:00Z",
                "consecutive_failures": 3,
            }
        )
        r1 = self._run_probe(
            str(self.health_path),
            "3",
            "3600",
            "--state-file",
            str(self.state_path),
            "--reminder-sla",
            "21600",
            "--now",
            "2026-01-15T08:00:00Z",
        )
        self.assertEqual(r1.returncode, 0)
        sig1 = self._parse_json(r1)["escalation_signature"]

        # Stale age grew and consecutive_failures incremented from 3 -> 5; signature stays stable.
        self._write_health(
            {
                "status": "failed",
                "checked_at": "2026-01-15T06:00:00Z",
                "consecutive_failures": 5,
            }
        )
        r2 = self._run_probe(
            str(self.health_path),
            "3",
            "3600",
            "--state-file",
            str(self.state_path),
            "--reminder-sla",
            "21600",
            "--now",
            "2026-01-15T09:00:00Z",
        )
        self.assertEqual(r2.returncode, 1)
        d2 = self._parse_json(r2)
        self.assertTrue(d2["suppressed_unchanged"])
        self.assertEqual(d2["escalation_signature"], sig1)

    def test_safety_fuse_is_never_suppressed_even_when_unchanged_or_acked(self):
        self._write_health(
            {
                "status": "ok",
                "safety_fuses_tripped": 1,
                "safety_fuse_ids": ["fuse_rate_cap"],
            }
        )
        r1 = self._run_probe(
            str(self.health_path),
            "3",
            "3600",
            "--state-file",
            str(self.state_path),
            "--reminder-sla",
            "21600",
            "--now",
            "2026-01-15T08:05:00Z",
        )
        self.assertEqual(r1.returncode, 0)
        d1 = self._parse_json(r1)
        self.assertEqual(d1["transition"], "safety_fuse")
        sig = d1["escalation_signature"]

        ack = self._run_probe(
            "--state-file",
            str(self.state_path),
            "--ack",
            sig,
            "--now",
            "2026-01-15T08:06:00Z",
        )
        self.assertEqual(ack.returncode, 0)

        # 5 minutes later, exact same safety fuse, even after ack -> STILL exit 0!
        r2 = self._run_probe(
            str(self.health_path),
            "3",
            "3600",
            "--state-file",
            str(self.state_path),
            "--reminder-sla",
            "21600",
            "--now",
            "2026-01-15T08:10:00Z",
        )
        self.assertEqual(r2.returncode, 0)
        d2 = self._parse_json(r2)
        self.assertTrue(d2["escalate"])
        self.assertEqual(d2["transition"], "safety_fuse")
        self.assertFalse(d2["suppressed_unchanged"])

    def test_ack_extends_reminder_anchor_but_new_fault_wakes_immediately(self):
        self._write_health({"tail_lane": {"queued": 4, "dead_letter": 0, "circuit_open": True}})
        r1 = self._run_probe(
            str(self.health_path),
            "3",
            "3600",
            "--state-file",
            str(self.state_path),
            "--reminder-sla",
            "21600",
            "--now",
            "2026-01-15T08:00:00Z",
        )
        self.assertEqual(r1.returncode, 0)
        sig1 = self._parse_json(r1)["escalation_signature"]

        ack = self._run_probe(
            "--state-file",
            str(self.state_path),
            "--ack",
            sig1,
            "--now",
            "2026-01-15T13:00:00Z",
        )
        self.assertEqual(ack.returncode, 0)

        # At 14:30 (+6.5h from onset, but only +1.5h from ack) -> suppressed
        self._write_health(
            {
                "checked_at": "2026-01-15T14:25:00Z",
                "tail_lane": {"queued": 4, "dead_letter": 0, "circuit_open": True},
            }
        )
        r2 = self._run_probe(
            str(self.health_path),
            "3",
            "3600",
            "--state-file",
            str(self.state_path),
            "--reminder-sla",
            "21600",
            "--now",
            "2026-01-15T14:30:00Z",
        )
        self.assertEqual(r2.returncode, 1)
        self.assertTrue(self._parse_json(r2)["suppressed_unchanged"])

        # Brand-new fault while acked -> immediate exit 0 and stale ack cleared
        self._write_health(
            {
                "checked_at": "2026-01-15T14:30:00Z",
                "quarantine_pending": 1,
                "quarantine_ids": ["item-99"],
                "tail_lane": {"queued": 4, "dead_letter": 1, "circuit_open": True},
            }
        )
        r3 = self._run_probe(
            str(self.health_path),
            "3",
            "3600",
            "--state-file",
            str(self.state_path),
            "--reminder-sla",
            "21600",
            "--now",
            "2026-01-15T14:35:00Z",
        )
        self.assertEqual(r3.returncode, 0)
        d3 = self._parse_json(r3)
        self.assertEqual(d3["transition"], "new_or_worsened")
        st3 = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertIsNone(st3["last_acked_signature"])

    def test_fail_closed_on_malformed_receipt_boolean_int_and_corrupt_state(self):
        cases = [
            ("missing_receipt", None),
            ("truncated_json", "{not valid"),
            ("boolean_int", json.dumps({"checked_at": "2026-01-15T08:00:00Z", "consecutive_failures": 0, "quarantine_pending": True, "safety_fuses_tripped": 0})),
            ("naive_timestamp", json.dumps({"checked_at": "2026-01-15T08:00:00", "consecutive_failures": 0, "quarantine_pending": 0, "safety_fuses_tripped": 0})),
            ("bad_quarantine_ids", json.dumps({"checked_at": "2026-01-15T08:00:00Z", "consecutive_failures": 0, "quarantine_pending": 0, "safety_fuses_tripped": 0, "quarantine_ids": [123]})),
        ]
        examined = 0
        for label, content in cases:
            examined += 1
            if self.health_path.exists():
                self.health_path.unlink()
            if content is not None:
                self.health_path.write_text(content, encoding="utf-8")
            res = self._run_probe(
                str(self.health_path),
                "3",
                "3600",
                "--now",
                "2026-01-15T08:05:00Z",
            )
            self.assertEqual(res.returncode, 0, "%s: %s" % (label, res.stdout + res.stderr))
            self.assertTrue(self._parse_json(res)["escalate"], label)
        self.assertEqual(examined, len(cases))

        # Corrupt escalation_state.json must never suppress a real fault
        self._write_health({"quarantine_pending": 1, "quarantine_ids": ["item-1"]})
        self.state_path.write_text("{corrupt", encoding="utf-8")
        res = self._run_probe(
            str(self.health_path),
            "3",
            "3600",
            "--state-file",
            str(self.state_path),
            "--now",
            "2026-01-15T08:05:00Z",
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertTrue(self._parse_json(res)["escalate"])


if __name__ == "__main__":
    unittest.main()
