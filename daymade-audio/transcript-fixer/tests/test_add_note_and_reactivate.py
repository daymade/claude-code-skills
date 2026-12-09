"""Standard-library CI regression tests for --add --note persistence and
Guard 3 reactivation/override hints."""
import argparse
import io
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from cli import create_argument_parser  # noqa: E402
from cli.commands import _get_service, cmd_add_correction  # noqa: E402
from core.correction_repository import ValidationError  # noqa: E402
from utils.config import reset_config  # noqa: E402


def _make_args(**overrides) -> argparse.Namespace:
    base = dict(
        add_correction=("样例错词", "正确词"),
        from_text="样例错词",
        to_text="正确词",
        domain="demo",
        force=False,
        check_corpus=False,
        corpus_dir=None,
        review_note=None,
        json_output=False,
    )
    base.update(overrides)
    return argparse.Namespace(**base)


class AddNoteAndReactivateHintTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config_dir = self.root / "config"
        self.config_dir.mkdir()
        self.corpus_dir = self.root / "corpus"
        self.corpus_dir.mkdir()
        (self.corpus_dir / "sample.md").write_text("占位语料内容。", encoding="utf-8")

        env = os.environ.copy()
        env["TRANSCRIPT_FIXER_CONFIG_DIR"] = str(self.config_dir)
        env.pop("TRANSCRIPT_FIXER_DB_PATH", None)
        env_patch = patch.dict(os.environ, env, clear=True)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        # Name-convergence guard requires optional rapidfuzz; full end-to-end
        # coverage with real rapidfuzz lives in scripts/tests/test_add_guards.py.
        guard_patch = patch("cli.commands._name_convergence_refusal")
        guard_patch.start()
        self.addCleanup(guard_patch.stop)
        reset_config()
        self.addCleanup(reset_config)

    def _read_row(self, from_text: str, domain: str = "demo"):
        with sqlite3.connect(self.config_dir / "corrections.db") as conn:
            return conn.execute(
                "SELECT to_text, is_active, notes FROM corrections "
                "WHERE from_text = ? AND domain = ?",
                (from_text, domain),
            ).fetchone()

    def test_parser_wires_note_for_add(self):
        parser = create_argument_parser()
        args = parser.parse_args([
            "--add", "样例错词", "样例正词", "--domain", "demo", "--note", "核对说明",
        ])
        self.assertEqual(args.add_correction, ["样例错词", "样例正词"])
        self.assertEqual(args.review_note, "核对说明")

    def test_add_persists_stripped_note_and_clears_whitespace_only(self):
        with redirect_stdout(io.StringIO()):
            cmd_add_correction(_make_args(review_note="  核对理由  "))
        self.assertEqual(self._read_row("样例错词"), ("正确词", 1, "核对理由"))

        with redirect_stdout(io.StringIO()):
            cmd_add_correction(_make_args(to_text="修订目标", review_note="   "))
        self.assertEqual(self._read_row("样例错词"), ("修订目标", 1, None))

    def test_add_null_byte_note_rejected_without_write(self):
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            cmd_add_correction(_make_args(review_note="\x00bad"))
        self.assertEqual(ctx.exception.code, 1)
        self.assertIn("null bytes", err.getvalue())
        self.assertIsNone(self._read_row("样例错词"))

    def test_disabled_short_rule_hint_and_reactivation_note_flow(self):
        service = _get_service()
        service.add_correction("甲乙", "旧形", "demo", force=True)
        self.assertTrue(service.report_false_positive("甲乙", "旧形", "demo", reported_by="tester"))

        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            cmd_add_correction(_make_args(
                from_text="甲乙",
                to_text="甲丙",
                check_corpus=True,
                corpus_dir=str(self.corpus_dir),
                force=False,
                review_note="用户裁决：正字为甲丙",
            ))
        self.assertEqual(ctx.exception.code, 1)
        self.assertIn(
            "To reactivate it with target '甲丙', "
            "re-run with --force and keep --check-corpus --corpus <dir>.",
            err.getvalue(),
        )

        with redirect_stdout(io.StringIO()):
            cmd_add_correction(_make_args(
                from_text="甲乙",
                to_text="甲丙",
                check_corpus=True,
                corpus_dir=str(self.corpus_dir),
                force=True,
                review_note="用户裁决：正字为甲丙",
            ))
        self.assertEqual(self._read_row("甲乙"), ("甲丙", 1, "用户裁决：正字为甲丙"))

    def test_disabled_non_real_word_and_direct_service_omit_check_corpus(self):
        service = _get_service()
        service.add_correction("样例错词", "旧目标", "demo")
        self.assertTrue(service.report_false_positive("样例错词", "旧目标", "demo", reported_by="tester"))

        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            cmd_add_correction(_make_args(from_text="样例错词", to_text="新目标", force=False))
        self.assertEqual(ctx.exception.code, 1)
        self.assertIn("To reactivate it with target '新目标', re-run with --force.", err.getvalue())
        self.assertNotIn("--check-corpus", err.getvalue())

        with self.assertRaises(ValidationError) as safety_ctx:
            service.add_correction("仿佛", "反复", "demo", force=False)
        self.assertIn("Use --force to override (at your own risk).", str(safety_ctx.exception))
        self.assertNotIn("--check-corpus", str(safety_ctx.exception))

    def test_safety_blocked_common_word_cli_hint_keeps_check_corpus(self):
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            cmd_add_correction(_make_args(
                from_text="仿佛",
                to_text="反复",
                check_corpus=True,
                corpus_dir=str(self.corpus_dir),
                force=False,
                review_note="用户裁决：测试用",
            ))
        self.assertEqual(ctx.exception.code, 1)
        self.assertIn(
            "Use --force and keep --check-corpus --corpus <dir> "
            "to override (at your own risk).",
            err.getvalue(),
        )


if __name__ == "__main__":
    unittest.main()
