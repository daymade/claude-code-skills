#!/usr/bin/env python3
"""Bidirectional adversarial tests for provider_registry.py (Python 3.9+ stdlib)."""

from __future__ import annotations

import http.server
import json
import os
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPT = SKILL_DIR / "scripts" / "provider_registry.py"


def run_cli(
    args: List[str],
    config_dir: Path,
    extra_env: Optional[Dict[str, str]] = None,
    script_path: Path = SCRIPT,
) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["API_PROVIDER_TOPUP_CONFIG_DIR"] = str(config_dir)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(script_path), *args],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=30,
    )


class _MockGatewayState:
    def __init__(self, expected_token: str) -> None:
        self.expected_token = expected_token
        self.requests: List[Dict[str, Any]] = []
        self.healthy = False
        self.force_status: Optional[int] = None
        self.redirect_location: Optional[str] = None


def _start_mock_server(
    expected_token: str,
) -> Tuple[socketserver.TCPServer, _MockGatewayState, str]:
    state = _MockGatewayState(expected_token)

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            auth = self.headers.get("Authorization")
            state.requests.append(
                {"method": "POST", "path": self.path, "auth": auth, "body": raw}
            )
            if state.redirect_location:
                self.send_response(302)
                self.send_header("Location", state.redirect_location)
                self.end_headers()
                return
            if state.force_status is not None:
                self.send_response(state.force_status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                # Echo token in error to verify client-side scrubbing
                self.wfile.write(
                    json.dumps({"error": "upstream_fail", "echo": auth}).encode("utf-8")
                )
                return
            if auth != f"Bearer {state.expected_token}":
                self.send_response(401)
                self.end_headers()
                self.wfile.write(b'{"error":"unauthorized"}')
                return
            state.healthy = True
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"reset": True, "provider": "example-provider"}).encode("utf-8"))

        def do_GET(self) -> None:
            auth = self.headers.get("Authorization")
            state.requests.append({"method": "GET", "path": self.path, "auth": auth})
            if auth != f"Bearer {state.expected_token}":
                self.send_response(401)
                self.end_headers()
                self.wfile.write(b'{"error":"unauthorized"}')
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    {"providers": {"example_provider": {"healthy": state.healthy}}}
                ).encode("utf-8")
            )

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, state, f"http://{host}:{port}"


class TestProviderRegistry(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="topup-reg-test-")
        self.root = Path(self._tmp.name)
        self.cfg_dir = self.root / "config"
        self.creds_file = self.root / "creds.md"
        self.creds_file.write_text("# Synthetic non-secret test fixture\n", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _save_valid_provider(
        self,
        slug: str = "example-provider",
        aliases: Optional[List[str]] = None,
        hook: Optional[Dict[str, Any]] = None,
        extra_args: Optional[List[str]] = None,
    ) -> subprocess.CompletedProcess:
        cred_ref = {
            "kind": "markdown_file",
            "path": str(self.creds_file),
            "email_pattern": r"\*\*Email\*\*:\s*`([^`]+)`",
            "password_pattern": r"\*\*Password\*\*:\s*`([^`]+)`",
        }
        cmd = [
            "save-provider",
            "--slug",
            slug,
            "--display-name",
            "Example Provider 示例",
            "--console-url",
            "https://console.example-api.invalid/dashboard?tab=overview",
            "--topup-url",
            "https://console.example-api.invalid/billing/topup?currency=USD",
            "--account-identifier",
            "user@example.com",
            "--browser-profile",
            "profile-main",
            "--preferred-channel",
            "wechat_pay",
            "--currency",
            "USD",
            "--fee-notes",
            "微信/支付宝扫码 0% 手续费; Use Bearer authentication on gateway",
            "--credential-ref-json",
            json.dumps(cred_ref),
        ]
        for alias in aliases or ["example", "ex-api"]:
            cmd.extend(["--alias", alias])
        if hook is not None:
            cmd.extend(["--post-topup-hook-json", json.dumps(hook)])
        if extra_args:
            cmd.extend(extra_args)
        return run_cli(cmd, self.cfg_dir)

    # ── Empty Store & Fail-Closed Defaults ───────────────────────────────────

    def test_empty_store_returns_needs_context_and_fail_closed_defaults(self) -> None:
        res = run_cli(["resolve", "--provider", "example-provider", "--mode", "topup-qr"], self.cfg_dir)
        self.assertEqual(res.returncode, 3, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["status"], "needs_context")
        self.assertFalse(data["ready"])
        self.assertEqual(data["reason"], "provider_not_found")
        prefs = data["preferences"]
        self.assertTrue(prefs["require_explicit_user_payment_action"])
        self.assertFalse(prefs["allow_auto_charge_saved_card"])
        self.assertEqual(prefs["max_autonomous_verification_probe_usd"], 0.0)

        bare = run_cli(["resolve", "--mode", "check-balance"], self.cfg_dir)
        self.assertEqual(bare.returncode, 3)
        bare_data = json.loads(bare.stdout)
        self.assertEqual(bare_data["reason"], "no_providers_registered")

    # ── Save, Partial Merge, Clear, Delete Guard & Permissions ───────────────

    def test_save_merge_clear_delete_and_permissions(self) -> None:
        r1 = self._save_valid_provider()
        self.assertEqual(r1.returncode, 0, r1.stderr)
        p_file = self.cfg_dir / "providers" / "example-provider.json"
        self.assertTrue(p_file.is_file())
        self.assertEqual(stat.S_IMODE(p_file.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.cfg_dir.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((self.cfg_dir / "providers").stat().st_mode), 0o700)

        # Partial update preserves untouched fields
        r2 = run_cli(
            ["save-provider", "--slug", "example-provider", "--notes", "Updated note only"],
            self.cfg_dir,
        )
        self.assertEqual(r2.returncode, 0, r2.stderr)
        saved = json.loads(r2.stdout)["profile"]
        self.assertEqual(saved["notes"], "Updated note only")
        self.assertEqual(saved["account_identifier"], "user@example.com")
        self.assertEqual(saved["console_url"], "https://console.example-api.invalid/dashboard?tab=overview")

        # --clear-field removes only the named optional field
        r3 = run_cli(
            ["save-provider", "--slug", "example-provider", "--clear-field", "fee_notes"],
            self.cfg_dir,
        )
        self.assertEqual(r3.returncode, 0, r3.stderr)
        cleared = json.loads(r3.stdout)["profile"]
        self.assertNotIn("fee_notes", cleared)
        self.assertEqual(cleared["notes"], "Updated note only")

        # delete-provider refuses without --confirm
        r_del_no = run_cli(["delete-provider", "--slug", "example-provider"], self.cfg_dir)
        self.assertEqual(r_del_no.returncode, 2)
        self.assertEqual(json.loads(r_del_no.stderr)["error"], "confirmation_required")
        self.assertTrue(p_file.is_file())

        # delete-provider succeeds with --confirm
        r_del_yes = run_cli(
            ["delete-provider", "--slug", "example-provider", "--confirm"], self.cfg_dir
        )
        self.assertEqual(r_del_yes.returncode, 0, r_del_yes.stderr)
        self.assertFalse(p_file.exists())

    # ── Liveness Invariant Across resolve / show-provider / list-providers ───

    def test_liveness_invariant_consistent_across_all_read_commands(self) -> None:
        self.assertEqual(self._save_valid_provider().returncode, 0)

        # Initially ready across all 3 commands
        res_ok = run_cli(["resolve", "--provider", "example-provider", "--mode", "topup-qr"], self.cfg_dir)
        self.assertEqual(res_ok.returncode, 0, res_ok.stderr)
        self.assertTrue(json.loads(res_ok.stdout)["ready"])

        # Remove local credential pointer file
        self.creds_file.unlink()

        res_stale = run_cli(["resolve", "--provider", "example-provider", "--mode", "topup-qr"], self.cfg_dir)
        self.assertEqual(res_stale.returncode, 3)
        d_resolve = json.loads(res_stale.stdout)
        self.assertEqual(d_resolve["status"], "needs_context")
        self.assertFalse(d_resolve["ready"])
        self.assertEqual(len(d_resolve["missing_local_paths"]), 1)
        self.assertEqual(d_resolve["missing_local_paths"][0]["field"], "credential_ref.path")

        show_stale = run_cli(["show-provider", "--slug", "example-provider", "--mode", "topup-qr"], self.cfg_dir)
        self.assertEqual(show_stale.returncode, 0, show_stale.stderr)
        d_show = json.loads(show_stale.stdout)
        self.assertFalse(d_show["ready"])
        self.assertEqual(d_show["missing_local_paths"], d_resolve["missing_local_paths"])

        list_stale = run_cli(["list-providers", "--mode", "topup-qr"], self.cfg_dir)
        self.assertEqual(list_stale.returncode, 0, list_stale.stderr)
        d_list = json.loads(list_stale.stdout)
        self.assertEqual(d_list["count"], 1)
        self.assertFalse(d_list["providers"][0]["ready"])
        self.assertEqual(d_list["providers"][0]["missing_local_paths"], d_resolve["missing_local_paths"])

    # ── Ambiguous Alias Tie ──────────────────────────────────────────────────

    def test_ambiguous_alias_tie_exits_3_and_exact_slug_wins(self) -> None:
        self.assertEqual(self._save_valid_provider("prov-a", aliases=["shared-api"]).returncode, 0)
        self.assertEqual(self._save_valid_provider("prov-b", aliases=["shared-api"]).returncode, 0)

        tie = run_cli(["resolve", "--provider", "shared-api", "--mode", "topup-qr"], self.cfg_dir)
        self.assertEqual(tie.returncode, 3)
        tie_data = json.loads(tie.stdout)
        self.assertEqual(tie_data["status"], "ambiguous")
        self.assertFalse(tie_data["ready"])
        self.assertEqual(sorted(c["slug"] for c in tie_data["candidates"]), ["prov-a", "prov-b"])

        # Bare resolve with 2 providers also exits 3 ambiguous
        bare = run_cli(["resolve", "--mode", "topup-qr"], self.cfg_dir)
        self.assertEqual(bare.returncode, 3)
        self.assertEqual(json.loads(bare.stdout)["status"], "ambiguous")

        # Exact slug resolves cleanly
        exact = run_cli(["resolve", "--provider", "prov-a", "--mode", "topup-qr"], self.cfg_dir)
        self.assertEqual(exact.returncode, 0, exact.stderr)
        self.assertEqual(json.loads(exact.stdout)["slug"], "prov-a")

    # ── Corruption, Non-UTF-8, Symlinks & Invalid Types (Exit 2, No Traceback)

    def test_corrupted_json_non_utf8_symlinks_and_bad_types_exit_2(self) -> None:
        providers_dir = self.cfg_dir / "providers"
        providers_dir.mkdir(parents=True, mode=0o700)

        # Malformed JSON
        (providers_dir / "bad-json.json").write_text("{not valid json", encoding="utf-8")
        r = run_cli(["show-provider", "--slug", "bad-json"], self.cfg_dir)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(json.loads(r.stderr)["error"], "malformed_json")
        (providers_dir / "bad-json.json").unlink()

        # Non-UTF-8 bytes
        (providers_dir / "bad-utf8.json").write_bytes(b"\xff\xfe\x00\x80")
        r = run_cli(["show-provider", "--slug", "bad-utf8"], self.cfg_dir)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(json.loads(r.stderr)["error"], "invalid_utf8")
        (providers_dir / "bad-utf8.json").unlink()

        # Scalar aliases instead of list
        (providers_dir / "bad-aliases.json").write_text(
            json.dumps({"schema_version": 1, "slug": "bad-aliases", "aliases": "not-a-list"}),
            encoding="utf-8",
        )
        r = run_cli(["show-provider", "--slug", "bad-aliases"], self.cfg_dir)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stderr)["error"], "invalid_schema")
        (providers_dir / "bad-aliases.json").unlink()

        # Symlinked provider file
        real_target = self.root / "outside.json"
        real_target.write_text(json.dumps({"schema_version": 1, "slug": "sym-prov"}), encoding="utf-8")
        (providers_dir / "sym-prov.json").symlink_to(real_target)
        r = run_cli(["show-provider", "--slug", "sym-prov"], self.cfg_dir)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stderr)["error"], "symlink_violation")
        (providers_dir / "sym-prov.json").unlink()

        # Symlinked preferences.json
        real_prefs = self.root / "outside-prefs.json"
        real_prefs.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
        (self.cfg_dir / "preferences.json").symlink_to(real_prefs)
        r = run_cli(["show-preferences"], self.cfg_dir)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stderr)["error"], "symlink_violation")
        (self.cfg_dir / "preferences.json").unlink()

        # Symlinked config directory
        sym_cfg = self.root / "sym-config"
        sym_cfg.symlink_to(self.cfg_dir)
        r = run_cli(["list-providers"], sym_cfg)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stderr)["error"], "symlink_violation")

        # Invalid slugs (use --slug=<val> so leading '-' reaches validate_slug)
        for bad_slug in ("../escape", "UPPER", "-leading", "has space", "a..b", "a" * 65):
            r = run_cli(["show-provider", f"--slug={bad_slug}"], self.cfg_dir)
            self.assertEqual(r.returncode, 2, f"slug should fail: {bad_slug}")
            self.assertEqual(json.loads(r.stderr)["error"], "invalid_slug")

        # Negative and NaN spend cap rejected
        for bad_cap in ("-0.01", "nan", "inf"):
            r = run_cli(
                ["save-preferences", "--max-autonomous-verification-probe-usd", bad_cap],
                self.cfg_dir,
            )
            self.assertEqual(r.returncode, 2, f"cap should fail: {bad_cap}")

    # ── Healthy FP Controls ──────────────────────────────────────────────────

    def test_healthy_fp_controls_pass(self) -> None:
        gw_cfg = self.root / "gateway.json"
        gw_cfg.write_text(json.dumps({"listen": {"service_token": "tok_runtime_only"}}), encoding="utf-8")
        # Test CGNAT 100.64.0.0/10 and RFC1918 hooks with dotted token path & password regex
        for host in ("127.0.0.1", "100.64.0.10", "192.168.10.5", "10.0.0.8"):
            hook = {
                "kind": "http_post_json",
                "url": f"http://{host}:8787/internal/reset",
                "method": "POST",
                "body": {"provider": "example-provider", "reason": "余额充值完成"},
                "auth_config_path": str(gw_cfg),
                "auth_token_json_path": "listen.service_token",
                "auth_scheme": "Bearer",
                "allow_non_private_host": False,
            }
            res = self._save_valid_provider(slug="fp-control", hook=hook)
            self.assertEqual(res.returncode, 0, f"FP control failed for {host}: {res.stderr}")

        # Dry-run succeeds and never prints the token
        dry = run_cli(["run-hook", "--slug", "fp-control", "--dry-run"], self.cfg_dir)
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertNotIn("tok_runtime_only", dry.stdout)
        self.assertNotIn("tok_runtime_only", dry.stderr)
        dry_data = json.loads(dry.stdout)
        self.assertEqual(dry_data["status"], "dry_run")
        self.assertTrue(dry_data["auth_resolved"])

    # ── Sneaky FN Bypasses (Anti-Secret Gate & Host/Scheme Guards) ───────────

    def test_sneaky_fn_secret_and_host_bypasses_rejected(self) -> None:
        # Dynamically construct synthetic attack literals so static secret scanners stay clean
        syn_sk = "sk" + "-" + "live" + "A1b2C3d4E5f6G7h8I9j0"
        syn_ghp = "ghp" + "_" + "A1b2C3d4E5f6G7h8I9j0K1l2"
        syn_aws = "AKIA" + "0123456789ABCDEF"
        syn_stripe = "cs_" + "live_" + "a1b2c3d4e5f6g7h8"
        syn_jwt = "eyJhbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiIxMjM0NTY3OCJ9" + "." + "abcdef123456"
        syn_pem = "-----BEGIN " + "PRIVATE KEY-----"
        syn_bearer = "Bearer " + "tok_secret_987654321"

        # 1. Nested api_key inside post_topup_hook.body
        nested_hook = {
            "kind": "http_post_json",
            "url": "http://127.0.0.1:8787/reset",
            "body": {"nested": {"api_key": "plaintext-secret"}},
        }
        r = self._save_valid_provider(slug="bad-nested", hook=nested_hook)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stderr)["error"], "secret_in_state")

        # 2. Secret-looking strings inside allowed fields (notes / console_url)
        for label, bad_val in (
            ("sk", syn_sk),
            ("ghp", syn_ghp),
            ("aws", syn_aws),
            ("stripe", syn_stripe),
            ("jwt", syn_jwt),
            ("pem", syn_pem),
            ("bearer", syn_bearer),
            ("query_token", "https://console.example-api.invalid/pay?token=abc123456"),
            ("fragment_token", "https://console.example-api.invalid/cb#access_token=abc123456"),
        ):
            r = run_cli(
                ["save-provider", "--slug", "bad-val", "--notes", bad_val],
                self.cfg_dir,
            )
            self.assertEqual(r.returncode, 2, f"FN bypass slipped through for {label}")
            self.assertEqual(json.loads(r.stderr)["error"], "secret_in_state")

        # 3. file:// hook scheme rejected
        r_file = self._save_valid_provider(
            slug="bad-scheme",
            hook={"kind": "http_post_json", "url": "file:///etc/passwd"},
        )
        self.assertEqual(r_file.returncode, 2)
        self.assertEqual(json.loads(r_file.stderr)["error"], "invalid_url")

        # 4. External hook host blocked without allow_non_private_host: true
        r_ext = self._save_valid_provider(
            slug="bad-host",
            hook={"kind": "http_post_json", "url": "https://api.example.com/reset"},
        )
        self.assertEqual(r_ext.returncode, 2)
        self.assertEqual(json.loads(r_ext.stderr)["error"], "disallowed_hook_host")

        # 5. External verify_url host blocked without allow_non_private_host: true
        r_ext_verify = self._save_valid_provider(
            slug="bad-verify-host",
            hook={
                "kind": "http_post_json",
                "url": "http://127.0.0.1:8787/reset",
                "verify_url": "https://api.example.com/status",
            },
        )
        self.assertEqual(r_ext_verify.returncode, 2)
        self.assertEqual(json.loads(r_ext_verify.stderr)["error"], "disallowed_hook_host")

        # 6. External host succeeds when allow_non_private_host: true is explicitly opted in
        r_ext_ok = self._save_valid_provider(
            slug="ext-optin",
            hook={
                "kind": "http_post_json",
                "url": "https://api.example.com/reset",
                "allow_non_private_host": True,
            },
        )
        self.assertEqual(r_ext_ok.returncode, 0, r_ext_ok.stderr)

        # 7. Secret planted directly on disk is also caught on read
        providers_dir = self.cfg_dir / "providers"
        (providers_dir / "tampered.json").write_text(
            json.dumps({"schema_version": 1, "slug": "tampered", "password": "raw"}),
            encoding="utf-8",
        )
        r_read = run_cli(["show-provider", "--slug", "tampered"], self.cfg_dir)
        self.assertEqual(r_read.returncode, 2)
        self.assertEqual(json.loads(r_read.stderr)["error"], "secret_in_state")

    # ── Live Loopback HTTP Server Hook Execution & Secret Non-Leakage ────────

    def test_run_hook_live_loopback_execute_verify_and_scrub(self) -> None:
        runtime_secret = "rt_" + "super_secret_token_424242"
        gw_cfg = self.root / "gateway-config.json"
        gw_cfg.write_text(
            json.dumps({"listen": {"service_token": runtime_secret}}),
            encoding="utf-8",
        )

        server, state, base_url = _start_mock_server(runtime_secret)
        try:
            hook = {
                "kind": "http_post_json",
                "url": f"{base_url}/internal/router/reset",
                "method": "POST",
                "body": {"provider": "example-provider", "action": "reset_circuit"},
                "auth_config_path": str(gw_cfg),
                "auth_token_json_path": "listen.service_token",
                "verify_url": f"{base_url}/internal/router/status",
                "verify_json_path": "providers.example_provider.healthy",
                "allow_non_private_host": False,
            }
            self.assertEqual(self._save_valid_provider("live-hook", hook=hook).returncode, 0)

            # Default (no flag) is dry-run: zero HTTP requests
            r_default = run_cli(["run-hook", "--slug", "live-hook"], self.cfg_dir)
            self.assertEqual(r_default.returncode, 0, r_default.stderr)
            self.assertEqual(len(state.requests), 0)
            self.assertNotIn(runtime_secret, r_default.stdout)
            self.assertNotIn(runtime_secret, r_default.stderr)

            # --execute runs POST + GET verify_url with bearer token in-memory
            r_exec = run_cli(["run-hook", "--slug", "live-hook", "--execute"], self.cfg_dir)
            self.assertEqual(r_exec.returncode, 0, r_exec.stderr)
            self.assertNotIn(runtime_secret, r_exec.stdout)
            self.assertNotIn(runtime_secret, r_exec.stderr)

            out = json.loads(r_exec.stdout)
            self.assertTrue(out["executed"])
            self.assertEqual(out["http_status"], 200)
            self.assertTrue(out["verification"]["extracted_found"])
            self.assertIs(out["verification"]["extracted_value"], True)
            self.assertEqual(len(state.requests), 2)
            self.assertEqual(state.requests[0]["auth"], f"Bearer {runtime_secret}")
            self.assertEqual(
                json.loads(state.requests[0]["body"]),
                {"provider": "example-provider", "action": "reset_circuit"},
            )

            # HTTP 500 error scrubs echoed token from stderr
            state.force_status = 500
            r_err = run_cli(["run-hook", "--slug", "live-hook", "--execute"], self.cfg_dir)
            self.assertEqual(r_err.returncode, 2)
            self.assertNotIn(runtime_secret, r_err.stdout)
            self.assertNotIn(runtime_secret, r_err.stderr)
            self.assertIn("[REDACTED]", r_err.stderr)

            # Redirect to external host blocked fail-closed
            state.force_status = None
            state.redirect_location = "https://external.example.com/steal"
            r_redir = run_cli(["run-hook", "--slug", "live-hook", "--execute"], self.cfg_dir)
            self.assertEqual(r_redir.returncode, 2)
            self.assertEqual(json.loads(r_redir.stderr)["error"], "disallowed_hook_host")

            # auth_env_var resolution and fail-closed when env var is missing
            state.redirect_location = None
            env_hook = {
                "kind": "http_post_json",
                "url": f"{base_url}/internal/router/reset",
                "method": "POST",
                "body": {"provider": "example-provider"},
                "auth_env_var": "TOPUP_TEST_GATEWAY_TOKEN",
                "allow_non_private_host": False,
            }
            self.assertEqual(self._save_valid_provider("env-hook", hook=env_hook).returncode, 0)
            r_missing_env = run_cli(["run-hook", "--slug", "env-hook", "--execute"], self.cfg_dir)
            self.assertEqual(r_missing_env.returncode, 2)
            self.assertEqual(json.loads(r_missing_env.stderr)["error"], "hook_auth_missing")

            r_env_ok = run_cli(
                ["run-hook", "--slug", "env-hook", "--execute"],
                self.cfg_dir,
                extra_env={"TOPUP_TEST_GATEWAY_TOKEN": runtime_secret},
            )
            self.assertEqual(r_env_ok.returncode, 0, r_env_ok.stderr)
            self.assertNotIn(runtime_secret, r_env_ok.stdout)
            self.assertNotIn(runtime_secret, r_env_ok.stderr)
        finally:
            server.shutdown()
            server.server_close()

    def test_all_credential_ref_kinds_and_none_hook(self) -> None:
        cases = [
            ("cred-autofill", {"kind": "browser_autofill", "origin_hint": "https://console.example-api.invalid"}),
            ("cred-env", {"kind": "env_var", "username_env": "EX_API_USER", "password_env": "EX_API_PASS"}),
            ("cred-keychain", {"kind": "keychain", "service": "example-api", "account": "user@example.com"}),
            ("cred-pm", {"kind": "password_manager_cli", "tool": "op", "item_ref": "Example API Console"}),
            ("cred-manual", {"kind": "manual_handoff", "login_url": "https://console.example-api.invalid/login"}),
        ]
        for slug, cred in cases:
            res = run_cli(
                [
                    "save-provider",
                    "--slug",
                    slug,
                    "--console-url",
                    "https://console.example-api.invalid/dashboard",
                    "--topup-url",
                    "https://console.example-api.invalid/billing",
                    "--account-identifier",
                    "user@example.com",
                    "--credential-ref-json",
                    json.dumps(cred),
                    "--post-topup-hook-json",
                    json.dumps({"kind": "none"}),
                ],
                self.cfg_dir,
            )
            self.assertEqual(res.returncode, 0, f"{slug} failed: {res.stderr}")
            resolved = run_cli(["resolve", "--provider", slug, "--mode", "topup-qr"], self.cfg_dir)
            self.assertEqual(resolved.returncode, 0, resolved.stderr)
            hook_none = run_cli(["run-hook", "--slug", slug, "--execute"], self.cfg_dir)
            self.assertEqual(hook_none.returncode, 0, hook_none.stderr)
            self.assertEqual(json.loads(hook_none.stdout)["status"], "no_hook")

    # ── Distribution-Form Symlinked Path With Spaces & --help Smoke ──────────

    def test_distribution_symlinked_path_with_spaces(self) -> None:
        space_parent = self.root / "tmp space dir"
        space_parent.mkdir(parents=True)
        sym_skill = space_parent / "api-provider-topup"
        sym_skill.symlink_to(SKILL_DIR)
        sym_script = sym_skill / "scripts" / "provider_registry.py"

        r_help = run_cli(["--help"], self.cfg_dir, script_path=sym_script)
        self.assertEqual(r_help.returncode, 0, r_help.stderr)
        self.assertIn("resolve", r_help.stdout)

        r_prefs = run_cli(["show-preferences"], self.cfg_dir, script_path=sym_script)
        self.assertEqual(r_prefs.returncode, 0, r_prefs.stderr)
        self.assertEqual(json.loads(r_prefs.stdout)["preferences"]["max_autonomous_verification_probe_usd"], 0.0)


if __name__ == "__main__":
    unittest.main()
