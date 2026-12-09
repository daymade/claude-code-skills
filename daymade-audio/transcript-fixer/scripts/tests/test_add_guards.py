"""Tests for the --add / --check-corpus command guards (review-driven)."""
import argparse
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cli.commands import cmd_add_correction, cmd_approve  # noqa: E402


def _args(**kw):
    base = dict(
        add_correction=("词", "正确词"), from_text="词", to_text="正确词",
        domain=None, force=False, check_corpus=False, corpus_dir=None,
        review_note=None, json_output=False,
    )
    base.update(kw)
    return argparse.Namespace(**base)


@pytest.fixture()
def isolated_config(tmp_path, monkeypatch):
    from utils.config import reset_config

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    monkeypatch.setenv("TRANSCRIPT_FIXER_CONFIG_DIR", str(config_dir))
    monkeypatch.delenv("TRANSCRIPT_FIXER_DB_PATH", raising=False)
    reset_config()
    try:
        yield config_dir
    finally:
        reset_config()


class TestCheckCorpusGuard:
    def test_missing_corpus_dir_fails_fast_no_write(self, isolated_config):
        # Review finding: a typo'd --corpus used to print the "0 occurrences /
        # zero-risk" verdict and then write the rule — false safety evidence at
        # the decision gate. Must exit 2 BEFORE any service write.
        with pytest.raises(SystemExit) as exc:
            cmd_add_correction(_args(
                check_corpus=True,
                corpus_dir="/nonexistent/tinkle-corpus",
                domain="proj-alpha",
            ))
        assert exc.value.code == 2

    def test_missing_corpus_flag_fails_fast(self, isolated_config):
        with pytest.raises(SystemExit) as exc:
            cmd_add_correction(_args(check_corpus=True, domain="proj-alpha"))
        assert exc.value.code == 2

    def test_existing_corpus_probes_then_writes(self, isolated_config, tmp_path, capsys):
        corpus = tmp_path / "corpus"
        corpus.mkdir()
        (corpus / "a.md").write_text("目标词出现一次。", encoding="utf-8")
        cmd_add_correction(_args(
            from_text="目标词", to_text="正确词",
            check_corpus=True, corpus_dir=str(corpus), domain="demo",
        ))
        out = capsys.readouterr().out
        assert "probe:" in out
        assert "Added: '目标词' -> '正确词' (domain: demo)" in out


class TestDomainWriteGuards:
    def test_add_multi_domain_fails_fast(self, isolated_config):
        with pytest.raises(SystemExit) as exc:
            cmd_add_correction(_args(domain="a,b"))
        assert exc.value.code == 2

    def test_add_writes_normalized_domain(self, isolated_config, capsys):
        # Trailing comma used to pass the count check and then die in the
        # pattern validator with a misleading attribution; the write must use
        # the normalized single domain. (from_text is 3 chars and word-free so
        # the newer real-word/name guards — not under test here — stay silent.)
        cmd_add_correction(_args(from_text="样例词", to_text="正确词", domain="demo ,"))
        out = capsys.readouterr().out
        assert "(domain: demo)" in out

    def test_approve_multi_domain_fails_fast(self, isolated_config):
        with pytest.raises(SystemExit) as exc:
            cmd_approve(_args(domain="a,b"))
        assert exc.value.code == 2

    def test_add_without_domain_falls_back_to_general(self, isolated_config, capsys):
        # Pre-existing crash (explicit None defeated the service default);
        # no --domain now lands in "general". (3-char word-free from_text keeps
        # the newer real-word/name guards — not under test here — silent.)
        cmd_add_correction(_args(from_text="样例词", to_text="正确词", domain=None))
        out = capsys.readouterr().out
        assert "(domain: general)" in out


class TestAllAliasWriteGuards:
    """The whole-library alias "all" folds to None on reads, but a write must
    land in exactly one real domain — fail loud instead of silently
    redirecting to general or minting a phantom "all" domain (2026-08-17
    independent review F1/F3)."""

    def test_add_domain_all_fails_loud(self, isolated_config, capsys):
        with pytest.raises(SystemExit) as exc:
            cmd_add_correction(_args(domain="all"))
        assert exc.value.code == 2
        assert "whole-library alias" in capsys.readouterr().err

    def test_add_domain_all_any_case_fails_loud(self, isolated_config):
        with pytest.raises(SystemExit) as exc:
            cmd_add_correction(_args(domain="ALL"))
        assert exc.value.code == 2

    def test_add_domain_all_inside_list_fails_loud(self, isolated_config):
        with pytest.raises(SystemExit) as exc:
            cmd_add_correction(_args(domain="all,huawei"))
        assert exc.value.code == 2

    def test_report_false_positive_domain_all_fails_loud(self, isolated_config, capsys):
        from cli.commands import cmd_report_false_positive
        with pytest.raises(SystemExit) as exc:
            cmd_report_false_positive(_args(domain="all"))
        assert exc.value.code == 2
        assert "whole-library alias" in capsys.readouterr().err

    def test_approve_domain_all_clears_override(self, isolated_config, monkeypatch):
        """--approve -d all must not write a literal 'all' domain: the alias
        override is cleared so the suggestion's own domain wins."""
        import cli.commands as commands
        captured = {}

        class _FakeEngine:
            def list_pending(self):
                return [{"from_text": "词", "to_text": "正确词",
                         "domain": "huawei", "confidence": 0.9, "frequency": 3}]

            def approve_suggestion(self, *a, **kw):
                return True

        class _FakeService:
            def __init__(self):
                self.repository = None

            def add_correction(self, from_text, to_text, domain, **kw):
                captured["domain"] = domain

        monkeypatch.setattr(commands, "_get_service", lambda: _FakeService())
        monkeypatch.setattr(commands, "_get_learning_engine", lambda service: _FakeEngine())
        cmd_approve(_args(domain="all"))
        assert captured["domain"] == "huawei"


class TestAddNotePersistence:
    """--add --note persists normalized text to corrections.notes across insert,
    update, and disabled-row reactivation."""

    @staticmethod
    def _read_row(config_dir: Path, from_text: str, domain: str):
        import sqlite3

        with sqlite3.connect(config_dir / "corrections.db") as conn:
            return conn.execute(
                "SELECT to_text, is_active, notes FROM corrections "
                "WHERE from_text = ? AND domain = ?",
                (from_text, domain),
            ).fetchone()

    def test_add_persists_stripped_note(self, isolated_config, capsys):
        cmd_add_correction(_args(
            from_text="样例错词", to_text="正确词", domain="demo",
            review_note="  人工核对结论：正字为正确词  ",
        ))
        assert "Added: '样例错词' -> '正确词' (domain: demo)" in capsys.readouterr().out
        assert self._read_row(isolated_config, "样例错词", "demo") == (
            "正确词", 1, "人工核对结论：正字为正确词",
        )

    def test_add_whitespace_only_note_stores_null(self, isolated_config, capsys):
        cmd_add_correction(_args(
            from_text="样例错词", to_text="正确词", domain="demo",
            review_note="   \t  ",
        ))
        assert "Added: '样例错词' -> '正确词' (domain: demo)" in capsys.readouterr().out
        assert self._read_row(isolated_config, "样例错词", "demo") == ("正确词", 1, None)

    def test_add_null_byte_note_fails_without_write(self, isolated_config, capsys):
        with pytest.raises(SystemExit) as exc:
            cmd_add_correction(_args(
                from_text="样例错词", to_text="正确词", domain="demo",
                review_note="\x00bad",
            ))
        assert exc.value.code == 1
        assert "null bytes" in capsys.readouterr().err
        assert self._read_row(isolated_config, "样例错词", "demo") is None

    def test_add_active_update_overwrites_and_omitted_note_clears(self, isolated_config):
        cmd_add_correction(_args(
            from_text="样例错词", to_text="初版目标", domain="demo",
            review_note="初次理由",
        ))
        assert self._read_row(isolated_config, "样例错词", "demo") == ("初版目标", 1, "初次理由")

        cmd_add_correction(_args(
            from_text="样例错词", to_text="修订目标", domain="demo",
            review_note="更新理由",
        ))
        assert self._read_row(isolated_config, "样例错词", "demo") == ("修订目标", 1, "更新理由")

        cmd_add_correction(_args(
            from_text="样例错词", to_text="终版目标", domain="demo",
            review_note=None,
        ))
        assert self._read_row(isolated_config, "样例错词", "demo") == ("终版目标", 1, None)

    def test_disabled_reactivation_persists_new_note_and_omitted_clears_fp_note(
        self, isolated_config,
    ):
        from cli.commands import _get_service

        cmd_add_correction(_args(from_text="样例错词", to_text="旧目标", domain="demo"))
        service = _get_service()
        assert service.report_false_positive("样例错词", "旧目标", "demo", reported_by="tester")

        cmd_add_correction(_args(
            from_text="样例错词", to_text="新目标", domain="demo",
            force=True, review_note="新裁定：确认启用",
        ))
        assert self._read_row(isolated_config, "样例错词", "demo") == (
            "新目标", 1, "新裁定：确认启用",
        )

        assert service.report_false_positive("样例错词", "新目标", "demo", reported_by="tester")
        cmd_add_correction(_args(
            from_text="样例错词", to_text="最终目标", domain="demo",
            force=True, review_note=None,
        ))
        assert self._read_row(isolated_config, "样例错词", "demo") == ("最终目标", 1, None)


class TestReactivationAndOverrideHints:
    """CLI --add error hints keep callers from dropping --check-corpus on retry
    when FROM is real-word/short shaped, without misleading non-Guard-3 paths."""

    def test_disabled_short_rule_hint_reminds_to_keep_check_corpus(
        self, isolated_config, tmp_path, capsys,
    ):
        from cli.commands import _get_service

        corpus = tmp_path / "corpus"
        corpus.mkdir()
        (corpus / "sample.md").write_text("占位语料内容。", encoding="utf-8")

        service = _get_service()
        service.add_correction("甲乙", "旧形", "demo", force=True)
        assert service.report_false_positive("甲乙", "旧形", "demo", reported_by="tester")

        with pytest.raises(SystemExit) as exc:
            cmd_add_correction(_args(
                from_text="甲乙", to_text="甲丙", domain="demo",
                check_corpus=True, corpus_dir=str(corpus),
                force=False, review_note="用户裁决：正字为甲丙",
            ))
        assert exc.value.code == 1
        err = capsys.readouterr().err
        assert (
            "To reactivate it with target '甲丙', "
            "re-run with --force and keep --check-corpus --corpus <dir>."
        ) in err

        cmd_add_correction(_args(
            from_text="甲乙", to_text="甲丙", domain="demo",
            check_corpus=True, corpus_dir=str(corpus),
            force=True, review_note="用户裁决：正字为甲丙",
        ))
        assert "Added: '甲乙' -> '甲丙' (domain: demo)" in capsys.readouterr().out
        row = TestAddNotePersistence._read_row(isolated_config, "甲乙", "demo")
        assert row == ("甲丙", 1, "用户裁决：正字为甲丙")

    def test_disabled_non_real_word_rule_hint_omits_check_corpus(
        self, isolated_config, capsys,
    ):
        from cli.commands import _get_service

        service = _get_service()
        service.add_correction("样例错词", "旧目标", "demo")
        assert service.report_false_positive("样例错词", "旧目标", "demo", reported_by="tester")

        with pytest.raises(SystemExit) as exc:
            cmd_add_correction(_args(
                from_text="样例错词", to_text="新目标", domain="demo", force=False,
            ))
        assert exc.value.code == 1
        err = capsys.readouterr().err
        assert "To reactivate it with target '新目标', re-run with --force." in err
        assert "--check-corpus" not in err

    def test_safety_blocked_common_word_cli_hint_reminds_to_keep_check_corpus(
        self, isolated_config, tmp_path, capsys,
    ):
        corpus = tmp_path / "corpus"
        corpus.mkdir()
        (corpus / "sample.md").write_text("占位语料内容。", encoding="utf-8")

        with pytest.raises(SystemExit) as exc:
            cmd_add_correction(_args(
                from_text="仿佛", to_text="反复", domain="demo",
                check_corpus=True, corpus_dir=str(corpus),
                force=False, review_note="用户裁决：测试用",
            ))
        assert exc.value.code == 1
        err = capsys.readouterr().err
        assert (
            "Use --force and keep --check-corpus --corpus <dir> "
            "to override (at your own risk)."
        ) in err

    def test_direct_service_call_omits_check_corpus_hint(self, isolated_config):
        from cli.commands import _get_service
        from core.correction_repository import ValidationError

        service = _get_service()
        with pytest.raises(ValidationError) as exc_safety:
            service.add_correction("仿佛", "反复", "demo", force=False)
        assert "Use --force to override (at your own risk)." in str(exc_safety.value)
        assert "--check-corpus" not in str(exc_safety.value)

        service.add_correction("甲乙", "旧形", "demo", force=True)
        assert service.report_false_positive("甲乙", "旧形", "demo", reported_by="tester")
        with pytest.raises(ValidationError) as exc_disabled:
            service.add_correction("甲乙", "甲丙", "demo", force=False)
        assert "To reactivate it with target '甲丙', re-run with --force." in str(
            exc_disabled.value
        )
        assert "--check-corpus" not in str(exc_disabled.value)
