"""Deterministic stdlib-only unit and CLI tests for varun-reset-antigravity."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = SKILL_DIR / "scripts"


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


def sample_agy_payload(
    *,
    gemini_weekly_rem: float = 0.865977,
    gemini_weekly_reset: str = "2026-12-12T21:51:28Z",
    gemini_5h_rem: float = 0.706518,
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
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            # Read-only --diff must NOT create state dir
            self.assertFalse(state.exists())

            out = json.loads(proc.stdout)
            self.assertTrue(out["ok"])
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
                ["--input-json", str(snap1), "--observed-at", "2026-12-05T15:00:00Z", "--state-dir", str(state), "--record"],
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
                ["--input-json", str(snap2), "--observed-at", "2026-12-06T02:00:00Z", "--state-dir", str(state), "--diff", "--record"],
            )
            self.assertEqual(p2.returncode, 0, p2.stderr)
            out2 = json.loads(p2.stdout)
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
                ["--input-json", str(snap3), "--observed-at", "2026-12-06T06:00:00Z", "--state-dir", str(state), "--diff", "--markdown"],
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
            p2 = run_script("query_antigravity_usage.py", ["--input-json", str(good), "--state-dir", str(state), "--diff"])
            self.assertEqual(p2.returncode, 1)
            self.assertIn("Corrupted JSONL", p2.stderr)

            p3 = run_script("query_antigravity_usage.py", ["--agy-bin", "/nonexistent/agy-bin-xyz"])
            self.assertEqual(p3.returncode, 1)


class FetchSignalsTests(unittest.TestCase):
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
                            "pool": "gemini",
                            "window": "weekly",
                            "status": "ACTIVE",
                            "remaining_fraction": 0.15,
                            "checked_at_utc": "2026-12-05T14:00:00Z",
                            "reset_time_utc": "2026-12-08T10:00:00Z",
                        },
                        "after": {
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
                "pool": "gemini",
                "window": "weekly",
                "status": "ACTIVE",
                "remaining_fraction": 0.12,
                "checked_at_utc": "2026-12-05T14:00:00Z",
                "reset_time_utc": "2026-12-08T10:00:00Z",
            },
            "after": {
                "pool": "gemini",
                "window": "weekly",
                "status": "UNOPENED",
                "remaining_fraction": 1.0,
                "checked_at_utc": "2026-12-06T00:00:00Z",
                "reset_time_utc": None,
            },
        }
        # 1 independent + 1 non-independent mirror + 1 unverified official summary -> still blocked!
        rc, out = self.run_gate(
            {
                "transitions": [base_transition],
                "events": [
                    {"kind": "community_report", "independent_source": True},
                    {"kind": "community_report", "independent_source": False},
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
                    {"kind": "community_report", "independent_source": True},
                    {"kind": "community_report", "independent_source": True},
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
                    {"kind": "official_teaser", "verified_full_text": True, "published_at_utc": "2026-11-20T18:38:40Z"}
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
                            "pool": "gemini",
                            "window": "5h",
                            "status": "ACTIVE",
                            "remaining_fraction": 0.10,
                            "checked_at_utc": "2026-12-06T07:00:00Z",
                            "reset_time_utc": "2026-12-06T10:00:00Z",
                        },
                        "after": {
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
                        "window_start_utc": (now + timedelta(hours=24)).isoformat(),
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
            fid = json.loads(p_rec.stdout)["id"]

            # Review forecast
            rev = t / "rev.json"
            rev.write_text(
                json.dumps(
                    {
                        "forecast_id": fid[:8],
                        "outcome": "hit",
                        "actual_event_at_utc": (now + timedelta(hours=48)).isoformat(),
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


if __name__ == "__main__":
    unittest.main()
