#!/usr/bin/env python3
"""Resolve and, in CI, fetch the immutable endpoints of an Actions event diff."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parents[2]


def is_sha(value: object) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f]{40}", value)) and value != "0" * 40


def event_diff(root: Path = ROOT, *, fetch: bool = False) -> tuple[str, str] | None:
    """Return (diff base, payload base), or None to keep all validation enabled."""

    def git(*args: str, check: bool = True, capture: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=root, text=True, capture_output=capture,
                              timeout=60, check=check)

    def has_commit(sha: str) -> bool:
        return git("cat-file", "-e", f"{sha}^{{commit}}", check=False).returncode == 0

    try:
        name = os.environ.get("GITHUB_EVENT_NAME")
        if name not in {"pull_request", "push"}:
            return None
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
        candidate = os.environ.get("GITHUB_SHA")
        if not is_sha(candidate) or candidate != git("rev-parse", "HEAD").stdout.strip():
            return None

        if name == "push":
            payload_base = event["before"]
            if event["after"] != candidate:
                return None
            base = payload_base
        else:
            payload_base = event["pull_request"]["base"]["sha"]
            pr_head = event["pull_request"]["head"]["sha"]
            parents = git("rev-list", "--parents", "-n", "1", candidate).stdout.split()
            if len(parents) != 3 or parents[2] != pr_head or not has_commit(parents[2]):
                return None
            base = parents[1]

        if not is_sha(payload_base) or not is_sha(base):
            return None
        for sha in dict.fromkeys((base, payload_base)):
            if not has_commit(sha):
                if not fetch:
                    return None
                git("fetch", "--no-tags", "--depth=1", "origin", sha, capture=False)

        if name == "pull_request" and payload_base != base:
            # A lagging payload base must be in the tested first parent's history.
            # Deepen only for this ancestry check, never to choose a different diff base.
            ancestor = ("merge-base", "--is-ancestor", payload_base, base)
            if git(*ancestor, check=False).returncode:
                if not fetch or git("rev-parse", "--is-shallow-repository").stdout.strip() != "true":
                    return None
                git("fetch", "--no-tags", "--deepen=64", "origin", base, capture=False)
                git(*ancestor)
        return base, payload_base
    except subprocess.CalledProcessError as exc:
        if fetch:
            print(f"::warning::Could not verify event diff: Git exit {exc.returncode} {exc.stderr or ''}".strip())
    except (KeyError, OSError, ValueError, TypeError, subprocess.TimeoutExpired) as exc:
        if fetch:
            print(f"::warning::Could not verify event diff: {exc}")
    return None


if __name__ == "__main__":
    endpoints = event_diff(fetch=True)
    if endpoints:
        base = endpoints[0]
        print(f"Using exact event diff {base}..{os.environ['GITHUB_SHA']}")
    else:
        base = ""
        print("::notice::No verified event diff. Event-based filtering is disabled.")
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        output.write(f"base={base}\n")
