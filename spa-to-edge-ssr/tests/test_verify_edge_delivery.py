#!/usr/bin/env python3
"""Bidirectional regression test suite for spa-to-edge-ssr/scripts/verify_edge_delivery.py.

Uses local stdlib http.server fixtures ONLY (zero internet dependency):
  - False-Positive (Healthy) Arm: realistic messy healthy Edge SSR origins MUST exit 0 in --mode gate.
  - False-Negative (Sneaky Bypass) Arm: every broken/spoofed invariant MUST fail in --mode gate.
  - Diagnose Mode Arm: structural_ceiling_hit=True on legacy empty-shell SPA, False on healthy SSR.
  - Security & Transport Arm: invalid schemes/URLs exit 2; gzip/deflate decoding works; redirects bounded.
"""

from __future__ import annotations

import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from typing import Any, Callable, Dict, List, Tuple, Union
import zlib


SCRIPT_PATH = (
    Path(__file__).resolve().parents[1] / "scripts" / "verify_edge_delivery.py"
)


HeaderCollection = Union[Dict[str, str], List[Tuple[str, str]]]
ResponseSpec = Tuple[int, HeaderCollection, bytes]
RouteHandler = Callable[[str, str, Dict[str, str]], ResponseSpec]


class FixtureServer:
    """Ephemeral localhost HTTP fixture server for hermetic unit tests."""

    def __init__(self, handler_fn: RouteHandler) -> None:
        self._handler_fn = handler_fn
        outer = self

        class _Handler(BaseHTTPRequestHandler):
            def _dispatch(self, method: str) -> None:
                hdrs = {k.lower(): v for k, v in self.headers.items()}
                content_len = int(hdrs.get("content-length", "0") or "0")
                if content_len > 0:
                    self.rfile.read(content_len)
                status, resp_headers, body = outer._handler_fn(method, self.path, hdrs)
                self.send_response(status)
                items = (
                    list(resp_headers.items())
                    if isinstance(resp_headers, dict)
                    else list(resp_headers)
                )
                has_cl = any(k.lower() == "content-length" for k, _ in items)
                for k, v in items:
                    self.send_header(k, v)
                if not has_cl:
                    self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if method != "HEAD" and body:
                    self.wfile.write(body)

            def do_GET(self) -> None:
                self._dispatch("GET")

            def do_HEAD(self) -> None:
                self._dispatch("HEAD")

            def do_POST(self) -> None:
                self._dispatch("POST")

            def log_message(self, format: str, *args: Any) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        self.origin = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )

    def __enter__(self) -> "FixtureServer":
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


def run_cli(*args: str) -> Tuple[int, str, str]:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    return proc.returncode, proc.stdout, proc.stderr


def make_healthy_handler(
    *,
    canonical_origin: str,
    revalidate_status: int = 401,
    html_cache_control: str = "s-maxage=60, stale-while-revalidate=300",
    encoding: str = "",
) -> RouteHandler:
    """Realistic messy healthy Edge SSR fixture (multiline tags, reversed attrs, CJK, comments)."""

    def _handler(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
        accept = headers.get("accept", "").lower()

        if path == "/":
            body = (
                "<!DOCTYPE HTML>\n"
                "<HTML lang='en'><HEAD>\n"
                "  <Title>Example Registry — Home</Title>\n"
                f"  <LINK href=\"{canonical_origin}/\" rel=\"canonical\" data-rh=\"true\" />\n"
                "</HEAD><BODY><div id=\"root\"><main><h1>Welcome</h1></main></div></BODY></HTML>"
            ).encode("utf-8")
            return 200, {
                "Content-Type": "text/html; charset=utf-8",
                "Cache-Control": html_cache_control,
                "Server-Timing": 'edge;desc="HIT";dur=4.2',
            }, body

        if path == "/pkg/widget":
            if "text/markdown" in accept:
                md = (
                    "# Sample Widget 边缘渲染组件\n\n"
                    "Fast zero-JS package detail.\n\n"
                    "```bash\n"
                    "pkg install sample-widget\n"
                    "```\n"
                ).encode("utf-8")
                return 200, {
                    "Content-Type": "text/markdown; charset=utf-8",
                    "Cache-Control": html_cache_control,
                    "Vary": "Accept",
                }, md

            html = (
                "<!doctype html>\n"
                "<html lang=\"zh-CN\">\n"
                "  <head>\n"
                "    <meta charset=\"UTF-8\">\n"
                "    <title data-rh=\"true\">\n"
                "      Sample Widget 边缘渲染组件 | Example Registry\n"
                "    </title>\n"
                "    <link\n"
                "      data-rh=\"true\"\n"
                f"      href=\"{canonical_origin}/pkg/widget\"\n"
                "      rel=\"canonical\"\n"
                "    />\n"
                "    <link href=\"/assets/style-8f9a0b.css\" rel=\"stylesheet\" />\n"
                "    <script type=\"module\" src=\"/assets/index-1a2b3c.js\"></script>\n"
                "  </head>\n"
                "  <body>\n"
                "    <div id=\"root\" data-edge-ssr=\"detail\">\n"
                "      <!-- edge ssr marker -->\n"
                "      <main>\n"
                "        <h1>Sample Widget 边缘渲染组件</h1>\n"
                "        <code>pkg install sample-widget</code>\n"
                "      </main>\n"
                "    </div>\n"
                "    <script id=\"__EDGE_DATA__\" type=\"application/json\">{\"slug\":\"widget\"}</script>\n"
                "  </body>\n"
                "</html>\n"
            ).encode("utf-8")
            hdrs = {
                "Content-Type": "text/html; charset=utf-8",
                "Cache-Control": html_cache_control,
                "Vary": "Accept",
                "Server-Timing": 'edge;desc="HIT";dur=6.1',
                "X-Edge-Cache": "HIT",
            }
            if encoding == "gzip":
                html = gzip.compress(html)
                hdrs["Content-Encoding"] = "gzip"
            elif encoding == "deflate":
                html = zlib.compress(html)
                hdrs["Content-Encoding"] = "deflate"
            return 200, hdrs, html

        if path == "/nonexistent-item-xyz":
            body = (
                "<!doctype html><html><head>"
                "<title>Not Found | Example Registry</title>"
                "<meta name=\"robots\" content=\"noindex, follow\" />"
                "</head><body><div id=\"root\"><h1>404 Not Found</h1></div></body></html>"
            ).encode("utf-8")
            return 404, {
                "Content-Type": "text/html; charset=utf-8",
                "Cache-Control": "public, max-age=30",
            }, body

        if path == "/_edge/revalidate" and method == "POST":
            return revalidate_status, {
                "Content-Type": "application/json",
                "Cache-Control": "no-store",
            }, b'{"ok":false,"error":"unauthorized"}'

        if path in ("/assets/index-1a2b3c.js", "/assets/style-8f9a0b.css"):
            ct = "application/javascript" if path.endswith(".js") else "text/css"
            return 200, {
                "Content-Type": ct,
                "Cache-Control": "public, max-age=31536000, immutable",
            }, b"/* asset */"

        return 404, {"Content-Type": "text/plain"}, b"not found"

    return _handler


class FalsePositiveHealthyArmTests(unittest.TestCase):
    """Realistic messy healthy SSR sites MUST exit 0 in --mode gate."""

    def test_healthy_messy_ssr_401_revalidate_passes_gate(self) -> None:
        canonical_origin = "https://example.com"
        with FixtureServer(
            make_healthy_handler(
                canonical_origin=canonical_origin,
                revalidate_status=401,
                html_cache_control="s-maxage=60, stale-while-revalidate=300",
                encoding="gzip",
            )
        ) as srv:
            code, out, err = run_cli(
                "--url", srv.origin,
                "--route", "/pkg/widget",
                "--missing-route", "/nonexistent-item-xyz",
                "--expect-text", "Sample Widget 边缘渲染组件",
                "--expect-text", "pkg install sample-widget",
                "--expect-canonical", f"{canonical_origin}/pkg/widget",
                "--check-markdown",
                "--revalidate-path", "/_edge/revalidate",
                "--check-assets",
                "--warm-probe",
                "--mode", "gate",
                "--json",
            )
            self.assertEqual(code, 0, f"stderr={err}\nstdout={out}")
            data = json.loads(out)
            self.assertEqual(data["failedCount"], 0)

    def test_healthy_deflate_encoded_ssr_passes_gate(self) -> None:
        canonical_origin = "https://example.com"
        with FixtureServer(
            make_healthy_handler(
                canonical_origin=canonical_origin,
                revalidate_status=401,
                html_cache_control="public, max-age=60",
                encoding="deflate",
            )
        ) as srv:
            code, out, err = run_cli(
                "--url", srv.origin,
                "--route", "/pkg/widget",
                "--expect-text", "Sample Widget 边缘渲染组件",
                "--mode", "gate",
                "--json",
            )
            self.assertEqual(code, 0, f"stderr={err}\nstdout={out}")
            data = json.loads(out)
            self.assertEqual(data["failedCount"], 0)
            self.assertGreaterEqual(data["examinedCount"], 10)
            self.assertEqual(data["assetsExaminedCount"], 2)
            self.assertFalse(data["ceilingVerdict"]["structural_ceiling_hit"])
            self.assertIn("detail_warm_ms", data["timings"])

    def test_healthy_503_unconfigured_revalidate_and_public_max_age_passes(self) -> None:
        canonical_origin = "https://example.com"
        with FixtureServer(
            make_healthy_handler(
                canonical_origin=canonical_origin,
                revalidate_status=503,
                html_cache_control="public, max-age=30, stale-while-revalidate=300",
            )
        ) as srv:
            code, out, err = run_cli(
                "--url", srv.origin,
                "--route", "/pkg/widget",
                "--missing-route", "/nonexistent-item-xyz",
                "--expect-text", "Sample Widget",
                "--expect-canonical", f"{canonical_origin}/pkg/widget",
                "--revalidate-path", "/_edge/revalidate",
                "--mode", "gate",
                "--json",
            )
            self.assertEqual(code, 0, f"stderr={err}\nstdout={out}")
            data = json.loads(out)
            self.assertEqual(data["failedCount"], 0)

    def test_healthy_deflate_encoded_ssr_passes_gate(self) -> None:
        canonical_origin = "https://example.com"
        with FixtureServer(
            make_healthy_handler(
                canonical_origin=canonical_origin,
                revalidate_status=401,
                html_cache_control="public, max-age=60",
                encoding="deflate",
            )
        ) as srv:
            code, out, err = run_cli(
                "--url", srv.origin,
                "--route", "/pkg/widget",
                "--expect-text", "Sample Widget 边缘渲染组件",
                "--mode", "gate",
                "--json",
            )
            self.assertEqual(code, 0, f"stderr={err}\nstdout={out}")
            data = json.loads(out)
            self.assertEqual(data["failedCount"], 0)


class FalseNegativeSneakyBypassArmTests(unittest.TestCase):
    """Every adversarial bypass MUST fail in --mode gate with exit 1."""

    def _run_gate_expect_fail(
        self,
        handler: RouteHandler,
        extra_args: Tuple[str, ...],
        expected_failed_id: str,
    ) -> Dict[str, Any]:
        with FixtureServer(handler) as srv:
            code, out, err = run_cli(
                "--url", srv.origin,
                "--route", "/pkg/widget",
                *extra_args,
                "--mode", "gate",
                "--json",
            )
            self.assertEqual(code, 1, f"expected exit 1, got {code}; stderr={err}\nstdout={out}")
            data = json.loads(out)
            failed_ids = [c["id"] for c in data["checks"] if not c["passed"]]
            self.assertIn(
                expected_failed_id,
                failed_ids,
                f"expected {expected_failed_id} in failed checks {failed_ids}",
            )
            return data

    def test_comment_and_whitespace_only_root_fails(self) -> None:
        base = make_healthy_handler(canonical_origin="https://example.com")

        def mutated(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/pkg/widget":
                html = (
                    "<!doctype html><html><head>"
                    "<title>Widget | Example</title>"
                    "<link rel=\"canonical\" href=\"https://example.com/pkg/widget\" />"
                    "</head><body>"
                    "<div id=\"root\">  <!-- ssr --> \n  </div>"
                    "<script id=\"__INITIAL_DATA__\" type=\"application/json\">{\"name\":\"Sample Widget\"}</script>"
                    "</body></html>"
                ).encode("utf-8")
                return 200, {
                    "Content-Type": "text/html; charset=utf-8",
                    "Cache-Control": "s-maxage=60, stale-while-revalidate=300",
                }, html
            return base(method, path, headers)

        data = self._run_gate_expect_fail(
            mutated, ("--expect-text", "Sample Widget"), "root_non_empty"
        )
        # Hidden JSON inside <script> must NOT satisfy --expect-text either.
        failed_ids = [c["id"] for c in data["checks"] if not c["passed"]]
        self.assertIn("expect_text_1", failed_ids)

    def test_loading_spinner_only_root_fails(self) -> None:
        base = make_healthy_handler(canonical_origin="https://example.com")

        def mutated(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/pkg/widget":
                html = (
                    "<!doctype html><html><head>"
                    "<title>Widget | Example</title>"
                    "<link rel=\"canonical\" href=\"https://example.com/pkg/widget\" />"
                    "</head><body><div id=\"root\"><span>Loading...</span></div></body></html>"
                ).encode("utf-8")
                return 200, {
                    "Content-Type": "text/html",
                    "Cache-Control": "public, max-age=60",
                }, html
            return base(method, path, headers)

        self._run_gate_expect_fail(mutated, (), "root_non_empty")

    def test_http_200_soft_404_fails(self) -> None:
        base = make_healthy_handler(canonical_origin="https://example.com")

        def mutated(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/nonexistent-item-xyz":
                body = b"<!doctype html><html><body><h1>404 Not Found</h1></body></html>"
                return 200, {"Content-Type": "text/html"}, body
            return base(method, path, headers)

        self._run_gate_expect_fail(
            mutated, ("--missing-route", "/nonexistent-item-xyz"), "missing_route_404"
        )

    def test_duplicate_canonical_fails(self) -> None:
        base = make_healthy_handler(canonical_origin="https://example.com")

        def mutated(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            status, hdrs, body = base(method, path, headers)
            if path == "/pkg/widget":
                body = body.replace(
                    b"</head>",
                    b'<link rel="canonical" href="https://example.com/" /></head>',
                )
            return status, hdrs, body

        self._run_gate_expect_fail(
            mutated,
            ("--expect-canonical", "https://example.com/pkg/widget"),
            "canonical_single_valid",
        )

    def test_missing_canonical_fails(self) -> None:
        base = make_healthy_handler(canonical_origin="https://example.com")

        def mutated(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/pkg/widget":
                html = (
                    "<!doctype html><html><head><title>Widget | Example</title></head>"
                    "<body><div id=\"root\"><h1>Sample Widget</h1></div></body></html>"
                ).encode("utf-8")
                return 200, {
                    "Content-Type": "text/html",
                    "Cache-Control": "public, max-age=60",
                }, html
            return base(method, path, headers)

        self._run_gate_expect_fail(mutated, (), "canonical_single_valid")

    def test_detail_title_identical_to_homepage_fails(self) -> None:
        base = make_healthy_handler(canonical_origin="https://example.com")

        def mutated(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/pkg/widget":
                html = (
                    "<!doctype html><html><head>"
                    "<title>Example Registry — Home</title>"
                    "<link rel=\"canonical\" href=\"https://example.com/pkg/widget\" />"
                    "</head><body><div id=\"root\"><h1>Sample Widget</h1></div></body></html>"
                ).encode("utf-8")
                return 200, {
                    "Content-Type": "text/html",
                    "Cache-Control": "public, max-age=60",
                }, html
            return base(method, path, headers)

        self._run_gate_expect_fail(mutated, (), "distinct_title")

    def test_no_cache_and_no_store_public_html_fails(self) -> None:
        for bad_cc in ("no-cache", "no-store", "private, max-age=60", "public, max-age=0"):
            with self.subTest(cache_control=bad_cc):
                handler = make_healthy_handler(
                    canonical_origin="https://example.com",
                    html_cache_control=bad_cc,
                )
                self._run_gate_expect_fail(handler, (), "html_cacheable")

    def test_markdown_returning_html_with_200_fails(self) -> None:
        base = make_healthy_handler(canonical_origin="https://example.com")

        def mutated(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/pkg/widget" and "text/markdown" in headers.get("accept", "").lower():
                return 200, {
                    "Content-Type": "text/html; charset=utf-8",
                }, b"<!doctype html><html><body>Sample Widget</body></html>"
            return base(method, path, headers)

        self._run_gate_expect_fail(
            mutated, ("--check-markdown", "--expect-text", "Sample Widget"), "markdown_negotiation"
        )

    def test_markdown_content_type_with_html_doctype_body_fails(self) -> None:
        base = make_healthy_handler(canonical_origin="https://example.com")

        def mutated(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/pkg/widget" and "text/markdown" in headers.get("accept", "").lower():
                return 200, {
                    "Content-Type": "text/markdown; charset=utf-8",
                }, b"<!doctype html><html><body>Sample Widget</body></html>"
            return base(method, path, headers)

        self._run_gate_expect_fail(
            mutated, ("--check-markdown",), "markdown_negotiation"
        )

    def test_unauthenticated_revalidate_200_fails(self) -> None:
        handler = make_healthy_handler(
            canonical_origin="https://example.com",
            revalidate_status=200,
        )
        self._run_gate_expect_fail(
            handler, ("--revalidate-path", "/_edge/revalidate"), "revalidate_fail_closed"
        )

    def test_non_immutable_no_cache_asset_fails(self) -> None:
        base = make_healthy_handler(canonical_origin="https://example.com")

        def mutated(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/assets/index-1a2b3c.js":
                return 200, {
                    "Content-Type": "application/javascript",
                    "Cache-Control": "no-cache",
                }, b"console.log(1);"
            return base(method, path, headers)

        self._run_gate_expect_fail(
            mutated, ("--check-assets",), "hashed_assets_cacheable"
        )

    def test_duplicate_cache_control_header_with_no_cache_fails(self) -> None:
        base = make_healthy_handler(canonical_origin="https://example.com")

        def mutated(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/pkg/widget":
                _, _, body = base(method, path, headers)
                return 200, [
                    ("Content-Type", "text/html; charset=utf-8"),
                    ("Cache-Control", "public, max-age=60"),
                    ("Cache-Control", "no-cache"),
                ], body
            return base(method, path, headers)

        self._run_gate_expect_fail(mutated, (), "html_cacheable")

    def test_check_assets_fails_when_zero_assets_discovered(self) -> None:
        base = make_healthy_handler(canonical_origin="https://example.com")

        def mutated(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/pkg/widget":
                html = (
                    "<!doctype html><html><head>"
                    "<title>Widget | Example</title>"
                    "<link rel=\"canonical\" href=\"https://example.com/pkg/widget\" />"
                    "</head><body><div id=\"root\"><h1>Sample Widget</h1></div></body></html>"
                ).encode("utf-8")
                return 200, {
                    "Content-Type": "text/html",
                    "Cache-Control": "public, max-age=60",
                }, html
            return base(method, path, headers)

        self._run_gate_expect_fail(
            mutated, ("--check-assets",), "hashed_assets_cacheable"
        )

    def test_duplicate_cache_control_header_with_no_cache_fails(self) -> None:
        base = make_healthy_handler(canonical_origin="https://example.com")

        def mutated(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/pkg/widget":
                _, _, body = base(method, path, headers)
                return 200, [
                    ("Content-Type", "text/html; charset=utf-8"),
                    ("Cache-Control", "public, max-age=60"),
                    ("Cache-Control", "no-cache"),
                ], body
            return base(method, path, headers)

        self._run_gate_expect_fail(mutated, (), "html_cacheable")


class DiagnoseModeAndSecurityTests(unittest.TestCase):
    """Diagnose mode ceiling verdict, baseline comparison, and fail-closed arg validation."""

    def test_diagnose_flags_structural_ceiling_on_empty_spa(self) -> None:
        def legacy_spa(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            shell = (
                "<!doctype html><html><head>"
                "<title>Generic SPA App</title>"
                "</head><body><div id=\"root\"></div>"
                "<script type=\"module\" src=\"/assets/index-old.js\"></script>"
                "</body></html>"
            ).encode("utf-8")
            return 200, {
                "Content-Type": "text/html; charset=utf-8",
                "Cache-Control": "no-cache",
            }, shell

        with FixtureServer(legacy_spa) as srv:
            code, out, err = run_cli(
                "--url", srv.origin,
                "--route", "/pkg/widget",
                "--missing-route", "/nonexistent-item-xyz",
                "--expect-text", "Sample Widget",
                "--mode", "diagnose",
                "--json",
            )
            self.assertEqual(code, 0, f"diagnose mode must exit 0; stderr={err}")
            data = json.loads(out)
            self.assertTrue(data["ceilingVerdict"]["structural_ceiling_hit"])
            self.assertIn(
                "empty_or_spinner_only_root_shell", data["ceilingVerdict"]["reasons"]
            )
            self.assertIn(
                "uncacheable_public_html", data["ceilingVerdict"]["reasons"]
            )
            self.assertGreater(data["failedCount"], 0)

    def test_diagnose_false_ceiling_on_healthy_ssr_with_baseline(self) -> None:
        def legacy_spa(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            return 200, {
                "Content-Type": "text/html",
                "Cache-Control": "no-cache",
            }, b"<!doctype html><html><head><title>App</title></head><body><div id=\"root\"></div></body></html>"

        with FixtureServer(
            make_healthy_handler(canonical_origin="https://example.com")
        ) as new_srv, FixtureServer(legacy_spa) as old_srv:
            code, out, err = run_cli(
                "--url", new_srv.origin,
                "--baseline", old_srv.origin,
                "--route", "/pkg/widget",
                "--mode", "diagnose",
                "--json",
            )
            self.assertEqual(code, 0, f"stderr={err}")
            data = json.loads(out)
            self.assertFalse(data["ceilingVerdict"]["structural_ceiling_hit"])
            self.assertTrue(
                data["baselineComparison"]["ceilingVerdict"]["structural_ceiling_hit"]
            )

    def test_invalid_scheme_exits_2(self) -> None:
        code, out, _ = run_cli(
            "--url", "file:///etc/passwd",
            "--route", "/pkg/widget",
            "--mode", "gate",
            "--json",
        )
        self.assertEqual(code, 2)
        self.assertIn("http or https", out)

    def test_redirect_to_disallowed_scheme_exits_2(self) -> None:
        def bad_redirect(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            return 302, {"Location": "file:///etc/passwd"}, b""

        with FixtureServer(bad_redirect) as srv:
            code, out, _ = run_cli(
                "--url", srv.origin,
                "--route", "/pkg/widget",
                "--mode", "gate",
                "--json",
            )
            self.assertEqual(code, 2)
            self.assertIn("Disallowed redirect", out)

    def test_help_renders_cleanly(self) -> None:
        code, out, err = run_cli("--help")
        self.assertEqual(code, 0, f"stderr={err}")
        self.assertIn("--mode", out)
        self.assertIn("--check-assets", out)


if __name__ == "__main__":
    unittest.main()
