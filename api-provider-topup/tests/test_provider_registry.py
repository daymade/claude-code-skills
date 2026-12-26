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
    config_dir: Optional[Path],
    extra_env: Optional[Dict[str, str]] = None,
    script_path: Path = SCRIPT,
    cwd: Optional[Path] = None,
) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    if config_dir is not None:
        env["API_PROVIDER_TOPUP_CONFIG_DIR"] = str(config_dir)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(script_path), *args],
        env=env,
        cwd=str(cwd) if cwd else None,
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
        self.healthy: Any = False
        self.status_label: str = "depleted"
        self.include_healthy_key: bool = True
        self.force_status: Optional[int] = None
        self.redirect_location: Optional[str] = None
        self.require_auth_on_get: bool = True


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
                self.wfile.write(
                    json.dumps({"error": "upstream_fail", "echo": auth}).encode("utf-8")
                )
                return
            if auth != f"Bearer {state.expected_token}":
                self.send_response(401)
                self.end_headers()
                self.wfile.write(b'{"error":"unauthorized"}')
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"reset": True, "echo_secret": auth}).encode("utf-8"))

        def do_GET(self) -> None:
            auth = self.headers.get("Authorization")
            state.requests.append({"method": "GET", "path": self.path, "auth": auth})
            if state.require_auth_on_get and auth != f"Bearer {state.expected_token}":
                self.send_response(401)
                self.end_headers()
                self.wfile.write(b'{"error":"unauthorized"}')
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            prov_obj: Dict[str, Any] = {"state": state.status_label}
            if state.include_healthy_key:
                prov_obj["healthy"] = state.healthy
            self.wfile.write(
                json.dumps({"providers": {"example_provider": prov_obj}}).encode("utf-8")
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
        self.creds_file.write_text(
            "# Provider Accounts\n\n"
            "## Example Provider (Primary)\n"
            "- **Email**: `user@example.com`\n"
            "- **Password**: `synthetic-fixture-placeholder`\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _save_valid_provider(
        self,
        slug: str = "example-provider",
        aliases: Optional[List[str]] = None,
        hook: Optional[Dict[str, Any]] = None,
        cred_ref: Optional[Dict[str, Any]] = None,
        extra_args: Optional[List[str]] = None,
        cwd: Optional[Path] = None,
    ) -> subprocess.CompletedProcess:
        default_cred = {
            "kind": "markdown_file",
            "path": str(self.creds_file),
            "section_hint": "Example Provider (Primary)",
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
            json.dumps(cred_ref if cred_ref is not None else default_cred),
        ]
        for alias in aliases or ["example", "ex-api"]:
            cmd.extend(["--alias", alias])
        if hook is not None:
            cmd.extend(["--post-topup-hook-json", json.dumps(hook)])
        if extra_args:
            cmd.extend(extra_args)
        return run_cli(cmd, self.cfg_dir, cwd=cwd)

    # ── P1.1: Immutable Payment Safety Invariants ────────────────────────────

    def test_immutable_payment_safety_invariants_reject_unsafe_prefs(self) -> None:
        # CLI attempts to disable payment safety MUST fail closed (exit 2)
        r1 = run_cli(
            ["save-preferences", "--require-explicit-user-payment-action", "false"],
            self.cfg_dir,
        )
        self.assertEqual(r1.returncode, 2)
        self.assertEqual(json.loads(r1.stderr)["error"], "unsafe_payment_policy")

        r2 = run_cli(
            ["save-preferences", "--allow-auto-charge-saved-card", "true"],
            self.cfg_dir,
        )
        self.assertEqual(r2.returncode, 2)
        self.assertEqual(json.loads(r2.stderr)["error"], "unsafe_payment_policy")

        # Tampered preferences.json on disk also fails closed on read
        self.cfg_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        (self.cfg_dir / "preferences.json").write_text(
            json.dumps({"schema_version": 1, "allow_auto_charge_saved_card": True}),
            encoding="utf-8",
        )
        r3 = run_cli(["show-preferences"], self.cfg_dir)
        self.assertEqual(r3.returncode, 2)
        self.assertEqual(json.loads(r3.stderr)["error"], "unsafe_payment_policy")

    # ── P1.2: Order-Bound Settlement Receipt & Reconciliation Gate ───────────

    def test_order_bound_receipt_lifecycle_and_settlement_reconciliation(self) -> None:
        self.assertEqual(self._save_valid_provider().returncode, 0)

        # Without a receipt, confirm-and-recover MUST NOT be ready
        r_missing = run_cli(
            ["resolve", "--provider", "example-provider", "--mode", "confirm-and-recover"],
            self.cfg_dir,
        )
        self.assertEqual(r_missing.returncode, 3)
        d_missing = json.loads(r_missing.stdout)
        self.assertFalse(d_missing["ready"])
        self.assertEqual(d_missing["receipt_status"], "missing")
        self.assertIn("active_receipt", d_missing["missing_blocking"])

        # Inline override works when user supplies opening balance + expected credit
        r_inline = run_cli(
            [
                "resolve",
                "--provider",
                "example-provider",
                "--mode",
                "confirm-and-recover",
                "--opening-balance",
                "4.0",
                "--expected-credit",
                "10.0",
            ],
            self.cfg_dir,
        )
        self.assertEqual(r_inline.returncode, 0, r_inline.stderr)
        self.assertEqual(json.loads(r_inline.stdout)["receipt_status"], "inline_override")

        # Persist receipt after QR generation
        r_save = run_cli(
            [
                "save-receipt",
                "--slug",
                "example-provider",
                "--account",
                "user@example.com",
                "--currency",
                "USD",
                "--opening-balance",
                "4.00",
                "--expected-credit",
                "10.00",
                "--order-id",
                "ord_20261226_001",
                "--order-evidence",
                "Checkout order #ord_20261226_001 created for $10.00",
                "--qr-pixel-sha256",
                "a" * 64,
            ],
            self.cfg_dir,
        )
        self.assertEqual(r_save.returncode, 0, r_save.stderr)

        # Now confirm-and-recover resolves ready=True
        r_ready = run_cli(
            ["resolve", "--provider", "example-provider", "--mode", "confirm-and-recover"],
            self.cfg_dir,
        )
        self.assertEqual(r_ready.returncode, 0, r_ready.stderr)
        d_ready = json.loads(r_ready.stdout)
        self.assertTrue(d_ready["ready"])
        self.assertEqual(d_ready["receipt_status"], "present")
        self.assertEqual(d_ready["receipt"]["order_id"], "ord_20261226_001")

        # P1.2 counterexample: $4 opening + $10 expected, closing is $5 (+$1 unrelated credit)
        r_short = run_cli(
            ["verify-settlement", "--slug", "example-provider", "--closing-balance", "5.00"],
            self.cfg_dir,
        )
        self.assertEqual(r_short.returncode, 3)
        d_short = json.loads(r_short.stdout)
        self.assertEqual(d_short["status"], "reconciliation_needed")
        self.assertFalse(d_short["settled"])
        self.assertAlmostEqual(d_short["shortfall"], 9.0)

        # Exact $14 closing balance settles and marks receipt balance_confirmed
        r_ok = run_cli(
            [
                "verify-settlement",
                "--slug",
                "example-provider",
                "--closing-balance",
                "14.00",
                "--order-paid-confirmed",
                "--mark-confirmed",
            ],
            self.cfg_dir,
        )
        self.assertEqual(r_ok.returncode, 0, r_ok.stderr)
        d_ok = json.loads(r_ok.stdout)
        self.assertTrue(d_ok["settled"])
        self.assertEqual(d_ok["phase"], "balance_confirmed")

        # clear-receipt requires --confirm
        r_clear_no = run_cli(["clear-receipt", "--slug", "example-provider"], self.cfg_dir)
        self.assertEqual(r_clear_no.returncode, 2)
        r_clear_yes = run_cli(
            ["clear-receipt", "--slug", "example-provider", "--confirm"], self.cfg_dir
        )
        self.assertEqual(r_clear_yes.returncode, 0, r_clear_yes.stderr)

    # ── P1.3 & P2.2: Uniform URL/Port/Userinfo Checks & Dir Mode Hardening ──

    def test_uniform_url_userinfo_port_validation_and_dir_chmod(self) -> None:
        # P1.3 counterexample: browser_autofill origin_hint with URL userinfo MUST exit 2
        r_origin = self._save_valid_provider(
            slug="bad-origin",
            cred_ref={
                "kind": "browser_autofill",
                "origin_hint": "https://user:pass@console.example-api.invalid/login",
            },
        )
        self.assertEqual(r_origin.returncode, 2)
        self.assertEqual(json.loads(r_origin.stderr)["error"], "secret_in_state")

        # Embedded URL userinfo in free-form notes also rejected
        r_notes_ui = run_cli(
            ["save-provider", "--slug", "bad-notes-ui", "--notes", "see https://alice:pw@example.invalid/a"],
            self.cfg_dir,
        )
        self.assertEqual(r_notes_ui.returncode, 2)
        self.assertEqual(json.loads(r_notes_ui.stderr)["error"], "secret_in_state")

        # P2.2 counterexample: non-numeric or out-of-range TCP ports MUST exit 2
        for bad_url in (
            "http://127.0.0.1:abc/reset",
            "http://127.0.0.1:0/reset",
            "http://127.0.0.1:70000/reset",
            "http://127.0.0.1:/reset",
        ):
            r_port = self._save_valid_provider(
                slug="bad-port",
                hook={"kind": "http_post_json", "url": bad_url},
            )
            self.assertEqual(r_port.returncode, 2, f"port should fail: {bad_url}")
            self.assertEqual(json.loads(r_port.stderr)["error"], "invalid_url")

        # P2.2: existing 0755 config dir is tightened to 0700 on save-provider
        self.cfg_dir.mkdir(parents=True, mode=0o755, exist_ok=True)
        os.chmod(self.cfg_dir, 0o755)
        self.assertEqual(self._save_valid_provider(slug="chmod-check").returncode, 0)
        self.assertEqual(stat.S_IMODE(self.cfg_dir.stat().st_mode), 0o700)

        # P2.5: empty API_PROVIDER_TOPUP_CONFIG_DIR falls back to XDG_CONFIG_HOME
        fake_xdg = self.root / "xdg"
        r_empty_env = run_cli(
            ["show-preferences"],
            config_dir=None,
            extra_env={"API_PROVIDER_TOPUP_CONFIG_DIR": "   ", "XDG_CONFIG_HOME": str(fake_xdg)},
        )
        self.assertEqual(r_empty_env.returncode, 0, r_empty_env.stderr)
        self.assertEqual(
            json.loads(r_empty_env.stdout)["config_dir"],
            str(fake_xdg / "api-provider-topup"),
        )

    # ── P1.4: Exact Private/CGNAT/ULA CIDRs, No Redirects, Origin-Scoped Auth

    def test_exact_private_cidr_policy_rejects_doc_and_link_local_ranges(self) -> None:
        # P1.4 counterexamples: RFC 5737 TEST-NET-1, RFC 3849 doc IPv6, link-local, MagicDNS
        for blocked_url in (
            "http://192.0.2.1:8787/reset",
            "http://[2001:db8::1]:8787/reset",
            "http://169.254.169.254/latest/meta-data",
            "http://0.0.0.0:8787/reset",
            "https://gateway.tailnet.ts.net/reset",
            "https://api.example.com/reset",
        ):
            r = self._save_valid_provider(
                slug="blocked-host",
                hook={"kind": "http_post_json", "url": blocked_url, "allow_non_private_host": False},
            )
            self.assertEqual(r.returncode, 2, f"should reject {blocked_url}")
            self.assertEqual(json.loads(r.stderr)["error"], "disallowed_hook_host")

        # Allowed exact private/loopback/CGNAT/ULA addresses
        for allowed_url in (
            "http://localhost:8787/reset",
            "http://127.0.0.1:8787/reset",
            "http://[::1]:8787/reset",
            "http://10.0.0.8:8787/reset",
            "http://172.16.1.2:8787/reset",
            "http://192.168.10.5:8787/reset",
            "http://100.64.0.10:8787/reset",
            "http://[fd00::1]:8787/reset",
        ):
            r = self._save_valid_provider(
                slug="allowed-host",
                hook={"kind": "http_post_json", "url": allowed_url, "allow_non_private_host": False},
            )
            self.assertEqual(r.returncode, 0, f"should allow {allowed_url}: {r.stderr}")

    # ── P1.4 + P1.5: Typed Verification, Dry-Run Auth Fail-Closed, Exit 4 & --verify-only

    def test_run_hook_origin_scoped_auth_no_redirect_expectations_and_verify_only(self) -> None:
        runtime_secret = "rt_" + "super_secret_token_424242"
        gw_cfg = self.root / "gateway-config.json"
        gw_cfg.write_text(json.dumps({"listen": {"service_token": runtime_secret}}), encoding="utf-8")

        server1, state1, base1 = _start_mock_server(runtime_secret)
        server2, state2, base2 = _start_mock_server(runtime_secret)
        state2.require_auth_on_get = False
        state2.healthy = True
        try:
            # 1. Dry-run MUST fail closed (exit 2) when configured auth key is missing
            bad_cfg = self.root / "bad-gateway.json"
            bad_cfg.write_text(json.dumps({"listen": {}}), encoding="utf-8")
            self.assertEqual(
                self._save_valid_provider(
                    "dry-fail",
                    hook={
                        "kind": "http_post_json",
                        "url": f"{base1}/reset",
                        "auth_config_path": str(bad_cfg),
                        "auth_token_json_path": "listen.service_token",
                    },
                ).returncode,
                0,
            )
            r_dry_fail = run_cli(["run-hook", "--slug", "dry-fail", "--dry-run"], self.cfg_dir)
            self.assertEqual(r_dry_fail.returncode, 2)
            self.assertEqual(json.loads(r_dry_fail.stderr)["error"], "hook_auth_missing")

            # 2. P1.5 counterexample: POST 200 + GET healthy=false -> MUST exit 4 (write_succeeded=true)
            hook = {
                "kind": "http_post_json",
                "url": f"{base1}/internal/router/reset",
                "method": "POST",
                "body": {"provider": "example-provider"},
                "auth_config_path": str(gw_cfg),
                "auth_token_json_path": "listen.service_token",
                "verify_url": f"{base1}/internal/router/status",
                "verify_json_path": "providers.example_provider.healthy",
                "verify_expect_equals": True,
            }
            self.assertEqual(self._save_valid_provider("live-hook", hook=hook).returncode, 0)

            state1.healthy = False
            r_unhealthy = run_cli(["run-hook", "--slug", "live-hook", "--execute"], self.cfg_dir)
            self.assertEqual(r_unhealthy.returncode, 4, r_unhealthy.stderr)
            d_unhealthy = json.loads(r_unhealthy.stdout)
            self.assertEqual(d_unhealthy["status"], "verification_failed")
            self.assertTrue(d_unhealthy["write_succeeded"])
            self.assertFalse(d_unhealthy["verified"])
            self.assertNotIn(runtime_secret, r_unhealthy.stdout)
            self.assertNotIn(runtime_secret, r_unhealthy.stderr)

            # Strict JSON type equality: integer 1 must NOT satisfy verify_expect_equals: true
            state1.healthy = 1
            r_int = run_cli(["run-hook", "--slug", "live-hook", "--verify-only"], self.cfg_dir)
            self.assertEqual(r_int.returncode, 4)

            # Missing verify_json_path -> exit 4 with verify_path_missing
            state1.include_healthy_key = False
            r_missing_path = run_cli(["run-hook", "--slug", "live-hook", "--verify-only"], self.cfg_dir)
            self.assertEqual(r_missing_path.returncode, 4)
            self.assertEqual(json.loads(r_missing_path.stdout)["status"], "verify_path_missing")

            # Now gateway becomes healthy -> --verify-only exits 0 WITHOUT sending another POST!
            post_count_before = sum(1 for req in state1.requests if req["method"] == "POST")
            state1.include_healthy_key = True
            state1.healthy = True
            r_ver_ok = run_cli(["run-hook", "--slug", "live-hook", "--verify-only"], self.cfg_dir)
            self.assertEqual(r_ver_ok.returncode, 0, r_ver_ok.stderr)
            d_ver = json.loads(r_ver_ok.stdout)
            self.assertEqual(d_ver["status"], "verified")
            self.assertFalse(d_ver["executed_mutation"])
            self.assertTrue(d_ver["verified"])
            post_count_after = sum(1 for req in state1.requests if req["method"] == "POST")
            self.assertEqual(post_count_before, post_count_after)

            # 3. P1.4: HTTP 302 redirect (even same-host) is blocked fail-closed (no auth forward)
            state1.redirect_location = f"{base1}/other"
            r_redir = run_cli(["run-hook", "--slug", "live-hook", "--execute"], self.cfg_dir)
            self.assertEqual(r_redir.returncode, 2)
            self.assertEqual(json.loads(r_redir.stderr)["error"], "redirect_blocked")
            state1.redirect_location = None

            # 4. P1.4: HTTP 500 error produces minimal output (never echoes upstream error body/secret)
            state1.force_status = 500
            r_500 = run_cli(["run-hook", "--slug", "live-hook", "--execute"], self.cfg_dir)
            self.assertEqual(r_500.returncode, 2)
            self.assertNotIn(runtime_secret, r_500.stderr)
            self.assertNotIn("upstream_fail", r_500.stderr)
            state1.force_status = None

            # 5. P1.4: Distinct-origin verify_url does NOT receive mutation Authorization header
            cross_hook = {
                "kind": "http_post_json",
                "url": f"{base1}/internal/router/reset",
                "method": "POST",
                "body": {"provider": "example-provider"},
                "auth_config_path": str(gw_cfg),
                "auth_token_json_path": "listen.service_token",
                "verify_url": f"{base2}/internal/router/status",
                "verify_json_path": "providers.example_provider.healthy",
                "verify_expect_equals": True,
            }
            self.assertEqual(self._save_valid_provider("cross-origin", hook=cross_hook).returncode, 0)
            r_cross = run_cli(["run-hook", "--slug", "cross-origin", "--execute"], self.cfg_dir)
            self.assertEqual(r_cross.returncode, 0, r_cross.stderr)
            d_cross = json.loads(r_cross.stdout)
            self.assertFalse(d_cross["verification"]["same_origin"])
            self.assertFalse(d_cross["verification"]["auth_sent"])
            self.assertIsNone(state2.requests[-1]["auth"])
        finally:
            server1.shutdown()
            server1.server_close()
            server2.shutdown()
            server2.server_close()

    # ── P1.6: Mode-Scoped Readiness, Prerequisite Verification, Path Canon & Precedence

    def test_mode_scoped_readiness_prerequisites_canonical_paths_and_profile_precedence(self) -> None:
        # 1. Relative credential path saved from dir_a still resolves ready from dir_b
        dir_a = self.root / "dir_a"
        dir_b = self.root / "dir_b"
        dir_a.mkdir()
        dir_b.mkdir()
        rel_creds = dir_a / "local_creds.md"
        rel_creds.write_text(
            "**Email**: `user@example.com`\n**Password**: `placeholder-only`\n",
            encoding="utf-8",
        )
        opt_doc = dir_a / "extra_notes.md"
        opt_doc.write_text("Supplemental billing notes\n", encoding="utf-8")
        missing_hook_cfg = self.root / "not-yet-created-gw.json"

        r_save = self._save_valid_provider(
            slug="rel-path",
            cred_ref={
                "kind": "markdown_file",
                "path": "./local_creds.md",
                "email_pattern": r"\*\*Email\*\*:\s*`([^`]+)`",
                "password_pattern": r"\*\*Password\*\*:\s*`([^`]+)`",
            },
            hook={
                "kind": "http_post_json",
                "url": "http://127.0.0.1:8787/reset",
                "auth_config_path": str(missing_hook_cfg),
                "auth_token_json_path": "listen.service_token",
            },
            extra_args=["--extra-doc-path", "./extra_notes.md"],
            cwd=dir_a,
        )
        self.assertEqual(r_save.returncode, 0, r_save.stderr)

        # Delete optional doc -> check-balance & topup-qr MUST STILL be ready from dir_b!
        # Also missing hook auth config MUST NOT block check-balance or topup-qr!
        opt_doc.unlink()
        for mode in ("check-balance", "topup-qr", "register"):
            r = run_cli(["resolve", "--provider", "rel-path", "--mode", mode], self.cfg_dir, cwd=dir_b)
            self.assertEqual(r.returncode, 0, f"{mode} should stay ready: {r.stdout} {r.stderr}")
            d = json.loads(r.stdout)
            self.assertTrue(d["ready"])
            self.assertEqual(len(d["missing_local_paths"]), 0)
            self.assertGreaterEqual(len(d["missing_optional_paths"]), 1)

        # In confirm-and-recover (with receipt), missing hook auth config DOES block ready!
        self.assertEqual(
            run_cli(
                [
                    "save-receipt",
                    "--slug",
                    "rel-path",
                    "--account",
                    "user@example.com",
                    "--currency",
                    "USD",
                    "--opening-balance",
                    "1",
                    "--expected-credit",
                    "5",
                ],
                self.cfg_dir,
            ).returncode,
            0,
        )
        r_rec = run_cli(
            ["resolve", "--provider", "rel-path", "--mode", "confirm-and-recover"],
            self.cfg_dir,
            cwd=dir_b,
        )
        self.assertEqual(r_rec.returncode, 3)
        d_rec = json.loads(r_rec.stdout)
        self.assertFalse(d_rec["ready"])
        self.assertEqual(d_rec["missing_local_paths"][0]["field"], "post_topup_hook.auth_config_path")

        # 2. Unset env_var credential -> ready=False across resolve/show/list; once set -> ready=True
        self.assertEqual(
            self._save_valid_provider(
                slug="env-cred",
                cred_ref={"kind": "env_var", "password_env": "TOPUP_UNITTEST_MISSING_PW"},
            ).returncode,
            0,
        )
        r_unset = run_cli(
            ["resolve", "--provider", "env-cred", "--mode", "check-balance"], self.cfg_dir
        )
        self.assertEqual(r_unset.returncode, 3)
        d_unset = json.loads(r_unset.stdout)
        self.assertFalse(d_unset["ready"])
        self.assertEqual(d_unset["missing_env_vars"][0]["env_var"], "TOPUP_UNITTEST_MISSING_PW")

        r_show_unset = run_cli(
            ["show-provider", "--slug", "env-cred", "--mode", "check-balance"], self.cfg_dir
        )
        self.assertEqual(r_show_unset.returncode, 0)
        self.assertFalse(json.loads(r_show_unset.stdout)["ready"])

        r_set = run_cli(
            ["resolve", "--provider", "env-cred", "--mode", "check-balance"],
            self.cfg_dir,
            extra_env={"TOPUP_UNITTEST_MISSING_PW": "present-for-test"},
        )
        self.assertEqual(r_set.returncode, 0, r_set.stderr)
        self.assertTrue(json.loads(r_set.stdout)["ready"])

        # 3. Invalid Markdown regex rejected on save, and non-matching regex sets ready=False
        r_bad_re = self._save_valid_provider(
            slug="bad-re",
            cred_ref={"kind": "markdown_file", "path": str(self.creds_file), "password_pattern": "[unclosed"},
        )
        self.assertEqual(r_bad_re.returncode, 2)
        self.assertEqual(json.loads(r_bad_re.stderr)["error"], "invalid_regex")

        self.assertEqual(
            self._save_valid_provider(
                slug="nomatch-re",
                cred_ref={
                    "kind": "markdown_file",
                    "path": str(self.creds_file),
                    "password_pattern": r"NONEXISTENT_LABEL:\s*(\S+)",
                },
            ).returncode,
            0,
        )
        r_nomatch = run_cli(
            ["resolve", "--provider", "nomatch-re", "--mode", "check-balance"], self.cfg_dir
        )
        self.assertEqual(r_nomatch.returncode, 3)
        d_nm = json.loads(r_nomatch.stdout)
        self.assertFalse(d_nm["ready"])
        self.assertEqual(d_nm["credential_issues"][0]["reason"], "pattern_no_match")

        # 4. Browser profile precedence: credential_ref > provider > preferences
        self.assertEqual(
            run_cli(["save-preferences", "--default-browser-profile", "pref-prof"], self.cfg_dir).returncode,
            0,
        )
        self.assertEqual(
            self._save_valid_provider(
                slug="bp-order",
                cred_ref={
                    "kind": "browser_autofill",
                    "origin_hint": "https://console.example-api.invalid",
                    "browser_profile": "cred-prof",
                },
            ).returncode,
            0,
        )
        d_bp1 = json.loads(
            run_cli(["resolve", "--provider", "bp-order", "--mode", "check-balance"], self.cfg_dir).stdout
        )
        self.assertEqual(d_bp1["resolved_browser_profile"], "cred-prof")
        self.assertEqual(d_bp1["browser_profile_source"], "credential_ref")

        # Replace credential_ref without browser_profile -> falls back to provider.browser_profile
        self.assertEqual(
            run_cli(
                [
                    "save-provider",
                    "--slug",
                    "bp-order",
                    "--credential-ref-json",
                    json.dumps({"kind": "browser_autofill", "origin_hint": "https://console.example-api.invalid"}),
                ],
                self.cfg_dir,
            ).returncode,
            0,
        )
        d_bp2 = json.loads(
            run_cli(["resolve", "--provider", "bp-order", "--mode", "check-balance"], self.cfg_dir).stdout
        )
        self.assertEqual(d_bp2["resolved_browser_profile"], "profile-main")
        self.assertEqual(d_bp2["browser_profile_source"], "provider")

        # Clear provider browser_profile -> falls back to preferences.default_browser_profile
        self.assertEqual(
            run_cli(["save-provider", "--slug", "bp-order", "--clear-field", "browser_profile"], self.cfg_dir).returncode,
            0,
        )
        d_bp3 = json.loads(
            run_cli(["resolve", "--provider", "bp-order", "--mode", "check-balance"], self.cfg_dir).stdout
        )
        self.assertEqual(d_bp3["resolved_browser_profile"], "pref-prof")
        self.assertEqual(d_bp3["browser_profile_source"], "preferences")

    # ── Existing Core Controls (Empty Store, Merge/Clear/Delete, Tie, Corruption, Symlinks, FN Secrets)

    def test_empty_store_merge_clear_delete_ties_and_corruption(self) -> None:
        res = run_cli(["resolve", "--provider", "missing", "--mode", "topup-qr"], self.cfg_dir)
        self.assertEqual(res.returncode, 3)
        data = json.loads(res.stdout)
        self.assertEqual(data["reason"], "provider_not_found")
        self.assertTrue(data["preferences"]["require_explicit_user_payment_action"])
        self.assertFalse(data["preferences"]["allow_auto_charge_saved_card"])
        self.assertEqual(data["preferences"]["max_autonomous_verification_probe_usd"], 0.0)

        # Save, partial update, clear, delete guard
        self.assertEqual(self._save_valid_provider("prov-a", aliases=["shared"]).returncode, 0)
        self.assertEqual(self._save_valid_provider("prov-b", aliases=["shared"]).returncode, 0)
        tie = run_cli(["resolve", "--provider", "shared", "--mode", "topup-qr"], self.cfg_dir)
        self.assertEqual(tie.returncode, 3)
        self.assertEqual(json.loads(tie.stdout)["status"], "ambiguous")

        # Partial update preserves untouched slots
        upd = run_cli(["save-provider", "--slug", "prov-a", "--notes", "Updated"], self.cfg_dir)
        self.assertEqual(upd.returncode, 0)
        self.assertEqual(json.loads(upd.stdout)["profile"]["account_identifier"], "user@example.com")

        # Delete requires --confirm
        self.assertEqual(run_cli(["delete-provider", "--slug", "prov-b"], self.cfg_dir).returncode, 2)
        self.assertEqual(
            run_cli(["delete-provider", "--slug", "prov-b", "--confirm"], self.cfg_dir).returncode, 0
        )

        # Malformed JSON, non-UTF-8, scalar aliases, symlinks, bad slugs
        pdir = self.cfg_dir / "providers"
        (pdir / "bad-json.json").write_text("{bad", encoding="utf-8")
        self.assertEqual(run_cli(["show-provider", "--slug", "bad-json"], self.cfg_dir).returncode, 2)
        (pdir / "bad-json.json").unlink()

        (pdir / "bad-utf8.json").write_bytes(b"\xff\xfe\x00")
        self.assertEqual(run_cli(["show-provider", "--slug", "bad-utf8"], self.cfg_dir).returncode, 2)
        (pdir / "bad-utf8.json").unlink()

        (pdir / "bad-al.json").write_text(
            json.dumps({"schema_version": 1, "slug": "bad-al", "aliases": "scalar"}), encoding="utf-8"
        )
        self.assertEqual(run_cli(["show-provider", "--slug", "bad-al"], self.cfg_dir).returncode, 2)
        (pdir / "bad-al.json").unlink()

        sym_cfg = self.root / "sym-cfg"
        sym_cfg.symlink_to(self.cfg_dir)
        self.assertEqual(run_cli(["list-providers"], sym_cfg).returncode, 2)

        for bad_slug in ("../escape", "UPPER", "-leading", "a..b", "a" * 65):
            r = run_cli(["show-provider", f"--slug={bad_slug}"], self.cfg_dir)
            self.assertEqual(r.returncode, 2)
            self.assertEqual(json.loads(r.stderr)["error"], "invalid_slug")

    def test_sneaky_fn_secret_bypasses_and_distribution_symlink_with_spaces(self) -> None:
        syn_sk = "sk" + "-" + "live" + "A1b2C3d4E5f6G7h8I9j0"
        syn_stripe = "cs_" + "live_" + "a1b2c3d4e5f6g7h8"
        syn_jwt = "eyJhbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiIxMjM0NTY3OCJ9" + "." + "abcdef123456"
        syn_bearer = "Bearer " + "tok_secret_987654321"

        for bad_val in (syn_sk, syn_stripe, syn_jwt, syn_bearer, "https://x.invalid/p?token=abc12345"):
            r = run_cli(["save-provider", "--slug", "bad-sec", "--notes", bad_val], self.cfg_dir)
            self.assertEqual(r.returncode, 2)
            self.assertEqual(json.loads(r.stderr)["error"], "secret_in_state")

        r_nested = self._save_valid_provider(
            slug="bad-nested",
            hook={"kind": "http_post_json", "url": "http://127.0.0.1:8787/r", "body": {"x": {"api_key": "1"}}},
        )
        self.assertEqual(r_nested.returncode, 2)

        # Distribution-form symlinked directory with spaces
        space_parent = self.root / "tmp space dir"
        space_parent.mkdir(parents=True)
        sym_skill = space_parent / "api-provider-topup"
        sym_skill.symlink_to(SKILL_DIR)
        sym_script = sym_skill / "scripts" / "provider_registry.py"
        r_help = run_cli(["--help"], self.cfg_dir, script_path=sym_script)
        self.assertEqual(r_help.returncode, 0, r_help.stderr)
        self.assertIn("verify-settlement", r_help.stdout)


if __name__ == "__main__":
    unittest.main()
