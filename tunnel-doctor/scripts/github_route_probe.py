#!/usr/bin/env python3
"""Probe the consumer's exact GitHub route without changing proxy or Git config."""

import argparse
import json
import os
import re
import subprocess
from urllib.parse import urlparse

REPO_PART = re.compile(r"[A-Za-z0-9_.-]+")
PROXY_SCHEMES = frozenset({"http", "https", "socks5", "socks5h"})
FIELDS = "visibility,isPrivate,stargazerCount,forkCount"


def valid_repository(value):
    parts = value.split("/")
    if len(parts) != 2:
        return False
    return all(
        REPO_PART.fullmatch(part) and not part.startswith("-") and part not in (".", "..")
        for part in parts
    )


def valid_proxy_url(value):
    stripped = value.strip()
    if not stripped or any(ch.isspace() for ch in stripped):
        return False
    try:
        parsed = urlparse(stripped)
        _ = parsed.port
    except ValueError:
        return False
    return parsed.scheme.lower() in PROXY_SCHEMES and bool(parsed.hostname)


def valid_remote_name(value):
    return (
        bool(value)
        and not value.startswith("-")
        and not any(ch.isspace() for ch in value)
        and "/" not in value
        and ":" not in value
    )


def valid_branch_ref(value):
    if not value.startswith("refs/heads/") or len(value) <= len("refs/heads/"):
        return False
    if any(ch.isspace() for ch in value):
        return False
    return not any(ch in value for ch in ("*", "?", "[", "\\", "..", "~", "^", ":"))


def classify(error):
    text = error.casefold()
    for status, needles in (
        ("ssh_banner_timeout", ("banner exchange",)),
        ("tls_failure", ("tls handshake", "ssl_error_syscall", "x509:")),
        ("proxy_failure", ("connect tunnel failed", "proxyconnect", "proxy authentication")),
        ("rate_limited", ("rate limit", "http 429")),
        ("auth_or_scope", ("http 401", "http 403", "could not resolve to a repository",
                           "permission denied", "could not read username")),
        ("connection_failure", ("connection reset", "connection refused", "timed out", "unexpected eof")),
    ):
        if any(needle in text for needle in needles):
            return status
    return "cli_failure"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=int, default=20, choices=range(1, 61),
                        metavar="SECONDS")
    modes = parser.add_subparsers(dest="mode", required=True)
    api = modes.add_parser("api")
    api.add_argument("repository")
    api.add_argument("--proxy", help="Use only the proxy recorded for api.github.com")
    git = modes.add_parser("git")
    git.add_argument("ref", help="Exact refs/heads/... ref")
    git.add_argument("--remote", default="origin")
    git.add_argument("--cwd", required=True)
    args = parser.parse_args(argv)
    env = os.environ.copy()
    env["GH_PROMPT_DISABLED"] = "1"
    env["GIT_TERMINAL_PROMPT"] = "0"
    cwd = None
    if args.mode == "api":
        if not valid_repository(args.repository):
            parser.error("expected OWNER/REPO")
        if args.proxy is not None:
            if not valid_proxy_url(args.proxy):
                parser.error("expected proxy URL with scheme and host")
            proxy = args.proxy.strip()
            env["HTTPS_PROXY"] = proxy
            env["https_proxy"] = proxy
        command = ["gh", "repo", "view", args.repository, "--json", FIELDS]
        result = {"consumer": "gh", "repository": args.repository,
                  "https_proxy_selected": bool((env.get("HTTPS_PROXY") or "").strip() or (env.get("https_proxy") or "").strip())}
    else:
        if not valid_branch_ref(args.ref) or not valid_remote_name(args.remote):
            parser.error("expected exact branch ref and a configured remote")
        if not args.cwd.strip() or not os.path.isdir(args.cwd):
            parser.error("expected existing directory for --cwd")
        cwd = args.cwd
        command = ["git", "ls-remote", "--exit-code", "--refs", "--", args.remote, args.ref]
        result = {"consumer": "git", "ref": args.ref}
    try:
        probe = subprocess.run(command, cwd=cwd, env=env, capture_output=True,
                               text=True, timeout=args.timeout, check=False)
        if probe.returncode:
            result["status"] = ("missing_ref" if args.mode == "git" and probe.returncode == 2
                                else classify(probe.stderr))
            result["exit_code"] = probe.returncode
        elif args.mode == "api":
            data = json.loads(probe.stdout)
            if not isinstance(data, dict) or set(data) != set(FIELDS.split(",")):
                raise ValueError("unexpected GitHub API response")
            result.update(status="ready", repository_state=data)
        else:
            records = [line.split("\t") for line in probe.stdout.splitlines()]
            matches = [sha for sha, ref in records if ref == args.ref and re.fullmatch(r"[0-9a-f]{40}", sha)]
            if len(matches) != 1:
                raise ValueError("unexpected Git ref response")
            result.update(status="ready", sha=matches[0])
    except subprocess.TimeoutExpired:
        result["status"] = "consumer_timeout"
    except (OSError, ValueError):
        result["status"] = "invalid_or_unavailable_consumer"
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "ready" else 2


if __name__ == "__main__":
    raise SystemExit(main())
