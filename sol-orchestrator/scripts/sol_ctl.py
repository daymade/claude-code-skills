#!/usr/bin/env python3
"""CLI companion for sol-orchestrator (shares exact state ledger with MCP server).

Useful for `/swarm` thin-shell workers, terminal inspection, and smoke tests.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import signal
import sys
from threading import Event
from typing import Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import sol_engine as engine
import quota_policy
from sol_diff import format_review_manifest_markdown, format_run_summary_markdown


def _read_prompt(prompt: Optional[str], prompt_file: Optional[str]) -> str:
    if prompt_file:
        return Path(prompt_file).expanduser().read_text(encoding="utf-8")
    if prompt == "-":
        return sys.stdin.read()
    if prompt:
        return prompt
    raise ValueError("Provide --prompt or --prompt-file")


def _quota_policy_path(value: str) -> Path:
    if not value.strip():
        raise argparse.ArgumentTypeError("quota policy path must not be blank")
    return Path(value)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, default=None, help="Override state ledger directory.")
    parser.add_argument("--quota-policy", type=_quota_policy_path, help="Override quota policy JSON for show, resolve, spawn, and resume.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("health", help="Read-only Codex CLI & cached login check (no model turn).")

    p_policy = sub.add_parser("quota-policy", help="Inspect quota policy and resolve a role's dispatch route.")
    policy_sub = p_policy.add_subparsers(dest="policy_cmd", required=True)
    policy_sub.add_parser("show", help="Show effective policy, config path, and wait strategy.")
    p_resolve = policy_sub.add_parser("resolve", help="Resolve a dispatch role without launching a worker.")
    p_resolve.add_argument("--role", required=True, choices=quota_policy.ROLES)
    p_resolve.add_argument("--backend", choices=quota_policy.RESOLVE_BACKENDS)

    p_spawn = sub.add_parser("spawn", help="Spawn a Codex CLI worker.")
    p_spawn.add_argument("--run-id", default=None)
    p_spawn.add_argument("--worker", required=True)
    p_spawn.add_argument("--workdir", required=True)
    p_spawn.add_argument("--backend", choices=(*quota_policy.SOL_BACKENDS, "auto"),
                         help="Omit or use auto to follow quota policy order.")
    p_spawn.add_argument("--prompt", default=None)
    p_spawn.add_argument("--prompt-file", default=None)
    p_spawn.add_argument("--goal", default=None)
    p_spawn.add_argument("--run-goal", default=None)
    p_spawn.add_argument("--verification-mode", choices=engine.VALID_VERIFICATION_MODES, default="git")
    p_spawn.add_argument("--role", default=None)
    p_spawn.add_argument("--quota-role", choices=quota_policy.ROLES,
                         help="Dispatch role (independent of the human-readable --role).")
    p_spawn.add_argument("--owned", action="append", default=[], help="Owned relative path (repeatable).")
    p_spawn.add_argument("--allow-overlap", action="store_true")
    p_spawn.add_argument("--model", help="Override SOL_DEFAULT_MODEL or the model configured in Codex.")
    p_spawn.add_argument("--effort", choices=engine.VALID_EFFORTS, default=None)
    p_spawn.add_argument("--sandbox", choices=engine.VALID_SANDBOXES, default=engine.DEFAULT_SANDBOX)
    mcp_mode = p_spawn.add_mutually_exclusive_group()
    mcp_mode.add_argument("--disable-mcp", dest="disable_mcp", action="store_true", default=None,
                          help="Disable apps, enabled MCP servers, and external plugins for the local worker.")
    mcp_mode.add_argument("--enable-mcp", dest="disable_mcp", action="store_false",
                          help="Use the local worker's configured apps, MCP servers, and plugins.")
    p_spawn.add_argument("--add-dir", action="append", default=[])
    p_spawn.add_argument("--timeout", type=int, default=engine.DEFAULT_TIMEOUT_SECONDS)
    p_spawn.add_argument("--no-contract", action="store_true")
    p_spawn.add_argument("--wait", action="store_true", help="Wait for this worker to finish before returning.")
    p_resume = sub.add_parser("resume", help="Resume an existing worker's warm Codex session.")
    p_resume.add_argument("--run-id", required=True)
    p_resume.add_argument("--worker", required=True)
    p_resume.add_argument("--prompt", default=None)
    p_resume.add_argument("--prompt-file", default=None)
    p_resume.add_argument("--model", default=None)
    p_resume.add_argument("--effort", choices=engine.VALID_EFFORTS, default=None)
    p_resume.add_argument("--allow-overlap", action="store_true")
    p_resume.add_argument("--timeout", type=int, default=engine.DEFAULT_TIMEOUT_SECONDS)
    p_resume.add_argument("--no-contract", action="store_true")
    p_resume.add_argument("--wait", action="store_true")

    p_wait = sub.add_parser("wait", help="Wait for any/all workers in a run.")
    p_wait.add_argument("--run-id", required=True)
    p_wait.add_argument("--worker", action="append", default=[])
    p_wait.add_argument("--mode", choices=["any", "all"], default="any")
    p_wait.add_argument("--only-running", action="store_true", help="Wait only on workers currently not in a terminal state.")
    p_wait.add_argument("--no-message", action="store_true", help="Omit last_message text from wait output.")
    p_wait.add_argument("--timeout", type=int, default=120, help="Wait budget in seconds (maximum 3600).")
    wait_formats = p_wait.add_mutually_exclusive_group()
    wait_formats.add_argument("--compact", action="store_true", help="Return a concise progress snapshot.")
    wait_formats.add_argument("--summary", action="store_true",
                              help="Return a per-worker snapshot, including finished targets, on completion or SIGINT.")

    p_status = sub.add_parser("status", help="Inspect run or worker status.")
    p_status.add_argument("--run-id", required=True)
    p_status.add_argument("--worker", default=None)
    p_status.add_argument("--no-message", action="store_true")
    p_status.add_argument("--max-message-chars", type=int, default=8000)
    p_status.add_argument("--compact", action="store_true", help="Return a concise progress snapshot.")

    p_diff = sub.add_parser("diff", help="Independently inspect git diff and out-of-scope edits (single worker or whole run).")
    p_diff.add_argument("--run-id", required=True)
    p_diff.add_argument("--worker", default=None, help="Optional single worker; omit for aggregated run-level diff.")
    p_diff.add_argument("--max-chars", type=int, default=16000)
    p_diff.add_argument("--path", default=None)
    p_diff.add_argument("--no-patches", action="store_true", help="Omit patch text in run-level diff.")

    p_summary = sub.add_parser("summary", help="Print compact run scorecard (status, token/cache metrics, parallel speedup, diff verdict).")
    p_summary.add_argument("--run-id", required=True)
    p_summary.add_argument("--markdown", action="store_true", help="Render as Markdown table instead of JSON.")
    p_summary.add_argument("--no-diff", action="store_true", help="Skip diff audit in summary.")

    p_manifest = sub.add_parser("review-manifest", help="Read exact base and HEAD commits and changed files for writable Git workers.")
    p_manifest.add_argument("--run-id", required=True)
    p_manifest.add_argument("--markdown", action="store_true", help="Render as Markdown instead of JSON.")

    p_cancel = sub.add_parser("cancel", help="Cancel a running worker.")
    p_cancel.add_argument("--run-id", required=True)
    p_cancel.add_argument("--worker", required=True)

    p_runs = sub.add_parser(
        "runs",
        help="List recent runs or scan all runs for running workers.",
    )
    p_runs.add_argument("--limit", type=int, default=15)
    p_runs.add_argument("--only-running", action="store_true",
                        help="Scan all runs for running workers.")
    p_runs.add_argument("--json", action="store_true", help="Explicitly request the default JSON output.")

    p_prune = sub.add_parser(
        "prune",
        help="Preview or remove old terminal runs and orphan run directories.",
        description="Prune old terminal runs and orphan run directories with no run.json. Skips active runs and symlinks.",
    )
    p_prune.add_argument("--older-than", type=float, default=14.0, metavar="DAYS",
                         help="Minimum age in days (default: 14).")
    p_prune.add_argument("--apply", action="store_true", help="Remove eligible runs. The default is a dry run.")
    p_prune.add_argument("--json", action="store_true", help="Print compact JSON.")

    args = parser.parse_args(argv)
    state_dir = args.state_dir.expanduser().resolve() if args.state_dir else None
    compact = getattr(args, "compact", False)
    wait_summary = getattr(args, "summary", False)
    cancel_event = Event() if wait_summary else None
    previous_sigint = None
    interrupted = False

    try:
        if cancel_event is not None:
            def stop_wait(_signum, _frame):
                nonlocal interrupted
                if not interrupted:
                    interrupted = True
                    cancel_event.set()

            previous_sigint = signal.signal(signal.SIGINT, stop_wait)

        if args.cmd == "health":
            res = engine.health_check(state_dir=state_dir)
        elif args.cmd == "quota-policy":
            policy = quota_policy.load(args.quota_policy)
            if args.policy_cmd == "show":
                res = policy.show()
            else:
                res = quota_policy.resolve(policy, args.role, args.backend)
        elif args.cmd == "spawn":
            prompt_text = _read_prompt(args.prompt, args.prompt_file)
            res = engine.spawn_worker(
                prompt=prompt_text,
                workdir=args.workdir,
                worker_name=args.worker,
                run_id=args.run_id,
                goal=args.goal,
                run_goal=args.run_goal,
                verification_mode=args.verification_mode,
                role=args.role,
                quota_role=args.quota_role,
                quota_policy_path=args.quota_policy,
                owned_paths=args.owned,
                allow_overlap=args.allow_overlap,
                model=args.model,
                reasoning_effort=args.effort,
                sandbox=args.sandbox,
                disable_mcp=args.disable_mcp,
                add_dirs=args.add_dir,
                timeout_seconds=args.timeout,
                backend=args.backend,
                wrap_contract=not args.no_contract,
                state_dir=state_dir,
            )
            if args.wait and res.get("status") == "running":
                wait_budget = min(args.timeout + 15, engine.MAX_TIMEOUT_SECONDS)
                res = engine.wait_workers(
                    run_id=res["run_id"],
                    worker_names=[res["worker_name"]],
                    mode="all",
                    timeout_seconds=wait_budget,
                    state_dir=state_dir,
                )
        elif args.cmd == "resume":
            prompt_text = _read_prompt(args.prompt, args.prompt_file)
            res = engine.resume_worker(
                run_id=args.run_id,
                worker_name=args.worker,
                prompt=prompt_text,
                model=args.model,
                reasoning_effort=args.effort,
                timeout_seconds=args.timeout,
                allow_overlap=args.allow_overlap,
                quota_policy_path=args.quota_policy,
                wrap_contract=not args.no_contract,
                state_dir=state_dir,
            )
            if args.wait and res.get("status") == "running":
                wait_budget = min(args.timeout + 15, engine.MAX_TIMEOUT_SECONDS)
                res = engine.wait_workers(
                    run_id=args.run_id,
                    worker_names=[args.worker],
                    mode="all",
                    timeout_seconds=wait_budget,
                    state_dir=state_dir,
                )
        elif args.cmd == "wait":
            wait_args = dict(
                run_id=args.run_id,
                worker_names=args.worker or None,
                mode=args.mode,
                only_running=args.only_running,
                include_last_message=not args.no_message,
                timeout_seconds=args.timeout,
                state_dir=state_dir,
                compact=compact,
                summary=wait_summary,
            )
            if cancel_event is None:
                res = engine.wait_workers(**wait_args)
            else:
                # Keep Event.wait() off the signal handler's thread.
                with ThreadPoolExecutor(max_workers=1) as executor:
                    res = executor.submit(engine.wait_workers, **wait_args, cancel_event=cancel_event).result()
                if cancel_event.is_set():
                    res["wait_cancelled"] = True
        elif args.cmd == "status":
            res = engine.get_status(
                run_id=args.run_id,
                worker_name=args.worker,
                include_last_message=not args.no_message,
                max_message_chars=args.max_message_chars,
                state_dir=state_dir,
                compact=compact,
            )
        elif args.cmd == "diff":
            if args.worker is not None:
                if not args.worker.strip():
                    raise ValueError("--worker must be non-empty when provided; omit --worker for run-level diff")
                res = engine.diff_worker(
                    run_id=args.run_id,
                    worker_name=args.worker,
                    max_chars=args.max_chars,
                    path_filter=args.path,
                    include_patch=not args.no_patches,
                    state_dir=state_dir,
                )
            else:
                res = engine.diff_run(
                    run_id=args.run_id,
                    max_chars=args.max_chars,
                    path_filter=args.path,
                    include_patches=not args.no_patches,
                    state_dir=state_dir,
                )
        elif args.cmd == "summary":
            res = engine.summarize_run(
                run_id=args.run_id,
                include_diff=not args.no_diff,
                state_dir=state_dir,
            )
            if args.markdown:
                print(format_run_summary_markdown(res))
                return 0
        elif args.cmd == "review-manifest":
            res = engine.review_manifest(run_id=args.run_id, state_dir=state_dir)
            if args.markdown:
                print(format_review_manifest_markdown(res))
                return 0
        elif args.cmd == "cancel":
            res = engine.cancel_worker(
                run_id=args.run_id,
                worker_name=args.worker,
                state_dir=state_dir,
            )
        elif args.cmd == "runs":
            res = engine.list_runs(limit=args.limit, only_running=args.only_running, state_dir=state_dir)
        elif args.cmd == "prune":
            res = engine.prune_runs(older_than_days=args.older_than, dry_run=not args.apply, state_dir=state_dir)
            compact = args.json
        else:
            raise ValueError(f"Unknown command: {args.cmd}")

        if compact or wait_summary:
            print(json.dumps(res, ensure_ascii=False, separators=(",", ":")))
        else:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"error": str(exc), "error_type": type(exc).__name__}, ensure_ascii=False), file=sys.stderr)
        return 1
    finally:
        if previous_sigint is not None:
            signal.signal(signal.SIGINT, previous_sigint)


if __name__ == "__main__":
    raise SystemExit(main())
