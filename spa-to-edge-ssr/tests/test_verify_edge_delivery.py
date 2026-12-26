#!/usr/bin/env python3
"""Bidirectional adversarial regression test suite for verify_edge_delivery.py.

Uses ephemeral localhost stdlib http.server fixtures ONLY (zero internet dependency):
  - False-Positive (Healthy) Arm: realistic messy healthy Edge SSR origins MUST exit 0 in --mode gate.
  - False-Negative (Sneaky Bypass) Arm: every broken/spoofed invariant MUST fail in --mode gate.
  - Timing, Diagnose & Security Arm: TTFB vs total separation, cold-to-warm honesty,
    honest HTTP shell clues, corrupt decompression JSON safety, and scheme guards.
"""

from __future__ import annotations

import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import threading
import time
import unittest
from typing import Any, Callable, Dict, List, Optional, Tuple, Union
import zlib


SCRIPT_PATH = (
    Path(__file__).resolve().parents[1] / "scripts" / "verify_edge_delivery.py"
)


HeaderCollection = Union[Dict[str, str], List[Tuple[str, str]]]
ResponseSpec = Tuple[int, HeaderCollection, bytes]
DelayedResponseSpec = Tuple[int, HeaderCollection, bytes, float]
RouteHandler = Callable[
    [str, str, Dict[str, str]], Union[ResponseSpec, DelayedResponseSpec]
]


class FixtureServer:
    """Ephemeral localhost HTTP fixture server supporting optional body delay."""

    def __init__(self, handler_fn: RouteHandler) -> None:
        self._handler_fn = handler_fn
        outer = self

        class _Handler(BaseHTTPRequestHandler):
            def _dispatch(self, method: str) -> None:
                hdrs = {k.lower(): v for k, v in self.headers.items()}
                content_len = int(hdrs.get("content-length", "0") or "0")
                if content_len > 0:
                    self.rfile.read(content_len)
                res = outer._handler_fn(method, self.path, hdrs)
                if len(res) == 4:
                    status, resp_headers, body, body_delay = res
                else:
                    status, resp_headers, body = res
                    body_delay = 0.0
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
                self.wfile.flush()
                if method != "HEAD" and body:
                    if body_delay > 0:
                        time.sleep(body_delay)
                    self.wfile.write(body)
                    self.wfile.flush()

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


def compress_raw_deflate(data: bytes) -> bytes:
    comp = zlib.compressobj(level=6, method=zlib.DEFLATED, wbits=-zlib.MAX_WBITS)
    return comp.compress(data) + comp.flush()


def make_healthy_handler(
    *,
    canonical_origin: str = "https://example.com",
    revalidate_status: int = 401,
    html_cache_control: str = "s-maxage=60, stale-while-revalidate=300",
    encoding: str = "",
    mount_id: str = "root",
    detail_route: str = "/pkg/widget",
    detail_assets_html: Optional[str] = None,
    detail_body_inner: Optional[str] = None,
    auth_headers: Optional[HeaderCollection] = None,
    first_cache_status: str = "MISS",
    repeat_cache_status: str = "HIT",
) -> RouteHandler:
    """Realistic messy healthy Edge SSR fixture (mixed-case headers, multiline tags, CJK, comments)."""
    detail_hits = {"count": 0}

    def _handler(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
        accept = headers.get("accept", "").lower()

        if path == "/":
            body = (
                "<!DOCTYPE HTML>\n"
                "<HTML lang='en'><HEAD>\n"
                "  <Title>Example Registry — Home</Title>\n"
                f'  <LINK href="{canonical_origin}/" rel="canonical" data-rh="true" />\n'
                f'</HEAD><BODY><div id="{mount_id}"><main><h1>Welcome</h1></main></div></BODY></HTML>'
            ).encode("utf-8")
            return 200, {
                "cOnTeNt-TyPe": "text/html; charset=utf-8",
                "cAcHe-CoNtRoL": html_cache_control,
                "Server-Timing": 'edge;desc="HIT";dur=4.2',
            }, body

        if path == detail_route:
            if "text/markdown" in accept:
                md = (
                    "# Sample Widget 边缘渲染组件\n\n"
                    "Purple Widget zero-JS package detail.\n\n"
                    "```bash\n"
                    "pkg install sample-widget\n"
                    "```\n"
                ).encode("utf-8")
                return 200, {
                    "Content-Type": "text/markdown; charset=utf-8",
                    "Cache-Control": html_cache_control,
                    "vArY": "Accept-Encoding, Accept",
                }, md

            detail_hits["count"] += 1
            cache_lbl = first_cache_status if detail_hits["count"] == 1 else repeat_cache_status
            assets_markup = (
                detail_assets_html
                if detail_assets_html is not None
                else (
                    '    <link href="/assets/style-8f9a0b.css" rel="stylesheet" />\n'
                    '    <link rel="modulepreload" href="/assets/use-pkg-likes-BQt82B-u.js" />\n'
                    '    <script type="module" src="/assets/client-DbIYWJqC.js"></script>\n'
                    '    <script type="module" src="/assets/index-1a2b3c.js"></script>\n'
                )
            )
            inner = (
                detail_body_inner
                if detail_body_inner is not None
                else (
                    "      <!-- edge ssr marker -->\n"
                    "      <main>\n"
                    "        <h1>Sample Widget 边缘渲染组件</h1>\n"
                    "        <p>Purple Wi<em>dget</em></p>\n"
                    "        <code>pkg install sample-widget</code>\n"
                    "      </main>\n"
                )
            )
            html = (
                "<!doctype html>\n"
                '<html lang="zh-CN">\n'
                "  <head>\n"
                '    <meta charset="UTF-8">\n'
                '    <title data-rh="true">\n'
                "      Sample Widget 边缘渲染组件 | Example Registry\n"
                "    </title>\n"
                "    <link\n"
                '      data-rh="true"\n'
                f'      href="{canonical_origin}{detail_route}"\n'
                '      rel="canonical"\n'
                "    />\n"
                f"{assets_markup}"
                "  </head>\n"
                "  <body>\n"
                f'    <div id="{mount_id}" data-edge-ssr="detail">\n'
                f"{inner}"
                "    </div>\n"
                '    <script id="__EDGE_DATA__" type="application/json">{"slug":"widget"}</script>\n'
                "  </body>\n"
                "</html>\n"
            ).encode("utf-8")
            hdrs: Dict[str, str] = {
                "Content-Type": "text/html; charset=utf-8",
                "Cache-Control": html_cache_control,
                "Vary": "Accept",
                "Server-Timing": f'edge;desc="{cache_lbl}";dur=6.1',
                "X-Edge-Cache": cache_lbl,
            }
            if encoding == "gzip":
                html = gzip.compress(html)
                hdrs["Content-Encoding"] = "gzip"
            elif encoding == "deflate":
                html = zlib.compress(html)
                hdrs["Content-Encoding"] = "deflate"
            elif encoding == "raw-deflate":
                html = compress_raw_deflate(html)
                hdrs["Content-Encoding"] = "deflate"
            return 200, hdrs, html

        if path == "/nonexistent-item-xyz":
            body = (
                "<!doctype html><html><head>"
                "<title>Not Found | Example Registry</title>"
                '<meta\n  name="robots"\n  content="noindex, follow"\n/>'
                f'</head><body><div id="{mount_id}"><h1>404 Not Found</h1></div></body></html>'
            ).encode("utf-8")
            return 404, {
                "Content-Type": "text/html; charset=utf-8",
                "Cache-Control": "public, max-age=30",
            }, body

        if path == "/auth":
            hdrs_auth: HeaderCollection = (
                auth_headers
                if auth_headers is not None
                else {
                    "Content-Type": "text/html; charset=utf-8",
                    "Cache-Control": "private, no-store",
                    "X-Edge-Cache": "BYPASS",
                }
            )
            return 200, hdrs_auth, b"<!doctype html><html><body>Sign in</body></html>"

        if path == "/_edge/revalidate" and method == "POST":
            return revalidate_status, {
                "Content-Type": "application/json",
                "Cache-Control": "no-store",
            }, b'{"ok":false,"error":"unauthorized"}'

        if path in (
            "/assets/index-1a2b3c.js",
            "/assets/use-pkg-likes-BQt82B-u.js",
            "/assets/client-DbIYWJqC.js",
            "/shop/assets/main-04ac.js",
            "/static/js/main.04ac.js",
        ):
            return 200, {
                "Content-Type": "application/javascript; charset=utf-8",
                "Cache-Control": "public, max-age=31536000, immutable",
            }, b"export const ok = true;\n"

        if path in ("/assets/style-8f9a0b.css", "/static/css/main.04ac.css"):
            return 200, {
                "Content-Type": "text/css; charset=utf-8",
                "Cache-Control": "public, max-age=31536000, immutable",
            }, b"body { margin: 0; }\n"

        return 404, {"Content-Type": "text/plain"}, b"not found"

    return _handler


class FalsePositiveHealthyArmTests(unittest.TestCase):
    """Realistic messy healthy SSR sites MUST exit 0 in --mode gate."""

    def test_healthy_messy_ssr_gzip_bypass_401_inline_tags_passes_gate(self) -> None:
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
                "--bypass-route", "/auth",
                "--expect-text", "Sample Widget 边缘渲染组件",
                "--expect-text", "Purple Widget",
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
            self.assertEqual(data["assetsDiscoveredTotal"], 4)
            self.assertEqual(data["assetsExaminedCount"], 4)
            self.assertFalse(data["truncated"])
            self.assertEqual(data["decompressionErrors"], [])
            self.assertTrue(data["timings"]["observed_cold_to_warm"])
            self.assertFalse(data["ceilingVerdict"]["empty_shell_detected"])
            self.assertFalse(data["ceilingVerdict"]["html_uncached_detected"])

    def test_healthy_403_revalidate_and_public_max_age_passes(self) -> None:
        with FixtureServer(
            make_healthy_handler(
                revalidate_status=403,
                html_cache_control="public, max-age=30, stale-while-revalidate=300",
            )
        ) as srv:
            code, out, err = run_cli(
                "--url", srv.origin,
                "--route", "/pkg/widget",
                "--missing-route", "/nonexistent-item-xyz",
                "--revalidate-path", "/_edge/revalidate",
                "--mode", "gate",
                "--json",
            )
            self.assertEqual(code, 0, f"stderr={err}\nstdout={out}")
            data = json.loads(out)
            self.assertEqual(data["failedCount"], 0)

    def test_healthy_503_revalidate_passes_only_with_allow_unconfigured_flag(self) -> None:
        with FixtureServer(make_healthy_handler(revalidate_status=503)) as srv:
            code, out, err = run_cli(
                "--url", srv.origin,
                "--route", "/pkg/widget",
                "--revalidate-path", "/_edge/revalidate",
                "--allow-unconfigured-revalidate",
                "--mode", "gate",
                "--json",
            )
            self.assertEqual(code, 0, f"stderr={err}\nstdout={out}")

    def test_healthy_deflate_and_raw_deflate_both_pass(self) -> None:
        for enc in ("deflate", "raw-deflate"):
            with self.subTest(encoding=enc):
                with FixtureServer(make_healthy_handler(encoding=enc)) as srv:
                    code, out, err = run_cli(
                        "--url", srv.origin,
                        "--route", "/pkg/widget",
                        "--expect-text", "Purple Widget",
                        "--mode", "gate",
                        "--json",
                    )
                    self.assertEqual(code, 0, f"stderr={err}\nstdout={out}")

    def test_healthy_custom_mount_id_passes(self) -> None:
        with FixtureServer(make_healthy_handler(mount_id="app-root")) as srv:
            code, out, err = run_cli(
                "--url", srv.origin,
                "--route", "/pkg/widget",
                "--mount-id", "app-root",
                "--expect-text", "Purple Widget",
                "--mode", "gate",
                "--json",
            )
            self.assertEqual(code, 0, f"stderr={err}\nstdout={out}")
            data = json.loads(out)
            root_chk = [c for c in data["checks"] if c["id"] == "root_non_empty"][0]
            self.assertEqual(root_chk["mountId"], "app-root")

    def test_healthy_relative_assets_and_cra_static_paths_pass(self) -> None:
        assets_html = (
            '    <script type="module" src="assets/main-04ac.js"></script>\n'
            '    <script src="/static/js/main.04ac.js"></script>\n'
            '    <link rel="stylesheet" href="/static/css/main.04ac.css" />\n'
        )
        with FixtureServer(
            make_healthy_handler(
                detail_route="/shop/widget",
                detail_assets_html=assets_html,
            )
        ) as srv:
            code, out, err = run_cli(
                "--url", srv.origin,
                "--route", "/shop/widget",
                "--check-assets",
                "--mode", "gate",
                "--json",
            )
            self.assertEqual(code, 0, f"stderr={err}\nstdout={out}")
            data = json.loads(out)
            asset_chk = [c for c in data["checks"] if c["id"] == "hashed_assets_cacheable"][0]
            urls = [a["url"] for a in asset_chk["assets"]]
            self.assertIn(f"{srv.origin}/shop/assets/main-04ac.js", urls)
            self.assertIn(f"{srv.origin}/static/js/main.04ac.js", urls)
            self.assertIn(f"{srv.origin}/static/css/main.04ac.css", urls)


class FalseNegativeSneakyBypassArmTests(unittest.TestCase):
    """Every adversarial bypass MUST fail in --mode gate with exit 1."""

    def _run_gate_expect_fail(
        self,
        handler: RouteHandler,
        extra_args: Tuple[str, ...],
        expected_failed_id: str,
        *,
        route: str = "/pkg/widget",
    ) -> Dict[str, Any]:
        with FixtureServer(handler) as srv:
            code, out, err = run_cli(
                "--url", srv.origin,
                "--route", route,
                *extra_args,
                "--mode", "gate",
                "--json",
            )
            self.assertEqual(code, 1, f"expected exit 1, got {code}; stderr={err}\nstdout={out}")
            self.assertEqual(err, "", f"unexpected stderr under --json: {err}")
            data = json.loads(out)
            failed_ids = [c["id"] for c in data["checks"] if not c["passed"]]
            self.assertIn(
                expected_failed_id,
                failed_ids,
                f"expected {expected_failed_id} in failed checks {failed_ids}",
            )
            return data

    def test_comment_only_root_and_hidden_json_script_fails(self) -> None:
        base = make_healthy_handler()

        def mutated(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/pkg/widget":
                html = (
                    "<!doctype html><html><head>"
                    "<title>Widget | Example</title>"
                    '<link rel="canonical" href="https://example.com/pkg/widget" />'
                    "</head><body>"
                    '<div id="root">  <!-- ssr --> \n  </div>'
                    '<script id="__INITIAL_DATA__" type="application/json">{"name":"Sample Widget"}</script>'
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
        failed_ids = [c["id"] for c in data["checks"] if not c["passed"]]
        self.assertIn("expect_text_1", failed_ids)

    def test_noscript_hidden_and_display_none_spoof_root_fail(self) -> None:
        spoofs = [
            ("<noscript>Sample Widget</noscript>", "noscript"),
            ("<div hidden>Sample Widget</div>", "hidden-attr"),
            ('<span style="display: none !important">Sample Widget</span>', "display-none"),
            ('<p style="visibility:hidden">Sample Widget</p>', "visibility-hidden"),
        ]
        for inner_html, label in spoofs:
            with self.subTest(spoof=label):
                handler = make_healthy_handler(detail_body_inner=inner_html)
                data = self._run_gate_expect_fail(
                    handler, ("--expect-text", "Sample Widget"), "root_non_empty"
                )
                failed_ids = [c["id"] for c in data["checks"] if not c["passed"]]
                self.assertIn("expect_text_1", failed_ids)

    def test_loading_spinner_only_root_fails(self) -> None:
        handler = make_healthy_handler(detail_body_inner="<span>Loading...</span>")
        self._run_gate_expect_fail(handler, (), "root_non_empty")

    def test_truncated_response_hiding_second_canonical_fails(self) -> None:
        base = make_healthy_handler()

        def mutated(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/pkg/widget":
                padding = "<!-- " + ("x" * 2048) + " -->"
                html = (
                    "<!doctype html><html><head>"
                    "<title>Widget | Example</title>"
                    '<link rel="canonical" href="https://example.com/pkg/widget" />'
                    f"{padding}"
                    '<link rel="canonical" href="https://example.com/" />'
                    '</head><body><div id="root"><h1>Sample Widget</h1></div></body></html>'
                ).encode("utf-8")
                return 200, {
                    "Content-Type": "text/html; charset=utf-8",
                    "Cache-Control": "public, max-age=60",
                }, html
            return base(method, path, headers)

        data = self._run_gate_expect_fail(
            mutated, ("--max-bytes", "512"), "detail_response_complete"
        )
        self.assertTrue(data["truncated"])
        failed_ids = [c["id"] for c in data["checks"] if not c["passed"]]
        self.assertIn("canonical_single_valid", failed_ids)

    def test_duplicate_and_missing_canonical_fail(self) -> None:
        base = make_healthy_handler()

        def dup_handler(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            status, hdrs, body = base(method, path, headers)
            if path == "/pkg/widget":
                body = body.replace(
                    b"</head>",
                    b'<link rel="canonical" href="https://example.com/" /></head>',
                )
            return status, hdrs, body

        self._run_gate_expect_fail(
            dup_handler,
            ("--expect-canonical", "https://example.com/pkg/widget"),
            "canonical_single_valid",
        )

        def missing_handler(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/pkg/widget":
                html = (
                    "<!doctype html><html><head><title>Widget | Example</title></head>"
                    '<body><div id="root"><h1>Sample Widget</h1></div></body></html>'
                ).encode("utf-8")
                return 200, {"Content-Type": "text/html", "Cache-Control": "public, max-age=60"}, html
            return base(method, path, headers)

        self._run_gate_expect_fail(missing_handler, (), "canonical_single_valid")

    def test_relative_and_non_http_canonical_without_expect_canonical_fail(self) -> None:
        base = make_healthy_handler()
        for bad_href in ("/shop/widget", "javascript:alert(1)", "ftp://example.com/pkg/widget"):
            with self.subTest(canonical=bad_href):
                def mutated(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
                    if path == "/pkg/widget":
                        html = (
                            "<!doctype html><html><head>"
                            "<title>Widget | Example</title>"
                            f'<link rel="canonical" href="{bad_href}" />'
                            '</head><body><div id="root"><h1>Sample Widget</h1></div></body></html>'
                        ).encode("utf-8")
                        return 200, {
                            "Content-Type": "text/html",
                            "Cache-Control": "public, max-age=60",
                        }, html
                    return base(method, path, headers)

                self._run_gate_expect_fail(mutated, (), "canonical_single_valid")

    def test_detail_cross_origin_redirect_fails_and_records_final_url(self) -> None:
        with FixtureServer(make_healthy_handler()) as foreign_srv:
            base = make_healthy_handler()

            def redirecting(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
                if path == "/pkg/widget":
                    return 302, {"Location": f"{foreign_srv.origin}/pkg/widget"}, b""
                return base(method, path, headers)

            data = self._run_gate_expect_fail(redirecting, (), "detail_same_origin")
            self.assertEqual(data["finalUrl"], f"{foreign_srv.origin}/pkg/widget")
            self.assertEqual(len(data["redirectChain"]), 1)

    def test_missing_route_soft_404_redirect_and_missing_noindex_all_fail(self) -> None:
        base = make_healthy_handler()

        def soft_404(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/nonexistent-item-xyz":
                return 200, {"Content-Type": "text/html"}, b"<html><body>404 Not Found</body></html>"
            return base(method, path, headers)

        self._run_gate_expect_fail(
            soft_404, ("--missing-route", "/nonexistent-item-xyz"), "missing_route_404"
        )

        def redirect_to_404(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/nonexistent-item-xyz":
                return 302, {"Location": "/404"}, b""
            if path == "/404":
                return 404, {
                    "Content-Type": "text/html",
                    "X-Robots-Tag": "noindex",
                }, b"<html><body>Not Found</body></html>"
            return base(method, path, headers)

        self._run_gate_expect_fail(
            redirect_to_404, ("--missing-route", "/nonexistent-item-xyz"), "missing_route_404"
        )

        def no_noindex_404(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/nonexistent-item-xyz":
                return 404, {"Content-Type": "text/html"}, b"<html><body>Not Found</body></html>"
            return base(method, path, headers)

        self._run_gate_expect_fail(
            no_noindex_404, ("--missing-route", "/nonexistent-item-xyz"), "missing_route_404"
        )

    def test_home_503_empty_title_and_identical_detail_title_fail(self) -> None:
        base = make_healthy_handler()

        def home_503(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/":
                return 503, {"Content-Type": "text/html"}, b"<html><body>Unavailable</body></html>"
            return base(method, path, headers)

        self._run_gate_expect_fail(home_503, (), "distinct_title")

        def home_empty_title(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/":
                return 200, {"Content-Type": "text/html"}, b"<html><head><title>  </title></head><body>Home</body></html>"
            return base(method, path, headers)

        self._run_gate_expect_fail(home_empty_title, (), "distinct_title")

        def same_title(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/pkg/widget":
                html = (
                    "<!doctype html><html><head>"
                    "<title>Example Registry — Home</title>"
                    '<link rel="canonical" href="https://example.com/pkg/widget" />'
                    '</head><body><div id="root"><h1>Sample Widget</h1></div></body></html>'
                ).encode("utf-8")
                return 200, {"Content-Type": "text/html", "Cache-Control": "public, max-age=60"}, html
            return base(method, path, headers)

        self._run_gate_expect_fail(same_title, (), "distinct_title")

    def test_shared_cache_s_maxage_zero_and_uncacheable_directives_fail(self) -> None:
        for bad_cc in (
            "public, max-age=3600, s-maxage=0",
            "no-cache",
            "no-store",
            "private, max-age=60",
            "public, max-age=0",
        ):
            with self.subTest(cache_control=bad_cc):
                self._run_gate_expect_fail(
                    make_healthy_handler(html_cache_control=bad_cc), (), "html_cacheable"
                )

    def test_duplicate_cache_control_header_with_no_cache_fails(self) -> None:
        base = make_healthy_handler()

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

    def test_markdown_html_comment_spoof_wrong_mime_and_missing_vary_fail(self) -> None:
        base = make_healthy_handler()

        def comment_html_spoof(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/pkg/widget" and "text/markdown" in headers.get("accept", "").lower():
                return 200, {
                    "Content-Type": "text/markdown; charset=utf-8",
                    "Vary": "Accept",
                }, b"<!-- splash --><html><body>Sample Widget</body></html>"
            return base(method, path, headers)

        self._run_gate_expect_fail(
            comment_html_spoof, ("--check-markdown",), "markdown_negotiation"
        )

        def html_mime(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/pkg/widget" and "text/markdown" in headers.get("accept", "").lower():
                return 200, {
                    "Content-Type": "text/html; charset=utf-8",
                    "Vary": "Accept",
                }, b"# Sample Widget"
            return base(method, path, headers)

        self._run_gate_expect_fail(html_mime, ("--check-markdown",), "markdown_negotiation")

        def missing_vary(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/pkg/widget" and "text/markdown" in headers.get("accept", "").lower():
                return 200, {
                    "Content-Type": "text/markdown; charset=utf-8",
                }, b"# Sample Widget"
            return base(method, path, headers)

        self._run_gate_expect_fail(missing_vary, ("--check-markdown",), "markdown_negotiation")

    def test_revalidate_200_and_default_gate_503_fail(self) -> None:
        self._run_gate_expect_fail(
            make_healthy_handler(revalidate_status=200),
            ("--revalidate-path", "/_edge/revalidate"),
            "revalidate_fail_closed",
        )
        self._run_gate_expect_fail(
            make_healthy_handler(revalidate_status=503),
            ("--revalidate-path", "/_edge/revalidate"),
            "revalidate_fail_closed",
        )

    def test_bypass_route_stale_or_missing_no_store_fails(self) -> None:
        bad_auth_cases = [
            ({"Content-Type": "text/html", "X-Edge-Cache": "STALE"}, "stale-no-cc"),
            (
                {
                    "Content-Type": "text/html",
                    "Cache-Control": "private, no-store",
                    "X-Edge-Cache": "HIT",
                },
                "hit-with-no-store",
            ),
            (
                {
                    "Content-Type": "text/html",
                    "Cache-Control": "public, max-age=60",
                    "X-Edge-Cache": "BYPASS",
                },
                "public-max-age",
            ),
        ]
        for hdrs, label in bad_auth_cases:
            with self.subTest(case=label):
                self._run_gate_expect_fail(
                    make_healthy_handler(auth_headers=hdrs),
                    ("--bypass-route", "/auth"),
                    "bypass_route_1",
                )

    def test_asset_html_fallback_head_vs_get_bare_immutable_unhashed_and_zero_fail(self) -> None:
        base = make_healthy_handler(
            detail_assets_html='<script type="module" src="/assets/index-1a2b3c.js"></script>\n'
        )

        # 1. 200 text/html SPA fallback with immutable header
        def html_fallback_asset(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/assets/index-1a2b3c.js":
                return 200, {
                    "Content-Type": "text/html; charset=utf-8",
                    "Cache-Control": "public, max-age=31536000, immutable",
                }, b"<!doctype html><html><body>SPA fallback</body></html>"
            return base(method, path, headers)

        self._run_gate_expect_fail(
            html_fallback_asset, ("--check-assets",), "hashed_assets_cacheable"
        )

        # 2. HEAD 200 but GET 404
        def head_200_get_404(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/assets/index-1a2b3c.js":
                if method == "HEAD":
                    return 200, {
                        "Content-Type": "application/javascript",
                        "Cache-Control": "public, max-age=31536000, immutable",
                    }, b""
                return 404, {"Content-Type": "text/plain"}, b"missing"
            return base(method, path, headers)

        self._run_gate_expect_fail(
            head_200_get_404, ("--check-assets",), "hashed_assets_cacheable"
        )

        # 3. Bare immutable + expired Expires (no max-age)
        def bare_immutable_expired(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/assets/index-1a2b3c.js":
                return 200, {
                    "Content-Type": "application/javascript",
                    "Cache-Control": "immutable",
                    "Expires": "Thu, 01 Jan 1970 00:00:00 GMT",
                }, b"export const x = 1;"
            return base(method, path, headers)

        self._run_gate_expect_fail(
            bare_immutable_expired, ("--check-assets",), "hashed_assets_cacheable"
        )

        # 4. no-cache asset
        def no_cache_asset(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/assets/index-1a2b3c.js":
                return 200, {
                    "Content-Type": "application/javascript",
                    "Cache-Control": "no-cache",
                }, b"export const x = 1;"
            return base(method, path, headers)

        self._run_gate_expect_fail(
            no_cache_asset, ("--check-assets",), "hashed_assets_cacheable"
        )

        # 5. Unhashed filename with long immutable header
        unhashed_base = make_healthy_handler(
            detail_assets_html='<script type="module" src="/assets/entry/live.js"></script>\n'
        )

        def unhashed_asset(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/assets/entry/live.js":
                return 200, {
                    "Content-Type": "application/javascript",
                    "Cache-Control": "public, max-age=31536000, immutable",
                }, b"export const live = true;"
            return unhashed_base(method, path, headers)

        self._run_gate_expect_fail(
            unhashed_asset, ("--check-assets",), "hashed_assets_cacheable"
        )

        # 6. Zero assets discovered
        self._run_gate_expect_fail(
            make_healthy_handler(detail_assets_html=""),
            ("--check-assets",),
            "hashed_assets_cacheable",
        )

    def test_warm_probe_repeat_500_fails(self) -> None:
        base = make_healthy_handler()
        hits = {"n": 0}

        def flaky_repeat(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/pkg/widget":
                hits["n"] += 1
                if hits["n"] >= 2:
                    return 500, {"Content-Type": "text/plain"}, b"boom"
            return base(method, path, headers)

        self._run_gate_expect_fail(flaky_repeat, ("--warm-probe",), "warm_probe_http_200")


class TimingDiagnoseAndSecurityTests(unittest.TestCase):
    """TTFB vs total separation, cold-to-warm honesty, corrupt gzip, diagnose & security."""

    def test_ttfb_separated_from_delayed_body_total_ms(self) -> None:
        base = make_healthy_handler()

        def delayed_body(method: str, path: str, headers: Dict[str, str]) -> Union[ResponseSpec, DelayedResponseSpec]:
            status, hdrs, body = base(method, path, headers)
            if path == "/pkg/widget":
                return status, hdrs, body, 0.18
            return status, hdrs, body

        with FixtureServer(delayed_body) as srv:
            code, out, err = run_cli(
                "--url", srv.origin,
                "--route", "/pkg/widget",
                "--mode", "gate",
                "--json",
            )
            self.assertEqual(code, 0, f"stderr={err}\nstdout={out}")
            data = json.loads(out)
            t = data["timings"]
            self.assertLess(t["detail_first_ttfb_ms"], 100.0)
            self.assertGreaterEqual(t["detail_first_total_ms"], 150.0)
            self.assertGreaterEqual(t["detail_first_body_ms"], 130.0)

    def test_warm_probe_hit_to_hit_marks_observed_cold_to_warm_false(self) -> None:
        with FixtureServer(
            make_healthy_handler(first_cache_status="HIT", repeat_cache_status="HIT")
        ) as srv:
            code, out, err = run_cli(
                "--url", srv.origin,
                "--route", "/pkg/widget",
                "--warm-probe",
                "--mode", "gate",
                "--json",
            )
            self.assertEqual(code, 0, f"stderr={err}\nstdout={out}")
            data = json.loads(out)
            self.assertFalse(data["timings"]["observed_cold_to_warm"])
            self.assertIn("cold_to_warm_note", data["timings"])

    def test_corrupt_gzip_returns_valid_json_nonzero_without_traceback(self) -> None:
        base = make_healthy_handler()

        def corrupt_gzip(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            if path == "/pkg/widget":
                return 200, {
                    "Content-Type": "text/html; charset=utf-8",
                    "Content-Encoding": "gzip",
                    "Cache-Control": "public, max-age=60",
                }, b"\x1f\x8bnot-a-valid-gzip-payload"
            return base(method, path, headers)

        with FixtureServer(corrupt_gzip) as srv:
            for mode, expected_code in (("gate", 1), ("diagnose", 2)):
                with self.subTest(mode=mode):
                    code, out, err = run_cli(
                        "--url", srv.origin,
                        "--route", "/pkg/widget",
                        "--mode", mode,
                        "--json",
                    )
                    self.assertEqual(code, expected_code, f"stderr={err}\nstdout={out}")
                    self.assertEqual(err, "", f"must not emit traceback to stderr: {err}")
                    data = json.loads(out)
                    self.assertTrue(data["decompressionErrors"])
                    failed_ids = [c["id"] for c in data["checks"] if not c["passed"]]
                    self.assertIn("decompression_error", failed_ids)

    def test_diagnose_honest_http_shell_clues_for_cached_and_uncached_spa(self) -> None:
        def empty_cached_spa(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            return 200, {
                "Content-Type": "text/html; charset=utf-8",
                "Cache-Control": "public, max-age=60",
            }, b'<!doctype html><html><head><title>App</title></head><body><div id="root"></div></body></html>'

        with FixtureServer(empty_cached_spa) as srv:
            code, out, err = run_cli(
                "--url", srv.origin,
                "--route", "/pkg/widget",
                "--mode", "diagnose",
                "--json",
            )
            self.assertEqual(code, 0, f"stderr={err}")
            data = json.loads(out)
            cv = data["ceilingVerdict"]
            self.assertTrue(cv["empty_shell_detected"])
            self.assertFalse(cv["html_uncached_detected"])
            self.assertTrue(cv["requires_browser_waterfall_confirmation"])

        def empty_uncached_spa(method: str, path: str, headers: Dict[str, str]) -> ResponseSpec:
            return 200, {
                "Content-Type": "text/html; charset=utf-8",
                "Cache-Control": "no-cache",
            }, b'<!doctype html><html><head><title>App</title></head><body><div id="root"></div></body></html>'

        with FixtureServer(make_healthy_handler()) as new_srv, FixtureServer(empty_uncached_spa) as old_srv:
            code, out, err = run_cli(
                "--url", new_srv.origin,
                "--baseline", old_srv.origin,
                "--route", "/pkg/widget",
                "--mode", "diagnose",
                "--json",
            )
            self.assertEqual(code, 0, f"stderr={err}")
            data = json.loads(out)
            self.assertFalse(data["ceilingVerdict"]["empty_shell_detected"])
            self.assertFalse(data["ceilingVerdict"]["requires_browser_waterfall_confirmation"])
            base_cv = data["baselineComparison"]["ceilingVerdict"]
            self.assertTrue(base_cv["empty_shell_detected"])
            self.assertTrue(base_cv["html_uncached_detected"])
            self.assertTrue(base_cv["requires_browser_waterfall_confirmation"])

    def test_invalid_scheme_and_disallowed_redirect_exit_2(self) -> None:
        code, out, _ = run_cli(
            "--url", "file:///etc/passwd",
            "--route", "/pkg/widget",
            "--mode", "gate",
            "--json",
        )
        self.assertEqual(code, 2)
        self.assertIn("http or https", out)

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
        self.assertIn("--bypass-route", out)
        self.assertIn("--allow-unconfigured-revalidate", out)
        self.assertIn("--mount-id", out)


if __name__ == "__main__":
    unittest.main()
