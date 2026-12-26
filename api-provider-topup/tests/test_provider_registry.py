#!/usr/bin/env python3
"""Bidirectional adversarial tests for provider_registry.py (Python 3.9+ stdlib)."""

from __future__ import annotations

import http.server
import importlib.util
import io
import json
import os
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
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
        self.drop_post_connection: bool = False
        self.get_short_content_length_extra: int = 0
        self.custom_get_body: Optional[Dict[str, Any]] = None
        self.post_entered_event: Optional[threading.Event] = None
        self.post_release_event: Optional[threading.Event] = None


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
            if state.post_entered_event is not None:
                state.post_entered_event.set()
            if state.post_release_event is not None:
                state.post_release_event.wait(timeout=10.0)
            if state.drop_post_connection:
                self.close_connection = True
                return
            if state.redirect_location:
                self.send_response(302)
                self.send_header("Location", state.redirect_location)
                self.end_headers()
                return
            if state.force_status is not None:
                body = json.dumps({"error": "upstream_fail", "echo": auth}).encode("utf-8")
                self.send_response(state.force_status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if auth != f"Bearer {state.expected_token}":
                body = b'{"error":"unauthorized"}'
                self.send_response(401)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            body = json.dumps({"reset": True, "echo_secret": auth}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            auth = self.headers.get("Authorization")
            state.requests.append({"method": "GET", "path": self.path, "auth": auth})
            if state.require_auth_on_get and auth != f"Bearer {state.expected_token}":
                body = b'{"error":"unauthorized"}'
                self.send_response(401)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if state.custom_get_body is not None:
                payload_obj = state.custom_get_body
            else:
                prov_obj: Dict[str, Any] = {"state": state.status_label}
                if state.include_healthy_key:
                    prov_obj["healthy"] = state.healthy
                payload_obj = {"providers": {"example_provider": prov_obj}}
            body = json.dumps(payload_obj).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body) + state.get_short_content_length_extra))
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()
            if state.get_short_content_length_extra > 0:
                self.close_connection = True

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

    def _save_and_confirm_receipt(
        self,
        slug: str,
        order_id: str = "ord_test_001",
        account: str = "user@example.com",
        currency: str = "USD",
        opening: str = "4.00",
        expected: str = "10.00",
        closing: str = "14.00",
    ) -> str:
        r_s = run_cli(
            [
                "save-receipt",
                "--slug",
                slug,
                "--account",
                account,
                "--currency",
                currency,
                "--opening-balance",
                opening,
                "--expected-credit",
                expected,
                "--order-id",
                order_id,
            ],
            self.cfg_dir,
        )
        self.assertEqual(r_s.returncode, 0, r_s.stderr)
        receipt_id = json.loads(r_s.stdout)["receipt_id"]
        r_v = run_cli(
            [
                "verify-settlement",
                "--slug",
                slug,
                "--expected-receipt-id",
                receipt_id,
                "--expected-order-id",
                order_id,
                "--currency",
                currency,
                "--closing-balance",
                closing,
                "--order-paid-confirmed",
                "--mark-confirmed",
            ],
            self.cfg_dir,
        )
        self.assertEqual(r_v.returncode, 0, r_v.stderr)
        return receipt_id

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

    # ── P1.1 & R1 P1.2: Strict Receipt Identity/Order Binding & Settlement Gate

    def test_order_bound_receipt_lifecycle_identity_binding_and_settlement(self) -> None:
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

        # R2 P1.1: Dead-end --opening-balance inline override flag is removed
        r_inline_removed = run_cli(
            [
                "resolve",
                "--provider",
                "example-provider",
                "--mode",
                "confirm-and-recover",
                "--opening-balance",
                "4.0",
            ],
            self.cfg_dir,
        )
        self.assertEqual(r_inline_removed.returncode, 2)

        # R2 P1.1: save-receipt without order-id, order-evidence, or QR pair MUST fail closed
        r_no_evidence = run_cli(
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
            ],
            self.cfg_dir,
        )
        self.assertEqual(r_no_evidence.returncode, 2)
        self.assertEqual(json.loads(r_no_evidence.stderr)["error"], "missing_order_evidence")

        # R2 P1.1: save-receipt rejects mismatched account or currency against profile
        r_bad_acc = run_cli(
            [
                "save-receipt",
                "--slug",
                "example-provider",
                "--account",
                "other@example.com",
                "--currency",
                "USD",
                "--opening-balance",
                "4.00",
                "--expected-credit",
                "10.00",
                "--order-id",
                "ord_bad_acc",
            ],
            self.cfg_dir,
        )
        self.assertEqual(r_bad_acc.returncode, 2)
        self.assertEqual(json.loads(r_bad_acc.stderr)["error"], "account_mismatch")

        # Persist valid order-bound receipt for Account A in USD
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

        # R2 P1.1 counterexample: Update profile to Account B in CNY -> MUST NOT resolve ready or settle!
        self.assertEqual(
            run_cli(
                [
                    "save-provider",
                    "--slug",
                    "example-provider",
                    "--account-identifier",
                    "account-b@example.com",
                    "--currency",
                    "CNY",
                ],
                self.cfg_dir,
            ).returncode,
            0,
        )
        r_mismatch = run_cli(
            ["resolve", "--provider", "example-provider", "--mode", "confirm-and-recover"],
            self.cfg_dir,
        )
        self.assertEqual(r_mismatch.returncode, 3)
        d_mismatch = json.loads(r_mismatch.stdout)
        self.assertFalse(d_mismatch["ready"])
        self.assertEqual(d_mismatch["receipt_status"], "identity_mismatch")
        self.assertEqual(len(d_mismatch["receipt_issues"]), 2)

        r_vs_mismatch = run_cli(
            [
                "verify-settlement",
                "--slug",
                "example-provider",
                "--expected-order-id",
                "ord_20261226_001",
                "--currency",
                "USD",
                "--closing-balance",
                "14.00",
                "--order-paid-confirmed",
                "--mark-confirmed",
            ],
            self.cfg_dir,
        )
        self.assertEqual(r_vs_mismatch.returncode, 3)
        d_vsm = json.loads(r_vs_mismatch.stdout)
        self.assertEqual(d_vsm["reason"], "identity_mismatch")
        self.assertFalse(d_vsm["settled"])
        # Receipt MUST remain untouched (still awaiting_payment)
        self.assertEqual(
            json.loads(run_cli(["show-receipt", "--slug", "example-provider"], self.cfg_dir).stdout)[
                "receipt"
            ]["phase"],
            "awaiting_payment",
        )

        # Restore profile back to Account A / USD
        self.assertEqual(
            run_cli(
                [
                    "save-provider",
                    "--slug",
                    "example-provider",
                    "--account-identifier",
                    "user@example.com",
                    "--currency",
                    "USD",
                ],
                self.cfg_dir,
            ).returncode,
            0,
        )

        # Now confirm-and-recover resolves ready=True with next_action=verify_settlement
        r_ready = run_cli(
            ["resolve", "--provider", "example-provider", "--mode", "confirm-and-recover"],
            self.cfg_dir,
        )
        self.assertEqual(r_ready.returncode, 0, r_ready.stderr)
        d_ready = json.loads(r_ready.stdout)
        self.assertTrue(d_ready["ready"])
        self.assertEqual(d_ready["receipt_status"], "present")
        self.assertEqual(d_ready["receipt_phase"], "awaiting_payment")
        self.assertEqual(d_ready["next_action"], "verify_settlement")
        self.assertEqual(d_ready["receipt"]["order_id"], "ord_20261226_001")

        # Shortfall counterexample: $4 opening + $10 expected, closing $5 (+$1 unrelated credit)
        r_short = run_cli(
            [
                "verify-settlement",
                "--slug",
                "example-provider",
                "--expected-order-id",
                "ord_20261226_001",
                "--currency",
                "USD",
                "--closing-balance",
                "5.00",
            ],
            self.cfg_dir,
        )
        self.assertEqual(r_short.returncode, 3)
        d_short = json.loads(r_short.stdout)
        self.assertEqual(d_short["status"], "reconciliation_needed")
        self.assertFalse(d_short["settled"])
        self.assertAlmostEqual(d_short["shortfall"], 9.0)

        # R2 P1.1: --mark-confirmed WITHOUT --order-paid-confirmed MUST exit 3 without mutating receipt!
        r_unpaid = run_cli(
            [
                "verify-settlement",
                "--slug",
                "example-provider",
                "--expected-order-id",
                "ord_20261226_001",
                "--currency",
                "USD",
                "--closing-balance",
                "14.00",
                "--mark-confirmed",
            ],
            self.cfg_dir,
        )
        self.assertEqual(r_unpaid.returncode, 3)
        d_unpaid = json.loads(r_unpaid.stdout)
        self.assertEqual(d_unpaid["reason"], "order_paid_unconfirmed")
        self.assertFalse(d_unpaid["settled"])
        self.assertEqual(
            json.loads(run_cli(["show-receipt", "--slug", "example-provider"], self.cfg_dir).stdout)[
                "receipt"
            ]["phase"],
            "awaiting_payment",
        )

        # Exact $14 closing balance WITH --order-paid-confirmed settles and marks balance_confirmed
        r_ok = run_cli(
            [
                "verify-settlement",
                "--slug",
                "example-provider",
                "--expected-order-id",
                "ord_20261226_001",
                "--currency",
                "USD",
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

            # 2. R2 P1.2: run-hook --execute without confirmed receipt MUST fail closed with zero POSTs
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

            r_no_rec = run_cli(["run-hook", "--slug", "live-hook", "--execute"], self.cfg_dir)
            self.assertEqual(r_no_rec.returncode, 2)
            self.assertEqual(json.loads(r_no_rec.stderr)["error"], "settlement_unconfirmed")
            self.assertEqual(len(state1.requests), 0)

            # R3 P1.1: save-receipt refuses non-initial phases (balance_confirmed / verified)
            for bad_phase in ("balance_confirmed", "verified"):
                r_bad_ph = run_cli(
                    [
                        "save-receipt",
                        "--slug",
                        "live-hook",
                        "--currency",
                        "USD",
                        "--opening-balance",
                        "4",
                        "--expected-credit",
                        "10",
                        "--order-id",
                        "ord_bypass_attempt",
                        "--phase",
                        bad_phase,
                    ],
                    self.cfg_dir,
                )
                self.assertEqual(r_bad_ph.returncode, 2)
                self.assertEqual(json.loads(r_bad_ph.stderr)["error"], "invalid_initial_phase")
            self.assertEqual(len(state1.requests), 0)

            # Confirm receipt legitimately -> POST 200 + GET healthy=false -> exit 4 + persisted hook_executed
            self._save_and_confirm_receipt("live-hook", order_id="ord_live_001")
            state1.healthy = False
            r_unhealthy = run_cli(["run-hook", "--slug", "live-hook", "--execute"], self.cfg_dir)
            self.assertEqual(r_unhealthy.returncode, 4, r_unhealthy.stderr)
            d_unhealthy = json.loads(r_unhealthy.stdout)
            self.assertEqual(d_unhealthy["status"], "verification_failed")
            self.assertTrue(d_unhealthy["write_succeeded"])
            self.assertFalse(d_unhealthy["verified"])
            self.assertEqual(d_unhealthy["receipt_phase"], "hook_executed")
            self.assertNotIn(runtime_secret, r_unhealthy.stdout)
            self.assertNotIn(runtime_secret, r_unhealthy.stderr)

            # R2 P1.2: Fresh-session show-receipt & resolve MUST see hook_executed + next_action=verify_only!
            d_sr = json.loads(run_cli(["show-receipt", "--slug", "live-hook"], self.cfg_dir).stdout)
            self.assertEqual(d_sr["receipt"]["phase"], "hook_executed")
            self.assertIn("hook_executed_at", d_sr["receipt"])

            r_res_after = run_cli(
                ["resolve", "--provider", "live-hook", "--mode", "confirm-and-recover"],
                self.cfg_dir,
            )
            self.assertEqual(r_res_after.returncode, 0, r_res_after.stderr)
            d_res_after = json.loads(r_res_after.stdout)
            self.assertEqual(d_res_after["receipt_phase"], "hook_executed")
            self.assertEqual(d_res_after["next_action"], "verify_only")

            # verify-settlement MUST NOT downgrade hook_executed back to balance_confirmed
            r_nodown = run_cli(
                [
                    "verify-settlement",
                    "--slug",
                    "live-hook",
                    "--expected-order-id",
                    "ord_live_001",
                    "--currency",
                    "USD",
                    "--closing-balance",
                    "14.00",
                    "--order-paid-confirmed",
                    "--mark-confirmed",
                ],
                self.cfg_dir,
            )
            self.assertEqual(r_nodown.returncode, 0)
            self.assertEqual(json.loads(r_nodown.stdout)["phase"], "hook_executed")
            self.assertTrue(json.loads(r_nodown.stdout)["already_past_settlement"])

            # R2 P1.2: Duplicate run-hook --execute MUST fail closed with ZERO extra POST requests!
            post_count_before_dup = sum(1 for req in state1.requests if req["method"] == "POST")
            r_dup_exec = run_cli(["run-hook", "--slug", "live-hook", "--execute"], self.cfg_dir)
            self.assertEqual(r_dup_exec.returncode, 2)
            self.assertEqual(json.loads(r_dup_exec.stderr)["error"], "hook_already_executed")
            self.assertEqual(
                sum(1 for req in state1.requests if req["method"] == "POST"),
                post_count_before_dup,
            )

            # Strict JSON type equality: integer 1 must NOT satisfy verify_expect_equals: true
            state1.healthy = 1
            r_int = run_cli(["run-hook", "--slug", "live-hook", "--verify-only"], self.cfg_dir)
            self.assertEqual(r_int.returncode, 4)

            # Missing verify_json_path -> exit 4 with verify_path_missing
            state1.include_healthy_key = False
            r_missing_path = run_cli(["run-hook", "--slug", "live-hook", "--verify-only"], self.cfg_dir)
            self.assertEqual(r_missing_path.returncode, 4)
            self.assertEqual(json.loads(r_missing_path.stdout)["status"], "verify_path_missing")

            # Now gateway becomes healthy -> --verify-only exits 0, advances to verified, ZERO extra POST!
            post_count_before = sum(1 for req in state1.requests if req["method"] == "POST")
            state1.include_healthy_key = True
            state1.healthy = True
            r_ver_ok = run_cli(["run-hook", "--slug", "live-hook", "--verify-only"], self.cfg_dir)
            self.assertEqual(r_ver_ok.returncode, 0, r_ver_ok.stderr)
            d_ver = json.loads(r_ver_ok.stdout)
            self.assertEqual(d_ver["status"], "verified")
            self.assertFalse(d_ver["executed_mutation"])
            self.assertTrue(d_ver["endpoint_verified"])
            self.assertTrue(d_ver["receipt_identity_matched"])
            self.assertTrue(d_ver["receipt_updated"])
            self.assertTrue(d_ver["order_recovery_confirmed"])
            self.assertEqual(d_ver["receipt_phase"], "verified")
            self.assertEqual(
                sum(1 for req in state1.requests if req["method"] == "POST"),
                post_count_before,
            )

            # 3. HTTP 302 redirect (even same-host) is blocked fail-closed (no auth forward)
            self._save_and_confirm_receipt("live-hook", order_id="ord_redir_001")
            state1.redirect_location = f"{base1}/other"
            r_redir = run_cli(["run-hook", "--slug", "live-hook", "--execute"], self.cfg_dir)
            self.assertEqual(r_redir.returncode, 2)
            self.assertEqual(json.loads(r_redir.stderr)["error"], "redirect_blocked")
            state1.redirect_location = None

            # 4. R3 P1.2: HTTP 500 error persists hook_uncertain (exit 3), produces minimal output,
            #    and blocks repeat POST!
            self._save_and_confirm_receipt("live-hook", order_id="ord_500_001")
            state1.force_status = 500
            r_500 = run_cli(["run-hook", "--slug", "live-hook", "--execute"], self.cfg_dir)
            self.assertEqual(r_500.returncode, 3, r_500.stderr)
            d_500 = json.loads(r_500.stdout)
            self.assertEqual(d_500["status"], "hook_uncertain")
            self.assertEqual(d_500["error"], "hook_http_5xx")
            self.assertEqual(d_500["http_status"], 500)
            self.assertTrue(d_500["write_uncertain"])
            self.assertEqual(d_500["receipt_phase"], "hook_uncertain")
            self.assertNotIn(runtime_secret, r_500.stdout)
            self.assertNotIn(runtime_secret, r_500.stderr)
            self.assertNotIn("upstream_fail", r_500.stdout)
            self.assertNotIn("upstream_fail", r_500.stderr)
            state1.force_status = None

            posts_after_500 = sum(1 for req in state1.requests if req["method"] == "POST")
            r_500_retry = run_cli(["run-hook", "--slug", "live-hook", "--execute"], self.cfg_dir)
            self.assertEqual(r_500_retry.returncode, 3)
            self.assertEqual(json.loads(r_500_retry.stdout)["status"], "hook_reconciliation_needed")
            self.assertEqual(
                sum(1 for req in state1.requests if req["method"] == "POST"),
                posts_after_500,
            )

            # 5. Distinct-origin verify_url does NOT receive mutation Authorization header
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
            self._save_and_confirm_receipt("cross-origin", order_id="ord_cross_001")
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

    # ── R2 P1.2 (uncertain), P1.3 (contradictory/truncated), P1.4 (dict-key scrub)

    def test_r2_hook_uncertain_contradictory_verify_truncated_http_and_key_scrubbing(self) -> None:
        runtime_secret = "rt_" + "key_scrub_secret_991188"
        gw_cfg = self.root / "gw_r2.json"
        gw_cfg.write_text(json.dumps({"listen": {"service_token": runtime_secret}}), encoding="utf-8")

        server, state, base = _start_mock_server(runtime_secret)
        try:
            # 1. R2 P1.3: contradictory verify_expect_equals: null + verify_expect_non_null: true MUST exit 2
            r_contra = self._save_valid_provider(
                "contra-hook",
                hook={
                    "kind": "http_post_json",
                    "url": f"{base}/reset",
                    "verify_url": f"{base}/status",
                    "verify_json_path": "providers.example_provider.healthy",
                    "verify_expect_equals": None,
                    "verify_expect_non_null": True,
                },
            )
            self.assertEqual(r_contra.returncode, 2)
            self.assertEqual(json.loads(r_contra.stderr)["error"], "contradictory_verify_expectation")

            # 2. R2 P1.3: GET returning valid JSON prefix 10 bytes short of Content-Length MUST fail verification!
            trunc_hook = {
                "kind": "http_post_json",
                "url": f"{base}/reset",
                "auth_config_path": str(gw_cfg),
                "auth_token_json_path": "listen.service_token",
                "verify_url": f"{base}/status",
                "verify_json_path": "providers.example_provider.healthy",
                "verify_expect_equals": True,
            }
            self.assertEqual(self._save_valid_provider("trunc-http", hook=trunc_hook).returncode, 0)
            self._save_and_confirm_receipt("trunc-http", order_id="ord_trunc_001")
            state.healthy = True
            state.get_short_content_length_extra = 10
            r_trunc = run_cli(["run-hook", "--slug", "trunc-http", "--execute"], self.cfg_dir)
            self.assertEqual(r_trunc.returncode, 4, r_trunc.stderr)
            d_trunc = json.loads(r_trunc.stdout)
            self.assertTrue(d_trunc["write_succeeded"])
            self.assertFalse(d_trunc["verified"])
            self.assertEqual(d_trunc["verification"]["error"], "incomplete_response")
            self.assertEqual(d_trunc["receipt_phase"], "hook_executed")
            state.get_short_content_length_extra = 0

            # 3. R2 P1.2: POST disconnect after send -> persists hook_uncertain, blocks retry POST, allows --verify-only
            self.assertEqual(self._save_valid_provider("uncertain-hook", hook=trunc_hook).returncode, 0)
            self._save_and_confirm_receipt("uncertain-hook", order_id="ord_unc_001")
            state.drop_post_connection = True
            r_unc = run_cli(["run-hook", "--slug", "uncertain-hook", "--execute"], self.cfg_dir)
            self.assertEqual(r_unc.returncode, 3, r_unc.stderr)
            d_unc = json.loads(r_unc.stdout)
            self.assertEqual(d_unc["status"], "hook_uncertain")
            self.assertTrue(d_unc["write_uncertain"])
            self.assertEqual(d_unc["receipt_phase"], "hook_uncertain")
            state.drop_post_connection = False

            # Fresh resolve routes directly to verify_only; retrying --execute returns exit 3 without POST
            d_res_unc = json.loads(
                run_cli(
                    ["resolve", "--provider", "uncertain-hook", "--mode", "confirm-and-recover"],
                    self.cfg_dir,
                ).stdout
            )
            self.assertEqual(d_res_unc["receipt_phase"], "hook_uncertain")
            self.assertEqual(d_res_unc["next_action"], "verify_only")

            posts_before = sum(1 for req in state.requests if req["method"] == "POST")
            r_retry_unc = run_cli(["run-hook", "--slug", "uncertain-hook", "--execute"], self.cfg_dir)
            self.assertEqual(r_retry_unc.returncode, 3)
            self.assertEqual(json.loads(r_retry_unc.stdout)["status"], "hook_reconciliation_needed")
            self.assertEqual(sum(1 for req in state.requests if req["method"] == "POST"), posts_before)

            # --verify-only once healthy exits 0 and advances hook_uncertain -> verified
            state.healthy = True
            r_unc_ver = run_cli(["run-hook", "--slug", "uncertain-hook", "--verify-only"], self.cfg_dir)
            self.assertEqual(r_unc_ver.returncode, 0, r_unc_ver.stderr)
            self.assertEqual(json.loads(r_unc_ver.stdout)["receipt_phase"], "verified")

            # 4. R2 P1.4: Auth secret reflected inside JSON dict KEY AND value MUST be scrubbed on exit 0 AND exit 4!
            state.custom_get_body = {
                "providers": {
                    "example_provider": {
                        "meta": {runtime_secret: {"nested": runtime_secret}}
                    }
                }
            }
            scrub_hook_pass = {
                "kind": "http_post_json",
                "url": f"{base}/reset",
                "auth_config_path": str(gw_cfg),
                "auth_token_json_path": "listen.service_token",
                "verify_url": f"{base}/status",
                "verify_json_path": "providers.example_provider.meta",
                "verify_expect_non_null": True,
            }
            self.assertEqual(self._save_valid_provider("scrub-pass", hook=scrub_hook_pass).returncode, 0)
            self._save_and_confirm_receipt("scrub-pass", order_id="ord_scrub_001")
            r_sp = run_cli(["run-hook", "--slug", "scrub-pass", "--execute"], self.cfg_dir)
            self.assertEqual(r_sp.returncode, 0, r_sp.stderr)
            self.assertNotIn(runtime_secret, r_sp.stdout)
            self.assertNotIn(runtime_secret, r_sp.stderr)
            self.assertIn("[REDACTED]", r_sp.stdout)

            scrub_hook_fail = dict(scrub_hook_pass, verify_expect_equals="not-matching")
            self.assertEqual(self._save_valid_provider("scrub-fail", hook=scrub_hook_fail).returncode, 0)
            self._save_and_confirm_receipt("scrub-fail", order_id="ord_scrub_002")
            r_sf = run_cli(["run-hook", "--slug", "scrub-fail", "--execute"], self.cfg_dir)
            self.assertEqual(r_sf.returncode, 4, r_sf.stderr)
            self.assertNotIn(runtime_secret, r_sf.stdout)
            self.assertNotIn(runtime_secret, r_sf.stderr)
            self.assertIn("[REDACTED]", r_sf.stdout)
            state.custom_get_body = None
        finally:
            server.shutdown()
            server.server_close()

    # ── R2 P1.5 (reissue receipt), P2.1 (ASCII host/port), P2.2 (capture regex)

    def test_r2_reissue_requires_prior_receipt_strict_ascii_urls_and_capture_regex(self) -> None:
        self.assertEqual(self._save_valid_provider("reissue-prov").returncode, 0)

        # R2 P1.5: reissue-qr without prior receipt MUST exit 3 with missing_prior_receipt
        r_no_prior = run_cli(
            ["resolve", "--provider", "reissue-prov", "--mode", "reissue-qr"], self.cfg_dir
        )
        self.assertEqual(r_no_prior.returncode, 3)
        d_np = json.loads(r_no_prior.stdout)
        self.assertFalse(d_np["ready"])
        self.assertEqual(d_np["receipt_status"], "missing_prior_receipt")
        self.assertIn("prior_receipt", d_np["missing_blocking"])

        # After saving prior receipt, reissue-qr resolves ready=True
        self.assertEqual(
            run_cli(
                [
                    "save-receipt",
                    "--slug",
                    "reissue-prov",
                    "--currency",
                    "USD",
                    "--opening-balance",
                    "4.0",
                    "--expected-credit",
                    "10.0",
                    "--order-id",
                    "ord_prior_001",
                ],
                self.cfg_dir,
            ).returncode,
            0,
        )
        r_with_prior = run_cli(
            ["resolve", "--provider", "reissue-prov", "--mode", "reissue-qr"], self.cfg_dir
        )
        self.assertEqual(r_with_prior.returncode, 0, r_with_prior.stderr)
        self.assertTrue(json.loads(r_with_prior.stdout)["ready"])

        # R2 P2.1: Literal space in host and full-width Unicode port digits MUST exit 2 (invalid_url)
        for bad_url in (
            "http://127.0.0.1 /reset",
            "https://ex ample.invalid/dashboard",
            "http://127.0.0.1:\uff18\uff17\uff18\uff17/reset",
        ):
            r_u = run_cli(
                ["save-provider", "--slug", "bad-ascii-url", "--console-url", bad_url],
                self.cfg_dir,
            )
            self.assertEqual(r_u.returncode, 2, f"should reject URL: {bad_url!r}")
            self.assertEqual(json.loads(r_u.stderr)["error"], "invalid_url")

        # R2 P2.2: Zero-width or capture-group-less Markdown regexes MUST be rejected!
        for bad_pat in ("(?=.*)", "Password"):
            r_pat = self._save_valid_provider(
                slug="no-group-pat",
                cred_ref={
                    "kind": "markdown_file",
                    "path": str(self.creds_file),
                    "password_pattern": bad_pat,
                },
            )
            self.assertEqual(r_pat.returncode, 2, f"should reject pattern: {bad_pat}")
            self.assertEqual(json.loads(r_pat.stderr)["error"], "invalid_regex")

        # Empty capture group match () saves syntactically, but resolve MUST mark ready=False (credential_unmatched)!
        self.assertEqual(
            self._save_valid_provider(
                slug="empty-capture",
                cred_ref={
                    "kind": "markdown_file",
                    "path": str(self.creds_file),
                    "password_pattern": r"\*\*Password\*\*:\s*()",
                },
            ).returncode,
            0,
        )
        r_ec = run_cli(
            ["resolve", "--provider", "empty-capture", "--mode", "check-balance"], self.cfg_dir
        )
        self.assertEqual(r_ec.returncode, 3)
        d_ec = json.loads(r_ec.stdout)
        self.assertFalse(d_ec["ready"])
        self.assertEqual(d_ec["credential_issues"][0]["reason"], "credential_unmatched")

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
                    "--order-id",
                    "ord_rel_001",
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

    # ── R3 P1.1, P1.2 (same-order resave), P2.1, P2.2 ────────────────────────

    def test_r3_interleaved_order_binding_currency_guard_and_same_order_resave(self) -> None:
        self.assertEqual(self._save_valid_provider("interleave-prov").returncode, 0)

        # Save Order A (opening 4, expected 10)
        r_a = run_cli(
            [
                "save-receipt",
                "--slug",
                "interleave-prov",
                "--currency",
                "USD",
                "--opening-balance",
                "4.00",
                "--expected-credit",
                "10.00",
                "--order-id",
                "ord_A_001",
            ],
            self.cfg_dir,
        )
        self.assertEqual(r_a.returncode, 0, r_a.stderr)
        rcpt_a = json.loads(r_a.stdout)["receipt_id"]

        # R3 P2.1: order-ID-only receipt exposes prior_qr_available=False on reissue-qr
        d_re = json.loads(
            run_cli(["resolve", "--provider", "interleave-prov", "--mode", "reissue-qr"], self.cfg_dir).stdout
        )
        self.assertTrue(d_re["ready"])
        self.assertFalse(d_re["prior_qr_available"])

        # Another process replaces Order A with Order B (same account, currency, opening 4, expected 10)
        r_b = run_cli(
            [
                "save-receipt",
                "--slug",
                "interleave-prov",
                "--currency",
                "USD",
                "--opening-balance",
                "4.00",
                "--expected-credit",
                "10.00",
                "--order-id",
                "ord_B_002",
            ],
            self.cfg_dir,
        )
        self.assertEqual(r_b.returncode, 0, r_b.stderr)
        rcpt_b = json.loads(r_b.stdout)["receipt_id"]
        self.assertNotEqual(rcpt_a, rcpt_b)

        # R3 P1.1: verify-settlement without binding flags fails closed (exit 2)
        r_nobind = run_cli(
            [
                "verify-settlement",
                "--slug",
                "interleave-prov",
                "--closing-balance",
                "14.00",
                "--order-paid-confirmed",
                "--mark-confirmed",
            ],
            self.cfg_dir,
        )
        self.assertEqual(r_nobind.returncode, 2)
        self.assertEqual(json.loads(r_nobind.stderr)["error"], "missing_receipt_binding")

        # R3 P1.1: settling with Order A's order_id or receipt_id exits 3 and leaves Order B awaiting_payment!
        for bind_flag, bind_val in (("--expected-order-id", "ord_A_001"), ("--expected-receipt-id", rcpt_a)):
            r_mis = run_cli(
                [
                    "verify-settlement",
                    "--slug",
                    "interleave-prov",
                    bind_flag,
                    bind_val,
                    "--currency",
                    "USD",
                    "--closing-balance",
                    "14.00",
                    "--order-paid-confirmed",
                    "--mark-confirmed",
                ],
                self.cfg_dir,
            )
            self.assertEqual(r_mis.returncode, 3)
            d_mis = json.loads(r_mis.stdout)
            self.assertEqual(d_mis["reason"], "receipt_order_mismatch")
            self.assertFalse(d_mis["settled"])
            d_show_b = json.loads(run_cli(["show-receipt", "--slug", "interleave-prov"], self.cfg_dir).stdout)
            self.assertEqual(d_show_b["receipt"]["order_id"], "ord_B_002")
            self.assertEqual(d_show_b["receipt"]["phase"], "awaiting_payment")
            self.assertFalse(d_show_b["receipt"]["order_paid_confirmed"])

        # R3 P2.2: Clear profile currency -> verify-settlement MUST require live --currency observation!
        self.assertEqual(
            run_cli(["save-provider", "--slug", "interleave-prov", "--clear-field", "currency"], self.cfg_dir).returncode,
            0,
        )
        r_nocur = run_cli(
            [
                "verify-settlement",
                "--slug",
                "interleave-prov",
                "--expected-order-id",
                "ord_B_002",
                "--closing-balance",
                "14.00",
                "--order-paid-confirmed",
                "--mark-confirmed",
            ],
            self.cfg_dir,
        )
        self.assertEqual(r_nocur.returncode, 2)
        self.assertEqual(json.loads(r_nocur.stderr)["error"], "missing_currency_observation")

        r_wrongcur = run_cli(
            [
                "verify-settlement",
                "--slug",
                "interleave-prov",
                "--expected-order-id",
                "ord_B_002",
                "--currency",
                "EUR",
                "--closing-balance",
                "14.00",
                "--order-paid-confirmed",
                "--mark-confirmed",
            ],
            self.cfg_dir,
        )
        self.assertEqual(r_wrongcur.returncode, 3)
        self.assertEqual(json.loads(r_wrongcur.stdout)["reason"], "identity_mismatch")

        # Now settle Order B with matching order_id, receipt_id, and live USD currency
        r_set_b = run_cli(
            [
                "verify-settlement",
                "--slug",
                "interleave-prov",
                "--expected-receipt-id",
                rcpt_b,
                "--expected-order-id",
                "ord_B_002",
                "--currency",
                "USD",
                "--closing-balance",
                "14.00",
                "--order-paid-confirmed",
                "--mark-confirmed",
            ],
            self.cfg_dir,
        )
        self.assertEqual(r_set_b.returncode, 0, r_set_b.stderr)
        self.assertEqual(json.loads(r_set_b.stdout)["phase"], "balance_confirmed")

        # R3 P1.2: Resaving the SAME progressed order ID via save-receipt MUST fail closed!
        r_resave = run_cli(
            [
                "save-receipt",
                "--slug",
                "interleave-prov",
                "--currency",
                "USD",
                "--opening-balance",
                "4.00",
                "--expected-credit",
                "10.00",
                "--order-id",
                "ord_B_002",
            ],
            self.cfg_dir,
        )
        self.assertEqual(r_resave.returncode, 2)
        self.assertEqual(json.loads(r_resave.stderr)["error"], "order_already_progressed")

    # ── R3 P1.2 (concurrent fence + post-write OSError) & P2.3 (verify-only)

    def test_r3_concurrent_hook_execute_post_write_oserror_and_verify_only_distinction(self) -> None:
        runtime_secret = "rt_" + "r3_concurrency_token_7744"
        gw_cfg = self.root / "gw_r3.json"
        gw_cfg.write_text(json.dumps({"listen": {"service_token": runtime_secret}}), encoding="utf-8")

        server, state, base = _start_mock_server(runtime_secret)
        try:
            hook = {
                "kind": "http_post_json",
                "url": f"{base}/internal/router/reset",
                "auth_config_path": str(gw_cfg),
                "auth_token_json_path": "listen.service_token",
                "verify_url": f"{base}/internal/router/status",
                "verify_json_path": "providers.example_provider.healthy",
                "verify_expect_equals": True,
            }
            self.assertEqual(self._save_valid_provider("conc-hook", hook=hook).returncode, 0)
            self._save_and_confirm_receipt("conc-hook", order_id="ord_conc_001")

            # 1. R3 P1.2: Concurrent two-process run-hook --execute -> strictly ONE POST!
            state.healthy = True
            entered = threading.Event()
            release = threading.Event()
            state.post_entered_event = entered
            state.post_release_event = release

            env = os.environ.copy()
            env["API_PROVIDER_TOPUP_CONFIG_DIR"] = str(self.cfg_dir)
            proc1 = subprocess.Popen(
                [sys.executable, str(SCRIPT), "run-hook", "--slug", "conc-hook", "--execute"],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
            )
            try:
                self.assertTrue(entered.wait(timeout=10.0), "Process 1 did not enter POST handler")
                # While Process 1 is held inside HTTP POST, launch Process 2
                proc2 = run_cli(["run-hook", "--slug", "conc-hook", "--execute"], self.cfg_dir)
            finally:
                release.set()

            out1, err1 = proc1.communicate(timeout=15.0)
            state.post_entered_event = None
            state.post_release_event = None

            self.assertEqual(proc1.returncode, 0, err1)
            self.assertEqual(json.loads(out1)["status"], "verified")
            self.assertEqual(proc2.returncode, 3, proc2.stderr)
            d_p2 = json.loads(proc2.stdout)
            self.assertEqual(d_p2["status"], "hook_reconciliation_needed")
            self.assertEqual(d_p2["receipt_phase"], "hook_dispatching")
            self.assertFalse(d_p2["executed_mutation"])
            self.assertEqual([req["method"] for req in state.requests], ["POST", "GET"])

            # 2. R3 P1.2: POST 200 + injected OSError on local post-write receipt replacement
            #    MUST leave hook_dispatching on disk and NEVER repeat POST on fresh resume!
            state.requests.clear()
            self.assertEqual(self._save_valid_provider("oserr-hook", hook=hook).returncode, 0)
            self._save_and_confirm_receipt("oserr-hook", order_id="ord_oserr_001")

            spec = importlib.util.spec_from_file_location("provider_registry_r3", str(SCRIPT))
            assert spec is not None and spec.loader is not None
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)

            real_replace = os.replace
            replace_calls = [0]

            def fail_post_write_replace(src: str, dst: str) -> None:
                replace_calls[0] += 1
                if replace_calls[0] == 2:
                    raise OSError("simulated disk full after POST 200")
                real_replace(src, dst)

            buf_out = io.StringIO()
            buf_err = io.StringIO()
            with mock.patch.dict(os.environ, {"API_PROVIDER_TOPUP_CONFIG_DIR": str(self.cfg_dir)}):
                with mock.patch.object(os, "replace", side_effect=fail_post_write_replace):
                    with mock.patch.object(sys, "stdout", buf_out), mock.patch.object(sys, "stderr", buf_err):
                        rc = mod.main(["run-hook", "--slug", "oserr-hook", "--execute"])

            self.assertEqual(rc, 4, buf_err.getvalue())
            d_os = json.loads(buf_out.getvalue())
            self.assertEqual(d_os["status"], "hook_persistence_failed")
            self.assertTrue(d_os["write_succeeded"])
            self.assertEqual(d_os["receipt_phase"], "hook_dispatching")

            # Fresh subprocess resolve sees hook_dispatching -> verify_only; retry --execute blocked!
            d_res_os = json.loads(
                run_cli(
                    ["resolve", "--provider", "oserr-hook", "--mode", "confirm-and-recover"],
                    self.cfg_dir,
                ).stdout
            )
            self.assertEqual(d_res_os["receipt_phase"], "hook_dispatching")
            self.assertEqual(d_res_os["next_action"], "verify_only")

            r_no_repeat = run_cli(["run-hook", "--slug", "oserr-hook", "--execute"], self.cfg_dir)
            self.assertEqual(r_no_repeat.returncode, 3)
            self.assertEqual(json.loads(r_no_repeat.stdout)["status"], "hook_reconciliation_needed")

            r_vo = run_cli(["run-hook", "--slug", "oserr-hook", "--verify-only"], self.cfg_dir)
            self.assertEqual(r_vo.returncode, 0, r_vo.stderr)
            d_vo = json.loads(r_vo.stdout)
            self.assertEqual(d_vo["status"], "verified")
            self.assertTrue(d_vo["order_recovery_confirmed"])
            self.assertTrue(d_vo["receipt_updated"])
            self.assertEqual(d_vo["receipt_phase"], "verified")
            self.assertEqual([req["method"] for req in state.requests], ["POST", "GET"])

            # 3. R3 P2.3: --verify-only on changed profile + mismatched receipt emits endpoint_verified_only
            #    and does NOT advance the mismatched receipt!
            self.assertEqual(self._save_valid_provider("vo-mismatch", hook=hook).returncode, 0)
            self._save_and_confirm_receipt("vo-mismatch", order_id="ord_vom_001")
            state.healthy = False
            self.assertEqual(run_cli(["run-hook", "--slug", "vo-mismatch", "--execute"], self.cfg_dir).returncode, 4)

            # Change profile account so receipt mismatches
            self.assertEqual(
                run_cli(
                    [
                        "save-provider",
                        "--slug",
                        "vo-mismatch",
                        "--account-identifier",
                        "changed@example.com",
                    ],
                    self.cfg_dir,
                ).returncode,
                0,
            )
            state.healthy = True
            r_vom = run_cli(["run-hook", "--slug", "vo-mismatch", "--verify-only"], self.cfg_dir)
            self.assertEqual(r_vom.returncode, 0, r_vom.stderr)
            d_vom = json.loads(r_vom.stdout)
            self.assertEqual(d_vom["status"], "endpoint_verified_only")
            self.assertTrue(d_vom["endpoint_verified"])
            self.assertFalse(d_vom["receipt_identity_matched"])
            self.assertFalse(d_vom["receipt_updated"])
            self.assertFalse(d_vom["order_recovery_confirmed"])
            self.assertEqual(d_vom["receipt_phase"], "hook_executed")
            # Disk receipt must still be hook_executed (NOT verified)
            self.assertEqual(
                json.loads(run_cli(["show-receipt", "--slug", "vo-mismatch"], self.cfg_dir).stdout)[
                    "receipt"
                ]["phase"],
                "hook_executed",
            )
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
