#!/usr/bin/env python3
"""Unit tests for scripts/ci/check_python39_stdlib_compat.py."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_python39_stdlib_compat as checker  # noqa: E402


class Python39StdlibCompatTests(unittest.TestCase):
    def test_future_annotations_allows_pep604_type_hints(self) -> None:
        src = (
            '"""Docstring."""\n'
            "from __future__ import annotations\n\n"
            "def f(x: int | None) -> str | None:\n"
            "    y: dict[str, int] | None = None\n"
            "    return str(x) if isinstance(x, (int, float)) else None\n"
        )
        self.assertEqual(checker.find_py39_issues(src), [])

    def test_unguarded_pep604_annotations_are_flagged(self) -> None:
        src = (
            "def f(x: int | None) -> str | None:\n"
            "    y: list[str] | None = None\n"
            "    return None\n"
        )
        issues = checker.find_py39_issues(src)
        self.assertEqual(len(issues), 3)
        self.assertTrue(any("return annotation" in i for i in issues))
        self.assertTrue(any("arg annotation" in i for i in issues))
        self.assertTrue(any("variable annotation" in i for i in issues))

    def test_runtime_isinstance_union_is_flagged_even_with_future_annotations(self) -> None:
        src = (
            "from __future__ import annotations\n\n"
            "def check(v: object) -> bool:\n"
            "    return isinstance(v, int | str)\n"
        )
        issues = checker.find_py39_issues(src)
        self.assertEqual(len(issues), 1)
        self.assertIn("runtime isinstance", issues[0])

    def test_match_case_is_flagged(self) -> None:
        src = (
            "from __future__ import annotations\n\n"
            "def route(x: str) -> int:\n"
            "    match x:\n"
            "        case 'a':\n"
            "            return 1\n"
            "        case _:\n"
            "            return 0\n"
        )
        issues = checker.find_py39_issues(src)
        self.assertTrue(issues)

    def test_audit_repository_respects_pep723_pyproject_and_ratcheting_allowlist(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # 1. Clean pure-stdlib script -> passes
            s_ok = root / "skill-a" / "scripts" / "ok.py"
            s_ok.parent.mkdir(parents=True)
            s_ok.write_text("from __future__ import annotations\ndef g(x: int | None) -> int: return x or 0\n", encoding="utf-8")

            # 2. PEP 723 >=3.11 script -> exempt
            s_723 = root / "skill-b" / "scripts" / "modern.py"
            s_723.parent.mkdir(parents=True)
            s_723.write_text(
                "# /// script\n# requires-python = \">=3.11\"\n# ///\n"
                "def h(x: int | str) -> bool: return isinstance(x, int | str)\n",
                encoding="utf-8",
            )

            # 3. Script inside pyproject.toml package -> exempt
            s_pkg = root / "skill-c" / "scripts" / "pkg_tool.py"
            s_pkg.parent.mkdir(parents=True)
            (root / "skill-c" / "pyproject.toml").write_text('[project]\nname = "skill-c"\n', encoding="utf-8")
            s_pkg.write_text("def k(x: int | None) -> None: pass\n", encoding="utf-8")

            # 4. Grandfathered legacy script -> allowed while still broken
            s_legacy = root / "skill-d" / "scripts" / "legacy.py"
            s_legacy.parent.mkdir(parents=True)
            s_legacy.write_text("def old(x: int | None) -> None: pass\n", encoding="utf-8")

            # 5. New unguarded script -> rejected
            s_bad = root / "skill-e" / "scripts" / "new_bad.py"
            s_bad.parent.mkdir(parents=True)
            s_bad.write_text("def bad(x: int | None) -> None: pass\n", encoding="utf-8")

            allow = frozenset({"skill-d/scripts/legacy.py", "skill-z/scripts/already_fixed.py"})
            scanned, violations, stale = checker.audit_repository(root, allowlist=allow)
            self.assertEqual(scanned, 3)  # ok.py, legacy.py, new_bad.py
            self.assertEqual(list(violations.keys()), ["skill-e/scripts/new_bad.py"])
            self.assertEqual(stale, ["skill-z/scripts/already_fixed.py"])


if __name__ == "__main__":
    unittest.main()
