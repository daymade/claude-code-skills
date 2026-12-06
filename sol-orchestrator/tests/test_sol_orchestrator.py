#!/usr/bin/env python3
"""Unit, integration, and stdio MCP protocol tests for sol-orchestrator.

Uses a deterministic fake `codex` binary to verify:
- async spawn + live session_id discovery + wait(mode=any|all)
- warm resume passing exact session_id and preserving cwd
- owned_paths collision rejection and allow_overlap override
- independent git diff audit + out_of_scope_files detection
- cancellation of long-running worker process groups
- timeout handling + auth/quota/network error classification + OPENAI_API_KEY scrubbing
- stdio MCP JSON-RPC 2.0 protocol (initialize, tools/list, tools/call, error handling)
- sol_ctl.py CLI subcommands
"""
from __future__ import annotations

from contextlib import contextmanager, redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
import selectors
import signal
import stat
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from unittest.mock import patch

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import sol_engine as engine
import sol_jsonl
import sol_toml
import mcp_server
import sol_ctl
import quota_policy


FAKE_CODEX_SCRIPT = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys, time
    from pathlib import Path

    args = sys.argv[1:]
    if args == ["--version"]:
        print("codex-cli 0.173.0-fake")
        raise SystemExit(0)
    if args[:2] == ["login", "status"]:
        print("Logged in using ChatGPT")
        raise SystemExit(0)

    # Verify OPENAI_API_KEY was scrubbed by sol_engine
    if "OPENAI_API_KEY" in os.environ:
        sys.stderr.write("LEAKED OPENAI_API_KEY\\n")
        raise SystemExit(99)

    mode = "exec"
    if len(args) >= 2 and args[0] == "exec" and args[1] == "resume":
        mode = "resume"

    out_file = None
    workdir = os.getcwd()
    model = None
    i = 0
    while i < len(args):
        if args[i] == "-o" and i + 1 < len(args):
            out_file = args[i + 1]
            i += 2
        elif args[i] == "-C" and i + 1 < len(args):
            workdir = args[i + 1]
            i += 2
        elif args[i] == "-m" and i + 1 < len(args):
            model = args[i + 1]
            i += 2
        else:
            i += 1

    prompt = sys.stdin.read()

    if "ACTION:SOL_V140" in prompt:
        if "EXPECT_CLEAN_OUTPUT" in prompt and Path(out_file).exists():
            raise SystemExit("stale output was visible at launch")
        marker_names = (
            "SOL_ORCHESTRATOR_WORKER", "SOL_RUN_ID", "SOL_WORKER_NAME",
            "SOL_WORKER_SANDBOX", "SOL_WORKER_ROLE", "SOL_TURN",
        )
        report = json.dumps({"env": {k: os.environ.get(k) for k in marker_names}, "argv": args})
        print(json.dumps({"type": "thread.started", "thread_id": "sid-v140"}), flush=True)
        if "TWO_INNER" in prompt:
            print(json.dumps({"type": "turn.started"}), flush=True)
            Path(out_file).write_text("FIRST", encoding="utf-8")
            print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "FIRST"}}), flush=True)
            print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 10}}), flush=True)
            print(json.dumps({"type": "turn.started"}), flush=True)
            if "SECOND_JSONL" in prompt:
                print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "SECOND"}}), flush=True)
            if "DELAY_FIRST_FILE" in prompt:
                events = Path(out_file).with_name(Path(out_file).name.replace(".last.txt", ".events.jsonl"))
                deadline = time.monotonic() + 3
                while events.read_text(encoding="utf-8").count('"type": "turn.started"') < 2:
                    if time.monotonic() >= deadline:
                        raise SystemExit("runner never observed the second turn start")
                    time.sleep(0.01)
                Path(out_file).write_text("FIRST", encoding="utf-8")
            print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 2}}), flush=True)
            time.sleep(30)
            raise SystemExit(0)
        if "SINGLE_FILE" in prompt:
            print(json.dumps({"type": "turn.started"}), flush=True)
        if "NO_MESSAGE" not in prompt:
            if "FILE_MESSAGE" in prompt:
                Path(out_file).write_text(report, encoding="utf-8")
            else:
                print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": report}}), flush=True)
        print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 13, "output_tokens": 8}}), flush=True)
        if "RESET_TURN" in prompt:
            print(json.dumps({"type": "turn.started"}), flush=True)
            print(json.dumps({"type": "item.started", "item": {
                "type": "command_execution", "id": "command-2", "command": "run pending tests",
            }}), flush=True)
        if "EMPTY_NEXT" in prompt:
            print(json.dumps({"type": "turn.started"}), flush=True)
            print(json.dumps({"type": "turn.completed"}), flush=True)
        if "CLOSE_STDOUT" in prompt:
            os.close(sys.stdout.fileno())
        if "HANG" in prompt:
            sys.stderr.write("2026-12-03T00:00:00Z WARN codex_mcp_startup: MCP startup incomplete\\n")
            sys.stderr.flush()
            time.sleep(30)
        raise SystemExit(0)

    if "ACTION:SLEEP" in prompt:
        print(json.dumps({"type": "thread.started", "thread_id": "sid-sleep-001"}), flush=True)
        time.sleep(30)
        raise SystemExit(0)

    if "ACTION:AUTH_FAIL" in prompt:
        sys.stderr.write("Error 401: token_revoked\\n")
        raise SystemExit(1)

    if "ACTION:QUOTA_FAIL" in prompt:
        sys.stderr.write("Error 429: usage limit reached\\n")
        raise SystemExit(1)

    if "ACTION:NETWORK_FAIL" in prompt:
        sys.stderr.write("TLS handshake failed: connection refused\\n")
        raise SystemExit(1)

    if "ACTION:TURN_FAIL" in prompt:
        print(json.dumps({"type": "thread.started", "thread_id": "sid-failed-001"}), flush=True)
        print(json.dumps({"type": "error", "message": "Synthetic turn failure"}), flush=True)
        raise SystemExit(1)

    if mode == "exec":
        sid = "sid-fake-12345"
        if "ACTION:WORKER_B" in prompt:
            sid = "sid-fake-67890"
            time.sleep(0.4)
        print(json.dumps({"type": "thread.started", "thread_id": sid}), flush=True)
        if "ACTION:WRITE_IN_SCOPE" in prompt:
            target = Path(workdir) / "src" / "a.py"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("def add(a, b):\\n    return a + b\\n", encoding="utf-8")
        if "ACTION:WRITE_OUT_OF_SCOPE" in prompt:
            target = Path(workdir) / "src" / "a.py"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("ok = True\\n", encoding="utf-8")
            sneaky = Path(workdir) / "README.md"
            sneaky.write_text("touched outside scope\\n", encoding="utf-8")
        msg = f"Completed exec on model={model} sid={sid}"
        print(
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {"type": "agent_message", "text": msg},
                }
            ),
            flush=True,
        )
        print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 120, "output_tokens": 45}}), flush=True)
        if out_file:
            Path(out_file).write_text(msg + "\\n", encoding="utf-8")
        raise SystemExit(0)

    if mode == "resume":
        # session id should be the positional arg before '-'
        sid = args[-2]
        print(json.dumps({"type": "thread.started", "thread_id": sid}), flush=True)
        if "ACTION:FIX_ADD" in prompt:
            target = Path(workdir) / "src" / "a.py"
            target.write_text("def add(a: int, b: int) -> int:\\n    return a + b\\n", encoding="utf-8")
        msg = f"Resumed sid={sid} model={model} cwd={workdir} args={' '.join(args)}"
        print(
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {"type": "agent_message", "text": msg},
                }
            ),
            flush=True,
        )
        print(json.dumps({
            "type": "turn.completed",
            "usage": {"input_tokens": 100, "cached_input_tokens": 90, "output_tokens": 12},
        }), flush=True)
        if out_file:
            Path(out_file).write_text(msg + "\\n", encoding="utf-8")
        raise SystemExit(0)
    """
)


class SolOrchestratorTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.state_dir = self.root / "state"
        self.repo_dir = self.root / "repo"
        self.repo_dir.mkdir(parents=True)
        self._init_git_repo(self.repo_dir)

        self.fake_codex = self.root / "fake-codex"
        self.fake_codex.write_text(FAKE_CODEX_SCRIPT, encoding="utf-8")
        self.fake_codex.chmod(self.fake_codex.stat().st_mode | stat.S_IEXEC)

        quota_env = patch.dict(os.environ, {
            "XDG_CONFIG_HOME": str(self.root / "config"),
            "CODEX_HOME": str(self.root / "codex-home"),
        })
        quota_env.start()
        self.addCleanup(quota_env.stop)
        os.environ.pop("SOL_ORCH_QUOTA_POLICY", None)
        os.environ.pop("SOL_DEFAULT_MODEL", None)
        self._old_codex_bin = os.environ.get("CODEX_BIN")
        self._old_state_dir = os.environ.get("SOL_ORCH_STATE_DIR")
        self._old_api_key = os.environ.get("OPENAI_API_KEY")
        os.environ["CODEX_BIN"] = str(self.fake_codex)
        os.environ["SOL_ORCH_STATE_DIR"] = str(self.state_dir)
        os.environ["OPENAI_API_KEY"] = "sk-should-be-scrubbed"

    def tearDown(self) -> None:
        for key, old in (
            ("CODEX_BIN", self._old_codex_bin),
            ("SOL_ORCH_STATE_DIR", self._old_state_dir),
            ("OPENAI_API_KEY", self._old_api_key),
        ):
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old
        self.tmp.cleanup()

    @staticmethod
    def _init_git_repo(repo: Path) -> None:
        env = dict(os.environ)
        env["GIT_AUTHOR_NAME"] = "Test"
        env["GIT_AUTHOR_EMAIL"] = "test@example.com"
        env["GIT_COMMITTER_NAME"] = "Test"
        env["GIT_COMMITTER_EMAIL"] = "test@example.com"
        subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True, env=env)
        subprocess.run(["git", "-C", str(repo), "config", "core.hooksPath", "/dev/null"], check=True, env=env)
        (repo / "README.md").write_text("# Demo\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True, env=env)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True, env=env)

    def _cli(self, *args: str) -> str:
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPTS_DIR / "sol_ctl.py"), "--state-dir", str(self.state_dir), *args],
            capture_output=True, text=True, timeout=15, check=True,
        ).stdout

    def _mcp(self, tool: str, **args) -> str:
        response = mcp_server._execute_tool(1, tool, args, self.state_dir)["result"]
        self.assertFalse(response["isError"], response)
        return response["content"][0]["text"]

    def _policy(self, profile: str, name: str = "policy.json", **fields) -> Path:
        path = self.root / name
        path.write_text(json.dumps({"schema_version": 1, "profile": profile, **fields}), encoding="utf-8")
        return path


    def test_blank_explicit_quota_paths_are_rejected(self) -> None:
        explicit = self._policy("balanced")
        for blank in ("", " \t "):
            with self.subTest(blank=blank):
                with patch.dict(os.environ, {"SOL_ORCH_QUOTA_POLICY": blank}):
                    with self.assertRaises(subprocess.CalledProcessError) as result:
                        self._cli("quota-policy", "show")
                    self.assertEqual(result.exception.returncode, 1)
                    self.assertIn("SOL_ORCH_QUOTA_POLICY must not be blank", result.exception.stderr)
                    shown = json.loads(self._cli("--quota-policy", str(explicit), "quota-policy", "show"))
                    self.assertEqual(shown["path"], str(explicit))
                    self.assertEqual(shown["profile"], "balanced")
                with self.assertRaises(subprocess.CalledProcessError) as result:
                    self._cli("--quota-policy", blank, "quota-policy", "show")
                self.assertEqual(result.exception.returncode, 2)
                self.assertIn("quota policy path must not be blank", result.exception.stderr)

    def test_default_quota_path_fails_closed_for_anomalous_ancestors(self) -> None:
        absent = self.root / "ordinary" / "missing"
        dangling = self.root / "dangling"
        dangling.symlink_to(self.root / "absent-target", target_is_directory=True)
        loop = self.root / "loop"
        loop.symlink_to(loop, target_is_directory=True)
        regular = self.root / "regular"
        regular.touch()
        healthy = self.root / "healthy"
        healthy.symlink_to(self.repo_dir, target_is_directory=True)
        leaf = self.root / "leaf-case" / "sol-orchestrator"
        leaf.mkdir(parents=True)
        (leaf / "quota-policy.json").symlink_to(self.root / "missing-policy")

        for root in (absent, healthy):
            with self.subTest(root=root), patch.dict(os.environ, {"XDG_CONFIG_HOME": str(root)}):
                self.assertEqual(quota_policy.load().profile, "legacy")
        for root in (dangling, dangling / "nested", loop, regular, leaf.parent):
            with self.subTest(root=root), patch.dict(os.environ, {"XDG_CONFIG_HOME": str(root)}):
                with self.assertRaises(ValueError):
                    quota_policy.load()

    def test_policy_errors_do_not_echo_unknown_or_duplicate_keys(self) -> None:
        path = self.root / "unsafe-policy.json"
        marker = "must-not-echo-key"
        for fields, reason in (
            (f',"{marker}":1', "Unknown quota policy fields"),
            (f',"{marker}":1,"{marker}":2', "Duplicate JSON field"),
            (f',"roles":{{"{marker}":[],"{marker}":[]}}', "Duplicate JSON field"),
        ):
            with self.subTest(reason=reason, fields=fields), patch.dict(os.environ, {
                "SOL_ORCH_QUOTA_POLICY": str(path),
            }):
                path.write_text('{"schema_version":1,"profile":"balanced"' + fields + "}", encoding="utf-8")
                with self.assertRaises(subprocess.CalledProcessError) as cli:
                    self._cli("quota-policy", "show")
                mcp = mcp_server._execute_tool(1, "sol_quota_policy", {}, self.state_dir)["result"]
                self.assertTrue(mcp["isError"])
                for message in (cli.exception.stderr, mcp["content"][0]["text"]):
                    self.assertIn(reason, message)
                    self.assertNotIn(marker, message)



    def test_model_precedence_through_cli_and_mcp_and_warm_resume(self) -> None:
        prompt = "ACTION:SOL_V140"
        checkout = str(self.repo_dir)
        first = json.loads(self._cli(
            "spawn", "--run-id", "model-default", "--worker", "cli",
            "--workdir", checkout, "--sandbox", "read-only", "--prompt", prompt, "--wait",
        ))["workers"][0]
        self.assertIsNone(first["model"])
        self.assertNotIn("-m", json.loads(first["last_message"])["argv"])

        with patch.dict(os.environ, {"SOL_DEFAULT_MODEL": "gpt-5.3-codex"}):
            for name, expected, kwargs in (
                ("environment", "gpt-5.3-codex", {}),
                ("explicit", "gpt-6.2-sol", {"model": "gpt-6.2-sol"}),
            ):
                launch = json.loads(self._mcp(
                    "sol_spawn", run_id="model-mcp", worker_name=name, workdir=checkout,
                    sandbox="read-only", prompt=prompt, **kwargs,
                ))
                self.assertEqual(launch["model"], expected)
                worker = engine.wait_workers("model-mcp", [name], state_dir=self.state_dir)["workers"][0]
                argv = json.loads(worker["last_message"])["argv"]
                self.assertEqual(argv[argv.index("-m") + 1], expected)

            resumed = json.loads(self._mcp("sol_resume", run_id="model-default", worker_name="cli", prompt=prompt))
            self.assertEqual(resumed["codex_session_id"], first["codex_session_id"])
            worker = engine.wait_workers("model-default", state_dir=self.state_dir)["workers"][0]
            argv = json.loads(worker["last_message"])["argv"]
            self.assertNotIn("-m", argv)
            self.assertIn(first["codex_session_id"], argv)

    def test_policy_routes_via_cli_and_mcp_and_rechecks_resume(self) -> None:
        preserve = self._policy("preserve-orchestrator")
        balanced = self._policy("balanced", name="balanced.json",
                                roles={"reviewer": ["native-subagent"]})
        with patch.dict(os.environ, {"SOL_ORCH_QUOTA_POLICY": str(balanced)}):
            mcp_route = json.loads(self._mcp("sol_quota_policy", role="reviewer"))
            self.assertEqual(mcp_route["dispatch"], "host")
            self.assertEqual(mcp_route["selected"], "native-subagent")
            route = json.loads(self._cli(
                "--quota-policy", str(preserve), "quota-policy", "resolve", "--role", "reviewer",
            ))
            self.assertEqual(route["selected"], "codex-cli")
            self.assertEqual(route["wait_strategy"], "background-cli")
            launch = engine.spawn_worker(
                "Audit", str(self.repo_dir), "review", run_id="policy", sandbox="read-only",
                quota_role="reviewer", quota_policy_path=preserve, state_dir=self.state_dir,
                model="gpt-5.3-codex",
            )
            self.assertEqual(launch["model"], "gpt-5.3-codex")
            engine.wait_workers("policy", mode="all", state_dir=self.state_dir)
            with self.assertRaisesRegex(ValueError, "quota_policy_blocked"):
                engine.resume_worker("policy", "review", "Audit again", state_dir=self.state_dir)
            worker = engine.get_status("policy", state_dir=self.state_dir)["workers"][0]
            self.assertEqual(worker["turn_count"], 1)
            self.assertEqual(worker["status"], "completed")

        for profile, fields in (
            ("preserve-orchestrator", {"roles": {"reviewer": ["native-subagent"]}}),
            ("balanced", {"default_order": ["codex-cli", "codex-cli"]}),
            ("balanced", {"roles": {"missing": ["codex-cli"]}}),
        ):
            with self.subTest(profile=profile, fields=fields), self.assertRaises(ValueError):
                quota_policy.load(self._policy(profile, **fields))

    def test_completed_read_only_diff_excludes_later_commit(self) -> None:
        run = "head-drift"
        engine.spawn_worker("Audit", str(self.repo_dir), "review", run_id=run,
                            sandbox="read-only", state_dir=self.state_dir)
        engine.wait_workers(run, mode="all", state_dir=self.state_dir)
        git = ["git", "-C", str(self.repo_dir)]
        (self.repo_dir / "later.py").write_text("LATER = True\n", encoding="utf-8")
        subprocess.run(git + ["add", "later.py"], check=True)
        subprocess.run(git + [
            "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "later commit",
        ], check=True)
        diff = engine.diff_worker(run, "review", state_dir=self.state_dir)
        self.assertTrue(diff["post_completion_head_drift"], diff)
        self.assertNotEqual(diff["git_end_sha"], diff["git_head_sha"])
        self.assertEqual(diff["changed_files"], [])
        self.assertEqual(diff["out_of_scope_files"], [])
        aggregate = engine.diff_run(run, include_patches=False, state_dir=self.state_dir)
        self.assertEqual(aggregate["verdict"], "clean_to_accept")
        self.assertTrue(aggregate["workers"][0]["post_completion_head_drift"])

    def test_background_wave_summary_includes_fast_worker_and_next_actions(self) -> None:
        run = "wave"
        for name, prompt, mode in (
            ("prior", "Previous wave", "git"),
            ("fast", "ACTION:QUOTA_FAIL", "git"),
            ("slow", "ACTION:WORKER_B", "external_probe"),
        ):
            engine.spawn_worker(prompt, str(self.repo_dir), name, run_id=run, sandbox="read-only",
                                verification_mode=mode, state_dir=self.state_dir)
            if name != "slow":
                waited = engine.wait_workers(run, [name], state_dir=self.state_dir)
                self.assertFalse(waited["timed_out"])
        result = self._cli("wait", "--run-id", run, "--mode", "all", "--only-running",
                           "--worker", "fast", "--worker", "slow", "--summary")
        self.assertEqual(len(result.splitlines()), 1)
        summary = json.loads(result)
        self.assertFalse(summary["timed_out"])
        by_name = {row["worker_name"]: row for row in summary["workers"]}
        self.assertEqual(set(by_name), {"fast", "slow"})
        self.assertEqual(by_name["fast"]["error_class"], "quota_limit")
        self.assertEqual(by_name["fast"]["next_action"], "inspect")
        self.assertEqual(by_name["slow"]["next_action"], "verify-live")
        self.assertIn("Completed exec on model=None", by_name["slow"]["worker_report"])
        again = json.loads(self._cli("wait", "--run-id", run, "--mode", "all", "--only-running",
                                    "--worker", "slow", "--summary", "--no-message"))
        self.assertEqual(again["summary"], {"completed": 1})
        self.assertNotIn("worker_report", again["workers"][0])

    def test_sigint_returns_wait_summary_and_restores_handler(self) -> None:
        run = "interrupt-wave"
        engine.spawn_worker("ACTION:SLEEP", str(self.repo_dir), "worker", run_id=run,
                            sandbox="read-only", state_dir=self.state_dir)
        probe = textwrap.dedent("""
            import signal
            import sys

            sys.path.insert(0, sys.argv[1])
            import sol_ctl

            previous = signal.getsignal(signal.SIGINT)
            reconcile = sol_ctl.engine._reconcile_worker

            def notify_wait_started(*args, **kwargs):
                print("waiting", file=sys.stderr, flush=True)
                return reconcile(*args, **kwargs)

            sol_ctl.engine._reconcile_worker = notify_wait_started
            code = sol_ctl.main(sys.argv[2:])
            assert signal.getsignal(signal.SIGINT) == previous
            raise SystemExit(code)
        """)
        try:
            with subprocess.Popen(
                [sys.executable, "-B", "-c", probe, str(SCRIPTS_DIR), "--state-dir", str(self.state_dir),
                 "wait", "--run-id", run, "--mode", "all", "--only-running", "--timeout", "15", "--summary"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            ) as proc, selectors.DefaultSelector() as selector:
                selector.register(proc.stderr, selectors.EVENT_READ)
                self.assertTrue(selector.select(timeout=5), "CLI wait did not begin")
                self.assertEqual(proc.stderr.readline(), "waiting\n")
                proc.send_signal(signal.SIGINT)
                stdout, stderr = proc.communicate(timeout=5)
                self.assertEqual(proc.returncode, 0, stderr)
            self.assertEqual(len(stdout.splitlines()), 1)
            summary = json.loads(stdout)
            self.assertTrue(summary["wait_cancelled"])
            self.assertFalse(summary["timed_out"])
            self.assertEqual(summary["summary"], {"running": 1})
            self.assertEqual(summary["workers"][0]["next_action"], "wait")
            status = engine.get_status(run, worker_name="worker", state_dir=self.state_dir)
            self.assertEqual(status["workers"][0]["status"], "running")
        finally:
            engine.cancel_worker(run, "worker", state_dir=self.state_dir)


    def test_mcp_wait_ceiling_keeps_long_cli_waits_available(self) -> None:
        schemas = {tool["name"]: tool["inputSchema"]["properties"] for tool in mcp_server.TOOLS}
        self.assertEqual(schemas["sol_wait"]["timeout_seconds"]["maximum"], 150)
        self.assertEqual(schemas["sol_spawn"]["timeout_seconds"]["maximum"], 3600)
        for requested, expected in ((None, 120), (120, 120), (150, 150), (151, 150), (3600, 150)):
            with self.subTest(requested=requested), patch.object(engine, "wait_workers", return_value={}) as wait:
                result = json.loads(self._mcp("sol_wait", run_id="r", timeout_seconds=requested))
                self.assertEqual(wait.call_args.kwargs["timeout_seconds"], expected)
                if requested is not None and requested > expected:
                    self.assertEqual(result["timeout_seconds_clamped_to"], 150)
                else:
                    self.assertNotIn("timeout_seconds_clamped_to", result)

        with patch.object(engine, "wait_workers", return_value={}) as wait, redirect_stdout(StringIO()):
            self.assertEqual(sol_ctl.main(["wait", "--run-id", "r", "--timeout", "3600"]), 0)
        self.assertEqual(wait.call_args.kwargs["timeout_seconds"], 3600)


    def test_compact_status_and_wait_keep_nine_workers_within_payload_budget(self) -> None:
        run_id = "compact"
        names = [f"w{i}" for i in range(9)]
        engine._atomic_write_json(engine._run_dir(self.state_dir, run_id) / "run.json", {
            "run_id": run_id, "goal": "Small wave", "workers": names, "workspace": str(self.repo_dir),
        })
        for name in names:
            wdir = engine._worker_dir(self.state_dir, run_id, name)
            wdir.mkdir(parents=True)
            events = wdir / "events.jsonl"
            events.write_text(
                json.dumps({
                    "type": "item.completed",
                    "item": {"type": "agent_message", "text": "detailed worker report " * 500},
                }) + "\n" + json.dumps({"type": "turn.completed"}) + "\n",
                encoding="utf-8",
            )
            after_finish = engine._parse_iso_ts("2026-11-28T01:00:11Z")
            os.utime(events, (after_finish, after_finish))
            engine._atomic_write_json(wdir / "state.json", {
                "worker_name": name, "status": "completed", "workdir": str(self.repo_dir),
                "owned_paths": ["src"], "turns": [{
                    "turn": 1, "status": "completed", "elapsed_seconds": 10, "exit_code": 0,
                    "started_at": "2026-11-28T01:00:00+00:00", "finished_at": "2026-11-28T01:00:10+00:00",
                    "events_file": str(events), "stderr_file": str(wdir / "stderr"),
                    "usage": {"input_tokens": 100, "cached_input_tokens": 80},
                }],
            })
        expected_row = {
            "worker_name": "w0", "status": "completed", "turn": 1, "elapsed_seconds": 10,
            "cache_hit_pct": 80, "error_class": None, "latest_event": "turn.completed",
            "event_count": 2, "seconds_since_last_event": 0.0,
        }
        # Keep the previous byte budget plus the two newly required fields per worker.
        budget = 1500 + len(names) * len(',"event_count":2,"seconds_since_last_event":0.0')
        for cmd in ("status", "wait"):
            with self.subTest(cmd=cmd):
                cli = self._cli(cmd, "--run-id", run_id, "--compact")
                mcp = self._mcp(f"sol_{cmd}", run_id=run_id, compact=True)
                self.assertLess(len(cli.encode("utf-8")), budget)
                self.assertLess(len(mcp.encode("utf-8")), budget)
                result = json.loads(mcp)
                self.assertEqual(json.loads(cli), result)
                self.assertEqual(result["run_id"], run_id)
                self.assertEqual(result["run_goal"], "Small wave")
                self.assertEqual(result["summary"], {"completed": 9})
                self.assertEqual(result["metrics"]["active_parallel_speedup"], 9)
                self.assertEqual([w["worker_name"] for w in result["workers"]], names)
                self.assertEqual(result["workers"][0], expected_row)
        full = engine.get_status(run_id, state_dir=self.state_dir)
        self.assertIn("detailed worker report", full["workers"][0]["last_message"])
        self.assertTrue(full["workers"][0]["latest_turn"]["recent_events"])
        self.assertTrue(full["workers"][0]["metrics"]["turns"])
        empty = engine.wait_workers(run_id, only_running=True, compact=True, state_dir=self.state_dir)
        self.assertEqual(empty["workers"], [])
        self.assertEqual(empty["summary"], {})
        self.assertFalse(empty["timed_out"])


    def test_multirepo_run_goal_active_interval_union_and_summary_without_diff(self) -> None:
        run_id = "two-repos"
        other = self.root / "other-repo"
        other.mkdir()
        self._init_git_repo(other)
        for worker, repo, goal, run_goal in (
            ("a", self.repo_dir, "First slice", "Deliver across repos"),
            ("b", other, "Second slice", None),
            ("c", other, "Third slice", None),
        ):
            self._mcp("sol_spawn", run_id=run_id, worker_name=worker, workdir=str(repo),
                      sandbox="read-only", prompt="Audit", goal=goal, run_goal=run_goal)
        engine.wait_workers(run_id, mode="all", state_dir=self.state_dir)
        def at(second):
            return f"2026-11-28T00:{second // 60:02}:{second % 60:02}+00:00"

        for worker, intervals in (
            ("a", [(0, 10), (100, 110)]),
            ("b", [(5, 12), (108, 115)]),
            ("c", [(7, 9), (115, 120)]),
        ):
            path = engine._worker_dir(self.state_dir, run_id, worker) / "state.json"
            state = json.loads(path.read_text())
            state["turns"] = [
                {"turn": index, "status": "completed", "started_at": at(start), "finished_at": at(end)}
                for index, (start, end) in enumerate(intervals, 1)
            ]
            engine._atomic_write_json(path, state)
        status = engine.get_status(run_id, state_dir=self.state_dir)
        self.assertEqual(status["run_goal"], "Deliver across repos")
        self.assertEqual(status["goal"], "First slice")
        self.assertEqual(status["workspace"], "multi-repo (2 workdirs)")
        self.assertEqual(status["workspaces"], [str(self.repo_dir.resolve()), str(other.resolve())])
        self.assertEqual(status["metrics"]["wall_clock_seconds"], 120)
        self.assertEqual(status["metrics"]["sum_worker_elapsed_seconds"], 41)
        self.assertEqual(status["metrics"]["parallel_speedup"], 0.34)
        self.assertEqual(status["metrics"]["active_wall_seconds"], 32)
        self.assertEqual(status["metrics"]["active_parallel_speedup"], 1.28)
        meta_path = engine._run_dir(self.state_dir, run_id) / "run.json"
        meta = json.loads(meta_path.read_text())
        self.assertEqual(meta["run_goal"], "Deliver across repos")
        self.assertEqual(meta["workspaces"], status["workspaces"])
        # Recover actual workdirs and the goal when opening a pre-1.2.6 ledger.
        meta.pop("run_goal")
        meta.pop("workspaces")
        engine._atomic_write_json(meta_path, meta)
        filtered = engine.get_status(run_id, worker_name="a", state_dir=self.state_dir)
        self.assertEqual(filtered["run_goal"], "First slice")
        self.assertEqual(filtered["workspaces"], status["workspaces"])

        summary = self._cli("summary", "--run-id", run_id, "--markdown", "--no-diff")
        self.assertIn("Diff: skipped (--no-diff)", summary)
        self.assertIn("multi-repo (2 workdirs)", summary)
        self.assertIn("active speedup `1.28x`", summary)
        self.assertNotIn("Verdict", summary)
        self.assertNotIn("Owned / OOS", summary)
        full = self._cli("summary", "--run-id", run_id, "--markdown")
        self.assertIn("Owned / OOS", full)
        self.assertIn("`clean_to_accept`", full)

        path = engine._worker_dir(self.state_dir, run_id, "a") / "state.json"
        active = json.loads(path.read_text())
        active["status"] = "running"
        active["runner_pid"] = os.getpid()
        active["runner_identity"] = engine.process_identity(os.getpid())
        active["turns"].append({"turn": 3, "status": "running", "started_at": at(130)})
        engine._atomic_write_json(path, active)
        with patch.object(engine.time, "time", return_value=engine._parse_iso_ts(at(135))):
            metrics = engine.get_status(run_id, state_dir=self.state_dir)["metrics"]
        self.assertEqual(metrics["active_wall_seconds"], 37)
        self.assertEqual(metrics["active_parallel_speedup"], 1.24)
        self.assertEqual(metrics["wall_clock_seconds"], 135)

    def test_active_speedup_uses_only_valid_intervals_even_with_overlapping_turns(self) -> None:
        run_id = "intervals"
        engine._atomic_write_json(engine._run_dir(self.state_dir, run_id) / "run.json", {
            "run_id": run_id, "workers": ["only"], "workspace": str(self.repo_dir),
        })
        path = engine._worker_dir(self.state_dir, run_id, "only") / "state.json"
        turns = [
            {"started_at": "2026-11-28T00:00:00Z", "finished_at": "2026-11-28T00:00:10Z", "elapsed_seconds": 10},
            {"started_at": "2026-11-28T00:00:05Z", "finished_at": "2026-11-28T00:00:12Z", "elapsed_seconds": 7},
            {"started_at": "2026-11-28T00:00:20Z", "elapsed_seconds": 30},
            {"started_at": "2026-11-28T00:00:30Z", "finished_at": "invalid", "elapsed_seconds": 5},
            {"started_at": "2026-11-28T00:00:40Z", "finished_at": "2026-11-28T00:00:39Z", "elapsed_seconds": 5},
        ]
        engine._atomic_write_json(path, {"worker_name": "only", "status": "completed", "turns": turns})
        metrics = engine.get_status(run_id, state_dir=self.state_dir)["metrics"]
        self.assertEqual(metrics["sum_worker_elapsed_seconds"], 57)
        self.assertEqual(metrics["active_wall_seconds"], 12)
        self.assertEqual(metrics["active_parallel_speedup"], 1.0)
        engine._atomic_write_json(path, {"worker_name": "only", "status": "completed", "turns": turns[2:]})
        metrics = engine.get_status(run_id, state_dir=self.state_dir)["metrics"]
        self.assertEqual(metrics["active_wall_seconds"], 0)
        self.assertIsNone(metrics["active_parallel_speedup"])


    def test_wrap_contract_discloses_boundaries_only_for_sandboxed_local_macos(self) -> None:
        for platform, sandbox, expected in (
            ("darwin", "workspace-write", True),
            ("darwin", "read-only", True),
            ("darwin", "danger-full-access", False),
            ("linux", "workspace-write", False),
            ("linux", "read-only", False),
        ):
            for resume in (False, True):
                with self.subTest(platform=platform, sandbox=sandbox, resume=resume), patch.object(
                    engine.sys, "platform", platform,
                ):
                    result = engine.build_executor_prompt(
                        "Check", "worker", "run", None, "/work", ["tests"], sandbox,
                        is_resume=resume,
                    )
                    self.assertEqual("macOS seatbelt" in result, expected)
                    for marker in (
                        "loopback socket binds", "~/.cache", "in-memory/mock probes",
                        "file:<path>?mode=ro&immutable=1", "PRAGMA query_only=ON",
                    ):
                        self.assertEqual(marker in result, expected)
                    for marker in (
                        "existing usable interpreter", "Avoid creating temporary directories under /tmp",
                        "temp-directory-dependent, real-socket, or live checks",
                        "authorized writable verifier", "git merge-tree --write-tree", ".git/objects/", "exits 128",
                    ):
                        self.assertEqual(marker in result, expected and sandbox == "read-only")
                    for marker in (
                        "UV_NO_CACHE=1 UV_NO_SYNC=1", "a cache in /tmp", "live checks for the orchestrator",
                    ):
                        self.assertEqual(marker in result, expected and sandbox == "workspace-write")

        for worker, wrap in (("wrapped", True), ("raw", False)):
            with patch.object(engine.sys, "platform", "darwin"):
                engine.spawn_worker("Audit", str(self.repo_dir), worker, run_id="wrap", sandbox="read-only",
                                    wrap_contract=wrap, state_dir=self.state_dir)
            prompt_file = engine._worker_dir(self.state_dir, "wrap", worker) / "turn-1.prompt.txt"
            self.assertEqual("macOS seatbelt" in prompt_file.read_text(), wrap)
        engine.wait_workers("wrap", mode="all", state_dir=self.state_dir)

    def test_spawn_and_resume_write_mode_specific_macos_briefs(self) -> None:
        run_id = "sandbox-brief"
        for sandbox in ("read-only", "workspace-write"):
            # Omit the argument for workspace-write to exercise the default.
            spawn_options = {"sandbox": sandbox} if sandbox == "read-only" else {}
            with self.subTest(sandbox=sandbox), patch.object(engine.sys, "platform", "darwin"):
                engine.spawn_worker(
                    "Audit", str(self.repo_dir), sandbox, run_id=run_id, state_dir=self.state_dir, **spawn_options,
                )
                spawn_result = engine.wait_workers(
                    run_id, [sandbox], mode="all", timeout_seconds=5, state_dir=self.state_dir,
                )
                self.assertEqual(spawn_result["workers"][0]["status"], "completed")
                engine.resume_worker(run_id, sandbox, "Verify again", state_dir=self.state_dir)
                resume_result = engine.wait_workers(
                    run_id, [sandbox], mode="all", timeout_seconds=5, state_dir=self.state_dir,
                )
                self.assertEqual(resume_result["workers"][0]["status"], "completed")

                worker_dir = engine._worker_dir(self.state_dir, run_id, sandbox)
                for turn in (1, 2):
                    with self.subTest(turn=turn):
                        brief = (worker_dir / f"turn-{turn}.prompt.txt").read_text(encoding="utf-8")
                        self.assertIn("in-memory/mock probes", brief)
                        if sandbox == "read-only":
                            self.assertNotIn("UV_NO_CACHE", brief)
                            self.assertNotIn("a cache in /tmp", brief)
                            self.assertIn("Avoid creating temporary directories under /tmp", brief)
                            self.assertIn("authorized writable verifier", brief)
                        else:
                            self.assertIn("UV_NO_CACHE=1 UV_NO_SYNC=1 or a cache in /tmp", brief)
                            self.assertNotIn("authorized writable verifier", brief)

    def test_review_manifest_pins_spawn_base_and_reads_live_commit(self) -> None:
        run_id = "review"
        subdir = self.repo_dir / "src"
        subdir.mkdir()
        for name, sandbox in (("writer", "workspace-write"), ("reader", "read-only"), ("bad-base", "workspace-write")):
            engine.spawn_worker("Audit", str(subdir), name, run_id=run_id, sandbox=sandbox, allow_overlap=True,
                                state_dir=self.state_dir)
        engine.wait_workers(run_id, mode="all", state_dir=self.state_dir)
        git_env = {
            **os.environ, "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com",
        }
        def git(*args):
            return subprocess.check_output(["git", "-C", str(self.repo_dir), *args], env=git_env, text=True).strip()

        base = git("rev-parse", "HEAD")
        branch = git("branch", "--show-current")
        (subdir / "feature name.py").write_text("VALUE = 1\n")
        git("add", "src/feature name.py")
        head = git("commit-tree", git("write-tree"), "-p", base, "-m", "Fixture commit")
        git("update-ref", "HEAD", head, base)
        (subdir / "uncommitted.py").write_text("VALUE = 2\n")
        writer_path = engine._worker_dir(self.state_dir, run_id, "writer") / "state.json"
        bad_path = engine._worker_dir(self.state_dir, run_id, "bad-base") / "state.json"
        bad = json.loads(bad_path.read_text())
        bad["git_base_sha"] = "1" * 40
        engine._atomic_write_json(bad_path, bad)
        ledger_paths = [writer_path, bad_path, engine._run_dir(self.state_dir, run_id) / "run.json"]
        before = [path.read_bytes() for path in ledger_paths]
        manifest = json.loads(self._cli("review-manifest", "--run-id", run_id))
        self.assertEqual(manifest["workers"], [{
            "worker_name": "writer", "workdir": str(subdir.resolve()), "branch": branch,
            "git_base_sha": base, "git_head_sha": head, "changed_files": ["src/feature name.py"],
        }])
        self.assertEqual([w["worker_name"] for w in manifest["unavailable"]], ["bad-base"])
        self.assertRegex(base, r"^[0-9a-f]{40}$")
        self.assertRegex(head, r"^[0-9a-f]{40}$")
        self.assertNotEqual(base, head)
        markdown = self._cli("review-manifest", "--run-id", run_id, "--markdown")
        for marker in (head, base, branch, "src/feature name.py", "Unavailable for `bad-base`"):
            self.assertIn(marker, markdown)
        self.assertNotIn("uncommitted.py", markdown)
        self.assertEqual([path.read_bytes() for path in ledger_paths], before)
        self.assertEqual(git("rev-parse", "HEAD"), head)

    def test_external_probe_workers_have_pending_verdict_and_genuine_failures_still_win(self) -> None:
        run_id = "rollout"
        non_git = self.root / "system"
        non_git.mkdir()
        self._mcp("sol_spawn", run_id=run_id, worker_name="rollout", workdir=str(non_git),
                  prompt="Read back system", verification_mode="external_probe")
        self._cli("spawn", "--run-id", run_id, "--worker", "code", "--workdir", str(self.repo_dir),
                  "--prompt", "Audit", "--verification-mode", "git")
        engine.wait_workers(run_id, mode="all", state_dir=self.state_dir)
        diff = json.loads(self._mcp("sol_diff", run_id=run_id, include_patches=False))
        self.assertEqual(diff["external_probe_workers"], ["rollout"])
        self.assertEqual(diff["unverified_workers"], [])
        self.assertEqual(diff["verdict"], "external_probe_required")
        self.assertEqual(diff["workers"][0]["verification_mode"], "external_probe")
        self.assertFalse(diff["workers"][0]["diff_available"])
        self.assertTrue(diff["workers"][1]["diff_available"])

        self._mcp("sol_spawn", run_id=run_id, worker_name="default", workdir=str(non_git), prompt="Audit")
        engine.wait_workers(run_id, mode="all", state_dir=self.state_dir)
        diff = engine.diff_run(run_id, state_dir=self.state_dir)
        self.assertEqual(diff["external_probe_workers"], ["rollout"])
        self.assertEqual(diff["unverified_workers"], ["default"])
        self.assertEqual(diff["verdict"], "diff_unverified")
        invalid = mcp_server._execute_tool(1, "sol_spawn", {
            "prompt": "Audit", "worker_name": "invalid", "workdir": str(non_git), "verification_mode": "skip",
        }, self.state_dir)
        self.assertTrue(invalid["result"]["isError"])
        self.assertIn("verification_mode", invalid["result"]["content"][0]["text"])


    def test_diff_and_manifest_resolve_engine_helpers_at_call_time(self) -> None:
        base, head = "1" * 40, "2" * 40
        state = {"worker_name": "worker", "status": "completed", "workdir": str(self.repo_dir), "git_base_sha": base}
        with (patch.object(engine, "_reconcile_worker", return_value=state),
              patch.object(engine, "_git_probe", return_value={"is_git_repo": False}) as probe,
              patch.object(engine, "_read_json", return_value={"workers": ["worker"]}) as read):
            self.assertFalse(engine.diff_worker("seams", "worker", state_dir=self.state_dir)["is_git_repo"])
            self.assertEqual(engine.diff_run("seams", state_dir=self.state_dir)["summary"], {"completed": 1})
        self.assertEqual(probe.call_count, 2)
        read.assert_any_call(engine._run_dir(self.state_dir, "seams") / "run.json")

        manifest_response = {"git_head_sha": head, "branch": "seam", "changed_files": ["verified.py"]}
        with (patch.object(engine, "_read_json", side_effect=[{"workers": ["worker"]}, state]),
              patch.object(engine, "_local_review_commits", return_value=manifest_response) as review):
            manifest = engine.review_manifest("seams", state_dir=self.state_dir)
        review.assert_called_once_with(str(self.repo_dir), base)
        self.assertEqual(manifest["workers"][0]["git_head_sha"], head)
        self.assertEqual(manifest["workers"][0]["changed_files"], ["verified.py"])

        (self.repo_dir / "README.md").write_text("dirty\n", encoding="utf-8")
        with patch.object(engine, "_read_index_shas", return_value={"README.md": base}) as read_index:
            snapshot = engine._capture_dirty_snapshot(self.repo_dir)
        read_index.assert_called_once_with(self.repo_dir)
        self.assertIn("README.md", snapshot)

    def test_headless_env_scrubs_keys_even_with_overrides(self) -> None:
        with patch.dict(os.environ, {"OPENAI_API_KEY": "parent", "CODEX_API_KEY": "parent"}):
            env = engine._sanitized_child_env({
                "SOL_ORCHESTRATOR_WORKER": "1", "OPENAI_API_KEY": "override", "CODEX_API_KEY": "override",
            })
            self.assertEqual(os.environ["OPENAI_API_KEY"], "parent")
        self.assertEqual(env["SOL_ORCHESTRATOR_WORKER"], "1")
        self.assertNotIn("OPENAI_API_KEY", env)
        self.assertNotIn("CODEX_API_KEY", env)

    def test_post_turn_timeout_preservation_and_reset(self) -> None:
        cases = (
            ("normal", "", 1, 5, "completed", False),
            ("hook", "HANG CLOSE_STDOUT", 0.02, 5, "completed", True),
            ("overall", "HANG FILE_MESSAGE", 10, 1, "completed", True),
            ("no-message", "HANG NO_MESSAGE", 0.02, 5, "timeout", False),
            ("reset", "RESET_TURN HANG", 0.02, 1, "timeout", False),
        )
        for name, scenario, grace, budget, expected_status, preserved in cases:
            with self.subTest(scenario=name):
                with patch.object(engine, "_launch_runner", return_value=(os.getpid(), None)):
                    spawned = engine.spawn_worker(
                        f"ACTION:SOL_V140 {scenario}", str(self.repo_dir), name, run_id="hooks",
                        sandbox="read-only", quota_role="reviewer", timeout_seconds=budget, state_dir=self.state_dir,
                    )
                with patch.object(engine, "POST_TURN_HOOK_GRACE_SECONDS", grace), patch.object(engine.signal, "signal"):
                    self.assertEqual(engine._run_turn_entry(self.state_dir, "hooks", name, 1, budget), 0)
                state = engine._read_json(Path(spawned["state_file"]))
                latest = state["turns"][-1]
                self.assertEqual(state["status"], expected_status)
                self.assertEqual(state["post_turn_hook_timeout"], preserved)
                self.assertEqual(latest["post_turn_hook_timeout"], preserved)
                self.assertEqual(latest["usage"], None if name == "reset" else {"input_tokens": 13, "output_tokens": 8})
                if expected_status == "completed":
                    self.assertIsNone(state["error"])
                    self.assertIsNone(state["error_class"])
                    report = json.loads(Path(latest["last_message_file"]).read_text(encoding="utf-8"))
                    self.assertEqual(report["env"], {
                        "SOL_ORCHESTRATOR_WORKER": "1", "SOL_RUN_ID": "hooks", "SOL_WORKER_NAME": name,
                        "SOL_WORKER_SANDBOX": "read-only", "SOL_WORKER_ROLE": "reviewer", "SOL_TURN": "1",
                    })
                    if name == "hook":
                        self.assertLess(latest["elapsed_seconds"], budget)
                else:
                    self.assertEqual(state["error_class"], "timeout")
                    self.assertNotIn("codex_mcp_startup", state["error"])
                if name == "reset":
                    self.assertIn("after 1s", state["error"])
                    self.assertIn("running cmd: run pending tests (events=5, idle=", state["error"])
                if name == "no-message":
                    self.assertIn("last event: turn.completed", state["error"])

        full = engine.get_status("hooks", "hook", state_dir=self.state_dir)["workers"][0]
        compact = engine.get_status("hooks", "hook", compact=True, state_dir=self.state_dir)["workers"][0]
        waited = engine.wait_workers(
            "hooks", ["hook"], summary=True, only_running=True, state_dir=self.state_dir,
        )["workers"][0]
        for row in (full["latest_turn"], compact, waited):
            self.assertIs(row["post_turn_hook_timeout"], True)
            self.assertEqual(row["event_count"], 3)
            self.assertIsInstance(row["seconds_since_last_event"], float)
        self.assertEqual(waited["next_action"], "verify-diff")
        self.assertEqual(waited["worker_report"], full["last_message"])

    def test_cancel_after_completed_event_wins_over_late_terminal_write(self) -> None:
        runner_pid = 424242
        runner_identity = "fixture-runner"
        with patch.object(engine, "_launch_runner", return_value=(runner_pid, runner_identity)):
            spawned = engine.spawn_worker(
                "ACTION:SOL_V140 HANG", str(self.repo_dir), "worker", run_id="cancel-finalize", state_dir=self.state_dir,
            )
        state_path = Path(spawned["state_file"])
        signalled = threading.Event()
        exited = threading.Event()
        results = []
        terminate_pgrp = engine._terminate_pgrp
        process_identity = engine.process_identity

        def recorded_identity(pid):
            if pid == runner_pid:
                return None if exited.is_set() else runner_identity
            return process_identity(pid)

        def terminate(pid):
            if pid == runner_pid:
                pending = engine._read_json(state_path)
                self.assertEqual(pending["status"], "running")
                self.assertEqual(pending["turns"][0]["status"], "running")
                self.assertIs(pending["cancel_requested"], True)
                self.assertIs(pending["turns"][0]["cancel_requested"], True)
                self.assertEqual(pending["cancel_requested_at"], pending["turns"][0]["cancel_requested_at"])
                self.assertIsNotNone(engine._parse_iso_ts(pending["cancel_requested_at"]))
                signalled.set()
                self.assertTrue(exited.wait(8))
            else:
                terminate_pgrp(pid)

        canceller = threading.Thread(
            target=lambda: results.append(engine.cancel_worker("cancel-finalize", "worker", self.state_dir)),
            daemon=True,
        )

        def cancel_before_final_write(workdir):
            pending = engine._read_json(state_path)
            event_path = Path(pending["turns"][0]["events_file"])
            self.assertIs(engine.summarize_jsonl_activity(event_path)["turn_completed_seen"], True)
            canceller.start()
            self.assertTrue(signalled.wait(5))
            return {"is_git_repo": False}

        with (patch.object(engine.signal, "signal"), patch.object(engine, "POST_TURN_HOOK_GRACE_SECONDS", 0.02),
              patch.object(engine, "process_identity", side_effect=recorded_identity),
              patch.object(engine, "_terminate_pgrp", side_effect=terminate),
              patch.object(engine, "_git_probe", side_effect=cancel_before_final_write)):
            try:
                self.assertEqual(engine._run_turn_entry(self.state_dir, "cancel-finalize", "worker", 1, 5), 0)
                pending = engine._read_json(state_path)
                self.assertEqual(pending["status"], "running")
                self.assertEqual(pending["runner_pid"], runner_pid)
                self.assertFalse(pending["post_turn_hook_timeout"])
                running = engine.list_runs(only_running=True, state_dir=self.state_dir)
                self.assertEqual(running["active_worker_count"], 1)
                wait = engine.wait_workers("cancel-finalize", timeout_seconds=1, state_dir=self.state_dir, summary=True)
                self.assertTrue(wait["timed_out"])
                self.assertEqual(wait["workers"][0]["next_action"], "wait")
            finally:
                exited.set()
                if canceller.ident is not None:
                    canceller.join(5)
        self.assertFalse(canceller.is_alive())
        self.assertEqual(results[0]["status"], "cancelled")
        worker = engine._read_json(state_path)
        self.assertEqual(worker["status"], "cancelled")
        self.assertEqual(worker["error_class"], "cancelled")
        self.assertFalse(worker["post_turn_hook_timeout"])
        self.assertFalse(worker["turns"][0]["post_turn_hook_timeout"])
        self.assertIsNone(worker["runner_pid"])
        settled = engine.wait_workers("cancel-finalize", state_dir=self.state_dir, summary=True)
        self.assertFalse(settled["timed_out"])
        self.assertEqual(settled["workers"][0]["status"], "cancelled")

    def test_reconcile_confirms_cancel_if_canceller_did_not_commit(self) -> None:
        path = self._write_run_record("abandoned-cancel", "running")
        state = engine._read_json(path)
        state["turns"][0]["cancel_requested"] = True
        engine._atomic_write_json(path, state)
        result = engine.get_status("abandoned-cancel", state_dir=self.state_dir)["workers"][0]
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(result["error_class"], "cancelled")

    def test_completed_inner_turn_prefers_current_jsonl_over_stale_file(self) -> None:
        cases = (("empty", "", None), ("second-jsonl", "SECOND_JSONL", "SECOND"),
                 ("delayed-first-file", "DELAY_FIRST_FILE", None))
        for name, suffix, expected in cases:
            with self.subTest(name=name), patch.object(engine, "_launch_runner", return_value=(os.getpid(), None)):
                spawned = engine.spawn_worker(
                    f"ACTION:SOL_V140 TWO_INNER {suffix}", str(self.repo_dir), name, run_id="inner-turn",
                    sandbox="read-only", state_dir=self.state_dir,
                )
                with (patch.object(engine, "POST_TURN_HOOK_GRACE_SECONDS", 0.02),
                      patch.object(engine.signal, "signal")):
                    self.assertEqual(engine._run_turn_entry(self.state_dir, "inner-turn", name, 1, 5), 0)
                state = engine._read_json(Path(spawned["state_file"]))
                turn = state["turns"][0]
                summary = engine.summarize_jsonl_activity(Path(turn["events_file"]))
                self.assertEqual(summary["turn_started_count"], 2)
                self.assertEqual(summary["latest_turn_started_event"], 5)
                self.assertTrue(summary["turn_completed_seen"])
                report_path = Path(turn["last_message_file"])
                if expected:
                    self.assertEqual(state["status"], "completed")
                    self.assertTrue(state["post_turn_hook_timeout"])
                    self.assertEqual(report_path.read_text(encoding="utf-8"), expected)
                    self.assertEqual(turn["usage"], {"input_tokens": 2})
                else:
                    self.assertEqual(state["status"], "timeout")
                    self.assertFalse(state["post_turn_hook_timeout"])
                    self.assertFalse(report_path.exists())
                worker = engine.get_status("inner-turn", name, state_dir=self.state_dir)["workers"][0]
                self.assertEqual(worker["last_message"], expected)
                # Status must make the right selection independently of runner cleanup.
                report_path.write_text("FIRST", encoding="utf-8")
                worker = engine.get_status("inner-turn", name, state_dir=self.state_dir)["workers"][0]
                self.assertEqual(worker["last_message"], "SECOND" if name == "second-jsonl" else None)

    def test_single_inner_turn_keeps_file_only_answer(self) -> None:
        with patch.object(engine, "_launch_runner", return_value=(os.getpid(), None)):
            spawned = engine.spawn_worker(
                "ACTION:SOL_V140 HANG FILE_MESSAGE SINGLE_FILE", str(self.repo_dir), "worker", run_id="file-only",
                sandbox="read-only", state_dir=self.state_dir,
            )
        with patch.object(engine, "POST_TURN_HOOK_GRACE_SECONDS", 0.02), patch.object(engine.signal, "signal"):
            self.assertEqual(engine._run_turn_entry(self.state_dir, "file-only", "worker", 1, 5), 0)
        state = engine._read_json(Path(spawned["state_file"]))
        turn = state["turns"][0]
        summary = engine.summarize_jsonl_activity(Path(turn["events_file"]))
        self.assertEqual(summary["turn_started_count"], 1)
        self.assertIsNone(summary["last_agent_message"])
        self.assertEqual(state["status"], "completed")
        self.assertTrue(state["post_turn_hook_timeout"])
        worker = engine.get_status("file-only", state_dir=self.state_dir)["workers"][0]
        file_answer = Path(turn["last_message_file"]).read_text(encoding="utf-8")
        self.assertEqual(worker["last_message"], file_answer)
        self.assertEqual(json.loads(file_answer)["env"]["SOL_RUN_ID"], "file-only")

    def test_hook_timeout_requires_fresh_output_for_current_turn(self) -> None:
        for name, prompt in (("empty-next", "EMPTY_NEXT"), ("stale-output", "NO_MESSAGE EXPECT_CLEAN_OUTPUT")):
            with self.subTest(name=name):
                with patch.object(engine, "_launch_runner", return_value=(os.getpid(), None)):
                    spawned = engine.spawn_worker(
                        f"ACTION:SOL_V140 HANG {prompt}", str(self.repo_dir), name, run_id="fresh-output",
                        sandbox="read-only", state_dir=self.state_dir,
                    )
                state_path = Path(spawned["state_file"])
                turn = engine._read_json(state_path)["turns"][0]
                last_message = Path(turn["last_message_file"])
                if name == "stale-output":
                    last_message.write_text("Answer from an earlier invocation", encoding="utf-8")
                with patch.object(engine, "POST_TURN_HOOK_GRACE_SECONDS", 0.02), patch.object(engine.signal, "signal"):
                    self.assertEqual(engine._run_turn_entry(self.state_dir, "fresh-output", name, 1, 5), 0)
                summary = engine.summarize_jsonl_activity(Path(turn["events_file"]))
                self.assertTrue(summary["turn_completed_seen"])
                self.assertIsNone(summary["last_agent_message"])
                if name == "empty-next":
                    self.assertIsNone(summary["usage"])
                worker = engine._read_json(state_path)
                self.assertEqual(worker["status"], "timeout")
                self.assertFalse(worker["post_turn_hook_timeout"])
                self.assertFalse(last_message.exists())

    def test_jsonl_active_command_completion_reset_and_cache(self) -> None:
        path = self.root / "events.jsonl"
        long_command = "command " * 30
        def append(event_type, **data):
            with path.open("a", encoding="utf-8") as log:
                log.write(json.dumps({"type": event_type, **data}) + "\n")
        self.assertIsNone(engine.summarize_jsonl_activity(path)["last_event_mtime_ns"])
        append("item.started", item={"type": "command_execution", "id": "a", "command": "older command"})
        append("item.started", item={"type": "command_execution", "id": "b", "command": long_command})
        activity = engine.summarize_jsonl_activity(path)
        self.assertEqual(activity["last_active_command"], long_command[:160])
        self.assertEqual(activity["last_event_mtime_ns"], path.stat().st_mtime_ns)
        activity["recent_events"].clear()
        cached = engine.summarize_jsonl_activity(path)
        self.assertEqual(len(cached["recent_events"]), 2)
        self.assertEqual(cached["last_active_command"], long_command[:160])
        append("item.completed", item={"id": "b"})
        self.assertEqual(engine.summarize_jsonl_activity(path)["last_active_command"], "older command")
        append("item.completed", item={"type": "command_execution", "id": "a"})
        for reset_event in ("turn.started", "item.started", "turn.failed"):
            append("turn.completed", usage={"input_tokens": 1})
            append("item.completed", item={"type": "agent_message", "text": "result"})
            self.assertIs(engine.summarize_jsonl_activity(path)["turn_completed_seen"], True)
            append(reset_event)
            self.assertIs(engine.summarize_jsonl_activity(path)["turn_completed_seen"], False)
        self.assertIsNone(engine.summarize_jsonl_activity(path)["last_active_command"])
        for end_event in ("turn.started", "turn.completed", "turn.failed"):
            append("item.started", item={"type": "command_execution", "id": "cmd", "command": "running"})
            self.assertEqual(engine.summarize_jsonl_activity(path)["last_active_command"], "running")
            append(end_event)
            self.assertIsNone(engine.summarize_jsonl_activity(path)["last_active_command"])

    def test_disable_mcp_config_discovery_on_both_parsers(self) -> None:
        home = Path(os.environ["CODEX_HOME"])
        base = ["-c", "features.apps=false"]
        self.assertEqual(engine._discover_disable_mcp_config_overrides(), base)
        home.mkdir()
        config = home / "config.toml"
        config.write_text(textwrap.dedent("""
            [mcp_servers.kimi-cu]
            command = "kimi"
            ["mcp_servers"."my-server"] # quoted keys
            enabled = true
            [mcp_servers.disabled]
            enabled = false # already disabled
            [mcp_servers."invalid.name"]
            command = "ignored"
            [plugins."libtv@libtv"]
            enabled = true
            [plugins.'my.tool@external']
            [plugins."documents@openai-primary-runtime"]
            [plugins."bundled@openai-bundled"]
            [plugins."already-off@external"]
            enabled = false
            [other]
            enabled = false
        """), encoding="utf-8")
        expected = base + [
            "-c", "mcp_servers.kimi-cu.enabled=false",
            "-c", "mcp_servers.my-server.enabled=false",
            "-c", 'plugins={"libtv@libtv"={enabled=false},"my.tool@external"={enabled=false}}',
        ]
        self.assertEqual(engine._discover_disable_mcp_config_overrides(home), expected)
        with patch.object(sol_jsonl, "tomllib", None):
            self.assertEqual(engine._discover_disable_mcp_config_overrides(), expected)
        with patch.object(Path, "read_text", side_effect=PermissionError):
            self.assertEqual(engine._discover_disable_mcp_config_overrides(home), base)

    def test_plugin_override_preserves_full_dotted_ids_in_inline_table(self) -> None:
        home = Path(os.environ["CODEX_HOME"])
        home.mkdir()
        (home / "config.toml").write_text(
            '[plugins."example.tool@vendor"]\nenabled = true\n'
            '[plugins."second@vendor"]\nenabled = true\n'
            '[plugins."keep@openai-bundled"]\nenabled = true\n',
            encoding="utf-8",
        )
        args = engine._discover_disable_mcp_config_overrides(home)
        overrides = [arg for arg in args if arg.startswith("plugins")]
        self.assertEqual(len(overrides), 1)
        self.assertTrue(overrides[0].startswith("plugins="))
        self.assertEqual(sol_toml.parse_config(overrides[0])["plugins"], {
            "example.tool@vendor": {"enabled": False},
            "second@vendor": {"enabled": False},
        })

    def test_public_readmes_route_installation_through_the_host_check(self) -> None:
        repo = SKILL_DIR.parent
        if not (repo / ".claude-plugin/marketplace.json").is_file():
            self.skipTest("Marketplace README coverage requires a repository checkout.")
        entry = "### **sol-orchestrator** - "
        route = "./sol-orchestrator/SKILL.md#check-the-host-first"
        skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        self.assertLess(skill.index("## Check the host first"), skill.index("## Quick Setup"))
        for name in ("README.md", "README.zh-CN.md"):
            with self.subTest(document=name):
                readme = (repo / name).read_text(encoding="utf-8")
                self.assertIn(entry, readme)
                setup, catalog = readme.split(entry, 1)
                self.assertIn(route, setup)
                self.assertIn(route, catalog.split("\n### ", 1)[0])
                self.assertNotIn("plugin install sol-orchestrator@daymade-skills", readme)
                self.assertNotIn("./sol-orchestrator/SKILL.md#quick-setup", readme)

    def test_fallback_toml_dotted_keys_multiline_values_and_invalid_input(self) -> None:
        home = Path(os.environ["CODEX_HOME"])
        home.mkdir()
        config = home / "config.toml"
        valid = (
            'mcp_servers.anydo.command = "anydo"\n'
            'mcp_servers.disabled.enabled = false\n'
            'description = """\n[mcp_servers.fake-basic]\nenabled = true\n"""\n'
            "literal = '''\n[mcp_servers.fake-literal]\nenabled = true\n'''\n"
            '[mcp_servers.anydo.env]\nenabled = false\nURL = "https://example.invalid"\n'
            '[mcp_servers.nested-only.env]\nTOKEN = "fixture"\n'
            '[plugins."external@vendor"]\nenabled = true\n'
        )
        base = ["-c", "features.apps=false"]
        expected = base + [
            "-c", "mcp_servers.anydo.enabled=false", "-c", "mcp_servers.nested-only.enabled=false",
            "-c", 'plugins={"external@vendor"={enabled=false}}',
        ]
        config.write_text(valid, encoding="utf-8")
        self.assertEqual(engine._discover_disable_mcp_config_overrides(home), expected)
        with patch.object(sol_jsonl, "tomllib", None):
            self.assertEqual(engine._discover_disable_mcp_config_overrides(home), expected)
            for broken in ('[mcp_servers.bad\n', '[mcp_servers.bad name]\n',
                           'bad = "unterminated\n', "bad = '''unterminated\n",
                           'bad = [1, 2\n', 'bad = { x = "y"\n', 'bad = arbitrary\n'):
                with self.subTest(broken=broken):
                    config.write_text(valid + broken, encoding="utf-8")
                    self.assertEqual(engine._discover_disable_mcp_config_overrides(home), base)

    def test_disable_mcp_defaults_override_and_resume_through_cli_and_mcp(self) -> None:
        home = Path(os.environ["CODEX_HOME"])
        home.mkdir()
        (home / "config.toml").write_text("[mcp_servers.kimi-cu]\ncommand='kimi'\n", encoding="utf-8")
        for sandbox, expected in (("read-only", True), ("workspace-write", True), ("danger-full-access", False)):
            with self.subTest(sandbox=sandbox), patch.object(engine, "_launch_runner", return_value=(os.getpid(), None)):
                result = engine.spawn_worker(
                    "Audit", str(self.repo_dir), "worker", run_id=sandbox, sandbox=sandbox,
                    allow_overlap=True, state_dir=self.state_dir,
                )
                self.assertIs(result["disable_mcp"], expected)
                self.assertIs(engine._read_json(Path(result["state_file"]))["disable_mcp"], expected)
        for flag, enabled in (("--enable-mcp", False), ("--disable-mcp", True)):
            sandbox = "danger-full-access" if enabled else "read-only"
            with self.subTest(flag=flag):
                result = json.loads(self._cli(
                    "spawn", "--run-id", "override", "--worker", flag[2:], "--workdir", str(self.repo_dir),
                    "--sandbox", sandbox, flag, "--allow-overlap", "--prompt", "ACTION:SOL_V140",
                ))
                self.assertIs(result["disable_mcp"], enabled)
                self.assertIs(engine._read_json(Path(result["state_file"]))["disable_mcp"], enabled)
                engine.wait_workers("override", [flag[2:]], mode="all", timeout_seconds=5, state_dir=self.state_dir)
                resumed = json.loads(self._cli(
                    "resume", "--run-id", "override", "--worker", flag[2:], "--allow-overlap",
                    "--prompt", "ACTION:SOL_V140",
                ))
                self.assertEqual(resumed["turn"], 2)
                row = engine.wait_workers(
                    "override", [flag[2:]], mode="all", timeout_seconds=5, state_dir=self.state_dir,
                )["workers"][0]
                self.assertEqual(row["status"], "completed")
                status = json.loads(row["last_message"])
                self.assertEqual(status["env"]["SOL_TURN"], "2")
                self.assertEqual(status["argv"][:2], ["exec", "resume"])
                self.assertEqual("features.apps=false" in status["argv"], enabled)
                self.assertEqual("mcp_servers.kimi-cu.enabled=false" in status["argv"], enabled)
                first = engine._read_json(Path(result["state_file"]))["turns"][0]
                self.assertEqual(
                    "features.apps=false" in json.loads(Path(first["last_message_file"]).read_text())["argv"], enabled,
                )
    def test_timeout_details_and_transient_failure_classes(self) -> None:
        noisy = (
            "2026-12-03T00:00:00.1Z WARN codex_mcp_startup: MCP server unavailable\n"
            "2026-12-03T00:00:00.2Z ERROR rmcp::transport::worker: transport closed\n"
            "2026-12-03T00:00:00.3Z ERROR codex_skills_extension::loader::host: skills scan reached its traversal limit\n"
        )
        activity = {
            "event_count": 8, "recent_events": ["turn.started"], "last_active_command": "run tests",
            "error_messages": ["older event error", "latest event error"],
        }
        self.assertEqual(engine._format_timeout_detail(activity, noisy, 2.3), "latest event error")
        activity.pop("error_messages")
        self.assertEqual(engine._format_timeout_detail(activity, noisy, 2.3), "running cmd: run tests (events=8, idle=2.3s)")
        activity.pop("last_active_command")
        self.assertEqual(engine._format_timeout_detail(activity, noisy, 2.3), "last event: turn.started (events=8, idle=2.3s)")
        self.assertEqual(sol_jsonl._filter_mcp_stderr_noise(noisy + "real message\n"), "real message")
        self.assertEqual(engine._format_timeout_detail({}, noisy), "")
        self.assertEqual(engine._format_timeout_detail({}, noisy + "a" * 500), "a" * 300)
        actionable = "ERROR disk is full writing codex_mcp_startup logs"
        loader_error = "ERROR codex_skills_extension::loader::host: cannot write cache"
        self.assertEqual(sol_jsonl._filter_mcp_stderr_noise(noisy + actionable + "\n" + loader_error),
                         actionable + "\n" + loader_error)
        self.assertEqual(engine._format_timeout_detail(activity, noisy + actionable, 2.3),
                         f"last event: turn.started (events=8, idle=2.3s); stderr: {actionable}")
        config_error = "ERROR codex_mcp_startup: failed reading user config: permission denied"
        auth_noise = (
            "2026-12-03T00:00:00Z WARN codex_mcp_startup: MCP startup incomplete (server: sample)\n"
            "ERROR codex_mcp_startup: MCP client for sample failed to start: Authentication required\n"
            "WARN codex_mcp_startup: OAuth token expired for sample\n"
        )
        self.assertEqual(sol_jsonl._filter_mcp_stderr_noise(auth_noise + config_error), config_error)
        self.assertEqual(engine._format_timeout_detail(activity, auth_noise + config_error, 2.3),
                         f"last event: turn.started (events=8, idle=2.3s); stderr: {config_error}")
        for msg, expected in (
            ("workspace routing discovery timed out", "network_error"),
            ("workspace routing discovery failed", "network_error"),
            ("error sending request to upstream", "network_error"),
            ("stream disconnected", "network_error"),
            ("Selected model is at capacity", "quota_limit"),
            ("The model is at capacity", "quota_limit"),
        ):
            with self.subTest(message=msg):
                self.assertEqual(engine.classify_failure(1, "", [msg]), expected)

    def test_timeout_detail_keeps_client_config_and_tls_errors(self) -> None:
        prefix = "ERROR codex_mcp_startup: MCP client for demo failed to start: "
        benign = "\n".join(prefix + reason for reason in (
            "OAuth token expired", "MCP startup timed out", "timed out while handshaking", "transport closed",
            "channel closed", "connection refused (os error 61)",
        ))
        activity = {"event_count": 1, "recent_events": ["turn.started"]}
        self.assertEqual(engine._format_timeout_detail(activity, benign), "last event: turn.started (events=1)")
        for reason in ("invalid TOML configuration", "failed TLS certificate verification",
                       "handshaking with MCP server failed: x509 certificate expired", "unexpected protocol reply"):
            with self.subTest(reason=reason):
                actionable = prefix + reason
                self.assertEqual(engine._format_timeout_detail(activity, f"{benign}\n{actionable}"),
                                 f"last event: turn.started (events=1); stderr: {actionable}")

    def test_progress_diagnostics_use_mtime_and_terminal_time(self) -> None:
        state_path = self._write_run_record("progress", "running", pid=os.getpid())
        path = state_path.with_name("events.jsonl")
        path.write_text(json.dumps({"type": "item.started", "item": {
            "type": "command_execution", "id": "cmd", "command": "uv run test",
        }}) + "\n")
        os.utime(path, (100, 100.25))
        state = engine._read_json(state_path)
        state["turns"][0]["events_file"] = str(path)
        engine._atomic_write_json(state_path, state)
        with patch.object(engine.time, "time", return_value=110.5):
            row = engine.get_status("progress", compact=True, state_dir=self.state_dir)["workers"][0]
        self.assertEqual(row["event_count"], 1)
        self.assertEqual(row["seconds_since_last_event"], 10.2)
        self.assertEqual(row["last_active_command"], "uv run test")
        state["status"] = "timeout"
        state["turns"][0].update(status="timeout", finished_at="1970-01-01T00:01:42Z")
        engine._atomic_write_json(state_path, state)
        waited = engine.wait_workers(
            "progress", summary=True, only_running=True, state_dir=self.state_dir,
        )["workers"][0]
        self.assertEqual(waited["seconds_since_last_event"], 1.8)
        self.assertEqual(waited["event_count"], 1)
        self.assertEqual(waited["last_active_command"], "uv run test")
        path.write_text("", encoding="utf-8")
        row = engine.get_status("progress", compact=True, state_dir=self.state_dir)["workers"][0]
        self.assertEqual(row["event_count"], 0)
        self.assertIsNone(row["seconds_since_last_event"])
        path.unlink()
        row = engine.get_status("progress", compact=True, state_dir=self.state_dir)["workers"][0]
        self.assertEqual(row["event_count"], 0)
        self.assertIsNone(row["seconds_since_last_event"])
        self.assertNotIn("last_active_command", row)

    def _write_run_record(self, run_id, status, *, updated_at="2026-01-01T00:00:00Z", pid=None, backend="codex-cli"):
        run_dir = engine._run_dir(self.state_dir, run_id)
        state_path = run_dir / "workers" / "worker" / "state.json"
        with engine._run_lock(run_dir):
            engine._atomic_write_json(run_dir / "run.json", {"run_id": run_id, "workers": ["worker"], "updated_at": updated_at})
            engine._atomic_write_json(state_path, {
                "worker_name": "worker", "status": status, "runner_pid": pid, "backend": backend,
                "turns": [{"turn": 1, "status": status}],
            })
        timestamp = engine._parse_iso_ts(updated_at)
        os.utime(run_dir, (timestamp, timestamp))
        return state_path

    def test_pid_reuse_in_the_ledger_does_not_signal_replacement(self) -> None:
        runner_pid, child_pid = 42421, 42422
        path = self._write_run_record("reused-pids", "running", pid=runner_pid)
        state = engine._read_json(path)
        state.update(runner_identity="original-runner", codex_pid=child_pid, codex_identity="original-child")
        engine._atomic_write_json(path, state)

        with (patch.object(engine, "process_identity", return_value="replacement"),
              patch.object(engine, "_pid_alive", return_value=True),
              patch.object(engine, "_terminate_pgrp") as terminate,
              patch.object(engine, "_kill_pgrp") as kill):
            result = engine.cancel_worker("reused-pids", "worker", state_dir=self.state_dir)

        terminate.assert_not_called()
        kill.assert_not_called()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(engine._read_json(path)["error_class"], "runner_exited_unexpectedly")

    def test_cancel_rechecks_process_identity_before_escalating(self) -> None:
        pid = 42421
        path = self._write_run_record("cancel-escalation", "running", pid=pid)
        state = engine._read_json(path)
        state["runner_identity"] = "original"
        engine._atomic_write_json(path, state)

        with (patch.object(engine, "process_identity", return_value="original") as identity,
              patch.object(engine, "_terminate_pgrp") as terminate,
              patch.object(engine, "_kill_pgrp") as kill):
            def replace_process(_pid):
                identity.return_value = "replacement"

            terminate.side_effect = replace_process
            result = engine.cancel_worker("cancel-escalation", "worker", state_dir=self.state_dir)

        terminate.assert_called_once_with(pid)
        kill.assert_not_called()
        self.assertEqual(result["status"], "cancelled")

    def test_cancel_refuses_a_live_legacy_pid_without_an_identity(self) -> None:
        path = self._write_run_record("legacy-pid", "running", pid=os.getpid())
        with (patch.object(engine, "_terminate_pgrp") as terminate,
              patch.object(engine, "_kill_pgrp") as kill):
            result = engine.cancel_worker("legacy-pid", "worker", state_dir=self.state_dir)

        terminate.assert_not_called()
        kill.assert_not_called()
        self.assertEqual(result["status"], "running")
        self.assertIn("no recorded process identity", result["note"])
        self.assertFalse(engine._read_json(path).get("cancel_requested"))

    def _write_live_worker_record(self, run_id):
        path = self._write_run_record(run_id, "running", pid=os.getpid())
        state = engine._read_json(path)
        state.update(runner_identity="recorded", workdir=str(self.repo_dir), owned_paths=["src/"])
        engine._atomic_write_json(path, state)
        return path

    def test_unavailable_process_identity_keeps_live_write_reservation(self) -> None:
        path = self._write_live_worker_record("unavailable")
        with (patch.object(engine, "process_identity", return_value=None),
              patch.object(engine, "_launch_runner") as launch):
            with self.assertRaisesRegex(ValueError, "Owned path collision"):
                engine.spawn_worker(
                    "Overlapping work", str(self.repo_dir), "next",
                    run_id="second", owned_paths=["src/a.py"], state_dir=self.state_dir,
                )
            self.assertEqual(engine.get_status("unavailable", state_dir=self.state_dir)["workers"][0]["status"], "running")
        launch.assert_not_called()
        self.assertEqual(engine._read_json(path)["runner_pid"], os.getpid())

    def test_unavailable_process_identity_refuses_cancel_without_clearing_live_pid(self) -> None:
        path = self._write_live_worker_record("unavailable")
        with (patch.object(engine, "process_identity", return_value=None),
              patch.object(engine, "_terminate_pgrp") as terminate,
              patch.object(engine, "_kill_pgrp") as kill):
            result = engine.cancel_worker("unavailable", "worker", state_dir=self.state_dir)

        terminate.assert_not_called()
        kill.assert_not_called()
        self.assertEqual(result["status"], "running")
        self.assertIn("Cancellation refused", result["note"])
        state = engine._read_json(path)
        self.assertEqual(state["runner_pid"], os.getpid())
        self.assertEqual(state["runner_identity"], "recorded")
        self.assertFalse(state.get("cancel_requested"))

    def test_mismatched_process_identity_releases_write_reservation(self) -> None:
        path = self._write_live_worker_record("reused")
        with (patch.object(engine, "process_identity", return_value="replacement"),
              patch.object(engine, "_launch_runner", return_value=(os.getpid(), "replacement"))):
            result = engine.spawn_worker(
                "Overlapping work", str(self.repo_dir), "next",
                run_id="second", owned_paths=["src/a.py"], state_dir=self.state_dir,
            )
        self.assertEqual(result["status"], "running")
        state = engine._read_json(path)
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["error_class"], "runner_exited_unexpectedly")
        self.assertIsNone(state["runner_pid"])

    def test_runs_json_flag_preserves_output(self) -> None:
        self._write_run_record("live", "running", pid=os.getpid())
        self._write_run_record("finished", "completed")

        for args, expected_ids in (((), {"live", "finished"}), (("--only-running",), {"live"})):
            with self.subTest(args=args):
                output = self._cli("runs", *args, "--json")
                self.assertEqual({run["run_id"] for run in json.loads(output)["runs"]}, expected_ids)
                self.assertEqual(output, self._cli("runs", *args))

    def test_list_only_running_scans_past_cap_and_reconciles(self) -> None:
        self.assertEqual(engine.list_runs(only_running=True, state_dir=self.state_dir)["total_runs_scanned"], 0)
        for i in range(51):
            self._write_run_record(f"recent-{i}", "completed", updated_at="2026-11-01T00:00:00Z")
        dead = self._write_run_record("dead", "running")
        self._write_run_record("live", "running", pid=os.getpid())
        self.assertEqual(len(engine.list_runs(50, self.state_dir)["runs"]), 50)
        self.assertEqual(engine._read_json(dead)["status"], "running")
        result = engine.list_runs(limit=1, only_running=True, state_dir=self.state_dir)
        self.assertIs(result["only_running"], True)
        self.assertEqual(result["total_runs_scanned"], 53)
        self.assertEqual(result["active_worker_count"], 1)
        self.assertEqual([run["run_id"] for run in result["runs"]], ["live"])
        dead_state = engine._read_json(dead)
        self.assertEqual(dead_state["error_class"], "runner_exited_unexpectedly")
        self.assertEqual(dead_state["turns"][0]["error_class"], dead_state["error_class"])
        self.assertEqual(dead_state["turns"][0]["error"], dead_state["error"])
        self.assertEqual(json.loads(self._mcp("sol_list_runs", only_running=True)), result)
        self.assertEqual(json.loads(self._cli("runs", "--only-running")), {
            **result, "state_dir": str(self.state_dir.resolve()),
        })

    def test_list_only_running_recovers_from_malformed_run_records(self) -> None:
        bad_worker = self._write_run_record("bad-roster", "completed")
        run_json = engine._run_dir(self.state_dir, "bad-roster") / "run.json"
        meta = engine._read_json(run_json)
        meta["workers"] = 17
        engine._atomic_write_json(run_json, meta)
        corrupt_worker = self._write_run_record("bad-state", "running")
        corrupt_worker.write_text("null", encoding="utf-8")
        self._write_run_record("healthy", "running", pid=os.getpid())

        result = engine.list_runs(only_running=True, state_dir=self.state_dir)
        self.assertEqual(result["active_worker_count"], 1)
        self.assertEqual([run["run_id"] for run in result["runs"]], ["healthy"])
        self.assertEqual(result["skipped_malformed"], ["bad-roster", "bad-state"])

        raw = engine._read_json(bad_worker)
        raw.update(status="running", runner_pid=os.getpid())
        engine._atomic_write_json(bad_worker, raw)
        result = engine.list_runs(only_running=True, state_dir=self.state_dir)
        self.assertEqual(result["active_worker_count"], 2)
        self.assertEqual({run["run_id"] for run in result["runs"]}, {"healthy", "bad-roster"})

    def test_mcp_active_inventory_sanitizes_malformed_metadata(self) -> None:
        self._write_run_record("recoverable", "running", pid=os.getpid())
        self._write_run_record("healthy", "running", pid=os.getpid())
        run_dir = engine._run_dir(self.state_dir, "recoverable")
        (run_dir / "run.json").write_text(
            '{"workers":17,"updated_at":1e309,"created_at":false,"goal":1e309,"run_goal":[1e309],'
            '"workspace":{"bad":1e309},"workspaces":["/recorded-path",1e309,null]}',
            encoding="utf-8",
        )
        response = mcp_server.handle_request({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "sol_list_runs", "arguments": {"only_running": True}},
        }, self.state_dir)
        result = response["result"]
        self.assertFalse(result["isError"], result)
        self.assertEqual(json.loads(json.dumps(response, allow_nan=False)), response)
        inventory = json.loads(result["content"][0]["text"])
        self.assertEqual(json.loads(json.dumps(inventory, allow_nan=False)), inventory)
        self.assertEqual(inventory["active_worker_count"], 2)
        self.assertEqual(inventory["skipped_malformed"], ["recoverable"])
        runs = {run["run_id"]: run for run in inventory["runs"]}
        self.assertEqual(set(runs), {"recoverable", "healthy"})
        recovered = runs["recoverable"]
        self.assertIsNone(recovered["updated_at"])
        self.assertIsNone(recovered["created_at"])
        self.assertEqual(recovered["goal"], "")
        self.assertEqual(recovered["run_goal"], "")
        self.assertEqual(recovered["workspace"], "/recorded-path")
        self.assertEqual(recovered["workspaces"], ["/recorded-path"])
        self.assertEqual(recovered["workers"][0]["status"], "running")
        self.assertIsInstance(runs["healthy"]["updated_at"], str)


    def test_prune_dry_run_apply_and_active_guards(self) -> None:
        cutoff = engine._parse_iso_ts("2026-12-01T00:00:00Z")
        self._write_run_record("old", "completed")
        self._write_run_record("crashed", "running")
        self._write_run_record("local-live", "running", pid=os.getpid())
        self._write_run_record("new", "completed", updated_at="2026-11-30T00:00:00Z")
        orphan = engine._run_dir(self.state_dir, "orphan")
        orphan.mkdir()
        (orphan / "log").write_bytes(b"legacy log")
        os.utime(orphan, (100, 100))
        with patch.object(engine.time, "time", return_value=cutoff):
            for age in (-1.0, float("nan")):
                with self.assertRaises(ValueError):
                    engine.prune_runs(age, state_dir=self.state_dir)
            with self.assertRaises(ValueError):
                engine.prune_runs(dry_run=None, state_dir=self.state_dir)
            preview = engine.prune_runs(state_dir=self.state_dir)
            self.assertEqual(preview["would_remove"], ["crashed", "old", "orphan"])
            self.assertEqual(preview["skipped_active"], 1)
            self.assertEqual(preview["total_runs_scanned"], 5)
            self.assertTrue(orphan.is_dir())
            self.assertEqual(orphan.stat().st_mtime, 100)
            expected_bytes = sum(
                p.stat().st_size for rid in preview["would_remove"]
                for p in engine._run_dir(self.state_dir, rid).rglob("*") if p.is_file()
            )
            self.assertEqual(preview["reclaimable_bytes"], expected_bytes)
            results = engine.prune_runs(dry_run=False, state_dir=self.state_dir)
        self.assertEqual(results["removed_count"], 3)
        self.assertEqual(results["removed_runs"], preview["would_remove"])
        self.assertEqual(results["reclaimed_bytes"], expected_bytes)
        self.assertEqual(results["skipped_active"], 1)
        self.assertEqual(results["total_runs_scanned"], 5)
        self.assertEqual(sorted(p.name for p in orphan.parent.iterdir()), [
            "local-live", "new",
        ])
        self.assertEqual(json.loads(self._cli("prune", "--older-than", "0", "--json"))["would_remove"], ["new"])
        self.assertEqual(json.loads(self._cli("prune", "--older-than", "0", "--apply"))["removed_runs"], ["new"])

    def test_prune_retention_uses_every_turn_and_timestamp_field(self) -> None:
        now = engine._parse_iso_ts("2026-12-01T00:00:00Z")
        old, recent = "2026-01-01T00:00:00Z", "2026-11-30T00:00:00Z"
        dates = ("started_at", "finished_at", "updated_at")
        for field in dates:
            path = self._write_run_record(f"earlier-{field}", "completed", backend="codex-cli")
            worker = engine._read_json(path)
            worker["turns"] = [
                {"turn": 1, "status": "completed", field: recent},
                {"turn": 2, "status": "completed", **dict.fromkeys(dates, old)},
            ]
            engine._atomic_write_json(path, worker)
        self._write_run_record("all-old", "completed")
        with patch.object(engine.time, "time", return_value=now):
            self.assertEqual(engine.prune_runs(state_dir=self.state_dir)["would_remove"], ["all-old"])
            self.assertEqual(engine.prune_runs(dry_run=False, state_dir=self.state_dir)["removed_runs"], ["all-old"])
        for field in dates:
            self.assertTrue(engine._run_dir(self.state_dir, f"earlier-{field}").is_dir())

    def test_prune_reports_malformed_runs_and_retains_successful_removals(self) -> None:
        now = engine._parse_iso_ts("2026-12-01T00:00:00Z")
        good = self._write_run_record("a-good", "completed")
        bad = self._write_run_record("z-bad", "completed")
        bad_state = engine._read_json(bad)
        bad_state["turns"] = [None]
        engine._atomic_write_json(bad, bad_state)

        malformed = {
            "z-bad-json": ("state.json", "{broken "),
            "z-bad-meta": ("run.json", "[]"),
            "z-bad-roster": ("run.json", '{"workers":17}'),
            "z-bad-turns": ("state.json", '{"status":"completed","turns":{}}'),
        }
        for name, (file, content) in malformed.items():
            path = self._write_run_record(name, "completed")
            if file == "run.json":
                path = engine._run_dir(self.state_dir, name) / file
            path.write_text(content, encoding="utf-8")

        with patch.object(engine.time, "time", return_value=now):
            preview = engine.prune_runs(state_dir=self.state_dir)
            self.assertEqual(preview["would_remove"], ["a-good"])
            self.assertEqual(preview["skipped_malformed"], ["z-bad", *malformed])
            self.assertTrue(good.is_file())
            result = engine.prune_runs(dry_run=False, state_dir=self.state_dir)
        self.assertEqual(result["removed_runs"], ["a-good"])
        self.assertEqual(result["removed_count"], 1)
        self.assertEqual(result["reclaimed_bytes"], preview["reclaimable_bytes"])
        self.assertEqual(result["skipped_malformed"], preview["skipped_malformed"])
        self.assertFalse(good.exists())
        self.assertTrue(bad.is_file())

    def test_prune_rechecks_worker_after_acquiring_run_lock(self) -> None:
        state_path = self._write_run_record("resuming", "completed")
        run_dir = engine._run_dir(self.state_dir, "resuming")
        run_lock = engine._run_lock
        waiting = threading.Event()
        output = []

        def observe_lock(*args, **kwargs):
            waiting.set()
            return run_lock(*args, **kwargs)

        def prune():
            output.append(engine.prune_runs(dry_run=False, state_dir=self.state_dir))

        thread = threading.Thread(target=prune, daemon=True)
        with patch.object(engine, "_run_lock", side_effect=observe_lock):
            with run_lock(run_dir):
                thread.start()
                self.assertTrue(waiting.wait(5))
                state = engine._read_json(state_path)
                state.update(status="running", runner_pid=os.getpid())
                engine._atomic_write_json(state_path, state)
            thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(output[0]["removed_runs"], [])
        self.assertEqual(output[0]["skipped_active"], 1)
        self.assertTrue(state_path.is_file())

    def test_prune_rejects_symlinked_ledger_paths_and_uses_latest_activity(self) -> None:
        now = engine._parse_iso_ts("2026-12-01T00:00:00Z")
        recent = "2026-11-30T00:00:00Z"
        external = self.root / "external-runs"
        external.mkdir()
        victim = external / "valid-looking-run"
        victim.mkdir()
        witness = victim / "keep.txt"
        witness.write_text("outside ledger", encoding="utf-8")
        os.utime(victim, (1, 1))
        self.state_dir.mkdir()
        runs = self.state_dir / "runs"
        runs.symlink_to(external, target_is_directory=True)
        with patch.object(engine.time, "time", return_value=now):
            self.assertEqual(engine.prune_runs(dry_run=False, state_dir=self.state_dir)["removed_runs"], [])
        self.assertEqual(witness.read_text(encoding="utf-8"), "outside ledger")
        runs.unlink()
        runs.mkdir()
        (runs / "escape").symlink_to(victim, target_is_directory=True)

        for name, timestamp_field, backend in (
            ("recent-worker", "updated_at", "codex-cli"), ("recent-finish", "finished_at", "codex-cli"),
            ("recent-start", "started_at", "codex-cli"), ("recent-dir", None, "codex-cli"),
        ):
            path = self._write_run_record(name, "completed", backend=backend)
            state = engine._read_json(path)
            if timestamp_field is None:
                timestamp = engine._parse_iso_ts(recent)
                os.utime(runs / name, (timestamp, timestamp))
            elif timestamp_field == "updated_at":
                state[timestamp_field] = recent
            else:
                state["turns"][0][timestamp_field] = recent
            engine._atomic_write_json(path, state)
        self._write_run_record("old-enough", "completed")
        with patch.object(engine.time, "time", return_value=now):
            preview = engine.prune_runs(state_dir=self.state_dir)
            result = engine.prune_runs(dry_run=False, state_dir=self.state_dir)
        self.assertEqual(preview["would_remove"], ["old-enough"])
        self.assertEqual(result["removed_runs"], ["old-enough"])
        self.assertEqual(witness.read_text(encoding="utf-8"), "outside ledger")
        self.assertTrue((runs / "escape").is_symlink())
        self.assertEqual(len(list(runs.glob("recent-*"))), 4)

    def test_prune_removes_nested_links_without_following_on_legacy_python(self) -> None:
        external = self.root / "outside"
        external.mkdir()
        witness = external / "keep.txt"
        witness.write_text("keep", encoding="utf-8")
        self._write_run_record("old", "completed")
        run = engine._run_dir(self.state_dir, "old")
        artifact_dir = run / "nested"
        artifact_dir.mkdir()
        (artifact_dir / "link").symlink_to(external, target_is_directory=True)
        os.utime(run, (1, 1))
        with patch.object(engine.sys, "version_info", (3, 10)):
            result = engine.prune_runs(dry_run=False, state_dir=self.state_dir)
        self.assertEqual(result["removed_runs"], ["old"])
        self.assertEqual(witness.read_text(encoding="utf-8"), "keep")

    def test_same_run_dead_sibling_reconciliation_uses_held_lock(self) -> None:
        native_lock = engine._run_lock
        held = set()

        @contextmanager
        def reject_recursive_lock(path, **kwargs):
            self.assertNotIn(path, held, "would deadlock taking the same flock twice")
            with native_lock(path, **kwargs):
                held.add(path)
                try:
                    yield
                finally:
                    held.remove(path)

        for operation in ("spawn", "resume"):
            with self.subTest(operation=operation):
                run_id = f"dead-sibling-{operation}"
                dead = self._write_run_record(run_id, "running")
                state = engine._read_json(dead)
                state.update(worker_name="worker", sandbox="workspace-write", workdir=str(self.repo_dir), owned_paths=["src"])
                engine._atomic_write_json(dead, state)
                if operation == "resume":
                    candidate = engine._worker_dir(self.state_dir, run_id, "new") / "state.json"
                    engine._atomic_write_json(candidate, {
                        **state, "status": "completed", "worker_name": "new",
                        "codex_session_id": "fake-session", "model": "gpt-6.2-sol",
                    })
                with (patch.object(engine, "_run_lock", side_effect=reject_recursive_lock),
                      patch.object(engine, "_launch_runner", return_value=(os.getpid(), None))):
                    if operation == "spawn":
                        result = engine.spawn_worker(
                            "Check", str(self.repo_dir), "new", run_id=run_id, owned_paths=["src"], state_dir=self.state_dir,
                        )
                    else:
                        result = engine.resume_worker(run_id, "new", "Check", state_dir=self.state_dir)
                self.assertEqual(result["status"], "running")
                self.assertEqual(engine._read_json(dead)["error_class"], "runner_exited_unexpectedly")
                # The fixture does not actually start the new worker.
                candidate = engine._worker_dir(self.state_dir, run_id, "new") / "state.json"
                current = engine._read_json(candidate)
                current.update(status="completed", runner_pid=None)
                engine._atomic_write_json(candidate, current)

    def test_same_inode_run_id_alias_does_not_reacquire_lock(self) -> None:
        dead = self._write_run_record("Upper", "running")
        upper = engine._run_dir(self.state_dir, "Upper")
        lower = engine._run_dir(self.state_dir, "upper")
        if not lower.exists():
            lower.symlink_to(upper, target_is_directory=True)
        self.assertNotEqual(lower.name, upper.name)
        self.assertTrue(lower.samefile(upper))
        state = engine._read_json(dead)
        state.update(sandbox="workspace-write", workdir=str(self.repo_dir), owned_paths=["src"])
        engine._atomic_write_json(dead, state)
        native_lock = engine._run_lock
        held = []

        @contextmanager
        def guard_lock_identity(path, **kwargs):
            self.assertFalse(any(path.samefile(other) for other in held), "recursive lock on alias of same run")
            with native_lock(path, **kwargs):
                held.append(path)
                try:
                    yield
                finally:
                    held.pop()

        with (patch.object(engine, "_run_lock", side_effect=guard_lock_identity),
              patch.object(engine, "_launch_runner", return_value=(os.getpid(), None))):
            result = engine.spawn_worker(
                "Check", str(self.repo_dir), "new", run_id="upper", owned_paths=["src"], state_dir=self.state_dir,
            )
        self.assertEqual(result["status"], "running")
        self.assertEqual(engine._read_json(dead)["error_class"], "runner_exited_unexpectedly")

    def test_mcp_new_flags_require_json_booleans(self) -> None:
        for tool, field, method, defaults, default in (
            ("sol_spawn", "disable_mcp", "spawn_worker", {"worker_name": "fixture", "prompt": "audit", "workdir": str(self.repo_dir)}, None),
            ("sol_list_runs", "only_running", "list_runs", {}, False),
        ):
            def request(arguments):
                return mcp_server.handle_request({
                    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": tool, "arguments": {**defaults, **arguments}},
                }, self.state_dir)["result"]

            with patch.object(engine, method, return_value={}) as dispatch:
                for invalid in ("false", 123, None):
                    with self.subTest(tool=tool, invalid=invalid):
                        result = request({field: invalid})
                        self.assertTrue(result["isError"])
                        self.assertIn(f"{field} must be a JSON boolean", result["content"][0]["text"])
                dispatch.assert_not_called()
                for arguments, expected in (({}, default), ({field: True}, True), ({field: False}, False)):
                    self.assertFalse(request(arguments)["isError"])
                    self.assertIs(dispatch.call_args.kwargs[field], expected)

    def test_maintenance_skill_and_prune_help_document_scope(self) -> None:
        skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        maintenance = " ".join(skill.split())
        for phrase in ("sol_list_runs(only_running=true)", "50-run cap", "all recorded runs", "live OS processes"):
            self.assertIn(phrase, maintenance)
        for content in (maintenance, " ".join(self._cli("prune", "--help").split())):
            for phrase in ("14", "orphan run directories", "run.json", "active runs", "symlinks", "--apply"):
                self.assertIn(phrase, content)
        self.assertIn("dry run", skill)
        self.assertIn("dry run", self._cli("prune", "--help"))

    def test_skill_documents_separate_hook_grace_and_timeout_outcomes(self) -> None:
        skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        grace = " ".join(skill.split())
        for phrase in ("turn.completed", "separate 45s grace window", "timeout_seconds"):
            self.assertIn(phrase, grace)
        timeout = next(line for line in skill.splitlines() if line.startswith("| `timeout`"))
        for phrase in ("fresh current-turn answer", "completed", "post_turn_hook_timeout: true", "preserved usage",
                       "Without a fresh answer", "status is `timeout`"):
            self.assertIn(phrase, timeout)

    def test_spawn_wait_diff_resume_lifecycle(self) -> None:
        sp = engine.spawn_worker(
            prompt="Implement add. ACTION:WRITE_IN_SCOPE",
            workdir=str(self.repo_dir),
            worker_name="math-worker",
            run_id="run-lifecycle",
            goal="Build math helper",
            model="gpt-6.2-sol",
            owned_paths=["src/a.py"],
            state_dir=self.state_dir,
        )
        self.assertEqual(sp["status"], "running")
        self.assertEqual(sp["model"], "gpt-6.2-sol")

        waited = engine.wait_workers("run-lifecycle", mode="all", timeout_seconds=15, state_dir=self.state_dir)
        self.assertFalse(waited["timed_out"])
        w = waited["workers"][0]
        self.assertEqual(w["status"], "completed")
        self.assertEqual(w["codex_session_id"], "sid-fake-12345")
        self.assertIn("gpt-6.2-sol", w["last_message"])
        self.assertEqual(w["latest_turn"]["usage"]["input_tokens"], 120)

        diff1 = engine.diff_worker("run-lifecycle", "math-worker", state_dir=self.state_dir)
        self.assertTrue(diff1["is_git_repo"])
        self.assertIn("src/a.py", diff1["changed_files"])
        self.assertIn("src/a.py", diff1["owned_changed_files"])
        self.assertEqual(diff1["out_of_scope_files"], [])
        self.assertIn("def add(a, b):", diff1["diff"])

        # Warm resume with review feedback
        resumed = engine.resume_worker(
            run_id="run-lifecycle",
            worker_name="math-worker",
            prompt="Add type hints. ACTION:FIX_ADD",
            state_dir=self.state_dir,
        )
        self.assertEqual(resumed["codex_session_id"], "sid-fake-12345")
        self.assertEqual(resumed["turn"], 2)

        waited2 = engine.wait_workers("run-lifecycle", mode="all", timeout_seconds=15, state_dir=self.state_dir)
        w2 = waited2["workers"][0]
        self.assertEqual(w2["status"], "completed")
        self.assertEqual(w2["turn_count"], 2)
        self.assertEqual(w2["metrics"]["turns"][1]["cache_hit_pct"], 90.0)
        self.assertIn("Resumed sid=sid-fake-12345", w2["last_message"])
        self.assertIn("-> int:", (self.repo_dir / "src" / "a.py").read_text(encoding="utf-8"))

    def test_out_of_scope_edit_detection(self) -> None:
        engine.spawn_worker(
            prompt="Write out of scope. ACTION:WRITE_OUT_OF_SCOPE",
            workdir=str(self.repo_dir),
            worker_name="sneaky",
            run_id="run-scope",
            owned_paths=["src/a.py"],
            state_dir=self.state_dir,
        )
        engine.wait_workers("run-scope", mode="all", timeout_seconds=15, state_dir=self.state_dir)
        diff = engine.diff_worker("run-scope", "sneaky", state_dir=self.state_dir)
        self.assertEqual(diff["out_of_scope_files"], ["README.md"])

    def test_reverted_preexisting_tracked_edits_are_out_of_scope(self) -> None:
        path = self.repo_dir / "README.md"
        original = path.read_bytes()
        git = ["git", "-C", str(self.repo_dir), "-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
        for staged in (False, True):
            with self.subTest(staged=staged):
                run_id = f"reverted-{staged}"
                path.write_text("User's pending work\n", encoding="utf-8")
                if staged:
                    subprocess.run(git + ["add", "README.md"], check=True)
                engine.spawn_worker(
                    "Observe without changing files", str(self.repo_dir), "worker",
                    run_id=run_id, owned_paths=["README.md"], state_dir=self.state_dir,
                )
                engine.wait_workers(run_id, mode="all", state_dir=self.state_dir)
                before = engine.diff_worker(run_id, "worker", state_dir=self.state_dir)
                self.assertEqual(before["preexisting_dirty_files"], ["README.md"])
                self.assertEqual(before["out_of_scope_files"], [])

                path.write_bytes(original)
                if staged:
                    subprocess.run(git + ["add", "README.md"], check=True)
                    subprocess.run(git + ["commit", "-qm", "Unrelated checkpoint", "--allow-empty"], check=True)
                self.assertEqual(subprocess.check_output(git + ["status", "--porcelain"]), b"")
                after = engine.diff_worker(run_id, "worker", state_dir=self.state_dir)
                self.assertEqual(after["changed_files"], ["README.md"])
                self.assertEqual(after["out_of_scope_files"], ["README.md"])
                self.assertEqual(after["owned_changed_files"], [])
                self.assertEqual(after["preexisting_dirty_files"], [])
                aggregate = engine.diff_run(run_id, include_patches=False, state_dir=self.state_dir)
                self.assertEqual(aggregate["verdict"], "out_of_scope_detected")

    def test_committed_preexisting_tracked_edits_are_preserved(self) -> None:
        path = self.repo_dir / "README.md"
        git = ["git", "-C", str(self.repo_dir), "-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
        for label, content, stage, sandbox in (
            ("staged", b"Staged pending work\n", True, "workspace-write"),
            ("unstaged", b"Unstaged pending work\n", False, "read-only"),
            ("large", b"Large pending work\x00" * 20000, False, "read-only"),
        ):
            with self.subTest(label=label):
                path.write_bytes(content)
                if stage:
                    subprocess.run(git + ["add", "--", "README.md"], check=True)
                engine.spawn_worker(
                    "Observe without changing files", str(self.repo_dir), "worker", run_id=label,
                    sandbox=sandbox, owned_paths=["README.md"] if stage else None,
                    state_dir=self.state_dir,
                )
                engine.wait_workers(label, mode="all", state_dir=self.state_dir)
                subprocess.run(git + ["add", "--", "README.md"], check=True)
                subprocess.run(git + ["commit", "-qm", "Preserve pending edits"], check=True)
                self.assertEqual(subprocess.check_output(git + ["status", "--porcelain"]), b"")
                after = engine.diff_worker(label, "worker", state_dir=self.state_dir)
                self.assertTrue(after["post_completion_head_drift"])
                self.assertEqual(after["preexisting_dirty_files"], ["README.md"])
                self.assertEqual(after["out_of_scope_files"], [])
                self.assertEqual(after["owned_changed_files"], [])
                self.assertEqual(after["diff"], "")
                run = engine.diff_run(label, include_patches=False, state_dir=self.state_dir)
                self.assertEqual(run["verdict"], "clean_to_accept")
                self.assertEqual(run["all_changed_files"], [])

    def test_commit_of_only_one_dirty_layer_does_not_hide_lost_edits(self) -> None:
        path = self.repo_dir / "README.md"
        git = ["git", "-C", str(self.repo_dir), "-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
        staged, unstaged = b"Staged edit\n", b"Different unstaged edit\n"
        for preserved in (unstaged, staged):
            with self.subTest(preserved=preserved):
                path.write_bytes(staged)
                subprocess.run(git + ["add", "--", "README.md"], check=True)
                path.write_bytes(unstaged)
                self.assertEqual(subprocess.check_output(git + ["status", "--porcelain"]), b"MM README.md\n")
                run_id = f"partial-{preserved == staged}"
                engine.spawn_worker(
                    "Observe without changing files", str(self.repo_dir), "worker",
                    run_id=run_id, owned_paths=["README.md"], state_dir=self.state_dir,
                )
                engine.wait_workers(run_id, mode="all", state_dir=self.state_dir)
                path.write_bytes(preserved)
                subprocess.run(git + ["add", "--", "README.md"], check=True)
                subprocess.run(git + ["commit", "-qm", "Preserve one edit"], check=True)
                self.assertEqual(subprocess.check_output(git + ["status", "--porcelain"]), b"")
                after = engine.diff_worker(run_id, "worker", state_dir=self.state_dir)
                self.assertEqual(after["out_of_scope_files"], ["README.md"])
                self.assertEqual(after["preexisting_dirty_files"], [])

    def test_owned_path_collision_and_cancel(self) -> None:
        spawned = engine.spawn_worker(
            prompt="Long job ACTION:SLEEP",
            workdir=str(self.repo_dir),
            worker_name="w1",
            run_id="run-collide",
            owned_paths=["src/"],
            state_dir=self.state_dir,
        )
        state_path = Path(spawned["state_file"])
        try:
            deadline = time.monotonic() + 5
            state = engine._read_json(state_path)
            while not state.get("codex_pid") and time.monotonic() < deadline:
                time.sleep(0.02)
                state = engine._read_json(state_path)
            for role in ("runner", "codex"):
                self.assertTrue(state.get(f"{role}_identity"), role)
                self.assertEqual(state[f"{role}_identity"], engine.process_identity(state[f"{role}_pid"]))
            with self.assertRaises(ValueError) as ctx:
                engine.spawn_worker(
                    prompt="Overlap job",
                    workdir=str(self.repo_dir),
                    worker_name="w2",
                    run_id="run-collide",
                    owned_paths=["src/sub/file.py"],
                    state_dir=self.state_dir,
                )
            self.assertIn("Owned path collision", str(ctx.exception))
        finally:
            cancelled = engine.cancel_worker("run-collide", "w1", state_dir=self.state_dir)
            self.assertEqual(cancelled["status"], "cancelled")
        state = engine._read_json(state_path)
        self.assertEqual(state["turns"][0]["error_class"], "cancelled")
        self.assertEqual(state["turns"][0]["error"], "Cancelled by orchestrator.")

    def test_writer_collision_reports_each_scope_source(self) -> None:
        shared = self.repo_dir / "shared"
        shared.mkdir()
        state_file = engine._worker_dir(self.state_dir, "active-run", "active") / "state.json"
        for candidate_add, existing_add in ((False, False), (True, False), (False, True), (True, True)):
            with self.subTest(candidate_add=candidate_add, existing_add=existing_add):
                engine._atomic_write_json(state_file, {
                    "worker_name": "active",
                    "status": "running",
                    "sandbox": "workspace-write",
                    "runner_pid": os.getpid(),
                    "workdir": str(self.repo_dir),
                    "owned_paths": ["active.py" if existing_add else "shared/active.py"],
                    "add_dirs": [str(shared)] if existing_add else [],
                })
                with engine._global_lock(self.state_dir), self.assertRaises(ValueError) as ctx:
                    engine._check_writer_collisions_locked(
                        self.state_dir, "new-run", "candidate", str(self.repo_dir),
                        ["candidate.py" if candidate_add else "shared/"], "workspace-write", False,
                        add_dirs=[str(shared)] if candidate_add else [],
                    )
                message = str(ctx.exception)
                candidate_source = "add_dirs" if candidate_add else "owned_paths"
                existing_source = "add_dirs" if existing_add else "owned_paths"
                existing_scope = shared if existing_add else shared / "active.py"
                self.assertTrue(message.startswith("Owned path collision:"), message)
                self.assertIn(f"new-run/'candidate' ({candidate_source}: {shared.resolve()})", message)
                self.assertIn(f"active-run/'active' ({existing_source}: {existing_scope.resolve()})", message)
                if candidate_add or existing_add:
                    self.assertIn("add_dirs grants extra writable roots and participates in writer collision checks", message)
                    self.assertIn("Omit shared read-only reference directories from add_dirs", message)
                    self.assertIn("Read-only access does not require add_dirs", message)
                    self.assertIn("allow_overlap=true only when intentionally sharing a writable root", message)
                else:
                    self.assertIn("Partition owned_paths", message)
                    self.assertNotIn("add_dirs", message)

    def test_parallel_wait_any_and_all(self) -> None:
        engine.spawn_worker(
            prompt="Fast worker A",
            workdir=str(self.repo_dir),
            worker_name="wa",
            run_id="run-par",
            owned_paths=["src/a.py"],
            state_dir=self.state_dir,
        )
        engine.spawn_worker(
            prompt="Slower worker B ACTION:WORKER_B",
            workdir=str(self.repo_dir),
            worker_name="wb",
            run_id="run-par",
            owned_paths=["src/b.py"],
            state_dir=self.state_dir,
        )
        first = engine.wait_workers("run-par", mode="any", timeout_seconds=15, state_dir=self.state_dir)
        self.assertTrue(len(first["terminal_workers"]) >= 1)
        all_done = engine.wait_workers("run-par", mode="all", timeout_seconds=15, state_dir=self.state_dir)
        self.assertEqual(sorted(all_done["terminal_workers"]), ["wa", "wb"])
        # Verify sibling_owned_files separates sibling work from true out-of-scope drift
        (self.repo_dir / "src").mkdir(exist_ok=True)
        (self.repo_dir / "src" / "a.py").write_text("a = 1\n", encoding="utf-8")
        (self.repo_dir / "src" / "b.py").write_text("b = 2\n", encoding="utf-8")
        (self.repo_dir / "stray.txt").write_text("drift\n", encoding="utf-8")
        da = engine.diff_worker("run-par", "wa", state_dir=self.state_dir)
        self.assertEqual(da["owned_changed_files"], ["src/a.py"])
        self.assertEqual(da["sibling_owned_files"], ["src/b.py"])
        self.assertEqual(da["out_of_scope_files"], ["stray.txt"])

    def test_seatbelt_failure_is_distinct_from_generic_command_permissions(self) -> None:
        for error in ("sandbox-exec: sandbox_apply: Operation not permitted", "failed to apply Seatbelt"):
            self.assertEqual(engine.classify_failure(1, error, []), "sandbox_error")
        self.assertEqual(engine.classify_failure(1, "read: Operation not permitted", []), "exec_error")
        self.assertEqual(engine.classify_failure(1, "sandbox-exec: failed", [], timed_out=True), "timeout")

    def test_failure_classifications_and_backend_guard(self) -> None:
        for tag, expected in (
            ("ACTION:AUTH_FAIL", "auth_error"),
            ("ACTION:QUOTA_FAIL", "quota_limit"),
            ("ACTION:NETWORK_FAIL", "network_error"),
        ):
            wname = f"w-{expected}"
            engine.spawn_worker(
                prompt=f"Trigger {tag}",
                workdir=str(self.repo_dir),
                worker_name=wname,
                run_id="run-errs",
                sandbox="read-only",
                state_dir=self.state_dir,
            )
            waited = engine.wait_workers("run-errs", worker_names=[wname], mode="all", timeout_seconds=15, state_dir=self.state_dir)
            self.assertEqual(waited["workers"][0]["status"], "failed")
            self.assertEqual(waited["workers"][0]["error_class"], expected)

        with self.assertRaises(ValueError):
            engine.spawn_worker(
                prompt="Unsupported backend attempt",
                workdir=str(self.repo_dir),
                worker_name="remote1",
                backend="unknown-backend",
                state_dir=self.state_dir,
            )


    def test_turn_errors_survive_successful_resume(self) -> None:
        cases = (
            ("timeout", "ACTION:SOL_V140 NO_MESSAGE RESET_TURN HANG", "timeout", 1),
            ("failed", "ACTION:TURN_FAIL", "exec_error", 10),
        )
        for status, prompt, error_class, budget in cases:
            with self.subTest(status=status):
                run_id = f"run-{status}-resume"
                worker = "worker"
                engine.spawn_worker(
                    prompt=prompt, workdir=str(self.repo_dir), worker_name=worker,
                    run_id=run_id, sandbox="read-only", timeout_seconds=budget,
                    state_dir=self.state_dir,
                )
                waited = engine.wait_workers(run_id, mode="all", timeout_seconds=15, state_dir=self.state_dir)
                self.assertEqual(waited["workers"][0]["status"], status)
                self.assertEqual(waited["workers"][0]["error_class"], error_class)

                state_path = engine._worker_dir(self.state_dir, run_id, worker) / "state.json"
                state = json.loads(state_path.read_text(encoding="utf-8"))
                original_turn = state["turns"][0]
                self.assertEqual(original_turn["error_class"], error_class)
                self.assertEqual(original_turn["error"], state["error"])
                if status == "timeout":
                    self.assertRegex(original_turn["error"], r"run pending tests \(events=\d+, idle=\d+\.\d+s\)")
                else:
                    self.assertEqual(original_turn["error"], "Synthetic turn failure")

                resumed = engine.resume_worker(run_id, worker, "Finish cleanly", state_dir=self.state_dir)
                self.assertEqual(resumed["turn"], 2)
                self.assertEqual(resumed["codex_session_id"], state["codex_session_id"])
                summary = engine.wait_workers(
                    run_id, mode="all", timeout_seconds=15, summary=True, state_dir=self.state_dir,
                )["workers"][0]
                self.assertEqual(summary["status"], "completed")
                self.assertIsNone(summary["error_class"])
                self.assertNotIn("error", summary)
                state = json.loads(state_path.read_text(encoding="utf-8"))
                self.assertIsNone(state["error_class"])
                self.assertIsNone(state["error"])
                self.assertEqual(state["turns"][0], original_turn)
                self.assertEqual(state["turns"][1]["status"], "completed")
                self.assertIsNone(state["turns"][1]["error_class"])
                self.assertIsNone(state["turns"][1]["error"])

    def test_mcp_stdio_protocol_and_cli(self) -> None:
        proc = subprocess.Popen(
            [sys.executable, str(SCRIPTS_DIR / "mcp_server.py"), "--state-dir", str(self.state_dir)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        try:
            def send(obj: dict) -> None:
                proc.stdin.write(json.dumps(obj) + "\n")
                proc.stdin.flush()

            def recv() -> dict:
                line = proc.stdout.readline()
                self.assertTrue(line, "MCP server closed stdout unexpectedly")
                return json.loads(line)

            send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
            r1 = recv()
            self.assertEqual(r1["result"]["serverInfo"]["name"], "sol-orchestrator")

            send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            r2 = recv()
            tool_names = [t["name"] for t in r2["result"]["tools"]]
            self.assertEqual(
                tool_names,
                [
                    "sol_health",
                    "sol_quota_policy",
                    "sol_spawn",
                    "sol_wait",
                    "sol_status",
                    "sol_diff",
                    "sol_resume",
                    "sol_cancel",
                    "sol_list_runs",
                ],
            )

            send(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "sol_spawn",
                        "arguments": {
                            "run_id": "mcp-run-1",
                            "worker_name": "mcp-w1",
                            "workdir": str(self.repo_dir),
                            "owned_paths": ["src/a.py"],
                            "prompt": "ACTION:WRITE_IN_SCOPE",
                        },
                    },
                }
            )
            self.assertEqual(recv()["id"], 3)

            send(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "sol_wait",
                        "arguments": {"run_id": "mcp-run-1", "mode": "all", "timeout_seconds": 15},
                    },
                }
            )
            r4 = recv()
            wait_payload = json.loads(r4["result"]["content"][0]["text"])
            self.assertEqual(wait_payload["workers"][0]["status"], "completed")

            send(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {
                        "name": "sol_diff",
                        "arguments": {"run_id": "mcp-run-1", "worker_name": "mcp-w1"},
                    },
                }
            )
            r5 = recv()
            diff_payload = json.loads(r5["result"]["content"][0]["text"])
            self.assertIn("src/a.py", diff_payload["changed_files"])

            send(
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {"name": "sol_list_runs", "arguments": {"limit": 5}},
                }
            )
            r6 = recv()
            runs_payload = json.loads(r6["result"]["content"][0]["text"])
            self.assertEqual(runs_payload["runs"][0]["run_id"], "mcp-run-1")

            send({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "no_such_tool", "arguments": {}}})
            r7 = recv()
            self.assertEqual(r7["error"]["code"], -32602)

            proc.stdin.write("{bad-json\n")
            proc.stdin.flush()
            r_bad = recv()
            self.assertIsNone(r_bad.get("id"))
            self.assertEqual(r_bad["error"]["code"], -32700)
        finally:
            proc.stdin.close()
            proc.stdout.close()
            proc.stderr.close()
            proc.wait(timeout=10)

        # CLI health check
        cli_proc = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "sol_ctl.py"), "--state-dir", str(self.state_dir), "health"],
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        health = json.loads(cli_proc.stdout)
        self.assertEqual(health["codex_version"], "codex-cli 0.173.0-fake")
        self.assertTrue(health["login_present"])

    def test_diff_non_ascii_renames_subdir_and_unborn_head(self) -> None:
        env = dict(os.environ)
        env["GIT_AUTHOR_NAME"] = "Test"
        env["GIT_AUTHOR_EMAIL"] = "test@example.com"
        env["GIT_COMMITTER_NAME"] = "Test"
        env["GIT_COMMITTER_EMAIL"] = "test@example.com"

        # 1. Non-ASCII filenames + git mv rename out-of-scope + path_filter on untracked file
        (self.repo_dir / "src").mkdir(exist_ok=True)
        (self.repo_dir / "src" / "orig.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo_dir), "add", "src/orig.py"], check=True, env=env)
        subprocess.run(["git", "-C", str(self.repo_dir), "commit", "-q", "-m", "add orig"], check=True, env=env)

        engine.spawn_worker(
            prompt="Noop",
            workdir=str(self.repo_dir),
            worker_name="zh-worker",
            run_id="run-diff-edge",
            owned_paths=["src/"],
            state_dir=self.state_dir,
        )
        engine.wait_workers("run-diff-edge", mode="all", timeout_seconds=15, state_dir=self.state_dir)

        (self.repo_dir / "src" / "中文模块.py").write_text("val = '你好'\n", encoding="utf-8")
        (self.repo_dir / "notes").mkdir(exist_ok=True)
        (self.repo_dir / "notes" / "测试.md").write_text("outside note\n", encoding="utf-8")
        (self.repo_dir / "outside").mkdir(exist_ok=True)
        subprocess.run(
            ["git", "-C", str(self.repo_dir), "mv", "src/orig.py", "outside/renamed.py"],
            check=True,
            env=env,
        )

        diff = engine.diff_worker("run-diff-edge", "zh-worker", state_dir=self.state_dir)
        self.assertIn("src/中文模块.py", diff["owned_changed_files"])
        self.assertIn("outside/renamed.py", diff["out_of_scope_files"])
        self.assertIn("notes/测试.md", diff["out_of_scope_files"])
        self.assertIn("val = '你好'", diff["diff"])

        # Explicit path_filter overrides owned_paths for untracked preview
        filtered = engine.diff_worker(
            "run-diff-edge",
            "zh-worker",
            path_filter="notes/测试.md",
            state_dir=self.state_dir,
        )
        self.assertIn("outside note", filtered["diff"])

        # 2. Subdirectory workdir != git_root rebasing
        sub_dir = self.repo_dir / "packages" / "sub"
        sub_dir.mkdir(parents=True)
        engine.spawn_worker(
            prompt="Subdir worker",
            workdir=str(sub_dir),
            worker_name="sub-w",
            run_id="run-subdir",
            owned_paths=["mod.py"],
            state_dir=self.state_dir,
        )
        engine.wait_workers("run-subdir", mode="all", timeout_seconds=15, state_dir=self.state_dir)
        (sub_dir / "mod.py").write_text("sub = True\n", encoding="utf-8")
        sub_diff = engine.diff_worker("run-subdir", "sub-w", state_dir=self.state_dir)
        self.assertIn("mod.py", sub_diff["owned_changed_files"])
        self.assertIn("sub = True", sub_diff["diff"])
        self.assertNotIn("mod.py", sub_diff["out_of_scope_files"])

        # 3. Unborn HEAD repo (no commits yet)
        unborn = self.root / "unborn-repo"
        unborn.mkdir()
        subprocess.run(["git", "-C", str(unborn), "init", "-q"], check=True, env=env)
        subprocess.run(["git", "-C", str(unborn), "config", "core.hooksPath", "/dev/null"], check=True, env=env)
        engine.spawn_worker(
            prompt="Unborn repo worker",
            workdir=str(unborn),
            worker_name="unborn-w",
            run_id="run-unborn",
            owned_paths=["app.py"],
            state_dir=self.state_dir,
        )
        engine.wait_workers("run-unborn", mode="all", timeout_seconds=15, state_dir=self.state_dir)
        (unborn / "app.py").write_text("print('first')\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(unborn), "add", "app.py"], check=True, env=env)
        unborn_diff = engine.diff_worker("run-unborn", "unborn-w", state_dir=self.state_dir)
        self.assertTrue(unborn_diff["is_git_repo"])
        self.assertIn("app.py", unborn_diff["owned_changed_files"])
        self.assertIn("print('first')", unborn_diff["diff"])

    def test_ownership_edge_cases_readonly_sibling_and_resume_add_dirs(self) -> None:
        # 1. Parent traversal rejected
        with self.assertRaises(ValueError):
            engine.spawn_worker(
                prompt="Escape attempt",
                workdir=str(self.repo_dir),
                worker_name="esc",
                run_id="run-own",
                owned_paths=["../outside.py"],
                state_dir=self.state_dir,
            )

        # 2. Empty owned_paths claims whole repo and collides with specific writer
        engine.spawn_worker(
            prompt="Whole repo sleeper ACTION:SLEEP",
            workdir=str(self.repo_dir),
            worker_name="whole",
            run_id="run-own",
            owned_paths=[],
            state_dir=self.state_dir,
        )
        try:
            with self.assertRaises(ValueError) as ctx:
                engine.spawn_worker(
                    prompt="Overlap writer",
                    workdir=str(self.repo_dir),
                    worker_name="narrow",
                    run_id="run-own",
                    owned_paths=["src/x.py"],
                    state_dir=self.state_dir,
                )
            self.assertIn("Owned path collision", str(ctx.exception))
        finally:
            engine.cancel_worker("run-own", "whole", state_dir=self.state_dir)

        # 3. Read-only sibling does NOT mask out-of-scope drift for writer
        engine.spawn_worker(
            prompt="Read-only observer",
            workdir=str(self.repo_dir),
            worker_name="ro-sib",
            run_id="run-ro",
            owned_paths=["README.md"],
            sandbox="read-only",
            state_dir=self.state_dir,
        )
        engine.spawn_worker(
            prompt="Writer touching README ACTION:WRITE_OUT_OF_SCOPE",
            workdir=str(self.repo_dir),
            worker_name="rw-main",
            run_id="run-ro",
            owned_paths=["src/a.py"],
            sandbox="workspace-write",
            state_dir=self.state_dir,
        )
        engine.wait_workers("run-ro", mode="all", timeout_seconds=15, state_dir=self.state_dir)
        diff = engine.diff_worker("run-ro", "rw-main", state_dir=self.state_dir)
        self.assertIn("README.md", diff["out_of_scope_files"])
        self.assertNotIn("README.md", diff["sibling_owned_files"])

        # 4. Resume preserves add_dirs via writable_roots and checks collisions
        extra_dir = self.root / "extra-writable"
        extra_dir.mkdir()
        engine.spawn_worker(
            prompt="Initial turn",
            workdir=str(self.repo_dir),
            worker_name="add-dir-w",
            run_id="run-res-col",
            owned_paths=["src/x.py"],
            add_dirs=[str(extra_dir)],
            state_dir=self.state_dir,
        )
        engine.wait_workers("run-res-col", worker_names=["add-dir-w"], mode="all", timeout_seconds=15, state_dir=self.state_dir)

        # Concurrent writer overlapping src/x.py blocks resume_worker
        engine.spawn_worker(
            prompt="Blocker ACTION:SLEEP",
            workdir=str(self.repo_dir),
            worker_name="blocker",
            run_id="run-res-col",
            owned_paths=["src/"],
            state_dir=self.state_dir,
        )
        try:
            with self.assertRaises(ValueError) as ctx_res:
                engine.resume_worker("run-res-col", "add-dir-w", "Resume blocked", state_dir=self.state_dir)
            self.assertIn("Owned path collision", str(ctx_res.exception))
        finally:
            engine.cancel_worker("run-res-col", "blocker", state_dir=self.state_dir)

        # Once blocker is cancelled, resume succeeds and forwards writable_roots
        engine.resume_worker("run-res-col", "add-dir-w", "Resume cleanly", state_dir=self.state_dir)
        w = engine.wait_workers("run-res-col", worker_names=["add-dir-w"], mode="all", timeout_seconds=15, state_dir=self.state_dir)["workers"][0]
        self.assertEqual(w["status"], "completed")
        self.assertIn("sandbox_workspace_write.writable_roots=", w["last_message"])
        self.assertIn(str(extra_dir.resolve()), w["last_message"])

    def test_mcp_surrogates_keep_stdio_available(self) -> None:
        requests = [
            {"jsonrpc": "2.0", "id": "\ud800", "method": "ping"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "\udfff"}},
            {"jsonrpc": "2.0", "id": 3, "method": "ping"},
        ]
        completed = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS_DIR / "mcp_server.py"), "--state-dir", str(self.state_dir)],
            input="".join(json.dumps(req) + "\n" for req in requests), encoding="utf-8",
            env={**os.environ, "PYTHONIOENCODING": "utf-8:strict"}, capture_output=True, timeout=10,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        responses = {resp["id"]: resp for resp in map(json.loads, completed.stdout.splitlines())}
        self.assertEqual(responses["\ud800"]["result"], {})
        self.assertEqual(responses[2]["error"]["code"], -32602)
        self.assertEqual(responses[3]["result"], {})

    def test_mcp_negotiates_version_and_rejects_malformed_requests(self) -> None:
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2099-01-01"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0"},
            {"jsonrpc": "2.0", "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "sol_unknown"}},
        ]
        completed = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS_DIR / "mcp_server.py"), "--state-dir", str(self.state_dir)],
            input="".join(json.dumps(req) + "\n" for req in requests), encoding="utf-8",
            capture_output=True, timeout=10, check=True,
        )
        responses = list(map(json.loads, completed.stdout.splitlines()))
        by_id = {resp["id"]: resp for resp in responses if resp["id"] is not None}
        for id_ in (1, 2):
            self.assertEqual(by_id[id_]["result"]["protocolVersion"], "2024-11-05")
        self.assertEqual([resp["error"]["code"] for resp in responses if resp["id"] is None], [-32600, -32600])
        self.assertEqual(by_id[3]["error"]["code"], -32602)
        self.assertEqual(len(responses), 5)

    def test_mcp_non_blocking_ping_cancel_and_protocol_validation(self) -> None:
        import time

        proc = subprocess.Popen(
            [sys.executable, str(SCRIPTS_DIR / "mcp_server.py"), "--state-dir", str(self.state_dir)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        assert proc.stdin is not None and proc.stdout is not None
        try:
            def send(obj: dict) -> None:
                proc.stdin.write(json.dumps(obj) + "\n")
                proc.stdin.flush()

            def recv() -> dict:
                line = proc.stdout.readline()
                self.assertTrue(line, "MCP server closed stdout unexpectedly")
                return json.loads(line)

            send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
            self.assertEqual(recv()["id"], 1)

            # Invalid jsonrpc version rejected with -32600
            send({"jsonrpc": "1.0", "id": 2, "method": "ping"})
            r_bad = recv()
            self.assertEqual(r_bad["id"], 2)
            self.assertEqual(r_bad["error"]["code"], -32600)

            # Unhashable JSON-RPC id rejected cleanly with -32600 (no crash)
            send({"jsonrpc": "2.0", "id": ["bad"], "method": "tools/call", "params": {"name": "sol_list_runs", "arguments": {}}})
            r_unhash = recv()
            self.assertIsNone(r_unhash.get("id"))
            self.assertEqual(r_unhash["error"]["code"], -32600)

            # Unhashable requestId in notifications/cancelled does not crash server
            send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": {"bad": 1}}})

            # Spawn a sleeping worker
            send(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "sol_spawn",
                        "arguments": {
                            "run_id": "mcp-conc",
                            "worker_name": "sleeper",
                            "workdir": str(self.repo_dir),
                            "sandbox": "read-only",
                            "prompt": "ACTION:SLEEP",
                        },
                    },
                }
            )
            self.assertEqual(recv()["id"], 3)

            # Start blocking sol_wait (15s), then immediately send ping
            t0 = time.monotonic()
            send(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "sol_wait",
                        "arguments": {"run_id": "mcp-conc", "mode": "all", "timeout_seconds": 15},
                    },
                }
            )
            send({"jsonrpc": "2.0", "id": 5, "method": "ping"})
            r_ping = recv()
            self.assertEqual(r_ping["id"], 5)
            self.assertLess(time.monotonic() - t0, 3.0)

            # Cancel the in-flight sol_wait via notifications/cancelled
            send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 4}})
            r_wait = recv()
            self.assertEqual(r_wait["id"], 4)
            self.assertLess(time.monotonic() - t0, 5.0)
            wait_data = json.loads(r_wait["result"]["content"][0]["text"])
            self.assertTrue(wait_data.get("wait_cancelled"))

            # Clean up sleeping worker
            send(
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {
                        "name": "sol_cancel",
                        "arguments": {"run_id": "mcp-conc", "worker_name": "sleeper"},
                    },
                }
            )
            r_cancel = recv()
            self.assertEqual(r_cancel["id"], 6)
        finally:
            proc.stdin.close()
            proc.stdout.close()
            if proc.stderr is not None:
                proc.stderr.close()
            proc.wait(timeout=10)

    def test_committed_rename_non_utf8_path_filter_and_empty_wait(self) -> None:
        env = dict(os.environ)
        env["GIT_AUTHOR_NAME"] = "Test"
        env["GIT_AUTHOR_EMAIL"] = "test@example.com"
        env["GIT_COMMITTER_NAME"] = "Test"
        env["GIT_COMMITTER_EMAIL"] = "test@example.com"

        # 1. Committed git mv from out-of-scope -> in-scope still flags source README.md (--no-renames)
        (self.repo_dir / "src").mkdir(exist_ok=True)
        engine.spawn_worker(
            prompt="Committed rename check",
            workdir=str(self.repo_dir),
            worker_name="ren-w",
            run_id="run-m4",
            owned_paths=["src/"],
            state_dir=self.state_dir,
        )
        engine.wait_workers("run-m4", mode="all", timeout_seconds=15, state_dir=self.state_dir)
        subprocess.run(["git", "-C", str(self.repo_dir), "mv", "README.md", "src/moved.md"], check=True, env=env)
        subprocess.run(["git", "-C", str(self.repo_dir), "commit", "-q", "-m", "move readme"], check=True, env=env)
        # Also write non-UTF-8 bytes in a tracked file to verify diff_worker does not crash with UnicodeDecodeError
        (self.repo_dir / "src" / "moved.md").write_bytes(b"# Demo\n\xff\xfe invalid utf8\n")

        diff = engine.diff_worker("run-m4", "ren-w", state_dir=self.state_dir)
        self.assertIn("README.md", diff["out_of_scope_files"])
        self.assertIn("src/moved.md", diff["owned_changed_files"])

        # 2. Traversal path_filter rejected
        with self.assertRaises(ValueError):
            engine.diff_worker("run-m4", "ren-w", path_filter="../escape.txt", state_dir=self.state_dir)

        # 3. Invalid session ID starting with '-' rejected
        with self.assertRaises(ValueError):
            engine._validate_session_id("--malicious-flag")

        # 4. Empty worker_names=[] returns empty result immediately without waiting on all workers
        empty_w = engine.wait_workers("run-m4", worker_names=[], mode="any", timeout_seconds=5, state_dir=self.state_dir)
        self.assertEqual(empty_w["workers"], [])
        self.assertFalse(empty_w["timed_out"])

    def test_redteam_hardening_regressions(self) -> None:
        env = dict(os.environ)
        env["GIT_AUTHOR_NAME"] = "Test"
        env["GIT_AUTHOR_EMAIL"] = "test@example.com"
        env["GIT_COMMITTER_NAME"] = "Test"
        env["GIT_COMMITTER_EMAIL"] = "test@example.com"

        # 1. Blank workdir rejected on codex-cli (never silently uses os.getcwd())
        with self.assertRaises(ValueError):
            engine.spawn_worker(
                prompt="No workdir",
                workdir="",
                worker_name="no-wd",
                run_id="run-rt1",
                state_dir=self.state_dir,
            )

        # 2. Cross-run collision blocked
        engine.spawn_worker(
            prompt="Run A sleeper ACTION:SLEEP",
            workdir=str(self.repo_dir),
            worker_name="w1",
            run_id="run-x-a",
            owned_paths=["src/app.py"],
            state_dir=self.state_dir,
        )
        try:
            with self.assertRaises(ValueError) as ctx_x:
                engine.spawn_worker(
                    prompt="Run B colliding writer",
                    workdir=str(self.repo_dir),
                    worker_name="w1",
                    run_id="run-x-b",
                    owned_paths=["src/app.py"],
                    state_dir=self.state_dir,
                )
            self.assertIn("Owned path collision", str(ctx_x.exception))
        finally:
            engine.cancel_worker("run-x-a", "w1", state_dir=self.state_dir)

        # 3. Backslash filename on POSIX does NOT bypass out_of_scope_files; staged AD payload IS visible; literal [id].py
        (self.repo_dir / "src").mkdir(exist_ok=True)
        (self.repo_dir / "src" / "[id].py").write_text("id = 1\n", encoding="utf-8")
        (self.repo_dir / "src" / "i.py").write_text("i = 1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo_dir), "add", "src/[id].py", "src/i.py"], check=True, env=env)
        subprocess.run(["git", "-C", str(self.repo_dir), "commit", "-q", "-m", "add glob test"], check=True, env=env)

        engine.spawn_worker(
            prompt="Diff hardening",
            workdir=str(self.repo_dir),
            worker_name="diff-rt",
            run_id="run-rt-diff",
            owned_paths=["src/[id].py"],
            state_dir=self.state_dir,
        )
        engine.wait_workers("run-rt-diff", mode="all", timeout_seconds=15, state_dir=self.state_dir)

        # Modify both [id].py and i.py -> literal pathspec must NOT leak i.py into diff_stat
        (self.repo_dir / "src" / "[id].py").write_text("id = 2\n", encoding="utf-8")
        (self.repo_dir / "src" / "i.py").write_text("i = 2\n", encoding="utf-8")
        # POSIX backslash filename must stay out-of-scope
        (self.repo_dir / "foo\\..\\src\\evil.py").write_text("evil = True\n", encoding="utf-8")
        # Staged-then-deleted AD payload in owned file
        (self.repo_dir / "src" / "[id].py").write_text("staged_secret = 999\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo_dir), "add", "src/[id].py"], check=True, env=env)
        (self.repo_dir / "src" / "[id].py").write_text("id = 1\n", encoding="utf-8")

        d = engine.diff_worker("run-rt-diff", "diff-rt", state_dir=self.state_dir)
        self.assertIn("foo\\..\\src\\evil.py", d["out_of_scope_files"])
        self.assertNotIn("src/i.py", d["diff_stat"])
        self.assertIn("staged_secret = 999", d["diff"])

        # 4. Invalid flag-like thread_id in JSONL is ignored instead of poisoning state
        self.assertIsNone(engine.extract_session_id_from_event({"type": "meta", "thread_id": "--dangerous"}))
        self.assertEqual(
            engine.extract_session_id_from_event({"type": "thread.started", "thread_id": "019a-valid"}),
            "019a-valid",
        )

        # 5. MCP rejects NaN/Infinity and survives invalid UTF-8 bytes without crashing
        proc = subprocess.Popen(
            [sys.executable, str(SCRIPTS_DIR / "mcp_server.py"), "--state-dir", str(self.state_dir)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        try:
            proc.stdin.write(b'{"jsonrpc":"2.0","id":NaN,"method":"ping"}\n')
            proc.stdin.write(b'{"jsonrpc":"2.0","id":1,"method":"ping"}\xff\xfe\n')
            proc.stdin.write(b'{"jsonrpc":"2.0","id":2,"method":"ping"}\n')
            proc.stdin.flush()
            proc.stdin.close()
            out_lines = [ln for ln in proc.stdout.read().decode("utf-8").splitlines() if ln.strip()]
            proc.wait(timeout=10)
            self.assertEqual(proc.returncode, 0)
            parsed = [json.loads(ln) for ln in out_lines]
            self.assertEqual(parsed[0]["error"]["code"], -32700)
            self.assertEqual(parsed[-1]["id"], 2)
        finally:
            proc.stdout.close()
            proc.stderr.close()


if __name__ == "__main__":
    unittest.main()
