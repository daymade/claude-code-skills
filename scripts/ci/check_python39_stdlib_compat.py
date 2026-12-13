#!/usr/bin/env python3
"""Ensure pure-stdlib skill scripts stay compatible with macOS system Python 3.9.

Many shipped skills are invoked directly via `/usr/bin/python3` (Python 3.9 on
macOS) when launched from LaunchAgents, cron, or clean shells without a managed
virtualenv. Unguarded PEP 604 union annotations (`X | Y` without
`from __future__ import annotations`), runtime `isinstance(..., X | Y)`, and
`match`/`case` statements crash immediately at import or runtime on Python 3.9.

Scripts inside a package declaring `pyproject.toml` or inline PEP 723 metadata
with `requires-python` >= 3.10 are exempt. Pre-existing legacy offenders are
tracked in a ratcheting allowlist that fails if an entry becomes stale (fixed
or deleted), so debt can only ever shrink.
"""
from __future__ import annotations

import argparse
import ast
import re
import sys
import warnings
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PEP723_RE = re.compile(r'requires-python\s*=\s*["\']([^"\']+)["\']')
PY310_PLUS_RE = re.compile(r"\b3\.(?:1[0-9]|[2-9][0-9])\b")

# Frozen pre-existing scripts that predate this gate. Remove an entry as soon
# as the file is updated; CI rejects stale allowlist entries.
LEGACY_ALLOWLIST: frozenset[str] = frozenset(
    {
        "daymade-audio/asr-transcribe-to-text/scripts/generate_audit_html.py",
        "daymade-docs/doc-to-markdown/scripts/html_to_markdown.py",
        "github-sensitive-data-cleanup/scripts/scan_repo.py",
        "github-sensitive-data-cleanup/scripts/verify_cleanup.py",
        "llm-eval-harness/scripts/availability_probe.py",
        "llm-eval-harness/scripts/fidelity_probe.py",
        "openclaw-model-switch/scripts/switch-model.py",
        "report-with-html/scripts/reconcile_content_diff.py",
        "report-with-html/scripts/test_reconcile_content_diff.py",
    }
)


def declares_python_310_plus(path: Path, src: str, repo_root: Path) -> bool:
    """Return True if the script opts into Python 3.10+ via PEP 723 or pyproject.toml."""
    m = PEP723_RE.search(src[:4000])
    if m and PY310_PLUS_RE.search(m.group(1)):
        return True
    cur = path.parent
    while cur != repo_root and repo_root in cur.parents:
        if (cur / "pyproject.toml").is_file():
            return True
        cur = cur.parent
    return False


def has_future_annotations(tree: ast.Module) -> bool:
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            if any(alias.name == "annotations" for alias in node.names):
                return True
        elif (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            continue
        else:
            break
    return False


def _contains_bitor(node: ast.AST | None) -> bool:
    if node is None:
        return False
    for child in ast.walk(node):
        if isinstance(child, ast.BinOp) and isinstance(child.op, ast.BitOr):
            return True
    return False


def find_py39_issues(src: str) -> list[str]:
    """Return a list of Python 3.9 compatibility errors found in Python source."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        try:
            tree = ast.parse(src)
        except SyntaxError as exc:
            return [f"L{exc.lineno or 1}: SyntaxError ({exc.msg})"]

    future_ann = has_future_annotations(tree)
    issues: list[str] = []

    for node in ast.walk(tree):
        if hasattr(ast, "Match") and isinstance(node, ast.Match):
            issues.append(f"L{node.lineno}: match/case requires Python 3.10+")
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in ("isinstance", "issubclass")
            and len(node.args) >= 2
            and _contains_bitor(node.args[1])
        ):
            issues.append(
                f"L{node.lineno}: runtime {node.func.id}(..., X | Y) requires Python 3.10+ (use tuple)"
            )
        if not future_ann:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if _contains_bitor(node.returns):
                    issues.append(
                        f"L{node.lineno}: PEP 604 return annotation requires `from __future__ import annotations`"
                    )
                all_args = (
                    list(node.args.posonlyargs)
                    + list(node.args.args)
                    + list(node.args.kwonlyargs)
                    + ([node.args.vararg] if node.args.vararg else [])
                    + ([node.args.kwarg] if node.args.kwarg else [])
                )
                for arg in all_args:
                    if _contains_bitor(arg.annotation):
                        issues.append(
                            f"L{arg.lineno}: PEP 604 arg annotation requires `from __future__ import annotations`"
                        )
            elif isinstance(node, ast.AnnAssign) and _contains_bitor(node.annotation):
                issues.append(
                    f"L{node.lineno}: PEP 604 variable annotation requires `from __future__ import annotations`"
                )
    return issues


def iter_candidate_scripts(repo_root: Path) -> list[Path]:
    candidates: list[Path] = []
    for path in sorted(repo_root.rglob("*.py")):
        parts = path.relative_to(repo_root).parts
        if any(
            seg in {"tests", "evals", "__pycache__", ".git"} or seg.endswith("-workspace")
            for seg in parts
        ):
            continue
        if "scripts" not in parts or parts[0] == "scripts":
            continue
        candidates.append(path)
    return candidates


def audit_repository(
    repo_root: Path,
    allowlist: frozenset[str] = LEGACY_ALLOWLIST,
) -> tuple[int, dict[str, list[str]], list[str]]:
    """Return (scanned_count, new_violations, stale_allowlist_entries)."""
    scanned = 0
    flagged: dict[str, list[str]] = {}
    for path in iter_candidate_scripts(repo_root):
        rel = path.relative_to(repo_root).as_posix()
        src = path.read_text(encoding="utf-8", errors="replace")
        if declares_python_310_plus(path, src, repo_root):
            continue
        scanned += 1
        issues = find_py39_issues(src)
        if issues:
            flagged[rel] = issues

    new_violations = {k: v for k, v in flagged.items() if k not in allowlist}
    stale_allowlist = sorted(entry for entry in allowlist if entry not in flagged)
    return scanned, new_violations, stale_allowlist


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="Repository root to scan")
    args = parser.parse_args(argv)

    scanned, violations, stale = audit_repository(args.root)
    if violations:
        print("FAIL: Python 3.9 stdlib compatibility violations in active skill scripts:", file=sys.stderr)
        for rel, issues in sorted(violations.items()):
            print(f"  {rel}:", file=sys.stderr)
            for issue in issues[:5]:
                print(f"    - {issue}", file=sys.stderr)
        print(
            "\nFix: add `from __future__ import annotations` at top of file, replace runtime "
            "`isinstance(x, A | B)` with `isinstance(x, (A, B))`, or declare PEP 723 "
            "`# requires-python = \">=3.10\"` / `pyproject.toml` if Python 3.10+ is required.",
            file=sys.stderr,
        )
    if stale:
        print("FAIL: Stale entries in LEGACY_ALLOWLIST (now clean or removed; delete from allowlist):", file=sys.stderr)
        for rel in stale:
            print(f"  - {rel}", file=sys.stderr)
    if violations or stale:
        return 1

    print(
        f"OK: scanned {scanned} pure-stdlib active skill scripts "
        f"(0 new Python 3.9 incompatibilities; {len(LEGACY_ALLOWLIST)} legacy allowlisted)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
