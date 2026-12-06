import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import github_route_probe as probe  # noqa: E402


class GitHubRouteProbeTests(unittest.TestCase):
    def _run_main(self, argv, *, env=None):
        stdout = io.StringIO()
        stderr = io.StringIO()
        patch_env = mock.patch.dict(os.environ, env, clear=True) if env is not None else mock.nullcontext()
        with patch_env, redirect_stdout(stdout), redirect_stderr(stderr):
            rc = probe.main(argv)
        return rc, json.loads(stdout.getvalue()), stderr.getvalue()

    def test_classify_maps_expected_transport_and_auth_failures(self):
        cases = [
            ("kex_exchange_identification: banner exchange: Connection closed", "ssh_banner_timeout"),
            ("net/http: TLS handshake timeout", "tls_failure"),
            ("proxyconnect tcp: dial tcp 127.0.0.1:7890: refused", "proxy_failure"),
            ("HTTP 429: API rate limit exceeded", "rate_limited"),
            ("HTTP 403: Resource not accessible by integration", "auth_or_scope"),
            ("read tcp: connection reset by peer", "connection_failure"),
            ("some unrecognized error text", "cli_failure"),
        ]
        for msg, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(probe.classify(msg), expected)

    def test_api_mode_validates_repo_and_proxy_fail_closed(self):
        for bad_argv in [
            ["api", "../evil"],
            ["api", "-owner/repo"],
            ["api", "owner/.."],
            ["api", "owner/repo", "--proxy", ""],
            ["api", "owner/repo", "--proxy", "127.0.0.1:7890"],
            ["api", "owner/repo", "--proxy", "http://"],
            ["api", "owner/repo", "--proxy", "http://[::1"],
            ["api", "owner/repo", "--proxy", "http://127.0.0.1:notaport"],
            ["api", "owner/repo", "--proxy", "http://127.0.0.1:99999"],
            ["api", "owner/repo", "--proxy", "ftp://proxy.example:8080"],
        ]:
            with self.subTest(bad_argv=bad_argv), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as cm:
                    probe.main(bad_argv)
                self.assertEqual(cm.exception.code, 2)

    def test_api_mode_sets_both_proxy_cases_and_returns_ready(self):
        repo_state = {
            "visibility": "PUBLIC",
            "isPrivate": False,
            "stargazerCount": 10,
            "forkCount": 2,
        }
        completed = subprocess.CompletedProcess(
            args=["gh"], returncode=0, stdout=json.dumps(repo_state), stderr=""
        )
        with mock.patch.object(subprocess, "run", return_value=completed) as run_mock:
            rc, data, _ = self._run_main(
                ["api", "octocat/hello-world", "--proxy", "http://127.0.0.1:7890"],
                env={"https_proxy": "http://127.0.0.1:9999"},
            )
        self.assertEqual(rc, 0)
        self.assertEqual(data["status"], "ready")
        self.assertEqual(data["repository_state"], repo_state)
        self.assertTrue(data["https_proxy_selected"])
        passed_env = run_mock.call_args.kwargs["env"]
        self.assertEqual(passed_env["HTTPS_PROXY"], "http://127.0.0.1:7890")
        self.assertEqual(passed_env["https_proxy"], "http://127.0.0.1:7890")
        self.assertEqual(passed_env["GH_PROMPT_DISABLED"], "1")

    def test_api_mode_rejects_unexpected_json_shape(self):
        completed = subprocess.CompletedProcess(
            args=["gh"], returncode=0, stdout=json.dumps({"visibility": "PUBLIC"}), stderr=""
        )
        with mock.patch.object(subprocess, "run", return_value=completed):
            rc, data, _ = self._run_main(["api", "octocat/hello-world"], env={})
        self.assertEqual(rc, 2)
        self.assertEqual(data["status"], "invalid_or_unavailable_consumer")

    def test_git_mode_validates_ref_remote_and_cwd_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            for bad_argv in [
                ["git", "main", "--cwd", tmpdir],
                ["git", "refs/heads/", "--cwd", tmpdir],
                ["git", "refs/heads/a b", "--cwd", tmpdir],
                ["git", "refs/heads/*", "--cwd", tmpdir],
                ["git", "refs/heads/main", "--remote", "--upload-pack=x", "--cwd", tmpdir],
                ["git", "refs/heads/main", "--remote", "https://github.com/octocat/hello-world", "--cwd", tmpdir],
                ["git", "refs/heads/main", "--cwd", os.path.join(tmpdir, "missing")],
            ]:
                with self.subTest(bad_argv=bad_argv), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as cm:
                        probe.main(bad_argv)
                    self.assertEqual(cm.exception.code, 2)

    def test_git_mode_handles_ready_missing_ref_and_timeout(self):
        sha = "a" * 40
        with tempfile.TemporaryDirectory() as tmpdir:
            ok_proc = subprocess.CompletedProcess(
                args=["git"], returncode=0, stdout=f"{sha}\trefs/heads/main\n", stderr=""
            )
            with mock.patch.object(subprocess, "run", return_value=ok_proc):
                rc, data, _ = self._run_main(["git", "refs/heads/main", "--cwd", tmpdir], env={})
            self.assertEqual(rc, 0)
            self.assertEqual(data["status"], "ready")
            self.assertEqual(data["sha"], sha)

            missing_proc = subprocess.CompletedProcess(args=["git"], returncode=2, stdout="", stderr="")
            with mock.patch.object(subprocess, "run", return_value=missing_proc):
                rc, data, _ = self._run_main(["git", "refs/heads/main", "--cwd", tmpdir], env={})
            self.assertEqual(rc, 2)
            self.assertEqual(data["status"], "missing_ref")

            with mock.patch.object(
                subprocess, "run", side_effect=subprocess.TimeoutExpired(cmd="git", timeout=5)
            ):
                rc, data, _ = self._run_main(
                    ["--timeout", "5", "git", "refs/heads/main", "--cwd", tmpdir], env={}
                )
            self.assertEqual(rc, 2)
            self.assertEqual(data["status"], "consumer_timeout")


if __name__ == "__main__":
    unittest.main()
