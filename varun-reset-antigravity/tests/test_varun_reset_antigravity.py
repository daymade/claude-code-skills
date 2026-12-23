"""Deterministic stdlib-only unit and CLI tests for varun-reset-antigravity."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import importlib.util
from io import StringIO
import json
import os
from pathlib import Path
import re
import stat
from statistics import median
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = SKILL_DIR / "scripts"
TEASER_URL = "https://x.com/_mohansolo/status/1234567890000000001"
COMPLETION_URL = "https://x.com/antigravity/status/1234567890000000002"


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_script(script_name: str, args: list[str], *, stdin_text: str | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(SCRIPTS_DIR / script_name), *args]
    return subprocess.run(
        cmd,
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )


IDENTITY_FIXTURE_SIGNALS = {"signals": {"keychain_cred_fp": {"status": "ok", "fp": "aaaaaaaa"}}}


def cli_env(**extra: str) -> dict[str, str]:
    merged = dict(os.environ)
    merged.update(extra)
    return merged


def identity_block(fp: str = "aaaaaaaa") -> dict:
    return {"source": "test-fixture", "signals": {"keychain_cred_fp": {"status": "ok", "fp": fp}}}


def sample_agy_payload(
    *,
    gemini_weekly_rem: float = 0.75,
    gemini_weekly_reset: str = "2026-12-12T21:51:28Z",
    gemini_5h_rem: float = 0.60,
    gemini_5h_reset: str = "2026-12-06T12:51:28Z",
    p3_weekly_rem: float = 1.0,
    p3_weekly_reset: str = "1970-01-01T00:00:00Z",
    p3_5h_rem: float = 1.0,
    p3_5h_reset: str = "1970-01-01T00:00:00Z",
) -> dict:
    return {
        "schema_version": "1",
        "status": "SUCCESS",
        "command": {
            "name": "usage",
            "data": {
                "groups": [
                    {
                        "name": "Gemini Models",
                        "description": "Gemini 3.1 Pro, Gemini 3 Flash",
                        "buckets": [
                            {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": gemini_weekly_rem, "reset_time": gemini_weekly_reset},
                            {"id": "gemini-5h", "window": "5h", "remaining_fraction": gemini_5h_rem, "reset_time": gemini_5h_reset},
                        ],
                    },
                    {
                        "name": "Claude and GPT models",
                        "description": "Claude Sonnet, Claude Opus, GPT",
                        "buckets": [
                            {"id": "3p-weekly", "window": "weekly", "remaining_fraction": p3_weekly_rem, "reset_time": p3_weekly_reset},
                            {"id": "3p-5h", "window": "5h", "remaining_fraction": p3_5h_rem, "reset_time": p3_5h_reset},
                        ],
                    },
                ]
            },
        },
    }


class QueryAntigravityUsageTests(unittest.TestCase):
    def test_normalization_statuses_and_implied_start(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            raw = sample_agy_payload(
                gemini_weekly_rem=0.005,  # SOFT_LOCKOUT (< 1%)
                gemini_5h_rem=0.0,        # LOCKED
                p3_weekly_rem=1.0,        # UNOPENED (epoch)
            )
            inp = t / "agy.json"
            inp.write_text(json.dumps(raw), encoding="utf-8")
            state = t / "state"

            proc = run_script(
                "query_antigravity_usage.py",
                ["--input-json", str(inp), "--observed-at", "2026-12-06T12:00:00Z", "--state-dir", str(state), "--diff"],
                env=cli_env(VARUN_AGY_IDENTITY_JSON=json.dumps(IDENTITY_FIXTURE_SIGNALS)),
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            # Read-only --diff must NOT create state dir
            self.assertFalse(state.exists())

            out = json.loads(proc.stdout)
            self.assertTrue(out["ok"])
            self.assertIsNone(out["snapshot"]["account_id"])
            buckets = {b["id"]: b for b in out["snapshot"]["buckets"]}
            self.assertEqual(buckets["gemini-weekly"]["status"], "SOFT_LOCKOUT")
            self.assertEqual(buckets["gemini-weekly"]["implied_window_start_utc"], "2026-12-05T21:51:28Z")
            self.assertEqual(buckets["gemini-5h"]["status"], "LOCKED")
            self.assertEqual(buckets["3p-weekly"]["status"], "UNOPENED")
            self.assertIsNone(buckets["3p-weekly"]["reset_time_utc"])
            self.assertIsNone(buckets["3p-weekly"]["implied_window_start_utc"])

    def test_diff_detects_premature_jump_unopened_shift_and_natural_rollover(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            state = t / "state"

            # Baseline: 15% left, resets Dec 8 10:00Z; 3p active at 95% resetting Dec 10 10:00Z
            snap1 = t / "s1.json"
            snap1.write_text(
                json.dumps(
                    sample_agy_payload(
                        gemini_weekly_rem=0.15,
                        gemini_weekly_reset="2026-12-08T10:00:00Z",
                        gemini_5h_rem=0.20,
                        gemini_5h_reset="2026-12-05T19:00:00Z",
                        p3_weekly_rem=0.95,
                        p3_weekly_reset="2026-12-10T10:00:00Z",
                    )
                ),
                encoding="utf-8",
            )
            p1 = run_script(
                "query_antigravity_usage.py",
                ["--input-json", str(snap1), "--observed-at", "2026-12-05T15:00:00Z", "--state-dir", str(state), "--account-id", "primary", "--record"],
                env=cli_env(VARUN_AGY_IDENTITY_JSON=json.dumps(IDENTITY_FIXTURE_SIGNALS)),
            )
            self.assertEqual(p1.returncode, 0, p1.stderr)
            ledger = state / "usage-snapshots.jsonl"
            self.assertEqual(stat.S_IMODE(ledger.stat().st_mode), 0o600)

            # Next observation Dec 6 02:00Z:
            # - gemini-weekly jumped 15% -> 87% with reset pushed to Dec 12 (premature_jump_candidate)
            # - gemini-5h naturally passed Dec 5 19:00Z -> natural_rollover_candidate
            # - 3p-weekly burned 95% -> 92% BUT reset jumped forward +2d before Dec 10 -> premature_jump_candidate
            snap2 = t / "s2.json"
            snap2.write_text(
                json.dumps(
                    sample_agy_payload(
                        gemini_weekly_rem=0.87,
                        gemini_weekly_reset="2026-12-12T22:00:00Z",
                        gemini_5h_rem=0.95,
                        gemini_5h_reset="2026-12-06T07:00:00Z",
                        p3_weekly_rem=0.92,
                        p3_weekly_reset="2026-12-12T22:00:00Z",
                    )
                ),
                encoding="utf-8",
            )
            p2 = run_script(
                "query_antigravity_usage.py",
                ["--input-json", str(snap2), "--observed-at", "2026-12-06T02:00:00Z", "--state-dir", str(state), "--account-id", "primary", "--diff", "--record"],
                env=cli_env(VARUN_AGY_IDENTITY_JSON=json.dumps(IDENTITY_FIXTURE_SIGNALS)),
            )
            self.assertEqual(p2.returncode, 0, p2.stderr)
            out2 = json.loads(p2.stdout)
            self.assertEqual(out2["snapshot"]["account_id"], "primary")
            self.assertEqual(out2["diff"]["account_binding"], "verified")
            self.assertTrue(out2["diff"]["any_candidate_reset_jump"])
            tr = {x["id"]: x for x in out2["diff"]["transitions"]}
            self.assertEqual(tr["gemini-weekly"]["kind"], "premature_jump_candidate")
            self.assertTrue(tr["gemini-weekly"]["candidate_reset_jump"])
            self.assertEqual(tr["gemini-5h"]["kind"], "natural_rollover_candidate")
            self.assertFalse(tr["gemini-5h"]["candidate_reset_jump"])
            self.assertEqual(tr["3p-weekly"]["kind"], "premature_jump_candidate")
            self.assertTrue(tr["3p-weekly"]["candidate_reset_jump"])

            # Next observation Dec 6 06:00Z: gemini-weekly reset straight to UNOPENED before Dec 12
            snap3 = t / "s3.json"
            snap3.write_text(
                json.dumps(
                    sample_agy_payload(
                        gemini_weekly_rem=1.0,
                        gemini_weekly_reset="1970-01-01T00:00:00Z",
                    )
                ),
                encoding="utf-8",
            )
            p3 = run_script(
                "query_antigravity_usage.py",
                ["--input-json", str(snap3), "--observed-at", "2026-12-06T06:00:00Z", "--state-dir", str(state), "--account-id", "primary", "--diff", "--markdown"],
                env=cli_env(VARUN_AGY_IDENTITY_JSON=json.dumps(IDENTITY_FIXTURE_SIGNALS)),
            )
            self.assertEqual(p3.returncode, 0, p3.stderr)
            self.assertIn("premature_jump_candidate", p3.stdout)
            self.assertIn("UNOPENED", p3.stdout)

    def test_fails_closed_on_bad_payload_and_corrupted_ledger(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            bad = t / "bad.json"
            bad.write_text(json.dumps({"status": "ERROR"}), encoding="utf-8")
            p = run_script("query_antigravity_usage.py", ["--input-json", str(bad)])
            self.assertEqual(p.returncode, 1)

            good = t / "good.json"
            good.write_text(json.dumps(sample_agy_payload()), encoding="utf-8")
            state = t / "state"
            state.mkdir()
            (state / "usage-snapshots.jsonl").write_text("{broken json\n", encoding="utf-8")
            p2 = run_script(
                "query_antigravity_usage.py",
                ["--input-json", str(good), "--state-dir", str(state), "--diff"],
                env=cli_env(VARUN_AGY_IDENTITY_JSON=json.dumps(IDENTITY_FIXTURE_SIGNALS)),
            )
            self.assertEqual(p2.returncode, 1)
            self.assertIn("Corrupted JSONL", p2.stderr)

            p3 = run_script("query_antigravity_usage.py", ["--agy-bin", "/nonexistent/agy-bin-xyz"])
            self.assertEqual(p3.returncode, 1)


    def test_no_ledger_displays_quota_and_rejects_history_flags_before_io(self) -> None:
        usage = load_script("query_antigravity_usage")
        with (
            patch.object(usage, "default_state_dir", side_effect=AssertionError("resolved state directory")),
            patch.object(usage, "load_snapshots", side_effect=AssertionError("read ledger")),
            patch.object(usage, "append_snapshot", side_effect=AssertionError("wrote ledger")),
            patch.object(usage, "fetch_live_agy_usage", return_value=sample_agy_payload()) as fetch,
        ):
            with redirect_stdout(StringIO()) as stdout:
                self.assertEqual(usage.main(["--markdown", "--no-ledger"]), 0)
            self.assertIn("gemini-weekly", stdout.getvalue())
            self.assertIn("3p-weekly", stdout.getvalue())
            fetch.assert_called_once()
            for extra in (["--diff"], ["--record"], ["--diff", "--record"]):
                with self.subTest(extra=extra), redirect_stderr(StringIO()) as stderr:
                    self.assertEqual(usage.main(["--no-ledger", *extra]), 2)
                    self.assertIn("--no-ledger cannot be combined", json.loads(stderr.getvalue())["error"])
            fetch.assert_called_once()

    def test_diff_blocks_unbound_mismatched_and_non_monotonic_observations(self) -> None:
        usage = load_script("query_antigravity_usage")
        before = usage.normalize_usage_payload(
            sample_agy_payload(gemini_weekly_rem=0.15),
            usage.parse_utc("2026-12-06T10:00:00Z", "before"), "primary",
        )
        after = usage.normalize_usage_payload(
            sample_agy_payload(gemini_weekly_rem=0.9),
            usage.parse_utc("2026-12-06T11:00:00Z", "after"), "primary",
        )
        before["identity"] = identity_block("aaaaaaaa")
        after["identity"] = identity_block("aaaaaaaa")
        verified_pair = usage.diff_snapshots(before, after)
        self.assertEqual(verified_pair["identity_binding"], "verified")
        self.assertEqual(verified_pair["account_binding"], "verified")
        self.assertTrue(verified_pair["any_candidate_reset_jump"])
        legacy = {key: value for key, value in before.items() if key not in ("account_id", "identity")}
        switched = {**after, "identity": identity_block("bbbbbbbb")}
        for prior, current, expected_kind, expected_binding in (
            (legacy, after, "unverified_account_binding", "unverified"),
            (before, {**after, "account_id": None, "identity": None}, "unverified_account_binding", "unverified"),
            (before, {**after, "account_id": " ", "identity": None}, "unverified_account_binding", "unverified"),
            (before, {**after, "account_id": "secondary"}, "account_mismatch", "mismatch"),
            (before, switched, "account_mismatch", "mismatch"),
            (before, {**after, "observed_at_utc": before["observed_at_utc"]}, "non_monotonic_observation", "verified"),
            (before, {**after, "observed_at_utc": "2026-12-06T09:00:00Z"}, "non_monotonic_observation", "verified"),
        ):
            with self.subTest(kind=expected_kind, account=current["account_id"], time=current["observed_at_utc"]):
                diff = usage.diff_snapshots(prior, current)
                self.assertEqual(diff["account_binding"], expected_binding)
                self.assertFalse(diff["any_candidate_reset_jump"])
                self.assertEqual(len(diff["transitions"]), 4)
                weekly = next(t for t in diff["transitions"] if t["id"] == "gemini-weekly")
                self.assertEqual(weekly["kind"], expected_kind)
                self.assertFalse(weekly["candidate_reset_jump"])
                self.assertEqual(weekly["remaining_delta_pct"], 75.0)

    def test_identity_gate_breaks_pairing_on_credential_change(self) -> None:
        usage = load_script("query_antigravity_usage")
        # Real incident shape (2026-12-09): pre-switch 0% LOCKED, post-switch 96.63% ACTIVE,
        # identical local label "primary" — only the credential fingerprint tells them apart.
        before = usage.normalize_usage_payload(
            sample_agy_payload(
                gemini_weekly_rem=0.0, gemini_weekly_reset="2026-12-12T21:51:28Z",
                gemini_5h_rem=0.0, gemini_5h_reset="2026-12-09T11:18:12Z",
            ),
            usage.parse_utc("2026-12-08T19:55:49Z", "before"), "primary",
        )
        after = usage.normalize_usage_payload(
            sample_agy_payload(
                gemini_weekly_rem=0.9663, gemini_weekly_reset="2026-12-15T20:15:47Z",
                gemini_5h_rem=1.0, gemini_5h_reset="2026-12-09T11:18:12Z",
            ),
            usage.parse_utc("2026-12-09T06:18:07Z", "after"), "primary",
        )
        before["identity"] = identity_block("aaaa1111")
        after["identity"] = identity_block("bbbb2222")
        switched = usage.diff_snapshots(before, after)
        self.assertEqual(switched["account_binding"], "mismatch")
        self.assertEqual(switched["identity_binding"], "mismatch")
        self.assertFalse(switched["any_candidate_reset_jump"])
        for transition in switched["transitions"]:
            self.assertEqual(transition["kind"], "account_mismatch")
            self.assertFalse(transition["candidate_reset_jump"])

        # Positive control: the exact same shapes pair and stay detectable when the
        # fingerprints match — the gate must not over-block healthy same-account jumps.
        after["identity"] = identity_block("aaaa1111")
        same_account = usage.diff_snapshots(before, after)
        self.assertEqual(same_account["identity_binding"], "verified")
        self.assertEqual(same_account["account_binding"], "verified")
        self.assertTrue(same_account["any_candidate_reset_jump"])
        weekly = next(t for t in same_account["transitions"] if t["id"] == "gemini-weekly")
        self.assertEqual(weekly["kind"], "premature_jump_candidate")
        self.assertTrue(weekly["candidate_reset_jump"])

    def test_identity_collection_override_and_binding_rules(self) -> None:
        usage = load_script("query_antigravity_usage")
        with patch.dict(os.environ, {"VARUN_AGY_IDENTITY_JSON": "{broken"}):
            with self.assertRaisesRegex(usage.UsageQueryError, "not valid JSON"):
                usage.collect_identity_signals(1.0)
        with patch.dict(os.environ, {"VARUN_AGY_IDENTITY_JSON": json.dumps({"signals": []})}):
            with self.assertRaisesRegex(usage.UsageQueryError, "signals object"):
                usage.collect_identity_signals(1.0)
        override = {"signals": {"keychain_cred_fp": {"status": "ok", "fp": "cafe0001"}}}
        with patch.dict(os.environ, {"VARUN_AGY_IDENTITY_JSON": json.dumps(override)}):
            signals = usage.collect_identity_signals(1.0)
        self.assertEqual(signals["source"], "env-override")
        self.assertEqual(signals["signals"]["keychain_cred_fp"]["fp"], "cafe0001")
        self.assertEqual(usage.identity_binding_between({"identity": signals}, {"identity": signals}), "verified")
        self.assertEqual(usage.identity_binding_between({"identity": None}, {"identity": signals}), "unverified")
        non_account_bound = {"identity": {"signals": {"cred_scope_file": {"status": "ok", "fp": "same00"}}}}
        self.assertEqual(usage.identity_binding_between(non_account_bound, non_account_bound), "unverified")
        snapshot = usage.normalize_usage_payload(sample_agy_payload(), datetime(2026, 12, 6, tzinfo=timezone.utc))
        for bad_identity in ("x", {"signals": "bad"}, {"signals": {"k": {"status": "nope"}}}, {"signals": {"k": {"status": "ok"}}}):
            with self.subTest(bad_identity=bad_identity):
                with self.assertRaisesRegex(usage.UsageQueryError, "identity"):
                    usage.validate_snapshot({**snapshot, "identity": bad_identity}, "row")

    def test_missing_reset_time_maps_to_unopened_only_at_full_quota(self) -> None:
        usage = load_script("query_antigravity_usage")
        raw = sample_agy_payload()
        del raw["command"]["data"]["groups"][1]["buckets"][0]["reset_time"]
        snapshot = usage.normalize_usage_payload(raw, datetime(2026, 12, 6, tzinfo=timezone.utc))
        weekly = next(b for b in snapshot["buckets"] if b["id"] == "3p-weekly")
        self.assertEqual(weekly["status"], "UNOPENED")
        self.assertIsNone(weekly["reset_time_utc"])
        self.assertIsNone(weekly["implied_window_start_utc"])
        partial = sample_agy_payload(p3_weekly_rem=0.5)
        del partial["command"]["data"]["groups"][1]["buckets"][0]["reset_time"]
        with self.assertRaisesRegex(usage.UsageQueryError, "no reset_time"):
            usage.normalize_usage_payload(partial, datetime(2026, 12, 6, tzinfo=timezone.utc))

    def test_rejects_malformed_snapshot_rows_without_appending(self) -> None:
        usage = load_script("query_antigravity_usage")
        valid = usage.normalize_usage_payload(sample_agy_payload(), datetime(2026, 12, 6, tzinfo=timezone.utc))
        malformed = [
            ([], "object"), ({**valid, "observed_at_utc": []}, "observed_at_utc"),
            ({**valid, "observed_at_utc": "yesterday"}, "observed_at_utc"),
            ({**valid, "observed_at_utc": "0001-01-01T00:00:00+01:00"}, "observed_at_utc"),
            ({**valid, "buckets": [None]}, "buckets[0]"),
        ]
        first_bucket = valid["buckets"][0]
        invalid_fields = {
            "id": [], "pool": " ", "window": 7, "status": "NA",
            "remaining_fraction": True, "remaining_pct": "75", "reset_time_utc": "yesterday",
        }
        for field, invalid in invalid_fields.items():
            malformed.append(({**valid, "buckets": [{**first_bucket, field: invalid}]}, field))
            if field != "reset_time_utc":
                bucket = {key: value for key, value in first_bucket.items() if key != field}
                malformed.append(({**valid, "buckets": [bucket]}, field))
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "usage-snapshots.jsonl"
            legacy = {key: value for key, value in valid.items() if key != "account_id"}
            ledger.write_text(json.dumps(legacy) + "\n", encoding="utf-8")
            self.assertEqual(usage.load_snapshots(ledger), [legacy])
            usage.append_snapshot(ledger, valid)
            self.assertEqual(usage.load_snapshots(ledger), [legacy, valid])
            for row, field in malformed:
                with self.subTest(field=field, row=row):
                    original = (json.dumps(legacy) + "\n" + json.dumps(row) + "\n").encode()
                    ledger.write_bytes(original)
                    with self.assertRaises(usage.UsageQueryError) as error:
                        usage.append_snapshot(ledger, valid)
                    self.assertIn(field, str(error.exception))
                    self.assertIn("line 2", str(error.exception))
                    self.assertEqual(ledger.read_bytes(), original)

    def test_first_snapshot_markdown_explains_missing_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = root / "usage.json"
            fixture.write_text(json.dumps(sample_agy_payload()), encoding="utf-8")
            state = root / "state"
            proc = run_script("query_antigravity_usage.py", [
                "--input-json", str(fixture), "--state-dir", str(state), "--diff", "--markdown",
            ], env=cli_env(VARUN_AGY_IDENTITY_JSON=json.dumps(IDENTITY_FIXTURE_SIGNALS)))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("Diff: No previous snapshot in ledger;", proc.stdout)
            self.assertNotIn("Diff vs", proc.stdout)
            self.assertFalse(state.exists())

    def test_normalized_quota_preserves_fraction_at_state_boundaries(self) -> None:
        usage = load_script("query_antigravity_usage")
        snapshot = usage.normalize_usage_payload(
            sample_agy_payload(gemini_weekly_rem=0.0099999, gemini_5h_rem=0.0000001),
            datetime(2026, 12, 6, tzinfo=timezone.utc),
        )
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "usage-snapshots.jsonl"
            usage.append_snapshot(ledger, snapshot)
            weekly, five_hour = usage.load_snapshots(ledger)[0]["buckets"][:2]
            self.assertEqual((weekly["status"], weekly["remaining_fraction"]), ("SOFT_LOCKOUT", 0.0099999))
            self.assertEqual((five_hour["status"], five_hour["remaining_fraction"]), ("SOFT_LOCKOUT", 0.0000001))
        with self.assertRaisesRegex(usage.UsageQueryError, "unopened window without full quota"):
            usage.normalize_usage_payload(sample_agy_payload(p3_weekly_rem=0.8), datetime(2026, 12, 6, tzinfo=timezone.utc))

    def test_agy_login_status_fp_oauth_refresh_precedence_and_no_pii_leak(self) -> None:
        import hashlib

        usage = load_script("query_antigravity_usage")
        expected_fp_a = hashlib.sha256(b"user-a@example.com").hexdigest()[:8]
        expected_fp_b = hashlib.sha256(b"user-b@example.com").hexdigest()[:8]

        for stdout, expected in (
            ("Signed in as user-a@example.com (Google OAuth).\n", "user-a@example.com"),
            ("Signed in as User-A@Example.COM (Google OAuth).\n", "user-a@example.com"),
            ("Update check ok\nSigned in as user-a@example.com.\n", "user-a@example.com"),
            ("Signed in as Example User <user-a@example.com> (Google OAuth).\n", "user-a@example.com"),
            ("Not signed in.\n", None),
            ("Signed in as invalid multiple tokens\n", None),
        ):
            with self.subTest(stdout=stdout):
                self.assertEqual(usage._parse_login_status_principal(stdout), expected)

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            stub_ok = t / "fake_agy_ok.py"
            stub_ok.write_text(
                "#!/usr/bin/env python3\n"
                "import sys\n"
                "if sys.argv[1:3] == ['login', '--status']:\n"
                "    print('Signed in as user-a@example.com (Google OAuth).')\n"
                "    raise SystemExit(0)\n"
                "raise SystemExit(1)\n",
                encoding="utf-8",
            )
            stub_ok.chmod(0o755)
            sig = usage._read_agy_login_status_fingerprint(str(stub_ok), 5.0)
            self.assertEqual(sig, {"status": "ok", "fp": expected_fp_a})
            self.assertNotIn("user-a@example.com", json.dumps(sig))

            # Signed-out stub whose stderr/stdout contains email must NEVER leak it into reason.
            stub_out = t / "fake_agy_out.py"
            stub_out.write_text(
                "#!/usr/bin/env python3\n"
                "import sys\n"
                "print('Expired session for user-a@example.com', file=sys.stderr)\n"
                "raise SystemExit(1)\n",
                encoding="utf-8",
            )
            stub_out.chmod(0o755)
            sig_out = usage._read_agy_login_status_fingerprint(str(stub_out), 5.0)
            self.assertEqual(sig_out["status"], "unavailable")
            self.assertNotIn("user-a@example.com", json.dumps(sig_out))

        # OAuth token rotation changes keychain_cred_fp on the SAME account; authoritative
        # matching agy_login_status_fp keeps identity_binding == "verified".
        before = usage.normalize_usage_payload(
            sample_agy_payload(gemini_weekly_rem=0.15, gemini_weekly_reset="2026-12-08T10:00:00Z"),
            usage.parse_utc("2026-12-05T15:00:00Z", "before"),
            "primary",
        )
        after = usage.normalize_usage_payload(
            sample_agy_payload(gemini_weekly_rem=0.90, gemini_weekly_reset="2026-12-12T22:00:00Z"),
            usage.parse_utc("2026-12-06T02:00:00Z", "after"),
            "primary",
        )
        before["identity"] = {
            "source": "live",
            "signals": {
                "agy_login_status_fp": {"status": "ok", "fp": expected_fp_a},
                "keychain_cred_fp": {"status": "ok", "fp": "1111aaaa", "slot": "antigravity-unified"},
            },
        }
        after["identity"] = {
            "source": "live",
            "signals": {
                "agy_login_status_fp": {"status": "ok", "fp": expected_fp_a},
                "keychain_cred_fp": {"status": "ok", "fp": "2222bbbb", "slot": "antigravity-unified"},
            },
        }
        diff_rotated = usage.diff_snapshots(before, after)
        self.assertEqual(diff_rotated["identity_binding"], "verified")
        self.assertEqual(diff_rotated["account_binding"], "verified")
        self.assertTrue(diff_rotated["any_candidate_reset_jump"])

        # Different agy_login_status_fp breaks pairing as account_mismatch even if keychain matched.
        after_switched = {
            **after,
            "identity": {
                "source": "live",
                "signals": {
                    "agy_login_status_fp": {"status": "ok", "fp": expected_fp_b},
                    "keychain_cred_fp": {"status": "ok", "fp": "1111aaaa", "slot": "antigravity-unified"},
                },
            },
        }
        diff_switched = usage.diff_snapshots(before, after_switched)
        self.assertEqual(diff_switched["identity_binding"], "mismatch")
        self.assertEqual(diff_switched["account_binding"], "mismatch")
        self.assertFalse(diff_switched["any_candidate_reset_jump"])

        # Legacy snapshot without agy_login_status_fp falls back to keychain_cred_fp.
        legacy_before = {**before, "identity": identity_block("1111aaaa")}
        new_after_same_kc = {
            **after,
            "identity": {
                "source": "live",
                "signals": {
                    "agy_login_status_fp": {"status": "ok", "fp": expected_fp_a},
                    "keychain_cred_fp": {"status": "ok", "fp": "1111aaaa", "slot": "antigravity-unified"},
                },
            },
        }
        self.assertEqual(usage.identity_binding_between(legacy_before, new_after_same_kc), "verified")
        self.assertEqual(usage.identity_binding_between(legacy_before, after), "mismatch")

    def test_keychain_fingerprint_tries_unified_then_legacy_slot(self) -> None:
        import hashlib

        usage = load_script("query_antigravity_usage")
        unified_secret = "synthetic-unified-token-value"
        legacy_secret = "synthetic-legacy-token-value"

        with patch.object(
            usage.subprocess,
            "run",
            return_value=subprocess.CompletedProcess([], 0, stdout=unified_secret + "\n", stderr=""),
        ) as run_mock:
            sig = usage._read_keychain_credential_fingerprint(5.0)
            self.assertEqual(run_mock.call_count, 1)
            self.assertIn("antigravity-unified", run_mock.call_args.args[0])
            self.assertEqual(sig["status"], "ok")
            self.assertEqual(sig["slot"], "antigravity-unified")
            self.assertEqual(sig["fp"], hashlib.sha256(unified_secret.encode()).hexdigest()[:8])
            self.assertNotIn(unified_secret, json.dumps(sig))

        with patch.object(
            usage.subprocess,
            "run",
            side_effect=[
                subprocess.CompletedProcess([], 44, stdout="", stderr="SecKeychainSearchCopyNext"),
                subprocess.CompletedProcess([], 0, stdout=legacy_secret + "\n", stderr=""),
            ],
        ) as run_mock:
            sig = usage._read_keychain_credential_fingerprint(5.0)
            self.assertEqual(run_mock.call_count, 2)
            self.assertIn("antigravity-unified", run_mock.call_args_list[0].args[0])
            self.assertIn("antigravity", run_mock.call_args_list[1].args[0])
            self.assertEqual(sig["status"], "ok")
            self.assertEqual(sig["slot"], "antigravity")
            self.assertEqual(sig["fp"], hashlib.sha256(legacy_secret.encode()).hexdigest()[:8])
            self.assertNotIn(legacy_secret, json.dumps(sig))

        with patch.object(
            usage.subprocess,
            "run",
            return_value=subprocess.CompletedProcess([], 44, stdout="", stderr=""),
        ):
            sig = usage._read_keychain_credential_fingerprint(5.0)
            self.assertEqual(sig["status"], "unavailable")
            self.assertIn("antigravity-unified", sig["reason"])

    def test_disabled_bucket_normalization_markdown_diff_and_attribution(self) -> None:
        usage = load_script("query_antigravity_usage")
        gate = load_script("reset_attribution")

        raw_disabled = sample_agy_payload(
            p3_weekly_rem=0.0,
            p3_weekly_reset="2026-12-26T16:08:34Z",
            p3_5h_rem=1.0,
        )
        p3_5h_raw = raw_disabled["command"]["data"]["groups"][1]["buckets"][1]
        del p3_5h_raw["reset_time"]
        p3_5h_raw["disabled"] = True
        p3_5h_raw["description"] = (
            "You have hit your weekly limit, the 5-hour limit does not currently apply."
        )

        snap_disabled = usage.normalize_usage_payload(
            raw_disabled,
            usage.parse_utc("2026-12-23T18:00:00Z", "disabled"),
            "primary",
        )
        snap_disabled["identity"] = identity_block("aaaaaaaa")
        usage.validate_snapshot(snap_disabled, "disabled")
        b_p3_5h = next(b for b in snap_disabled["buckets"] if b["id"] == "3p-5h")
        self.assertEqual(b_p3_5h["status"], "DISABLED")
        self.assertTrue(b_p3_5h["disabled"])
        self.assertIsNone(b_p3_5h["reset_time_utc"])
        self.assertIsNone(b_p3_5h["implied_window_start_utc"])

        # Contradictory disabled/status combinations must fail validation.
        with self.assertRaisesRegex(usage.UsageQueryError, "status is inconsistent"):
            usage.validate_snapshot(
                {**snap_disabled, "buckets": [{**b_p3_5h, "disabled": False}]}, "bad-disabled-false"
            )
        with self.assertRaisesRegex(usage.UsageQueryError, "status is inconsistent"):
            usage.validate_snapshot(
                {**snap_disabled, "buckets": [{**b_p3_5h, "status": "UNOPENED", "disabled": True}]},
                "bad-disabled-unopened",
            )
        with self.assertRaisesRegex(usage.UsageQueryError, "disabled must be a boolean"):
            usage.validate_snapshot(
                {**snap_disabled, "buckets": [{**b_p3_5h, "disabled": "yes"}]}, "bad-disabled-type"
            )

        # Markdown renders DISABLED cleanly and never mislabels it as 100.00% UNOPENED.
        md = usage.render_markdown(snap_disabled, None)
        p3_5h_line = next(line for line in md.splitlines() if "`3p-5h`" in line)
        self.assertIn("DISABLED", p3_5h_line)
        self.assertIn("周限停用", p3_5h_line)
        self.assertNotIn("100.00%", p3_5h_line)
        self.assertNotIn("未开窗 (UNOPENED)", p3_5h_line)

        # ACTIVE (0.20) -> DISABLED (1.0) must NOT fire premature_jump_candidate.
        snap_active = usage.normalize_usage_payload(
            sample_agy_payload(
                p3_weekly_rem=0.05,
                p3_weekly_reset="2026-12-26T16:08:34Z",
                p3_5h_rem=0.20,
                p3_5h_reset="2026-12-23T22:00:00Z",
            ),
            usage.parse_utc("2026-12-23T17:30:00Z", "active"),
            "primary",
        )
        snap_active["identity"] = identity_block("aaaaaaaa")
        diff_to_disabled = usage.diff_snapshots(snap_active, snap_disabled)
        self.assertFalse(diff_to_disabled["any_candidate_reset_jump"])
        tr_to_dis = next(t for t in diff_to_disabled["transitions"] if t["id"] == "3p-5h")
        self.assertEqual(tr_to_dis["kind"], "disabled_by_parent_limit")
        self.assertFalse(tr_to_dis["candidate_reset_jump"])
        md_diff = usage.render_markdown(snap_disabled, diff_to_disabled)
        self.assertIn("20.00% → DISABLED", md_diff)
        self.assertIn("reset_shift=N/A", md_diff)
        self.assertNotIn("Nones", md_diff)

        # DISABLED -> DISABLED stays unchanged.
        snap_disabled_later = {**snap_disabled, "observed_at_utc": "2026-12-23T19:00:00Z"}
        diff_stay_disabled = usage.diff_snapshots(snap_disabled, snap_disabled_later)
        tr_stay = next(t for t in diff_stay_disabled["transitions"] if t["id"] == "3p-5h")
        self.assertEqual(tr_stay["kind"], "unchanged")
        self.assertFalse(tr_stay["candidate_reset_jump"])

        # DISABLED -> UNOPENED on 3p-5h never triggers premature jump on 3p-5h itself, while
        # 3p-weekly LOCKED -> UNOPENED before weekly reset DOES still detect a real premature reset.
        snap_reenabled = usage.normalize_usage_payload(
            sample_agy_payload(
                p3_weekly_rem=1.0,
                p3_weekly_reset="1970-01-01T00:00:00Z",
                p3_5h_rem=1.0,
                p3_5h_reset="1970-01-01T00:00:00Z",
            ),
            usage.parse_utc("2026-12-24T00:00:00Z", "reenabled"),
            "primary",
        )
        snap_reenabled["identity"] = identity_block("aaaaaaaa")
        diff_reenabled = usage.diff_snapshots(snap_disabled, snap_reenabled)
        tr_map = {t["id"]: t for t in diff_reenabled["transitions"]}
        self.assertEqual(tr_map["3p-5h"]["kind"], "reenabled_from_disabled")
        self.assertFalse(tr_map["3p-5h"]["candidate_reset_jump"])
        self.assertEqual(tr_map["3p-weekly"]["kind"], "premature_jump_candidate")
        self.assertTrue(tr_map["3p-weekly"]["candidate_reset_jump"])

        # reset_attribution.py agrees on DISABLED observations and transitions.
        report = gate.evaluate_bundle(
            {
                "transitions": [
                    {
                        "before": {
                            "account_id": "primary",
                            "pool": "3p",
                            "window": "5h",
                            "status": "ACTIVE",
                            "remaining_fraction": 0.20,
                            "checked_at_utc": "2026-12-23T17:30:00Z",
                            "reset_time_utc": "2026-12-23T22:00:00Z",
                        },
                        "after": {
                            "account_id": "primary",
                            "pool": "3p",
                            "window": "5h",
                            "status": "DISABLED",
                            "remaining_fraction": 1.0,
                            "checked_at_utc": "2026-12-23T18:00:00Z",
                            "reset_time_utc": None,
                        },
                    },
                    {
                        "before": {
                            "account_id": "primary",
                            "pool": "3p",
                            "window": "5h",
                            "status": "DISABLED",
                            "remaining_fraction": 1.0,
                            "checked_at_utc": "2026-12-23T18:00:00Z",
                            "reset_time_utc": None,
                        },
                        "after": {
                            "account_id": "primary",
                            "pool": "3p",
                            "window": "5h",
                            "status": "UNOPENED",
                            "remaining_fraction": 1.0,
                            "checked_at_utc": "2026-12-24T00:00:00Z",
                            "reset_time_utc": None,
                        },
                    },
                ]
            }
        )
        self.assertEqual(report["transitions"][0]["shape"], "disabled_by_parent_limit")
        self.assertFalse(report["transitions"][0]["premature_jump"])
        self.assertEqual(report["transitions"][1]["shape"], "reenabled_from_disabled")
        self.assertFalse(report["transitions"][1]["premature_jump"])
        self.assertEqual(report["claim_gates"]["claim_local_reset_observed"]["decision"], "block")

    def test_untouched_sliding_100_percent_window_avoids_false_premature_jump(self) -> None:
        usage = load_script("query_antigravity_usage")
        gate = load_script("reset_attribution")

        # agy 1.6.3 observed shape: untouched 100% bucket with reset_time sliding along observed_at + window.
        s1 = usage.normalize_usage_payload(
            sample_agy_payload(
                gemini_weekly_rem=1.0,
                gemini_weekly_reset="2026-12-30T18:07:00Z",  # +7s clock skew from obs 18:06:53Z
                gemini_5h_rem=1.0,
                gemini_5h_reset="2026-12-23T23:07:00Z",
            ),
            usage.parse_utc("2026-12-23T18:06:53Z", "s1"),
            "primary",
        )
        s1["identity"] = identity_block("aaaaaaaa")
        b_gw1 = next(b for b in s1["buckets"] if b["id"] == "gemini-weekly")
        self.assertTrue(b_gw1["sliding_untouched"])
        self.assertIn("未消费滑动", usage.render_markdown(s1, None))

        # 48 minutes later (> 1800s shift!), still untouched at 100% -> must NOT flag premature_jump_candidate.
        s2 = usage.normalize_usage_payload(
            sample_agy_payload(
                gemini_weekly_rem=1.0,
                gemini_weekly_reset="2026-12-30T18:55:00Z",
                gemini_5h_rem=1.0,
                gemini_5h_reset="2026-12-23T23:55:00Z",
            ),
            usage.parse_utc("2026-12-23T18:55:00Z", "s2"),
            "primary",
        )
        s2["identity"] = identity_block("aaaaaaaa")
        diff_slide = usage.diff_snapshots(s1, s2)
        self.assertFalse(diff_slide["any_candidate_reset_jump"])
        tr_slide = {t["id"]: t for t in diff_slide["transitions"]}
        self.assertEqual(tr_slide["gemini-weekly"]["kind"], "untouched_sliding_window")
        self.assertEqual(tr_slide["gemini-5h"]["kind"], "untouched_sliding_window")
        self.assertGreater(tr_slide["gemini-weekly"]["reset_shift_seconds"], 1800)

        # First real prompt at 18:58:00Z locks anchor and consumes 5% -> normal_consumption, not premature jump.
        s3 = usage.normalize_usage_payload(
            sample_agy_payload(
                gemini_weekly_rem=0.95,
                gemini_weekly_reset="2026-12-30T18:58:00Z",
                gemini_5h_rem=0.90,
                gemini_5h_reset="2026-12-23T23:58:00Z",
            ),
            usage.parse_utc("2026-12-23T19:00:00Z", "s3"),
            "primary",
        )
        s3["identity"] = identity_block("aaaaaaaa")
        diff_lock = usage.diff_snapshots(s1, s3)
        self.assertFalse(diff_lock["any_candidate_reset_jump"])
        tr_lock = {t["id"]: t for t in diff_lock["transitions"]}
        self.assertEqual(tr_lock["gemini-weekly"]["kind"], "normal_consumption")
        self.assertEqual(tr_lock["gemini-5h"]["kind"], "normal_consumption")

        # Recall control: a non-sliding 100% bucket with an established historical anchor shifting forward
        # BEFORE expiry MUST still trigger premature_jump_candidate.
        s_old_anchor = usage.normalize_usage_payload(
            sample_agy_payload(
                gemini_weekly_rem=1.0,
                gemini_weekly_reset="2026-12-28T18:00:00Z",  # implied start Dec 21, 2 days before obs!
                gemini_5h_rem=0.80,
                gemini_5h_reset="2026-12-23T21:00:00Z",
            ),
            usage.parse_utc("2026-12-23T18:06:53Z", "s_old_anchor"),
            "primary",
        )
        s_old_anchor["identity"] = identity_block("aaaaaaaa")
        diff_real_jump = usage.diff_snapshots(s_old_anchor, s2)
        self.assertTrue(diff_real_jump["any_candidate_reset_jump"])
        tr_real = {t["id"]: t for t in diff_real_jump["transitions"]}
        self.assertEqual(tr_real["gemini-weekly"]["kind"], "premature_jump_candidate")
        self.assertTrue(tr_real["gemini-weekly"]["candidate_reset_jump"])

        # Attribution gate agrees on untouched sliding window.
        attr = gate.evaluate_bundle(
            {
                "transitions": [
                    {
                        "before": {
                            "account_id": "primary",
                            "pool": "gemini",
                            "window": "weekly",
                            "status": "ACTIVE",
                            "remaining_fraction": 1.0,
                            "checked_at_utc": "2026-12-23T18:06:53Z",
                            "reset_time_utc": "2026-12-30T18:07:00Z",
                        },
                        "after": {
                            "account_id": "primary",
                            "pool": "gemini",
                            "window": "weekly",
                            "status": "ACTIVE",
                            "remaining_fraction": 1.0,
                            "checked_at_utc": "2026-12-23T18:55:00Z",
                            "reset_time_utc": "2026-12-30T18:55:00Z",
                        },
                    }
                ]
            }
        )
        self.assertEqual(attr["transitions"][0]["shape"], "untouched_sliding_window")
        self.assertFalse(attr["transitions"][0]["premature_jump"])
        self.assertEqual(attr["claim_gates"]["claim_local_reset_observed"]["decision"], "block")


class FetchSignalsTests(unittest.TestCase):
    def test_nonfinite_timeouts_are_rejected_before_io(self) -> None:
        signals = load_script("fetch_signals")
        usage = load_script("query_antigravity_usage")
        for script, fetch in ((signals, "http_get_text"), (usage, "fetch_live_agy_usage")):
            with patch.object(script, fetch, side_effect=AssertionError("called provider")) as provider:
                for timeout in ("inf", "-inf", "nan", "0", "-1"):
                    with self.subTest(script=script.__name__, timeout=timeout), redirect_stderr(StringIO()) as stderr:
                        self.assertEqual(script.main([f"--timeout={timeout}"]), 2)
                        self.assertIn("finite positive", json.loads(stderr.getvalue())["error"])
                provider.assert_not_called()

    def test_offline_fixtures_and_lexical_hints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            rn_fix = t / "resetnow.json"
            rn_fix.write_text(
                json.dumps(
                    {
                        "schema": "v1",
                        "generated_at": "2026-12-06T11:44:57Z",
                        "entries": [
                            {
                                "id": "ev-codex",
                                "type": "event",
                                "product": "Codex",
                                "lang": "en",
                                "published": "2026-12-06",
                                "title": "Codex reset",
                                "source": "https://x.com/thsottiaux/status/2129999999999999999",
                            },
                            {
                                "id": "ev-agy-1",
                                "type": "event",
                                "product": "Antigravity",
                                "lang": "en",
                                "published": "2026-12-05",
                                "title": "5M WAU Gemini reset",
                                "summary": "Gemini quota reset for everyone",
                                "source": "https://x.com/_mohansolo/status/2129336314948681895",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            sec_fix = t / "secondary.html"
            sec_fix.write_text(
                """
                <html><body>
                <div>Nov 26, 2026 · 07:19 UTC</div>
                <a href="https://x.com/_mohansolo/status/2125851902009311306">post</a>
                <a href="https://x.com/_mohansolo/status/2122836883877347836">anniv</a>
                </body></html>
                """,
                encoding="utf-8",
            )
            fx_fix = t / "fx.json"
            fx_fix.write_text(
                json.dumps(
                    {
                        "code": 200,
                        "tweet": {
                            "id": "2129336314948681895",
                            "text": "Antigravity passed 5M WAU! Resetting Gemini quota for everyone!",
                            "created_at": "Sat Dec 05 22:05:13 +0000 2026",
                            "author": {"screen_name": "_mohansolo"},
                        },
                    }
                ),
                encoding="utf-8",
            )

            proc = run_script(
                "fetch_signals.py",
                [
                    "--fixture-resetnow", str(rn_fix),
                    "--fixture-secondary", str(sec_fix),
                    "--fixture-fxtwitter", str(fx_fix),
                    "--verify-top", "1",
                ],
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = json.loads(proc.stdout)
            self.assertTrue(out["ok"])
            self.assertEqual(out["sources"]["resetnow"]["total_antigravity_entries"], 1)
            self.assertTrue(out["sources"]["resetnow"]["discovery_only"])
            self.assertEqual(out["sources"]["antigravityreset"]["total_status_links"], 2)
            self.assertEqual(len(out["verified_posts"]), 1)
            vp = out["verified_posts"][0]
            self.assertEqual(vp["authority"], "first_party")
            self.assertEqual(vp["created_at_utc"], "2026-12-05T22:05:13Z")
            self.assertEqual(vp["created_at_bj"], "2026-12-06 06:05:13 CST")
            self.assertTrue(vp["hints"]["reset_completed_hint"])
            self.assertFalse(vp["hints"]["reset_teaser_hint"])
            self.assertEqual(vp["hints"]["model_scope_hint"], "gemini_only")
            self.assertEqual(vp["hints"]["user_scope_hint"], "all_users")

    def test_teaser_all_models_negation_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            # Teaser fixture
            fx_teaser = t / "teaser.json"
            fx_teaser.write_text(
                json.dumps(
                    {
                        "tweet": {
                            "id": "2123848516581892181",
                            "text": "Rolling out cache fix on Neon. Will issue a reset after it's done!",
                            "created_at": "Fri Nov 20 18:38:40 +0000 2026",
                            "author": {"screen_name": "_mohansolo"},
                        }
                    }
                ),
                encoding="utf-8",
            )
            p = run_script("fetch_signals.py", ["--skip-resetnow", "--fixture-fxtwitter", str(fx_teaser)])
            self.assertEqual(p.returncode, 0, p.stderr)
            hints = json.loads(p.stdout)["verified_posts"][0]["hints"]
            self.assertTrue(hints["reset_teaser_hint"])
            self.assertFalse(hints["reset_completed_hint"])

            # Negated reset fixture
            fx_neg = t / "neg.json"
            fx_neg.write_text(
                json.dumps(
                    {
                        "tweet": {
                            "id": "2123848516581892999",
                            "text": "There is no reset scheduled today; wait for your normal window.",
                            "created_at": "Fri Nov 20 19:00:00 +0000 2026",
                            "author": {"screen_name": "random_user"},
                        }
                    }
                ),
                encoding="utf-8",
            )
            p2 = run_script("fetch_signals.py", ["--skip-resetnow", "--fixture-fxtwitter", str(fx_neg)])
            self.assertEqual(p2.returncode, 0, p2.stderr)
            vp2 = json.loads(p2.stdout)["verified_posts"][0]
            self.assertEqual(vp2["authority"], "third_party")
            self.assertFalse(vp2["hints"]["reset_teaser_hint"])
            self.assertFalse(vp2["hints"]["reset_completed_hint"])

            # Invalid handle rejected with exit 2
            p3 = run_script("fetch_signals.py", ["--skip-resetnow", "--handle", "bad/handle"])
            self.assertEqual(p3.returncode, 2)

            # Invalid status id rejected with exit 2
            p4 = run_script("fetch_signals.py", ["--skip-resetnow", "--status-id", "not-a-number"])
            self.assertEqual(p4.returncode, 2)

    def test_twitter_cli_stub_and_missing_binary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            # Missing binary fails explicitly without crashing
            p_miss = run_script(
                "fetch_signals.py",
                ["--skip-resetnow", "--twitter-cli", "--twitter-bin", "/nonexistent/twitter-bin"],
            )
            self.assertEqual(p_miss.returncode, 1)
            out_miss = json.loads(p_miss.stdout)
            self.assertEqual(out_miss["sources"]["twitter_cli"]["status"], "failed_unknown")

            # Fake executable returning valid timeline
            stub = t / "fake_twitter.py"
            stub.write_text(
                "#!/usr/bin/env python3\n"
                "import json\n"
                "print(json.dumps({'ok': True, 'data': [{'id': '2122836883877347836', "
                "'createdAtISO': '2026-11-17T23:38:48Z', "
                "'text': 'Happy 1st anniversary! Resetting quota for everyone across all models!'}]}))\n",
                encoding="utf-8",
            )
            stub.chmod(0o755)
            p_ok = run_script(
                "fetch_signals.py",
                ["--skip-resetnow", "--twitter-cli", "--twitter-bin", str(stub)],
            )
            self.assertEqual(p_ok.returncode, 0, p_ok.stderr)
            out_ok = json.loads(p_ok.stdout)
            tl = out_ok["sources"]["twitter_cli"]
            self.assertEqual(tl["status"], "checked")
            self.assertEqual(tl["coverage_scope"], "main_posts_only_replies_uncovered")
            self.assertEqual(tl["posts"][0]["hints"]["model_scope_hint"], "all_models")


    def test_status_id_boundary_in_urls_and_html(self) -> None:
        signals = load_script("fetch_signals")
        root = "https://x.com/example_user/status/"
        sid = "1" * 25
        for suffix in ("", "/", "?", "#", " ", '"', "'", "<", ">"):
            with self.subTest(suffix=suffix):
                self.assertEqual(signals.parse_x_status_url(root + sid + suffix), ("example_user", sid))
        self.assertIsNone(signals.parse_x_status_url(root + sid + "2"))
        self.assertIsNone(signals.parse_x_status_url(root + sid + "x"))
        html = f'<a href="{root}{sid}2">invalid</a><a href="{root}{sid}">valid</a>'
        self.assertEqual(signals.parse_secondary_history_html(html, 5)["total_status_links"], 1)

    def test_negated_reset_and_model_scope_hints(self) -> None:
        signals = load_script("fetch_signals")
        for phrase in ("will not reset", "won't reset", "not resetting", "no reset", "didn't reset", "not going to reset"):
            with self.subTest(phrase=phrase):
                hints = signals.classify_post_hints(f"We {phrase} Gemini quota tomorrow.")
                self.assertTrue(hints["mentions_reset"])
                self.assertFalse(hints["reset_teaser_hint"])
                self.assertFalse(hints["reset_completed_hint"])
        for phrase in ("not across all models", "not all models"):
            with self.subTest(phrase=phrase):
                self.assertEqual(
                    signals.classify_post_hints(f"Resetting Gemini quota, {phrase}.")["model_scope_hint"],
                    "gemini_only",
                )
        hints = signals.classify_post_hints("We will reset quota across all models tomorrow.")
        self.assertTrue(hints["reset_teaser_hint"])
        self.assertEqual(hints["model_scope_hint"], "all_models")

    def test_fxtwitter_requires_post_identity_full_text_and_timestamp(self) -> None:
        signals = load_script("fetch_signals")
        sid = "1234567890123456789"
        tweet = {
            "id": sid, "text": "Resetting Gemini quota.", "created_at": "2026-12-05T22:05:13Z",
            "author": {"screen_name": "_MOHANSOLO"},
        }
        for field, invalids in (
            ("author", (None, [], {}, {"screen_name": None}, {"screen_name": 123}, {"screen_name": ""}, {"screen_name": "bad/handle"})),
            ("id", (None, "", "9876543210123456789")),
            ("text", (None, 1, " \n")),
            ("created_at", (None, " ", "unparseable", "2026-12-05T22:05:13")),
        ):
            for invalid in invalids:
                with self.subTest(field=field, invalid=invalid):
                    with self.assertRaisesRegex(signals.SignalFetchError, f"tweet.{field}|author.screen_name"):
                        signals.parse_fxtwitter_payload(json.dumps({"tweet": {**tweet, field: invalid}}), "_mohansolo", sid)
        good = signals.parse_fxtwitter_payload(json.dumps({"tweet": tweet}), "_mohansolo", sid)
        self.assertTrue(good["verified_full_text"])
        self.assertEqual(good["authority"], "first_party")
        self.assertEqual(good["status_id"], sid)
        self.assertEqual(good["created_at_utc"], "2026-12-05T22:05:13Z")

    def test_failed_live_posts_do_not_discard_later_success(self) -> None:
        signals = load_script("fetch_signals")
        ids = ["1234567890123456780", "1234567890123456781", "1234567890123456782", "1234567890123456783"]
        valid_body = json.dumps({"tweet": {
            "id": ids[-1], "text": "Resetting Gemini quota.", "created_at": "2026-12-05T22:05:13Z",
            "author": {"screen_name": "_mohansolo"},
        }})
        args = ["--skip-resetnow"]
        for sid in ids:
            args.extend(["--status-id", sid])
        with patch.object(signals, "http_get_text", side_effect=[
            (200, "{broken JSON"), ValueError("bad value"), TypeError("bad type"), (200, valid_body),
        ]) as fetch, redirect_stdout(StringIO()) as stdout:
            self.assertEqual(signals.main(args), 0)
        self.assertEqual(fetch.call_count, len(ids))
        posts = json.loads(stdout.getvalue())["verified_posts"]
        self.assertEqual([post["status_id"] for post in posts], ids)
        self.assertEqual([post["status"] for post in posts], ["failed_unknown"] * 3 + ["checked"])
        self.assertTrue(posts[-1]["verified_full_text"])

    def test_malformed_fixture_returns_post_failure_with_discovery_intact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fx = Path(tmp) / "broken.json"
            fx.write_text("{not JSON", encoding="utf-8")
            discovery = Path(tmp) / "discovery.json"
            discovery.write_text('{"entries":[]}', encoding="utf-8")
            sid = "1234567890123456789"
            proc = run_script("fetch_signals.py", [
                "--fixture-resetnow", str(discovery), "--fixture-fxtwitter", str(fx), "--status-id", sid,
            ])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertEqual(report["sources"]["resetnow"]["status"], "checked")
            self.assertEqual(len(report["verified_posts"]), 1)
            post = report["verified_posts"][0]
            self.assertEqual(post["status"], "failed_unknown")
            self.assertEqual(post["status_id"], sid)

    def test_twitter_cli_nonzero_exit_is_not_checked(self) -> None:
        signals = load_script("fetch_signals")
        for raw, reason in (
            ("[]", "twitter-cli exited 7"),
            ('{"ok":true,"data":[]}', "twitter-cli exited 7"),
            ("{broken", "twitter-cli exited 7"),
            ("", "twitter-cli exited 7"),
            ('{"ok":false,"error":{"code":"AUTH_NEEDED"}}', "twitter-cli error: AUTH_NEEDED"),
        ):
            with self.subTest(raw=raw), patch.object(
                signals.subprocess, "run", return_value=subprocess.CompletedProcess([], 7, stdout=raw),
            ):
                report = signals.fetch_twitter_cli_timeline("_mohansolo", 5, 1.0, sys.executable)
                self.assertEqual(report["status"], "failed_unknown")
                self.assertEqual(report["reason"], reason)
                self.assertEqual(report["posts"], [])
        with patch.object(signals.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout="[]")):
            self.assertEqual(
                signals.fetch_twitter_cli_timeline("_mohansolo", 5, 1.0, sys.executable)["status"], "checked",
            )


class ResetAttributionTests(unittest.TestCase):
    def run_gate(self, bundle: dict) -> tuple[int, dict]:
        proc = run_script("reset_attribution.py", [], stdin_text=json.dumps(bundle))
        payload = json.loads(proc.stdout if proc.returncode == 0 else proc.stderr)
        return proc.returncode, payload

    def test_gemini_only_official_blocks_3p_and_all_models_and_exact_ts(self) -> None:
        rc, out = self.run_gate(
            {
                "transitions": [
                    {
                        "before": {
                            "account_id": "primary",
                            "pool": "gemini",
                            "window": "weekly",
                            "status": "ACTIVE",
                            "remaining_fraction": 0.15,
                            "checked_at_utc": "2026-12-05T14:00:00Z",
                            "reset_time_utc": "2026-12-08T10:00:00Z",
                        },
                        "after": {
                            "account_id": "primary",
                            "pool": "gemini",
                            "window": "weekly",
                            "status": "ACTIVE",
                            "remaining_fraction": 0.87,
                            "checked_at_utc": "2026-12-06T12:40:00Z",
                            "reset_time_utc": "2026-12-12T21:51:28Z",
                        },
                    }
                ],
                "events": [
                    {
                        "kind": "official_announcement",
                        "model_scope": "gemini_only",
                        "user_scope": "all_users",
                        "verified_full_text": True,
                        "published_at_utc": "2026-12-05T22:05:13Z",
                        "source_url": "https://x.com/_mohansolo/status/2129336314948681895",
                    }
                ],
            }
        )
        self.assertEqual(rc, 0)
        self.assertEqual(out["verdict"], "official_global_gemini")
        g = out["claim_gates"]
        self.assertEqual(g["claim_global_reset"]["decision"], "allow")
        self.assertEqual(g["claim_gemini_reset"]["decision"], "allow")
        self.assertEqual(g["claim_local_reset_observed"]["decision"], "allow")
        self.assertEqual(g["claim_all_models_reset"]["decision"], "block")
        self.assertEqual(g["claim_3p_affected"]["decision"], "block")
        self.assertEqual(g["claim_exact_reset_timestamp"]["decision"], "block")

    def test_all_models_official_allows_3p(self) -> None:
        rc, out = self.run_gate(
            {
                "events": [
                    {
                        "kind": "official_announcement",
                        "model_scope": "all_models",
                        "user_scope": "all_users",
                        "verified_full_text": True,
                        "published_at_utc": "2026-11-17T23:38:48Z",
                        "source_url": COMPLETION_URL,
                    }
                ]
            }
        )
        self.assertEqual(rc, 0)
        self.assertEqual(out["verdict"], "official_global_all_models")
        self.assertEqual(out["claim_gates"]["claim_all_models_reset"]["decision"], "allow")
        self.assertEqual(out["claim_gates"]["claim_3p_affected"]["decision"], "allow")

    def test_single_local_jump_cannot_claim_global_without_two_independent_reports(self) -> None:
        base_transition = {
            "before": {
                "account_id": "primary",
                "pool": "gemini",
                "window": "weekly",
                "status": "ACTIVE",
                "remaining_fraction": 0.12,
                "checked_at_utc": "2026-12-05T14:00:00Z",
                "reset_time_utc": "2026-12-08T10:00:00Z",
            },
            "after": {
                "account_id": "primary",
                "pool": "gemini",
                "window": "weekly",
                "status": "UNOPENED",
                "remaining_fraction": 1.0,
                "checked_at_utc": "2026-12-06T00:00:00Z",
                "reset_time_utc": None,
            },
        }
        first_report = {
            "kind": "community_report", "independent_source": True,
            "source_url": "https://example.com/reports/one", "published_at_utc": "2026-12-05T14:30:00Z",
        }
        second_report = {**first_report, "source_url": "https://example.com/reports/two"}
        # One independent report plus a mirror and an unverified official summary remain insufficient.
        rc, out = self.run_gate(
            {
                "transitions": [base_transition],
                "events": [
                    first_report,
                    {**second_report, "independent_source": False},
                    {"kind": "official_announcement", "model_scope": "gemini_only", "user_scope": "all_users", "verified_full_text": False},
                ],
            }
        )
        self.assertEqual(rc, 0)
        self.assertEqual(out["verdict"], "local_premature_jump_unattributed")
        self.assertEqual(out["claim_gates"]["claim_global_reset"]["decision"], "block")
        self.assertEqual(out["claim_gates"]["claim_local_reset_observed"]["decision"], "allow")

        # 2 independent community reports unlock silent global reset
        rc2, out2 = self.run_gate(
            {
                "transitions": [base_transition],
                "events": [
                    first_report,
                    second_report,
                ],
            }
        )
        self.assertEqual(rc2, 0)
        self.assertEqual(out2["verdict"], "silent_reset_observed")
        self.assertEqual(out2["claim_gates"]["claim_global_reset"]["decision"], "allow")

    def test_teaser_and_natural_rollover_and_malformed_rejection(self) -> None:
        rc, out = self.run_gate(
            {
                "events": [
                    {"kind": "official_teaser", "verified_full_text": True, "published_at_utc": "2026-11-20T18:38:40Z", "source_url": TEASER_URL}
                ]
            }
        )
        self.assertEqual(rc, 0)
        self.assertEqual(out["verdict"], "teaser_pending")
        self.assertEqual(out["claim_gates"]["claim_teaser_pending"]["decision"], "allow")

        # Natural rollover
        rc_nat, out_nat = self.run_gate(
            {
                "transitions": [
                    {
                        "before": {
                            "account_id": "primary",
                            "pool": "gemini",
                            "window": "5h",
                            "status": "ACTIVE",
                            "remaining_fraction": 0.10,
                            "checked_at_utc": "2026-12-06T07:00:00Z",
                            "reset_time_utc": "2026-12-06T10:00:00Z",
                        },
                        "after": {
                            "account_id": "primary",
                            "pool": "gemini",
                            "window": "5h",
                            "status": "ACTIVE",
                            "remaining_fraction": 0.95,
                            "checked_at_utc": "2026-12-06T10:30:00Z",
                            "reset_time_utc": "2026-12-06T15:15:00Z",
                        },
                    }
                ]
            }
        )
        self.assertEqual(rc_nat, 0)
        self.assertEqual(out_nat["verdict"], "natural_cycle_rollover")
        self.assertEqual(out_nat["claim_gates"]["claim_local_reset_observed"]["decision"], "block")

        # Malformed: mismatched pools
        rc_bad, _ = self.run_gate(
            {
                "transitions": [
                    {
                        "before": {"pool": "gemini", "window": "weekly", "remaining_fraction": 0.5, "checked_at_utc": "2026-12-05T00:00:00Z", "reset_time_utc": "2026-12-10T00:00:00Z"},
                        "after": {"pool": "3p", "window": "weekly", "remaining_fraction": 1.0, "checked_at_utc": "2026-12-06T00:00:00Z", "reset_time_utc": "2026-12-12T00:00:00Z"},
                    }
                ]
            }
        )
        self.assertEqual(rc_bad, 2)


    @staticmethod
    def premature_pair() -> dict:
        before = {
            "pool": "gemini", "window": "weekly", "status": "ACTIVE", "account_id": "primary",
            "remaining_fraction": 0.15, "checked_at_utc": "2026-12-05T14:00:00Z",
            "reset_time_utc": "2026-12-08T10:00:00Z",
        }
        return {"before": before, "after": {
            **before, "remaining_fraction": 0.87, "checked_at_utc": "2026-12-06T00:00:00Z",
            "reset_time_utc": "2026-12-12T10:00:00Z",
        }}

    def test_newer_teaser_survives_earlier_equal_or_unverified_completion(self) -> None:
        teaser = {
            "kind": "official_teaser", "model_scope": "gemini_only", "verified_full_text": True,
            "published_at_utc": "2026-12-05T18:00:00Z",
            "source_url": TEASER_URL,
        }
        announcement = {
            **teaser, "kind": "official_announcement", "model_scope": "all_models", "user_scope": "all_users",
            "source_url": COMPLETION_URL,
        }
        for completion in (
            {**announcement, "published_at_utc": "2026-12-04T18:00:00Z"},
            announcement,
            {**announcement, "published_at_utc": "2026-12-06T18:00:00Z", "verified_full_text": False},
        ):
            with self.subTest(completion=completion):
                rc, report = self.run_gate({"events": [teaser, completion]})
                self.assertEqual(rc, 0)
                self.assertEqual(report["verdict"], "teaser_pending")
                self.assertEqual(report["claim_gates"]["claim_teaser_pending"]["decision"], "allow")
                self.assertEqual(report["evidence_counts"]["verified_teasers"], 1)
                self.assertEqual(report["evidence_counts"]["verified_official_resets"], int(completion["verified_full_text"]))

    def test_teaser_fulfillment_requires_model_coverage_for_each_teaser(self) -> None:
        teaser = {
            "kind": "official_teaser", "verified_full_text": True,
            "published_at_utc": "2026-12-05T18:00:00Z", "source_url": TEASER_URL,
        }
        completion = {
            "kind": "official_announcement", "verified_full_text": True,
            "user_scope": "all_users", "published_at_utc": "2026-12-05T19:00:00Z",
            "source_url": COMPLETION_URL,
        }
        for promised, completed, expected in (
            ("gemini_only", "gemini_only", "block"),
            ("gemini_only", "gemini_and_argon", "block"),
            ("all_models", "all_models", "block"),
            ("gemini_and_argon", "all_models", "block"),
            ("unspecified", "gemini_only", "block"),
            ("all_models", "gemini_and_argon", "allow"),
            ("gemini_and_argon", "gemini_only", "allow"),
            ("gemini_only", "unspecified", "allow"),
        ):
            with self.subTest(promised=promised, completed=completed):
                rc, report = self.run_gate({"events": [
                    {**teaser, "model_scope": promised}, {**completion, "model_scope": completed},
                ]})
                self.assertEqual(rc, 0)
                self.assertEqual(report["claim_gates"]["claim_teaser_pending"]["decision"], expected)
                if completed == "gemini_only" and promised == "gemini_and_argon":
                    self.assertEqual(report["verdict"], "official_global_gemini")
        rc, report = self.run_gate({"events": [
            {**teaser, "model_scope": "gemini_only"},
            {**teaser, "model_scope": "all_models", "published_at_utc": "2026-12-05T20:00:00Z"},
            {**completion, "model_scope": "gemini_only"},
        ]})
        self.assertEqual(rc, 0)
        self.assertEqual(report["evidence_counts"]["verified_teasers"], 2)
        self.assertEqual(report["verdict"], "teaser_pending")
        self.assertEqual(report["claim_gates"]["claim_teaser_pending"]["decision"], "allow")

    def test_verified_official_events_require_valid_publication_timestamps(self) -> None:
        for kind in ("official_teaser", "official_announcement"):
            for published in (None, "", "yesterday", "2026-12-05T18:00:00"):
                with self.subTest(kind=kind, published=published):
                    rc, report = self.run_gate({"events": [{
                        "kind": kind, "verified_full_text": True, "published_at_utc": published,
                        "source_url": TEASER_URL if kind == "official_teaser" else COMPLETION_URL,
                    }]})
                    self.assertEqual(rc, 2)
                    self.assertIn("published_at_utc", report["error"])

    def test_teaser_fulfillment_requires_matching_event_and_audience(self) -> None:
        gate = load_script("reset_attribution")
        teaser = {
            "kind": "official_teaser", "model_scope": "gemini_only", "user_scope": "all_users",
            "verified_full_text": True, "published_at_utc": "2026-12-05T18:00:00Z", "source_url": TEASER_URL,
        }
        completion = {
            **teaser, "kind": "official_announcement", "published_at_utc": "2026-12-08T18:00:00Z",
            "source_url": COMPLETION_URL,
        }
        for teaser_fields, completion_fields, decision in (
            ({}, {}, "block"),  # Untagged and exactly 72 hours apart.
            ({}, {"published_at_utc": "2026-12-08T18:00:01Z"}, "allow"),
            ({}, {"event_id": "separate-release"}, "allow"),
            ({}, {"fulfills_event_id": "separate-release"}, "allow"),
            ({"event_id": "release"}, {}, "allow"),
            ({"event_id": "release"}, {"event_id": "other"}, "allow"),
            ({"event_id": "release"}, {"fulfills_event_id": "other"}, "allow"),
            ({"event_id": " release "}, {"event_id": "release", "published_at_utc": "2026-12-20T18:00:00Z"}, "block"),
            ({"event_id": "release"}, {"event_id": "other", "fulfills_event_id": " release "}, "block"),
            ({"event_id": "release"}, {"event_id": "release", "user_scope": "paid_plans"}, "allow"),
            ({"user_scope": "paid_plans"}, {"user_scope": "unspecified"}, "allow"),
            ({"user_scope": "paid_plans"}, {"user_scope": "paid_plans"}, "block"),
            ({"user_scope": "paid_plans"}, {}, "block"),
            ({"user_scope": "unspecified"}, {"user_scope": "paid_plans"}, "block"),
        ):
            with self.subTest(teaser=teaser_fields, completion=completion_fields):
                report = gate.evaluate_bundle({"events": [{**teaser, **teaser_fields}, {**completion, **completion_fields}]})
                self.assertEqual(report["evidence_counts"]["verified_teasers"], 1)
                self.assertEqual(report["evidence_counts"]["verified_official_resets"], 1)
                self.assertEqual(report["claim_gates"]["claim_teaser_pending"]["decision"], decision)

    def test_official_verification_requires_a_first_party_https_post(self) -> None:
        gate = load_script("reset_attribution")
        event = {
            "verified_full_text": True, "model_scope": "all_models", "user_scope": "all_users",
            "published_at_utc": "2026-12-05T18:00:00Z",
        }
        for kind, claim, count in (
            ("official_announcement", "claim_global_reset", "verified_official_resets"),
            ("official_teaser", "claim_teaser_pending", "verified_teasers"),
        ):
            for source in (
                None, "", " ", "https://example.com/_mohansolo/status/1234567890",
                "https://x.com/other/status/1234567890", "http://x.com/_mohansolo/status/1234567890",
                "https://x.com.evil.example/_mohansolo/status/1234567890",
                "https://example.com@x.com/_mohansolo/status/1234567890",
                "https://:password@x.com/_mohansolo/status/1234567890",
                "https://x.com:8443/_mohansolo/status/1234567890",
                "https://x.com:65536/_mohansolo/status/1234567890",
                "https://x.com/_mohansolo/status/1234567890/photo/1",
                "https://x.com/_mohansolo/status/123456789",
                "https://x.com/_mohansolo/status/" + "1" * 26,
            ):
                with self.subTest(kind=kind, source=source):
                    report = gate.evaluate_bundle({"events": [{**event, "kind": kind, "source_url": source}]})
                    self.assertEqual(report["evidence_counts"][count], 0)
                    self.assertEqual(report["claim_gates"][claim]["decision"], "block")
            for host, handle in (
                ("X.COM", "_MOHANSOLO"), ("www.x.com:443", "antigravity"), ("twitter.com", "KevinHou22"),
                ("www.twitter.com", "_mohansolo"), ("mobile.twitter.com", "antigravity"),
            ):
                source = f"https://{host}/{handle}/status/1234567890?s=1"
                with self.subTest(kind=kind, source=source):
                    report = gate.evaluate_bundle({"events": [{**event, "kind": kind, "source_url": source}]})
                    self.assertEqual(report["evidence_counts"][count], 1)
                    self.assertEqual(report["claim_gates"][claim]["decision"], "allow")
            with self.assertRaisesRegex(gate.AttributionError, "source_url"):
                gate.evaluate_bundle({"events": [{**event, "kind": kind, "source_url": []}]})

    def test_event_labels_are_strict_and_fulfillment_is_announcement_only(self) -> None:
        gate = load_script("reset_attribution")
        for invalid in (" ", [], 7):
            for field in ("event_id", "fulfills_event_id"):
                with self.subTest(field=field, invalid=invalid):
                    with self.assertRaisesRegex(gate.AttributionError, field):
                        gate.evaluate_bundle({"events": [{"kind": "official_announcement", field: invalid}]})
            with self.assertRaisesRegex(gate.AttributionError, "event_id"):
                gate.evaluate_bundle({"transitions": [{**self.premature_pair(), "event_id": invalid}]})
        for kind in ("official_teaser", "community_report"):
            with self.subTest(kind=kind), self.assertRaisesRegex(gate.AttributionError, "fulfills_event_id"):
                gate.evaluate_bundle({"events": [{"kind": kind, "fulfills_event_id": "release"}]})

    def test_global_scope_must_be_supported_by_one_announcement(self) -> None:
        partial = {
            "kind": "official_announcement", "verified_full_text": True,
            "model_scope": "all_models", "published_at_utc": "2026-12-05T18:00:00Z",
            "source_url": COMPLETION_URL,
        }
        users = {**partial, "model_scope": "unspecified", "user_scope": "all_users"}
        rc, report = self.run_gate({"events": [partial, users]})
        self.assertEqual(rc, 0)
        self.assertEqual(report["verdict"], "official_reset_scope_partial")
        self.assertEqual(report["claim_gates"]["claim_global_reset"]["decision"], "block")
        self.assertEqual(report["claim_gates"]["claim_all_models_reset"]["decision"], "allow")
        rc, report = self.run_gate({"events": [partial, {**users, "model_scope": "gemini_only", "user_scope": "paid_plans"}]})
        self.assertEqual(rc, 0)
        self.assertEqual(report["verdict"], "official_global_gemini")
        self.assertEqual(report["claim_gates"]["claim_global_reset"]["decision"], "allow")

    def test_community_reports_require_opt_in_unique_source_and_time_correlation(self) -> None:
        good = {
            "kind": "community_report", "independent_source": True,
            "source_url": "https://example.com/post/one",
            "published_at_utc": "2026-12-05T13:00:00Z",  # before minus one hour, inclusive
        }
        second = {
            **good, "source_url": "https://example.com/post/two",
            "published_at_utc": "2026-12-07T00:00:00Z",  # after plus 24 hours, inclusive
        }
        for invalid in (
            {key: value for key, value in second.items() if key != "independent_source"},
            {**second, "independent_source": False}, {**second, "source_url": None},
            {**second, "source_url": "not a url"}, {**second, "published_at_utc": None},
            {**second, "source_url": " HTTPS://EXAMPLE.COM/post/one/?tracking=1#reply "},
            {**second, "published_at_utc": "2026-12-05T12:59:59Z"},
            {**second, "published_at_utc": "2026-12-07T00:00:01Z"},
        ):
            with self.subTest(report=invalid):
                rc, report = self.run_gate({"transitions": [self.premature_pair()], "events": [good, invalid]})
                self.assertEqual(rc, 0)
                self.assertEqual(report["evidence_counts"]["independent_community_reports"], 1)
                self.assertEqual(report["claim_gates"]["claim_global_reset"]["decision"], "block")
        for transitions, expected_count, decision in (
            ([self.premature_pair()], 2, "allow"),
            ([], 0, "block"),
        ):
            rc, report = self.run_gate({"transitions": transitions, "events": [good, second]})
            self.assertEqual(rc, 0)
            self.assertEqual(report["evidence_counts"]["independent_community_reports"], expected_count)
            self.assertEqual(report["claim_gates"]["claim_global_reset"]["decision"], decision)

    def test_attribution_requires_verified_same_account_and_strict_time_order(self) -> None:
        for side, label, shape in (
            ("before", None, "unverified_account_binding"),
            ("after", None, "unverified_account_binding"),
            ("after", "secondary", "account_mismatch"),
            ("after", " primary ", "premature_quota_jump"),
        ):
            with self.subTest(side=side, label=label):
                pair = self.premature_pair()
                pair[side]["account_id"] = label
                rc, report = self.run_gate({"transitions": [pair]})
                self.assertEqual(rc, 0)
                self.assertEqual(report["transitions"][0]["shape"], shape)
                self.assertEqual(report["transitions"][0]["premature_jump"], shape == "premature_quota_jump")
        for timestamp in ("2026-12-05T14:00:00Z", "2026-12-05T13:59:59Z"):
            pair = self.premature_pair()
            pair["after"]["checked_at_utc"] = timestamp
            rc, report = self.run_gate({"transitions": [pair]})
            self.assertEqual(rc, 2)
            self.assertIn("strictly after", report["error"])
        for invalid in ([], {}, False, "", " "):
            pair = self.premature_pair()
            pair["after"]["account_id"] = invalid
            rc, report = self.run_gate({"transitions": [pair]})
            self.assertEqual(rc, 2)
            self.assertIn("account_id", report["error"])

    def test_community_corroboration_cannot_combine_different_transitions(self) -> None:
        gate = load_script("reset_attribution")
        first = self.premature_pair()
        second = self.premature_pair()
        second["before"].update(checked_at_utc="2026-12-10T14:00:00Z", reset_time_utc="2026-12-14T10:00:00Z")
        second["after"].update(checked_at_utc="2026-12-11T00:00:00Z", reset_time_utc="2026-12-17T10:00:00Z")
        reports = [
            {"kind": "community_report", "independent_source": True,
             "source_url": f"https://example.com/report/{day}", "published_at_utc": f"2026-12-{day}T16:00:00Z"}
            for day in ("05", "10")
        ]
        result = gate.evaluate_bundle({"transitions": [first, second], "events": reports})
        self.assertTrue(all(t["premature_jump"] for t in result["transitions"]))
        self.assertEqual(result["evidence_counts"]["independent_community_reports"], 1)
        self.assertEqual(result["claim_gates"]["claim_global_reset"]["decision"], "block")
        additional = {**reports[1], "source_url": "https://example.org/report/ten"}
        result = gate.evaluate_bundle({"transitions": [first, second], "events": [*reports, additional]})
        self.assertEqual(result["evidence_counts"]["independent_community_reports"], 2)
        self.assertEqual(result["claim_gates"]["claim_global_reset"]["decision"], "allow")

    def test_community_corroboration_respects_pool_and_compatible_event(self) -> None:
        gate = load_script("reset_attribution")
        pair = self.premature_pair()
        pair["before"]["pool"] = pair["after"]["pool"] = "3p"
        first = {
            "kind": "community_report", "independent_source": True,
            "source_url": "https://example.com/report/one", "published_at_utc": "2026-12-05T16:00:00Z",
        }
        second = {**first, "source_url": "https://example.org/report/two"}
        for transition_id, first_fields, second_fields, count in (
            (None, {"model_scope": "gemini_only"}, {"model_scope": "gemini_and_argon"}, 0),
            (None, {"model_scope": "gemini_only"}, {"model_scope": "all_models"}, 1),
            (None, {"model_scope": "all_models"}, {"model_scope": "unspecified"}, 2),
            (None, {"event_id": "one"}, {"event_id": "two"}, 1),
            (None, {"event_id": "one"}, {"event_id": " one "}, 2),
            (None, {"event_id": "one"}, {}, 2),
            ("one", {"event_id": "two"}, {"event_id": "two"}, 0),
            ("one", {"event_id": "two"}, {}, 1),
            (" one ", {"event_id": "one"}, {}, 2),
        ):
            with self.subTest(transition_id=transition_id, first=first_fields, second=second_fields):
                result = gate.evaluate_bundle({
                    "transitions": [{**pair, "event_id": transition_id}],
                    "events": [{**first, **first_fields}, {**second, **second_fields}],
                })
                self.assertTrue(result["transitions"][0]["premature_jump"])
                self.assertEqual(result["evidence_counts"]["independent_community_reports"], count)
                self.assertEqual(result["claim_gates"]["claim_global_reset"]["decision"], "allow" if count == 2 else "block")

    def test_community_sources_deduplicate_status_aliases_and_require_https(self) -> None:
        gate = load_script("reset_attribution")
        first = {
            "kind": "community_report", "independent_source": True,
            "source_url": "https://x.com/first/status/1234567890", "published_at_utc": "2026-12-05T16:00:00Z",
        }
        for alias in (
            "https://www.x.com/different/status/1234567890/photo/1?track=1",
            "https://twitter.com/first/status/1234567890/",
            "https://www.twitter.com/first/status/1234567890#replies",
            "https://mobile.twitter.com/first/status/1234567890/video/1",
            "https://mobile.x.com/first/status/1234567890",
            "http://example.org/second", "https://example.org:bad/second", "https://%zz/second",
        ):
            with self.subTest(alias=alias):
                result = gate.evaluate_bundle({
                    "transitions": [self.premature_pair()], "events": [first, {**first, "source_url": alias}],
                })
                self.assertEqual(result["evidence_counts"]["independent_community_reports"], 1)
                self.assertEqual(result["claim_gates"]["claim_global_reset"]["decision"], "block")
        result = gate.evaluate_bundle({
            "transitions": [self.premature_pair()],
            "events": [first, {**first, "source_url": "https://twitter.com/first/status/1234567891"}],
        })
        self.assertEqual(result["evidence_counts"]["independent_community_reports"], 2)
        self.assertEqual(result["verdict"], "silent_reset_observed")

    def test_community_sources_collapse_default_https_ports_and_path_slashes(self) -> None:
        gate = load_script("reset_attribution")
        template = {
            "kind": "community_report", "independent_source": True, "published_at_utc": "2026-12-05T16:00:00Z",
        }
        urls = (
            "https://example.com/post",
            "https://example.com:443/post/",
            "https://EXAMPLE.COM:443//post///?tracking=1#reply",
        )
        result = gate.evaluate_bundle({
            "transitions": [self.premature_pair()],
            "events": [{**template, "source_url": url} for url in urls],
        })
        self.assertEqual(result["evidence_counts"]["independent_community_reports"], 1)
        self.assertEqual(result["claim_gates"]["claim_global_reset"]["decision"], "block")
        self.assertEqual(gate.community_source_key("https://example.com:8443/post/"), "https://example.com:8443/post")
        self.assertEqual(gate.community_source_key("https://EXAMPLE.COM:443/?q=1"), "https://example.com/")

    def test_community_sources_collapse_all_x_status_path_forms(self) -> None:
        gate = load_script("reset_attribution")
        template = {
            "kind": "community_report", "independent_source": True, "published_at_utc": "2026-12-05T16:00:00Z",
        }
        status_id = "1234567890"
        urls = (
            f"https://x.com/user/status/{status_id}",
            f"https://x.com/i/web/status/{status_id}",
            f"https://mobile.x.com/i/status/{status_id}",
            f"https://www.twitter.com:443/user/statuses/{status_id}/video/1",
            f"https://www.x.com:443/i/status/{status_id}/photo/1",
            f"https://mobile.twitter.com/user/statuses/{status_id}?s=1",
            f"https://twitter.com/i/web/status/{status_id}#reply",
        )
        result = gate.evaluate_bundle({
            "transitions": [self.premature_pair()],
            "events": [{**template, "source_url": url} for url in urls],
        })
        self.assertEqual(result["evidence_counts"]["independent_community_reports"], 1)
        self.assertEqual(result["claim_gates"]["claim_global_reset"]["decision"], "block")
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(gate.community_source_key(url), f"x-status:{status_id}")
        port_url = f"https://x.com:8443/user/status/{status_id}"
        self.assertEqual(gate.community_source_key(port_url), port_url)
        for invalid_id in ("1" * 9, "1" * 26):
            with self.subTest(invalid_id=invalid_id):
                url = f"https://x.com/i/web/status/{invalid_id}"
                self.assertEqual(gate.community_source_key(url), url)

    def test_open_buckets_reject_raw_epoch_sentinel_in_attribution_and_usage_ledger(self) -> None:
        usage = load_script("query_antigravity_usage")
        gate = load_script("reset_attribution")
        base = self.premature_pair()["before"]
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "usage-snapshots.jsonl"
            for status, fraction in (("ACTIVE", 0.15), ("SOFT_LOCKOUT", 0.005), ("LOCKED", 0.0)):
                for reset_time in ("1969-12-31T23:59:59Z", "1970-01-01T00:00:00Z", "1970-01-01T08:00:01+08:00"):
                    with self.subTest(status=status, reset_time=reset_time):
                        observation = {**base, "status": status, "remaining_fraction": fraction, "reset_time_utc": reset_time}
                        row = {
                            "observed_at_utc": observation["checked_at_utc"],
                            "buckets": [{**observation, "id": "gemini-weekly", "remaining_pct": fraction * 100}],
                        }
                        ledger.write_text(json.dumps(row) + "\n", encoding="utf-8")
                        with self.assertRaisesRegex(usage.UsageQueryError, "epoch sentinel"):
                            usage.load_snapshots(ledger)
                        with self.assertRaisesRegex(gate.AttributionError, "epoch sentinel"):
                            gate.validate_observation(observation, "observation")
            reset_time = "1970-01-01T00:00:02Z"
            observation = {**base, "reset_time_utc": reset_time}
            row = {
                "observed_at_utc": observation["checked_at_utc"],
                "buckets": [{**observation, "id": "gemini-weekly", "remaining_pct": 15.0}],
            }
            ledger.write_text(json.dumps(row) + "\n", encoding="utf-8")
            self.assertEqual(usage.load_snapshots(ledger), [row])
            self.assertEqual(gate.validate_observation(observation, "observation")["status"], "ACTIVE")

    def test_usage_and_attribution_agree_on_five_point_threshold(self) -> None:
        usage = load_script("query_antigravity_usage")
        gate = load_script("reset_attribution")
        for before, after, expected in ((0.15, 0.20, True), (0.30, 0.35, True), (0.30, 0.349999, False)):
            with self.subTest(before=before, after=after):
                pair = self.premature_pair()
                same_reset = pair["before"]["reset_time_utc"]
                pair["before"]["remaining_fraction"] = before
                pair["after"].update(remaining_fraction=after, reset_time_utc=same_reset)
                snapshots = [
                    usage.normalize_usage_payload(
                        sample_agy_payload(gemini_weekly_rem=observation["remaining_fraction"], gemini_weekly_reset=same_reset),
                        usage.parse_utc(observation["checked_at_utc"], "checked_at_utc"), "primary",
                    )
                    for observation in pair.values()
                ]
                for snapshot in snapshots:
                    snapshot["identity"] = identity_block("aaaaaaaa")
                diff = usage.diff_snapshots(*snapshots)
                report = gate.evaluate_bundle({"transitions": [pair]})
                self.assertEqual(diff["any_candidate_reset_jump"], expected)
                self.assertEqual(report["transitions"][0]["premature_jump"], expected)

    def test_bucket_state_invariants_are_identical_in_attribution_and_usage_ledger(self) -> None:
        usage = load_script("query_antigravity_usage")
        gate = load_script("reset_attribution")
        base = self.premature_pair()["before"]
        active_reset = base["reset_time_utc"]
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "usage-snapshots.jsonl"
            for status, fraction, reset_time, accepted in (
                ("UNOPENED", 1.0, None, True), ("UNOPENED", 0.999999, None, True),
                ("UNOPENED", 0.999998, None, False), ("UNOPENED", 1.0, active_reset, False),
                ("UNOPENED", 1.0, "", False),
                ("ACTIVE", 0.01, active_reset, True), ("ACTIVE", 0.009, active_reset, False),
                ("ACTIVE", 0.8, None, False),
                ("SOFT_LOCKOUT", 0.005, active_reset, True), ("SOFT_LOCKOUT", 0.0, active_reset, False),
                ("SOFT_LOCKOUT", 0.01, active_reset, False), ("SOFT_LOCKOUT", 0.005, None, False),
                ("LOCKED", 0.0, active_reset, True), ("LOCKED", 0.005, active_reset, False),
                ("LOCKED", 0.0, None, False),
            ):
                with self.subTest(status=status, fraction=fraction, reset_time=reset_time):
                    observation = {**base, "status": status, "remaining_fraction": fraction, "reset_time_utc": reset_time}
                    row = {
                        "observed_at_utc": observation["checked_at_utc"],
                        "buckets": [{**observation, "id": "gemini-weekly", "remaining_pct": fraction * 100}],
                    }
                    ledger.write_text(json.dumps(row) + "\n", encoding="utf-8")
                    if accepted:
                        self.assertEqual(usage.load_snapshots(ledger), [row])
                        self.assertEqual(gate.validate_observation(observation, "observation")["status"], status)
                    else:
                        with self.assertRaises(usage.UsageQueryError):
                            usage.load_snapshots(ledger)
                        with self.assertRaises(gate.AttributionError):
                            gate.validate_observation(observation, "observation")

    def test_attribution_rejects_malformed_object_and_enum_shapes(self) -> None:
        for field in ("kind", "model_scope", "user_scope"):
            for invalid in ([], {}, False, None):
                with self.subTest(field=field, invalid=invalid):
                    event = {"kind": "community_report", field: invalid}
                    rc, report = self.run_gate({"events": [event]})
                    self.assertEqual(rc, 2)
                    self.assertIn(field, report["error"])
        for bundle in ({"events": [[]]}, {"transitions": [None]}, {"transitions": [{"after": []}]}):
            rc, report = self.run_gate(bundle)
            self.assertEqual(rc, 2)
            self.assertIn("must be an object", report["error"])


class ForecastLogTests(unittest.TestCase):
    def test_readonly_and_full_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            state = t / "ledger-state"

            # Read-only commands must not create directory
            p_sum = run_script("forecast_log.py", ["--state-dir", str(state), "summary"])
            self.assertEqual(p_sum.returncode, 0, p_sum.stderr)
            self.assertFalse(state.exists())
            self.assertEqual(json.loads(p_sum.stdout)["forecast_count"], 0)

            p_ho = run_script("forecast_log.py", ["--state-dir", str(state), "handoff"])
            self.assertEqual(p_ho.returncode, 0)
            self.assertIsNone(json.loads(p_ho.stdout))
            self.assertFalse(state.exists())

            # Write finding #1 (monitor)
            f1 = t / "f1.json"
            f1.write_text(
                json.dumps(
                    {
                        "invocation": "monitor",
                        "query": "Check resets",
                        "endpoints": ["https://resetnow.ai/agent/index.json"],
                        "readings": {"latest_id": "2129336314948681895"},
                        "notes": ["replies uncovered"],
                    }
                ),
                encoding="utf-8",
            )
            p_f1 = run_script("forecast_log.py", ["--state-dir", str(state), "finding", "--input", str(f1)])
            self.assertEqual(p_f1.returncode, 0, p_f1.stderr)
            f1_id = json.loads(p_f1.stdout)["id"]
            self.assertEqual(stat.S_IMODE((state / "findings.jsonl").stat().st_mode), 0o600)

            p_ho1 = run_script("forecast_log.py", ["--state-dir", str(state), "handoff"])
            self.assertEqual(json.loads(p_ho1.stdout)["id"], f1_id)

            # Invalidate finding #1 with finding #2
            f2 = t / "f2.json"
            f2.write_text(
                json.dumps(
                    {
                        "invocation": "interactive",
                        "query": "Retract erroneous monitor note",
                        "endpoints": [],
                        "readings": {},
                        "invalidates": [f1_id[:8]],
                    }
                ),
                encoding="utf-8",
            )
            p_f2 = run_script("forecast_log.py", ["--state-dir", str(state), "finding", "--input", str(f2)])
            self.assertEqual(p_f2.returncode, 0, p_f2.stderr)
            p_ho2 = run_script("forecast_log.py", ["--state-dir", str(state), "handoff"])
            self.assertIsNone(json.loads(p_ho2.stdout))

            # Announce
            ann = t / "ann.json"
            ann.write_text(
                json.dumps(
                    {
                        "event_kind": "reset_completed",
                        "model_scope": "gemini_only",
                        "user_scope": "all_users",
                        "published_at_utc": "2026-12-05T22:05:13Z",
                        "source_url": "https://x.com/_mohansolo/status/2129336314948681895",
                        "summary": "5M WAU Gemini reset",
                        "evidence_refs": ["https://x.com/_mohansolo/status/2129336314948681895"],
                    }
                ),
                encoding="utf-8",
            )
            p_ann = run_script("forecast_log.py", ["--state-dir", str(state), "announce", "--input", str(ann)])
            self.assertEqual(p_ann.returncode, 0, p_ann.stderr)

            # Record future forecast
            now = datetime.now(timezone.utc)
            rec = t / "rec.json"
            rec.write_text(
                json.dumps(
                    {
                        "window_start_utc": (now - timedelta(hours=24)).isoformat(),
                        "window_end_utc": (now + timedelta(hours=96)).isoformat(),
                        "model_scope": "gemini_only",
                        "confidence": "medium",
                        "catalyst_expected": "Recent 2-5d cadence",
                        "revision_trigger": "Advance on teaser; downgrade after 7d silence",
                        "evidence_refs": ["https://x.com/_mohansolo/status/2129336314948681895"],
                    }
                ),
                encoding="utf-8",
            )
            p_rec = run_script("forecast_log.py", ["--state-dir", str(state), "record", "--input", str(rec)])
            self.assertEqual(p_rec.returncode, 0, p_rec.stderr)
            receipt = json.loads(p_rec.stdout)
            fid = receipt["id"]

            # Review forecast
            rev = t / "rev.json"
            rev.write_text(
                json.dumps(
                    {
                        "forecast_id": fid[:8],
                        "outcome": "hit",
                        "actual_event_at_utc": receipt["recorded_at"],
                        "catalyst_actual": "Model update reset",
                        "lesson": "Mid-week model launch matched 4d rhythm.",
                        "evidence_refs": ["https://x.com/_mohansolo/status/2130000000000000000"],
                    }
                ),
                encoding="utf-8",
            )
            p_rev = run_script("forecast_log.py", ["--state-dir", str(state), "review", "--input", str(rev)])
            self.assertEqual(p_rev.returncode, 0, p_rev.stderr)

            p_sum2 = run_script("forecast_log.py", ["--state-dir", str(state), "summary"])
            sum2 = json.loads(p_sum2.stdout)
            self.assertEqual(sum2["pending_count"], 0)
            self.assertEqual(sum2["resolved_counts"]["hit"], 1)
            self.assertEqual(len(sum2["recent_announcements"]), 1)

            # Show by prefix
            p_show = run_script("forecast_log.py", ["--state-dir", str(state), "show", "--id", fid[:8]])
            self.assertEqual(p_show.returncode, 0)
            self.assertEqual(json.loads(p_show.stdout)["id"], fid)

    def test_secret_rejection_past_window_and_corruption_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            state = t / "state"

            # Forbidden secret value
            sec1 = t / "sec1.json"
            sec1.write_text(
                json.dumps(
                    {
                        "invocation": "monitor",
                        "query": "Bearer abcdefghijklmnop123456",
                        "endpoints": [],
                        "readings": {},
                    }
                ),
                encoding="utf-8",
            )
            p1 = run_script("forecast_log.py", ["--state-dir", str(state), "finding", "--input", str(sec1)])
            self.assertEqual(p1.returncode, 2)
            self.assertIn("Secret-like", p1.stderr)

            # Forbidden key name
            sec2 = t / "sec2.json"
            sec2.write_text(
                json.dumps(
                    {
                        "invocation": "monitor",
                        "query": "test",
                        "endpoints": [],
                        "readings": {"cookie": "abc"},
                    }
                ),
                encoding="utf-8",
            )
            p2 = run_script("forecast_log.py", ["--state-dir", str(state), "finding", "--input", str(sec2)])
            self.assertEqual(p2.returncode, 2)
            self.assertIn("Forbidden credential key", p2.stderr)

            # Past forecast window rejected
            past = t / "past.json"
            past.write_text(
                json.dumps(
                    {
                        "window_start_utc": "2020-01-01T00:00:00Z",
                        "window_end_utc": "2020-01-02T00:00:00Z",
                        "confidence": "low",
                        "catalyst_expected": "x",
                        "revision_trigger": "y",
                    }
                ),
                encoding="utf-8",
            )
            p3 = run_script("forecast_log.py", ["--state-dir", str(state), "record", "--input", str(past)])
            self.assertEqual(p3.returncode, 2)

            # Corrupted JSONL fails closed
            state.mkdir()
            (state / "findings.jsonl").write_text("not-json\n", encoding="utf-8")
            p4 = run_script("forecast_log.py", ["--state-dir", str(state), "summary"])
            self.assertEqual(p4.returncode, 2)
            self.assertIn("Corrupted JSONL", p4.stderr)

    def test_forecast_review_enforces_current_clock_and_window_boundaries(self) -> None:
        journal = load_script("forecast_log")
        start = datetime(2026, 12, 8, 8, tzinfo=timezone.utc)
        end = start + timedelta(hours=2)
        epsilon = timedelta(seconds=1)
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            with patch.object(journal, "now_utc", return_value=start - timedelta(hours=1)):
                forecast = journal.cmd_record_forecast(state, {
                    "window_start_utc": start.isoformat(), "window_end_utc": end.isoformat(),
                    "confidence": "medium", "catalyst_expected": "Fixture rollout", "revision_trigger": "Launch delay",
                }, full=True)
            ledger = state / "forecasts.jsonl"
            for outcome, event, now, rejected in (
                ("hit", None, end, True),
                ("hit", start - epsilon, end, True),
                ("hit", start, start, False),
                ("hit", end, end, False),
                ("hit", end + epsilon, end + epsilon, True),
                ("hit", end, end - epsilon, True),  # Inside the window but still in the future.
                ("miss_early", None, end, True),
                ("miss_early", start, end, True),
                ("miss_early", start - epsilon, start, False),
                ("miss_late", start, end + epsilon, True),
                ("miss_late", end, end + epsilon, True),
                ("miss_late", end + epsilon, end + epsilon, False),
                ("miss_late", None, end - epsilon, True),
                ("miss_late", None, end, True),
                ("miss_late", None, end + epsilon, False),
                ("unknown", end, end - epsilon, True),
                ("confirmed_unscored", None, start, False),
            ):
                with self.subTest(outcome=outcome, event=event, now=now), patch.object(journal, "now_utc", return_value=now):
                    payload = {
                        "forecast_id": forecast["id"], "outcome": outcome, "lesson": "Synthetic review",
                    }
                    if event is not None:
                        payload["actual_event_at_utc"] = event.isoformat()
                    prior = ledger.read_bytes()
                    if rejected:
                        with self.assertRaises(journal.LedgerError):
                            journal.cmd_review_forecast(state, payload, full=True)
                        self.assertEqual(ledger.read_bytes(), prior)
                    else:
                        review = journal.cmd_review_forecast(state, payload, full=True)
                        self.assertEqual(journal.read_jsonl(ledger)[-1], review)
                        self.assertEqual(review["outcome"], outcome)
                        self.assertEqual(review["actual_event_at_utc"], payload.get("actual_event_at_utc"))

    def test_forecast_reviews_reject_scoring_events_that_predate_recording(self) -> None:
        journal = load_script("forecast_log")
        start = datetime(2026, 12, 8, 8, tzinfo=timezone.utc)
        end = start + timedelta(hours=2)
        recorded = start + timedelta(hours=1)
        tick = timedelta(seconds=1)
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            with patch.object(journal, "now_utc", return_value=recorded):
                forecast = journal.cmd_record_forecast(state, {
                    "window_start_utc": start.isoformat(), "window_end_utc": end.isoformat(),
                    "confidence": "medium", "catalyst_expected": "Fixture rollout", "revision_trigger": "Launch delay",
                }, full=True)
            path = state / "forecasts.jsonl"
            for outcome, event, stored_forecast in (
                ("hit", recorded - tick, forecast),
                ("miss_early", start - tick, forecast),
                # Synthetic imported row recorded after its window. Its prior event is still unscorable.
                ("miss_late", end + tick, {**forecast, "recorded_at": (end + tick * 2).isoformat()}),
            ):
                with self.subTest(outcome=outcome):
                    payload = {
                        "forecast_id": forecast["id"], "outcome": outcome, "lesson": "Fixture review",
                        "actual_event_at_utc": event.isoformat(),
                    }
                    original = (json.dumps(stored_forecast) + "\n").encode()
                    path.write_bytes(original)
                    with patch.object(journal, "now_utc", return_value=end + timedelta(hours=1)):
                        with self.assertRaisesRegex(journal.LedgerError, "precede the forecast's recorded_at"):
                            journal.cmd_review_forecast(state, payload, full=True)
                    self.assertEqual(path.read_bytes(), original)
            path.write_text(json.dumps(forecast) + "\n", encoding="utf-8")
            with patch.object(journal, "now_utc", return_value=end):
                for outcome, event in (("hit", recorded), ("confirmed_unscored", recorded - tick)):
                    review = journal.cmd_review_forecast(state, {
                        "forecast_id": forecast["id"], "outcome": outcome, "lesson": "Fixture review",
                        "actual_event_at_utc": event.isoformat(),
                    }, full=True)
                    self.assertEqual(review["outcome"], outcome)
                    self.assertEqual(review["actual_event_at_utc"], event.isoformat())

    def test_forecast_write_cli_requires_object_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "state"
            fixture = root / "input.json"
            for command in ("finding", "announce", "record", "review"):
                for raw in ("[]", "null", "17", '"text"'):
                    with self.subTest(command=command, raw=raw):
                        fixture.write_text(raw, encoding="utf-8")
                        proc = run_script("forecast_log.py", ["--state-dir", str(state), command, "--input", str(fixture)])
                        self.assertEqual(proc.returncode, 2, proc.stderr)
                        self.assertEqual(json.loads(proc.stderr)["error"], f"{command} input must be an object")
                        self.assertFalse(state.exists())

    def test_ledger_readers_fail_closed_on_malformed_stored_rows(self) -> None:
        base = {"id": "fixture-id", "recorded_at": "2026-12-05T12:00:00Z"}
        cases = (
            ("findings.jsonl", [], "must be an object"),
            ("findings.jsonl", {"id": "fixture-id"}, "record_type"),
            ("findings.jsonl", {**base, "record_type": "finding", "readings": {}}, "endpoints"),
            ("findings.jsonl", {
                **base, "record_type": "finding", "readings": {}, "invocation": "monitor",
                "query": "synthetic check", "endpoints": ["https://example.com"], "invalidates": [{}],
            }, "invalidates"),
            ("announcements.jsonl", {**base, "record_type": "official_announcement"}, "published_at_utc"),
            ("forecasts.jsonl", {**base, "record_type": "forecast"}, "window_start_utc"),
            ("forecasts.jsonl", {**base, "record_type": "review", "outcome": []}, "outcome"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            for name, row, field in cases:
                path = state / name
                path.write_text(json.dumps(row) + "\n", encoding="utf-8")
                commands = [["summary"], ["show", "--id", "fixture-id"]]
                if name == "findings.jsonl":
                    commands += [["findings"], ["handoff"]]
                for command in commands:
                    with self.subTest(name=name, field=field, command=command):
                        proc = run_script("forecast_log.py", ["--state-dir", str(state), *command])
                        self.assertEqual(proc.returncode, 2, proc.stderr)
                        self.assertIn(f"{name} line 1", json.loads(proc.stderr)["error"])
                        self.assertIn(field, json.loads(proc.stderr)["error"])
                path.unlink()

    def test_secret_patterns_reject_nested_keys_without_echoing_credentials(self) -> None:
        journal = load_script("forecast_log")
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state"
            fixture = Path(tmp) / "finding.json"
            for key in ("Bearer " + "A" * 20, "sk-" + "B" * 20, "AIza" + "C" * 20, "auth_token=" + "D" * 20):
                with self.subTest(prefix=key[:4]):
                    fixture.write_text(json.dumps({
                        "invocation": "monitor", "query": "synthetic check", "endpoints": [],
                        "readings": {"nested": [{key: "synthetic"}]},
                    }), encoding="utf-8")
                    with redirect_stderr(StringIO()) as stderr:
                        self.assertEqual(journal.main(["--state-dir", str(state), "finding", "--input", str(fixture)]), 2)
                    error = json.loads(stderr.getvalue())["error"]
                    self.assertIn("Secret-like token rejected", error)
                    self.assertNotIn(key, error)
                    self.assertFalse(state.exists())

    def test_fchmod_failure_closes_both_ledgers_without_appending(self) -> None:
        journal = load_script("forecast_log")
        usage = load_script("query_antigravity_usage")
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, {"VARUN_AGY_IDENTITY_JSON": json.dumps(IDENTITY_FIXTURE_SIGNALS)}
        ):
            root = Path(tmp)
            input_usage = root / "usage.json"
            input_usage.write_text(json.dumps(sample_agy_payload()), encoding="utf-8")
            input_finding = root / "finding.json"
            input_finding.write_text(json.dumps({
                "invocation": "monitor", "query": "synthetic check", "endpoints": [], "readings": {},
            }), encoding="utf-8")
            for module, filename, args, exit_code in (
                (journal, "findings.jsonl", ["finding", "--input", str(input_finding)], 2),
                (usage, "usage-snapshots.jsonl", ["--record", "--input-json", str(input_usage)], 1),
            ):
                for existing in (False, True):
                    with self.subTest(filename=filename, existing=existing):
                        state = root / f"{filename}-{existing}"
                        argv = ["--state-dir", str(state), *args]
                        ledger = state / filename
                        prior = b""
                        if existing:
                            with redirect_stdout(StringIO()):
                                self.assertEqual(module.main(argv), 0)
                            prior = ledger.read_bytes()
                            self.assertTrue(prior)
                            ledger.chmod(0o644)
                        with patch.object(module.os, "fchmod", side_effect=PermissionError("fixture denial")) as secure:
                            with redirect_stderr(StringIO()) as stderr:
                                self.assertEqual(module.main(argv), exit_code)
                            secure.assert_called_once()
                            fd, mode = secure.call_args.args
                            self.assertEqual(mode, 0o600)
                            with self.assertRaises(OSError):
                                os.fstat(fd)
                            self.assertIn("fixture denial", json.loads(stderr.getvalue())["error"])
                        self.assertEqual(ledger.read_bytes(), prior)
                        with redirect_stdout(StringIO()):
                            self.assertEqual(module.main(argv), 0)
                        self.assertEqual(stat.S_IMODE(ledger.stat().st_mode), 0o600)
                        self.assertEqual(len(ledger.read_bytes().splitlines()), 2 if existing else 1)

    def test_minimal_path_help_smoke_all_scripts(self) -> None:
        minimal_env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
        for name in (
            "query_antigravity_usage.py",
            "fetch_signals.py",
            "reset_attribution.py",
            "forecast_log.py",
        ):
            p = run_script(name, ["--help"], env=minimal_env)
            self.assertEqual(p.returncode, 0, f"{name} failed --help under minimal PATH: {p.stderr}")


class ReferenceTests(unittest.TestCase):
    def test_managed_lookup_documents_the_no_ledger_command(self) -> None:
        skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        for section in (
            skill.split("## 先判宿主", 1)[1].split("## 入口分流", 1)[0],
            skill.split("## 入口分流", 1)[1].split("## 输出合同", 1)[0],
        ):
            self.assertIn("python3 scripts/query_antigravity_usage.py --markdown --no-ledger", section)
        self.assertIn("历史对比只用宿主明确授权并提供的上一条观测", skill)
        self.assertIn("非托管交互或本地巡检", skill)
        self.assertIn("--account-id primary", skill)

    def test_history_cadence_and_pacific_example_match_timestamped_rows(self) -> None:
        history = (SKILL_DIR / "references/reset-history-and-patterns.md").read_text(encoding="utf-8")
        completed = sorted(datetime.fromisoformat(stamp.replace("Z", "+00:00")) for stamp in re.findall(
            r"^\| `(\d{4}-\d{2}-\d{2}T[\d:]+Z)` [^\n]* \| Completed \|", history, re.M,
        ))
        self.assertEqual(len(completed), 6)
        gaps = [(after - before).total_seconds() / 86400 for before, after in zip(completed, completed[1:])]
        self.assertEqual(len(gaps), 5)
        self.assertIn(f"{min(gaps):.2f} to {max(gaps):.2f} days", history)
        self.assertIn(f"median {median(gaps):.2f} days", history)
        self.assertAlmostEqual(gaps[3], 4.9586574074)
        pacific = completed[-1].astimezone(ZoneInfo("America/Los_Angeles"))
        self.assertIn(pacific.strftime("%A at `%H:%M:%S %Z`"), history)

    def test_finding_example_labels_synthetic_quota(self) -> None:
        reference = (SKILL_DIR / "references/forecast-feedback.md").read_text(encoding="utf-8")
        example = reference.split("### 2. Record a Finding or Monitor Handoff", 1)[1]
        schema, fenced = example.split("```json", 1)
        json_body = fenced.split("```", 1)[0]
        self.assertIn("synthetic local quota readings", schema)
        self.assertEqual(json.loads(json_body)["readings"]["gemini_weekly_remaining_pct"], 75.0)


if __name__ == "__main__":
    unittest.main()
