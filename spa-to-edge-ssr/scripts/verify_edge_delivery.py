#!/usr/bin/env python3
"""Deterministic Edge SSR delivery diagnostic and fail-closed verification gate.

Pure Python 3.9+ standard library tool (zero third-party dependencies) that
inspects public web origins for Edge SSR HTTP/HTML invariants:
  - Non-empty visible rendered HTML inside mount container (rejects blank,
    comment-only, <noscript>-only, hidden/display:none, and spinner shells)
  - Inline-aware visible body text matching for --expect-text (scripts, styles,
    templates, noscript, hidden, display:none, visibility:hidden stripped)
  - Response integrity: fail closed on --max-bytes truncation and corrupt
    gzip/deflate streams (always emits valid JSON under --json)
  - Single valid absolute HTTP(S) <link rel="canonical"> (exact match when
    --expect-canonical is supplied)
  - Distinct per-route <title> compared to a verified HTTP 200 homepage with
    non-empty <title>
  - RFC 9111 s-maxage-precedent shared-cache Cache-Control check on public HTML
  - Same-origin redirect policy on detail routes (records full redirectChain
    and finalUrl; rejects cross-origin redirects unless explicitly permitted)
  - Direct HTTP 404 + noindex (X-Robots-Tag or meta robots) on missing routes
  - Optional Accept: text/markdown negotiation parity (comment-stripped HTML
    spoof detection + Vary: Accept enforcement)
  - Optional --bypass-route checks (requires Cache-Control: no-store and
    forbids HIT/STALE edge cache status headers)
  - Optional --revalidate-path fail-closed probe (401/403 pass; 503 fails
    default gate unless --allow-unconfigured-revalidate is passed)
  - Optional --check-assets real bounded GET verification (relative/<base> URL
    resolution, Vite/CRA/Webpack/Astro same-origin discovery, JS/CSS MIME +
    non-HTML body sniffing, explicit max-age/s-maxage>=86400 with s-maxage
    precedence, and content-hash filename heuristic)
  - Separate TTFB (headers received) vs total response timing and strict
    --warm-probe verification (repeat HTTP 200 + observed_cold_to_warm)

Modes:
  diagnose  Emit findings and honest HTTP shell clues (never overclaiming
            browser waterfall causality); exit 0 unless bad args, transport
            error, or corrupt decompression (exit 2).
  gate      Fail closed: exit 0 only if every check passes, 1 on any invariant
            violation or decompression/truncation error, 2 on bad args or
            transport failure.
"""

from __future__ import annotations

import argparse
import gzip
from html.parser import HTMLParser
import json
import re
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import urllib.error
import urllib.parse
import urllib.request
import zlib


SCHEMA_VERSION = "2.0.0"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 EdgeDeliveryGate/2.0"
)
MAX_REDIRECTS = 5
ASSET_GET_MAX_BYTES = 65536
LOADING_ONLY_RE = re.compile(
    r"^(?:loading(?:\.\.\.|…)?|please wait(?:\.\.\.|…)?|initializing(?:\.\.\.|…)?)$",
    re.IGNORECASE,
)
LEADING_HTML_COMMENT_RE = re.compile(r"^(?:\s*<!--.*?-->\s*)+", re.DOTALL)
HTML_DOC_PREFIX_RE = re.compile(
    r"^\s*(?:<!doctype\s+html\b|<html\b|<head\b|<body\b|<div\b|<script\b)",
    re.IGNORECASE,
)
ASSET_HTML_SNIFF_RE = re.compile(
    r"^\s*(?:\ufeff)?(?:<!--.*?-->\s*)*(?:<!doctype\s+html\b|<html\b)",
    re.IGNORECASE | re.DOTALL,
)
WHITESPACE_RE = re.compile(r"\s+")
CACHE_STATUS_HEADER_RE = re.compile(
    r"^(?:cf-cache-status|cdn-cache-status|x-cache|x-[a-z0-9-]+-cache)$",
    re.IGNORECASE,
)
SKIP_TEXT_TAGS = frozenset({"script", "style", "template", "noscript"})
DEFAULT_MOUNT_IDS = frozenset({"root", "app"})
ASSET_EXTENSIONS = (".js", ".mjs", ".css")
VOID_ELEMENTS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
INLINE_TAGS = frozenset(
    {
        "a",
        "abbr",
        "b",
        "bdi",
        "bdo",
        "cite",
        "code",
        "data",
        "del",
        "dfn",
        "em",
        "i",
        "ins",
        "kbd",
        "mark",
        "q",
        "rb",
        "rp",
        "rt",
        "rtc",
        "ruby",
        "s",
        "samp",
        "small",
        "span",
        "strong",
        "sub",
        "sup",
        "time",
        "u",
        "var",
        "wbr",
    }
)
# Heuristic hash patterns for immutable fingerprinted build assets.
# Covers Vite/Rollup 8-char base64url hashes (including hyphens like BQt82B-u
# or mixed-case like DbIYWJqC), hex hashes (4-7 chars with >=1 digit such as
# 04ac or 8f9a0b, or >=8 lowercase hex chars), and >=6 char mixed alnum hashes.
VITE_B64URL_TAIL_RE = re.compile(r"[-.]([A-Za-z0-9_-]{8})$")
HEX_WITH_DIGIT_RE = re.compile(r"^(?=[0-9a-fA-F]*[0-9])[0-9a-fA-F]{4,64}$")
LONG_HEX_RE = re.compile(r"^[0-9a-f]{8,64}$")
MIXED_ALNUM_HASH_RE = re.compile(
    r"^(?=[A-Za-z0-9_]*[0-9])(?=[A-Za-z0-9_]*[A-Za-z])[A-Za-z0-9_]{6,32}$"
)


class FetchError(RuntimeError):
    """Raised when an HTTP request fails at the network/transport layer."""


class ValidationError(ValueError):
    """Raised on invalid CLI inputs or disallowed URL schemes."""


def normalize_whitespace(text: str) -> str:
    return WHITESPACE_RE.sub(" ", text).strip()


def validate_origin_url(raw_url: str, label: str = "--url") -> str:
    parsed = urllib.parse.urlsplit(raw_url.strip())
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValidationError(
            f"{label} must use http or https scheme, got {parsed.scheme!r}"
        )
    if not parsed.netloc or not parsed.hostname:
        raise ValidationError(f"{label} must include a valid host: {raw_url!r}")
    if parsed.query or parsed.fragment:
        raise ValidationError(
            f"{label} must be an origin (scheme://host[:port]), without query/fragment: {raw_url!r}"
        )
    base_path = parsed.path.rstrip("/")
    return f"{parsed.scheme.lower()}://{parsed.netloc}{base_path}"


def normalize_route(raw_route: str, label: str = "--route") -> str:
    route = raw_route.strip()
    if not route:
        raise ValidationError(f"{label} must not be empty")
    parsed = urllib.parse.urlsplit(route)
    if parsed.scheme or parsed.netloc:
        raise ValidationError(
            f"{label} must be a relative path (e.g. /items/demo), not a full URL: {raw_route!r}"
        )
    if not route.startswith("/"):
        route = "/" + route
    return route


def build_target_url(origin: str, route: str) -> str:
    return origin.rstrip("/") + route


def origin_tuple(url: str) -> Tuple[str, str]:
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    port = parsed.port
    if port is None:
        port = 443 if scheme == "https" else 80
    return scheme, f"{host}:{port}"


def is_valid_absolute_http_url(url: str) -> bool:
    parsed = urllib.parse.urlsplit(url.strip())
    return parsed.scheme.lower() in ("http", "https") and bool(
        parsed.netloc and parsed.hostname
    )


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follow bounded HTTP/HTTPS-only redirects while recording the full chain."""

    def __init__(self, max_redirects: int = MAX_REDIRECTS) -> None:
        super().__init__()
        self.max_redirects = max_redirects
        self.redirect_count = 0
        self.redirect_chain: List[Dict[str, Any]] = []

    def http_error_302(self, req, fp, code, msg, headers):
        location = headers.get("location") or headers.get("uri")
        if not location:
            return None
        target = urllib.parse.urljoin(req.full_url, location.strip())
        parsed = urllib.parse.urlsplit(target)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
            raise urllib.error.URLError(
                f"Disallowed redirect target URL: {location!r}"
            )
        self.redirect_count += 1
        if self.redirect_count > self.max_redirects:
            raise urllib.error.URLError(
                f"Exceeded maximum redirects ({self.max_redirects})"
            )
        self.redirect_chain.append(
            {
                "status": int(code),
                "from": req.full_url,
                "location": location.strip(),
                "to": target,
            }
        )
        return super().http_error_302(req, fp, code, msg, headers)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Do not follow redirects (used for direct 404 and fail-closed POST probes)."""

    def http_error_302(self, req, fp, code, msg, headers):
        return None

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def decode_body_bytes(
    raw_bytes: bytes,
    content_encoding: str,
    max_bytes: int,
    *,
    raw_truncated: bool = False,
) -> Tuple[bytes, Optional[str], bool]:
    """Decode gzip or deflate (zlib or raw) with bounded output and explicit errors.

    Returns (decoded_bytes, decompression_error, output_truncated).
    """
    enc = content_encoding.strip().lower()
    if not enc or enc == "identity" or not raw_bytes:
        return raw_bytes, None, False

    max_decompressed = max_bytes * 4
    tokens = [t.strip() for t in enc.split(",") if t.strip()]

    if "gzip" in tokens:
        try:
            decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
            out = decompressor.decompress(raw_bytes, max_decompressed + 1)
            decompressed_truncated = len(out) > max_decompressed
            if decompressed_truncated:
                return out[:max_decompressed], None, True
            tail = decompressor.flush()
            out += tail
            if len(out) > max_decompressed:
                return out[:max_decompressed], None, True
            if not raw_truncated and not decompressor.eof:
                return (
                    b"",
                    "Corrupt or truncated gzip stream (unexpected EOF before trailer)",
                    False,
                )
            return out, None, False
        except (zlib.error, gzip.BadGzipFile, EOFError, OSError) as exc:
            return b"", f"Corrupt gzip stream: {exc}", False

    if "deflate" in tokens:
        last_err: Optional[Exception] = None
        for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
            try:
                decompressor = zlib.decompressobj(wbits)
                out = decompressor.decompress(raw_bytes, max_decompressed + 1)
                if len(out) > max_decompressed:
                    return out[:max_decompressed], None, True
                out += decompressor.flush()
                if len(out) > max_decompressed:
                    return out[:max_decompressed], None, True
                if not raw_truncated and not decompressor.eof:
                    last_err = zlib.error("incomplete deflate stream")
                    continue
                return out, None, False
            except (zlib.error, EOFError, OSError) as exc:
                last_err = exc
                continue
        return b"", f"Corrupt deflate stream: {last_err}", False

    return raw_bytes, None, False


def extract_charset(content_type: str) -> str:
    for part in content_type.split(";")[1:]:
        key, _, val = part.partition("=")
        if key.strip().lower() == "charset":
            charset = val.strip().strip("\"'")
            if charset:
                return charset
    return "utf-8"


def aggregate_headers(raw_headers: Any) -> Dict[str, str]:
    """Combine duplicate HTTP response headers per RFC 9110 (comma-separated)."""
    combined: Dict[str, List[str]] = {}
    if raw_headers is None:
        return {}
    for key, val in raw_headers.items():
        lk = key.lower()
        combined.setdefault(lk, []).append(val)
    return {k: ", ".join(vals) for k, vals in combined.items()}


def fetch_http(
    url: str,
    *,
    method: str = "GET",
    headers: Optional[Dict[str, str]] = None,
    data: Optional[bytes] = None,
    timeout: float = 15.0,
    max_bytes: int = 2 * 1024 * 1024,
    follow_redirects: bool = True,
    user_agent: str = DEFAULT_USER_AGENT,
) -> Dict[str, Any]:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ValidationError(f"Disallowed request URL: {url!r}")

    req_headers: Dict[str, str] = {
        "User-Agent": user_agent,
        "Accept-Encoding": "gzip, deflate",
    }
    if headers:
        req_headers.update(headers)

    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    if follow_redirects:
        handler: Optional[SafeRedirectHandler] = SafeRedirectHandler(MAX_REDIRECTS)
        opener = urllib.request.build_opener(handler)
    else:
        handler = None
        opener = urllib.request.build_opener(NoRedirectHandler())

    started = time.perf_counter()
    status = 0
    resp_headers: Dict[str, str] = {}
    final_url = url
    raw_bytes = b""
    ttfb_ms = 0.0

    try:
        with opener.open(req, timeout=timeout) as resp:
            ttfb_ms = round((time.perf_counter() - started) * 1000.0, 1)
            status = int(resp.getcode())
            final_url = resp.geturl()
            resp_headers = aggregate_headers(resp.headers)
            if method != "HEAD":
                raw_bytes = resp.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
        ttfb_ms = round((time.perf_counter() - started) * 1000.0, 1)
        status = int(exc.code)
        final_url = exc.geturl() or url
        resp_headers = aggregate_headers(exc.headers)
        if method != "HEAD":
            try:
                raw_bytes = exc.read(max_bytes + 1)
            except Exception:
                raw_bytes = b""
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise FetchError(f"{method} {url} failed: {exc}") from exc

    total_ms = round((time.perf_counter() - started) * 1000.0, 1)
    body_ms = round(max(0.0, total_ms - ttfb_ms), 1)
    raw_truncated = len(raw_bytes) > max_bytes
    if raw_truncated:
        raw_bytes = raw_bytes[:max_bytes]

    decoded_bytes, decompression_error, decomp_truncated = decode_body_bytes(
        raw_bytes,
        resp_headers.get("content-encoding", ""),
        max_bytes,
        raw_truncated=raw_truncated,
    )
    truncated = raw_truncated or decomp_truncated

    charset = extract_charset(resp_headers.get("content-type", ""))
    try:
        text = decoded_bytes.decode(charset, errors="replace")
    except LookupError:
        text = decoded_bytes.decode("utf-8", errors="replace")

    redirect_chain = handler.redirect_chain if handler is not None else []
    cross_origin_redirect = origin_tuple(url) != origin_tuple(final_url)

    return {
        "url": url,
        "final_url": final_url,
        "method": method,
        "status": status,
        "headers": resp_headers,
        "body": text,
        "bytes": len(decoded_bytes),
        "truncated": truncated,
        "decompression_error": decompression_error,
        "ttfb_ms": ttfb_ms,
        "body_ms": body_ms,
        "total_ms": total_ms,
        "redirects": handler.redirect_count if handler is not None else 0,
        "redirect_chain": redirect_chain,
        "cross_origin_redirect": cross_origin_redirect,
    }


def _is_hidden_element(attr_map: Dict[str, str]) -> bool:
    if "hidden" in attr_map:
        val = attr_map["hidden"].strip().lower()
        if val != "until-found":
            return True
    style = attr_map.get("style", "")
    if style:
        for decl in style.split(";"):
            prop, sep, val = decl.partition(":")
            if not sep:
                continue
            prop_l = prop.strip().lower()
            val_clean = re.sub(r"!important\s*$", "", val.strip(), flags=re.IGNORECASE).strip().lower()
            if prop_l == "display" and val_clean == "none":
                return True
            if prop_l == "visibility" and val_clean in ("hidden", "collapse"):
                return True
    return False


class EdgeHTMLInspector(HTMLParser):
    """Spec-tolerant stdlib HTML parser extracting SSR, SEO, and asset signals."""

    def __init__(self, mount_ids: Sequence[str] = ()) -> None:
        super().__init__(convert_charrefs=True)
        self._mount_ids = (
            frozenset(m.strip().lower() for m in mount_ids if m.strip())
            if mount_ids
            else DEFAULT_MOUNT_IDS
        )

        self.base_href: Optional[str] = None
        self.titles: List[str] = []
        self._in_title = False
        self._current_title: List[str] = []

        self.canonicals: List[str] = []
        self.robots_contents: List[str] = []
        self.asset_urls: List[str] = []

        # Stack entries: (tag_name, pushed_skip, pushed_hidden, is_mount_root)
        self._open_stack: List[Tuple[str, bool, bool, bool]] = []
        self._skip_depth = 0
        self._hidden_depth = 0
        self._in_body = False
        self.body_text_parts: List[str] = []
        self.all_visible_text_parts: List[str] = []

        self.mount_found = False
        self.mount_id: Optional[str] = None
        self._in_mount = False
        self.mount_text_parts: List[str] = []

    def _emit_block_sep(self) -> None:
        if self._skip_depth > 0 or self._hidden_depth > 0:
            return
        if self._in_mount:
            self.mount_text_parts.append(" ")
        if self._in_body:
            self.body_text_parts.append(" ")
        self.all_visible_text_parts.append(" ")

    def _inspect_tag_metadata(self, tag_l: str, attr_map: Dict[str, str]) -> None:
        if tag_l == "base" and self.base_href is None:
            href = attr_map.get("href", "").strip()
            if href:
                self.base_href = href
        elif tag_l == "link":
            rel_tokens = set(attr_map.get("rel", "").lower().split())
            href = attr_map.get("href", "").strip()
            if "canonical" in rel_tokens:
                self.canonicals.append(href)
            if href and rel_tokens.intersection(
                {"stylesheet", "modulepreload", "preload"}
            ):
                self.asset_urls.append(href)
        elif tag_l == "meta":
            name_val = attr_map.get("name", "").strip().lower()
            if name_val in ("robots", "googlebot"):
                content = attr_map.get("content", "").strip()
                if content:
                    self.robots_contents.append(content)
        elif tag_l == "script":
            src = attr_map.get("src", "").strip()
            if src:
                self.asset_urls.append(src)

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        tag_l = tag.lower()
        attr_map: Dict[str, str] = {}
        for k, v in attrs:
            if k is not None:
                attr_map[k.lower()] = "" if v is None else v

        self._inspect_tag_metadata(tag_l, attr_map)

        if tag_l == "title":
            self._in_title = True
            self._current_title = []
            return
        if tag_l == "body":
            self._in_body = True

        if tag_l not in INLINE_TAGS:
            self._emit_block_sep()

        if tag_l in VOID_ELEMENTS:
            if not self.mount_found and attr_map.get("id", "").strip().lower() in self._mount_ids:
                self.mount_found = True
                self.mount_id = attr_map.get("id", "").strip().lower()
            return

        is_skip = tag_l in SKIP_TEXT_TAGS
        is_hidden = _is_hidden_element(attr_map)
        is_mount_root = False

        if not self.mount_found:
            el_id = attr_map.get("id", "").strip().lower()
            if el_id in self._mount_ids:
                self.mount_found = True
                self.mount_id = el_id
                self._in_mount = True
                is_mount_root = True

        if is_skip:
            self._skip_depth += 1
        if is_hidden:
            self._hidden_depth += 1

        self._open_stack.append((tag_l, is_skip, is_hidden, is_mount_root))

    def handle_startendtag(
        self, tag: str, attrs: List[Tuple[str, Optional[str]]]
    ) -> None:
        tag_l = tag.lower()
        attr_map: Dict[str, str] = {}
        for k, v in attrs:
            if k is not None:
                attr_map[k.lower()] = "" if v is None else v

        self._inspect_tag_metadata(tag_l, attr_map)
        if tag_l not in INLINE_TAGS:
            self._emit_block_sep()
        if not self.mount_found:
            el_id = attr_map.get("id", "").strip().lower()
            if el_id in self._mount_ids:
                self.mount_found = True
                self.mount_id = el_id

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l == "title" and self._in_title:
            self._in_title = False
            self.titles.append(normalize_whitespace("".join(self._current_title)))
            return
        if tag_l == "body":
            self._in_body = False
        if tag_l not in INLINE_TAGS:
            self._emit_block_sep()

        for idx in range(len(self._open_stack) - 1, -1, -1):
            if self._open_stack[idx][0] == tag_l:
                popped = self._open_stack[idx:]
                del self._open_stack[idx:]
                for _, was_skip, was_hidden, was_mount in popped:
                    if was_skip and self._skip_depth > 0:
                        self._skip_depth -= 1
                    if was_hidden and self._hidden_depth > 0:
                        self._hidden_depth -= 1
                    if was_mount:
                        self._in_mount = False
                break

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._current_title.append(data)
            return
        if self._skip_depth > 0 or self._hidden_depth > 0:
            return
        if self._in_mount:
            self.mount_text_parts.append(data)
        if self._in_body:
            self.body_text_parts.append(data)
        self.all_visible_text_parts.append(data)

    @property
    def primary_title(self) -> str:
        for title in self.titles:
            if title:
                return title
        return ""

    @property
    def mount_visible_text(self) -> str:
        return normalize_whitespace("".join(self.mount_text_parts))

    @property
    def visible_body_text(self) -> str:
        if self.body_text_parts:
            return normalize_whitespace("".join(self.body_text_parts))
        return normalize_whitespace("".join(self.all_visible_text_parts))

    @property
    def has_noindex_meta(self) -> bool:
        for content in self.robots_contents:
            tokens = [t.strip().lower() for t in re.split(r"[,\s]+", content) if t.strip()]
            if "noindex" in tokens:
                return True
        return False


def parse_html(html_text: str, mount_ids: Sequence[str] = ()) -> EdgeHTMLInspector:
    parser = EdgeHTMLInspector(mount_ids=mount_ids)
    parser.feed(html_text)
    parser.close()
    return parser


def parse_cache_control(header_value: str) -> Dict[str, Optional[str]]:
    directives: Dict[str, Optional[str]] = {}
    if not header_value:
        return directives
    for part in header_value.split(","):
        item = part.strip()
        if not item:
            continue
        if "=" in item:
            key, val = item.split("=", 1)
            directives[key.strip().lower()] = val.strip().strip("\"'")
        else:
            directives[item.lower()] = None
    return directives


def parse_nonneg_int(val: Optional[str]) -> Optional[int]:
    if val is None:
        return None
    try:
        parsed = int(val)
    except ValueError:
        return None
    return parsed if parsed >= 0 else None


def evaluate_html_cacheable(cache_control_header: str) -> Tuple[bool, str]:
    """Evaluate shared-cache freshness per RFC 9111 §5.2.2.10 (s-maxage overrides max-age)."""
    if not cache_control_header.strip():
        return False, "Missing Cache-Control header on public HTML"
    directives = parse_cache_control(cache_control_header)
    forbidden = [d for d in ("no-cache", "no-store", "private") if d in directives]
    if forbidden:
        return (
            False,
            f"Disallowed directive(s) {', '.join(forbidden)} in Cache-Control: {cache_control_header}",
        )
    if "s-maxage" in directives:
        s_maxage = parse_nonneg_int(directives.get("s-maxage"))
        if s_maxage is not None and s_maxage > 0:
            return True, f"Cacheable public HTML via s-maxage={s_maxage} ({cache_control_header})"
        return (
            False,
            f"Shared-cache s-maxage={directives.get('s-maxage')!r} overrides max-age and disables shared caching ({cache_control_header})",
        )
    max_age = parse_nonneg_int(directives.get("max-age"))
    if max_age is not None and max_age > 0:
        return True, f"Cacheable public HTML ({cache_control_header})"
    return (
        False,
        f"No positive s-maxage or max-age in Cache-Control: {cache_control_header}",
    )


def evaluate_asset_cacheable(cache_control_header: str) -> Tuple[bool, str]:
    """Require explicit long TTL (>=86400s) honoring RFC 9111 s-maxage precedence.

    Bare `immutable` without explicit positive max-age/s-maxage >= 86400 fails so
    missing freshness or expired Expires headers cannot slip through.
    """
    if not cache_control_header.strip():
        return False, "Missing Cache-Control header"
    directives = parse_cache_control(cache_control_header)
    forbidden = [d for d in ("no-cache", "no-store", "private") if d in directives]
    if forbidden:
        return (
            False,
            f"Disallowed directive(s) {', '.join(forbidden)} ({cache_control_header})",
        )
    if "s-maxage" in directives:
        s_maxage = parse_nonneg_int(directives.get("s-maxage"))
        if s_maxage is not None and s_maxage >= 86400:
            return True, cache_control_header
        return (
            False,
            f"Shared-cache s-maxage={directives.get('s-maxage')!r} < 86400 ({cache_control_header})",
        )
    max_age = parse_nonneg_int(directives.get("max-age"))
    if max_age is not None and max_age >= 86400:
        return True, cache_control_header
    return (
        False,
        f"Expected explicit max-age>=86400 (or s-maxage>=86400), got: {cache_control_header}",
    )


def has_content_hash(asset_path: str) -> bool:
    """Heuristic check that a build asset filename contains a content fingerprint.

    Recognizes common bundler patterns (Vite/Rollup 8-char base64url tails,
    Webpack/CRA/Astro hex or mixed-alnum hash segments) while rejecting plain
    unhashed entry names like /assets/entry/live.js or /assets/app.js.
    """
    filename = asset_path.rsplit("/", 1)[-1]
    stem = filename
    for ext in ASSET_EXTENSIONS:
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
            break
    if not stem:
        return False

    # Pattern A: Vite/Rollup 8-char base64url tail (e.g. -BQt82B-u, -DbIYWJqC).
    tail_match = VITE_B64URL_TAIL_RE.search(stem)
    if tail_match:
        tok = tail_match.group(1)
        has_digit = any(ch.isdigit() for ch in tok)
        upper_count = sum(1 for ch in tok if ch.isupper())
        lower_count = sum(1 for ch in tok if ch.islower())
        if has_digit or (upper_count >= 2 and lower_count >= 1):
            return True

    # Pattern B: Dot- or hyphen-delimited hash segment after the base filename.
    segments = [seg for seg in re.split(r"[.-]", stem) if seg]
    for seg in segments[1:]:
        if HEX_WITH_DIGIT_RE.match(seg) or LONG_HEX_RE.match(seg) or MIXED_ALNUM_HASH_RE.match(seg):
            return True
    return False


def discover_same_origin_assets(
    asset_urls: List[str],
    page_final_url: str,
    base_href: Optional[str],
    max_assets: int,
) -> Tuple[List[str], int]:
    """Discover same-origin JS/CSS assets resolved against <base href> / final URL.

    Returns (sampled_assets, total_discovered_count).
    """
    doc_base = (
        urllib.parse.urljoin(page_final_url, base_href)
        if base_href
        else page_final_url
    )
    page_origin = origin_tuple(page_final_url)
    all_discovered: List[str] = []
    seen: Set[str] = set()

    for raw in asset_urls:
        resolved = urllib.parse.urljoin(doc_base, raw)
        parts = urllib.parse.urlsplit(resolved)
        if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
            continue
        if origin_tuple(resolved) != page_origin:
            continue
        path_lower = parts.path.lower()
        if not path_lower.endswith(ASSET_EXTENSIONS):
            continue
        canonical_asset = f"{parts.scheme.lower()}://{parts.netloc}{parts.path}"
        if parts.query:
            canonical_asset += "?" + parts.query
        if canonical_asset not in seen:
            seen.add(canonical_asset)
            all_discovered.append(canonical_asset)

    return all_discovered[:max_assets], len(all_discovered)


def expected_asset_kind(asset_url: str) -> str:
    path_lower = urllib.parse.urlsplit(asset_url).path.lower()
    if path_lower.endswith(".css"):
        return "css"
    return "js"


def asset_content_type_matches(kind: str, content_type: str) -> bool:
    media = content_type.split(";", 1)[0].strip().lower()
    if not media or media == "text/html" or media == "application/xhtml+xml":
        return False
    if kind == "css":
        return media == "text/css"
    return ("javascript" in media) or ("ecmascript" in media)


def extract_cache_status_headers(headers: Dict[str, str]) -> Dict[str, str]:
    found: Dict[str, str] = {}
    for k, v in headers.items():
        if CACHE_STATUS_HEADER_RE.match(k):
            found[k] = v
    return found


def primary_cache_status(headers: Dict[str, str]) -> Optional[str]:
    for key in ("x-edge-cache", "cf-cache-status", "cdn-cache-status", "x-cache"):
        if headers.get(key):
            return headers[key]
    for k, v in sorted(headers.items()):
        if CACHE_STATUS_HEADER_RE.match(k) and v:
            return v
    return None


def cache_status_is_hit_or_stale(value: str) -> bool:
    for token in re.split(r"[\s,;]+", value.strip().upper()):
        if token in ("HIT", "STALE", "REVALIDATED") or token.startswith(("HIT-", "STALE-")):
            return True
    return False


def cache_status_is_cold_miss(value: Optional[str]) -> bool:
    if not value:
        return False
    for token in re.split(r"[\s,;]+", value.strip().upper()):
        if token in ("MISS", "EXPIRED") or token.startswith(("MISS-", "EXPIRED-")):
            return True
    return False


def has_vary_accept(vary_header: str) -> bool:
    if not vary_header.strip():
        return False
    tokens = {t.strip().lower() for t in vary_header.split(",") if t.strip()}
    return "accept" in tokens or "*" in tokens


def strip_leading_html_comments(text: str) -> str:
    return LEADING_HTML_COMMENT_RE.sub("", text).lstrip()


def check_root_content(parsed_html: EdgeHTMLInspector) -> Tuple[bool, str]:
    if parsed_html.mount_found:
        mount_text = parsed_html.mount_visible_text
        if not mount_text:
            return (
                False,
                f"Mount container #{parsed_html.mount_id} has no visible rendered content "
                "(empty/comment/noscript/hidden/script-only shell)",
            )
        if LOADING_ONLY_RE.match(mount_text):
            return (
                False,
                f"Mount container #{parsed_html.mount_id} renders only a loading placeholder ({mount_text!r})",
            )
        return (
            True,
            f"Mount container #{parsed_html.mount_id} contains visible rendered text ({len(mount_text)} chars)",
        )
    body_text = parsed_html.visible_body_text
    if not body_text:
        return False, "HTML body has no visible rendered text"
    if LOADING_ONLY_RE.match(body_text):
        return False, f"HTML body renders only a loading placeholder ({body_text!r})"
    return True, f"HTML body contains visible rendered text ({len(body_text)} chars)"


def inspect_origin(
    origin: str,
    route: str,
    *,
    home_route: str = "/",
    mount_ids: Sequence[str] = (),
    missing_route: Optional[str] = None,
    bypass_routes: Optional[List[str]] = None,
    expect_texts: Optional[List[str]] = None,
    expect_canonical: Optional[str] = None,
    check_markdown: bool = False,
    revalidate_path: Optional[str] = None,
    allow_unconfigured_revalidate: bool = False,
    allow_cross_origin_redirect: bool = False,
    check_assets: bool = False,
    max_assets: int = 12,
    warm_probe: bool = False,
    timeout: float = 15.0,
    max_bytes: int = 2 * 1024 * 1024,
    user_agent: str = DEFAULT_USER_AGENT,
) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []
    timings: Dict[str, Any] = {}
    decompression_errors: List[str] = []

    detail_url = build_target_url(origin, route)
    detail_resp = fetch_http(
        detail_url,
        method="GET",
        headers={"Accept": "text/html,application/xhtml+xml"},
        timeout=timeout,
        max_bytes=max_bytes,
        follow_redirects=True,
        user_agent=user_agent,
    )
    first_cache = primary_cache_status(detail_resp["headers"])
    timings["detail_first_ttfb_ms"] = detail_resp["ttfb_ms"]
    timings["detail_first_body_ms"] = detail_resp["body_ms"]
    timings["detail_first_total_ms"] = detail_resp["total_ms"]
    timings["detail_first_server_timing"] = detail_resp["headers"].get("server-timing")
    timings["detail_first_cache_status"] = first_cache

    if detail_resp["decompression_error"]:
        decompression_errors.append(f"detail: {detail_resp['decompression_error']}")

    if warm_probe:
        repeat_resp = fetch_http(
            detail_url,
            method="GET",
            headers={"Accept": "text/html,application/xhtml+xml"},
            timeout=timeout,
            max_bytes=max_bytes,
            follow_redirects=True,
            user_agent=user_agent,
        )
        repeat_cache = primary_cache_status(repeat_resp["headers"])
        timings["detail_repeat_ttfb_ms"] = repeat_resp["ttfb_ms"]
        timings["detail_repeat_body_ms"] = repeat_resp["body_ms"]
        timings["detail_repeat_total_ms"] = repeat_resp["total_ms"]
        timings["detail_repeat_server_timing"] = repeat_resp["headers"].get("server-timing")
        timings["detail_repeat_cache_status"] = repeat_cache
        observed_cold_to_warm = cache_status_is_cold_miss(first_cache) and bool(
            repeat_cache and cache_status_is_hit_or_stale(repeat_cache)
        )
        timings["observed_cold_to_warm"] = observed_cold_to_warm
        if not observed_cold_to_warm:
            timings["cold_to_warm_note"] = (
                "First request was already cached or cache-status headers did not prove MISS -> HIT; "
                "do not report this pair as a Cold MISS vs Warm HIT comparison."
            )
        if repeat_resp["decompression_error"]:
            decompression_errors.append(
                f"warm_probe: {repeat_resp['decompression_error']}"
            )
        repeat_ok = (
            repeat_resp["status"] == 200
            and not repeat_resp["decompression_error"]
            and (allow_cross_origin_redirect or not repeat_resp["cross_origin_redirect"])
        )
        checks.append(
            {
                "id": "warm_probe_http_200",
                "passed": repeat_ok,
                "detail": (
                    f"Repeat GET returned HTTP {repeat_resp['status']} "
                    f"(ttfb={repeat_resp['ttfb_ms']}ms, total={repeat_resp['total_ms']}ms, "
                    f"observed_cold_to_warm={observed_cold_to_warm})"
                    if repeat_ok
                    else f"Repeat GET failed: HTTP {repeat_resp['status']}"
                    + (
                        f" ({repeat_resp['decompression_error']})"
                        if repeat_resp["decompression_error"]
                        else ""
                    )
                ),
                "status": repeat_resp["status"],
                "observedColdToWarm": observed_cold_to_warm,
            }
        )

    detail_ct = detail_resp["headers"].get("content-type", "")
    detail_is_html = "text/html" in detail_ct.lower() or "application/xhtml+xml" in detail_ct.lower()
    checks.append(
        {
            "id": "detail_http_200",
            "passed": detail_resp["status"] == 200 and detail_is_html,
            "detail": f"HTTP {detail_resp['status']} ({detail_ct or 'missing Content-Type'})",
            "status": detail_resp["status"],
            "contentType": detail_ct,
            "finalUrl": detail_resp["final_url"],
            "redirectChain": detail_resp["redirect_chain"],
        }
    )

    same_origin_ok = allow_cross_origin_redirect or not detail_resp["cross_origin_redirect"]
    checks.append(
        {
            "id": "detail_same_origin",
            "passed": same_origin_ok,
            "detail": (
                f"Final URL stayed on target origin: {detail_resp['final_url']}"
                if not detail_resp["cross_origin_redirect"]
                else (
                    f"Cross-origin redirect to {detail_resp['final_url']} (explicitly allowed)"
                    if allow_cross_origin_redirect
                    else f"Detail route redirected cross-origin to {detail_resp['final_url']}"
                )
            ),
            "finalUrl": detail_resp["final_url"],
            "crossOriginRedirect": detail_resp["cross_origin_redirect"],
            "redirectChain": detail_resp["redirect_chain"],
        }
    )

    if detail_resp["decompression_error"]:
        checks.append(
            {
                "id": "decompression_error",
                "passed": False,
                "detail": detail_resp["decompression_error"],
            }
        )

    checks.append(
        {
            "id": "detail_response_complete",
            "passed": not detail_resp["truncated"],
            "detail": (
                f"Complete response read ({detail_resp['bytes']} bytes, truncated=False)"
                if not detail_resp["truncated"]
                else f"Response truncated at --max-bytes ({max_bytes}); full-document HTML checks cannot pass"
            ),
            "truncated": detail_resp["truncated"],
            "bytes": detail_resp["bytes"],
        }
    )

    detail_html = parse_html(detail_resp["body"], mount_ids=mount_ids)

    root_ok, root_detail = check_root_content(detail_html)
    if detail_resp["decompression_error"]:
        root_ok = False
        root_detail = f"Cannot verify rendered root: {detail_resp['decompression_error']}"
    checks.append(
        {
            "id": "root_non_empty",
            "passed": root_ok,
            "detail": root_detail,
            "mountFound": detail_html.mount_found,
            "mountId": detail_html.mount_id,
        }
    )

    # Canonical check: fail closed on truncation/decompression error, require single valid absolute HTTP(S) URL.
    canonicals = detail_html.canonicals
    if detail_resp["decompression_error"]:
        canon_ok = False
        canon_detail = f"Cannot verify canonical: {detail_resp['decompression_error']}"
    elif detail_resp["truncated"]:
        canon_ok = False
        canon_detail = (
            f"Response truncated at --max-bytes ({max_bytes}); cannot verify single canonical "
            f"(observed {len(canonicals)} before cutoff)"
        )
    elif len(canonicals) == 0:
        canon_ok = False
        canon_detail = 'Missing <link rel="canonical"> tag'
    elif len(canonicals) > 1:
        canon_ok = False
        canon_detail = f'Duplicate <link rel="canonical"> tags found ({len(canonicals)}): {canonicals}'
    elif not canonicals[0].strip():
        canon_ok = False
        canon_detail = 'Single <link rel="canonical"> has empty href'
    elif not is_valid_absolute_http_url(canonicals[0]):
        canon_ok = False
        canon_detail = (
            f'Canonical href must be an absolute http(s) URL, got {canonicals[0].strip()!r}'
        )
    elif expect_canonical is not None and canonicals[0].strip() != expect_canonical.strip():
        canon_ok = False
        canon_detail = (
            f"Canonical mismatch: expected {expect_canonical.strip()!r}, got {canonicals[0].strip()!r}"
        )
    elif expect_canonical is not None:
        canon_ok = True
        canon_detail = f"Single exact canonical: {canonicals[0].strip()}"
    else:
        canon_ok = True
        canon_detail = f"Single valid absolute canonical: {canonicals[0].strip()}"

    checks.append(
        {
            "id": "canonical_single_valid",
            "passed": canon_ok,
            "detail": canon_detail,
            "canonicals": canonicals,
        }
    )

    # Distinct title check against homepage (homepage must return HTTP 200 + non-empty title).
    detail_title = detail_html.primary_title
    home_title: Optional[str] = None
    home_status: Optional[int] = None
    norm_route = route.rstrip("/") or "/"
    norm_home = home_route.rstrip("/") or "/"
    if detail_resp["decompression_error"]:
        title_ok = False
        title_detail = f"Cannot verify title: {detail_resp['decompression_error']}"
    elif not detail_title:
        title_ok = False
        title_detail = "Detail page <title> is missing or empty"
    elif norm_route != norm_home:
        home_url = build_target_url(origin, home_route)
        home_resp = fetch_http(
            home_url,
            method="GET",
            headers={"Accept": "text/html,application/xhtml+xml"},
            timeout=timeout,
            max_bytes=max_bytes,
            follow_redirects=True,
            user_agent=user_agent,
        )
        timings["home_ttfb_ms"] = home_resp["ttfb_ms"]
        timings["home_total_ms"] = home_resp["total_ms"]
        home_status = home_resp["status"]
        if home_resp["decompression_error"]:
            decompression_errors.append(f"home: {home_resp['decompression_error']}")
            title_ok = False
            title_detail = (
                f"Homepage {home_route} decompression failed ({home_resp['decompression_error']}); "
                "cannot establish distinct detail title"
            )
        elif home_resp["status"] != 200:
            title_ok = False
            title_detail = (
                f"Homepage {home_route} returned HTTP {home_resp['status']} (expected 200); "
                "cannot establish distinct detail title"
            )
        else:
            home_html = parse_html(home_resp["body"], mount_ids=mount_ids)
            home_title = home_html.primary_title
            if not home_title:
                title_ok = False
                title_detail = (
                    f"Homepage {home_route} has missing/empty <title>; "
                    "cannot establish distinct detail title"
                )
            elif detail_title == home_title:
                title_ok = False
                title_detail = (
                    f"Detail <title> is identical to homepage {home_route} <title>: {detail_title!r}"
                )
            else:
                title_ok = True
                title_detail = (
                    f"Distinct detail <title> {detail_title!r} (home: {home_title!r})"
                )
    else:
        title_ok = True
        title_detail = f"Non-empty <title>: {detail_title!r}"

    checks.append(
        {
            "id": "distinct_title",
            "passed": title_ok,
            "detail": title_detail,
            "detailTitle": detail_title,
            "homeTitle": home_title,
            "homeStatus": home_status,
        }
    )

    # Shared-cache Cache-Control check on public detail HTML (RFC 9111 s-maxage precedence).
    cc_header = detail_resp["headers"].get("cache-control", "")
    cc_ok, cc_detail = evaluate_html_cacheable(cc_header)
    checks.append(
        {
            "id": "html_cacheable",
            "passed": cc_ok,
            "detail": cc_detail,
            "cacheControl": cc_header,
        }
    )

    # Expected visible text checks (inline-aware; scripts/styles/noscript/hidden stripped).
    visible_body = detail_html.visible_body_text
    for idx, needle in enumerate(expect_texts or [], start=1):
        norm_needle = normalize_whitespace(needle)
        found = (
            not detail_resp["decompression_error"]
            and bool(norm_needle)
            and (norm_needle in visible_body)
        )
        checks.append(
            {
                "id": f"expect_text_{idx}",
                "passed": found,
                "detail": (
                    f"Visible no-JS HTML contains {needle!r}"
                    if found
                    else f"Expected text {needle!r} not found in visible no-JS HTML body"
                ),
                "expectedText": needle,
            }
        )

    # Missing route check: MUST return direct HTTP 404 (no redirect!) AND noindex.
    if missing_route is not None:
        missing_url = build_target_url(origin, missing_route)
        missing_resp = fetch_http(
            missing_url,
            method="GET",
            headers={"Accept": "text/html,application/xhtml+xml"},
            timeout=timeout,
            max_bytes=max_bytes,
            follow_redirects=False,
            user_agent=user_agent,
        )
        timings["missing_route_ttfb_ms"] = missing_resp["ttfb_ms"]
        timings["missing_route_total_ms"] = missing_resp["total_ms"]
        if missing_resp["decompression_error"]:
            decompression_errors.append(
                f"missing_route: {missing_resp['decompression_error']}"
            )
        missing_html = parse_html(missing_resp["body"], mount_ids=mount_ids)
        x_robots = missing_resp["headers"].get("x-robots-tag", "")
        noindex_present = missing_html.has_noindex_meta or (
            "noindex" in [t.strip().lower() for t in re.split(r"[,\s]+", x_robots) if t.strip()]
        )
        is_direct_404 = missing_resp["status"] == 404
        missing_ok = (
            is_direct_404
            and noindex_present
            and not missing_resp["decompression_error"]
        )
        if 300 <= missing_resp["status"] < 400:
            loc = missing_resp["headers"].get("location", "")
            missing_detail = (
                f"Missing route {missing_route} redirected (HTTP {missing_resp['status']} -> {loc!r}) "
                "instead of returning direct HTTP 404"
            )
        elif not is_direct_404:
            missing_detail = (
                f"Expected direct HTTP 404 on {missing_route}, got HTTP {missing_resp['status']} (soft-404)"
            )
        elif missing_resp["decompression_error"]:
            missing_detail = (
                f"Missing route {missing_route} returned HTTP 404 with decompression error: "
                f"{missing_resp['decompression_error']}"
            )
        elif not noindex_present:
            missing_detail = (
                f"Missing route {missing_route} returned HTTP 404 without noindex "
                '(missing X-Robots-Tag: noindex and <meta name="robots" content="...noindex...">)'
            )
        else:
            missing_detail = f"Direct HTTP 404 with noindex on {missing_route}"

        checks.append(
            {
                "id": "missing_route_404",
                "passed": missing_ok,
                "detail": missing_detail,
                "status": missing_resp["status"],
                "noindexPresent": noindex_present,
            }
        )

    # Bypass routes check (e.g. --bypass-route /auth): requires no-store + non-HIT/STALE edge status.
    for idx, b_route in enumerate(bypass_routes or [], start=1):
        b_url = build_target_url(origin, b_route)
        b_resp = fetch_http(
            b_url,
            method="GET",
            headers={"Accept": "text/html,application/xhtml+xml"},
            timeout=timeout,
            max_bytes=min(max_bytes, 65536),
            follow_redirects=False,
            user_agent=user_agent,
        )
        if b_resp["decompression_error"]:
            decompression_errors.append(
                f"bypass_route({b_route}): {b_resp['decompression_error']}"
            )
        b_cc = b_resp["headers"].get("cache-control", "")
        b_directives = parse_cache_control(b_cc)
        b_cache_headers = extract_cache_status_headers(b_resp["headers"])
        b_errors: List[str] = []
        if b_resp["decompression_error"]:
            b_errors.append(b_resp["decompression_error"])
        if "no-store" not in b_directives:
            b_errors.append(
                f"Cache-Control must include no-store (got {b_cc!r})"
            )
        s_max = parse_nonneg_int(b_directives.get("s-maxage"))
        if s_max is not None and s_max > 0:
            b_errors.append(f"disallowed positive s-maxage={s_max} on bypass route")
        max_a = parse_nonneg_int(b_directives.get("max-age"))
        if "public" in b_directives and max_a is not None and max_a > 0:
            b_errors.append(f"disallowed public max-age={max_a} on bypass route")
        for hdr_name, hdr_val in b_cache_headers.items():
            if cache_status_is_hit_or_stale(hdr_val):
                b_errors.append(f"edge cache header {hdr_name}={hdr_val!r} indicates HIT/STALE")

        checks.append(
            {
                "id": f"bypass_route_{idx}",
                "passed": len(b_errors) == 0,
                "detail": (
                    f"Bypass route {b_route} enforces no-store and non-cached edge status "
                    f"(HTTP {b_resp['status']}, Cache-Control={b_cc!r})"
                    if not b_errors
                    else f"Bypass route {b_route} failed: " + "; ".join(b_errors)
                ),
                "route": b_route,
                "status": b_resp["status"],
                "cacheControl": b_cc,
                "cacheStatusHeaders": b_cache_headers,
            }
        )

    # Accept: text/markdown negotiation check (comment-stripped HTML check + Vary: Accept).
    if check_markdown:
        md_resp = fetch_http(
            detail_url,
            method="GET",
            headers={"Accept": "text/markdown"},
            timeout=timeout,
            max_bytes=max_bytes,
            follow_redirects=True,
            user_agent=user_agent,
        )
        timings["markdown_ttfb_ms"] = md_resp["ttfb_ms"]
        timings["markdown_total_ms"] = md_resp["total_ms"]
        if md_resp["decompression_error"]:
            decompression_errors.append(f"markdown: {md_resp['decompression_error']}")
        md_ct = md_resp["headers"].get("content-type", "")
        md_media = md_ct.split(";", 1)[0].strip().lower()
        md_body = md_resp["body"]
        md_stripped = md_body.strip()
        md_uncommented = strip_leading_html_comments(md_stripped)
        looks_html = bool(HTML_DOC_PREFIX_RE.match(md_uncommented))
        md_vary = md_resp["headers"].get("vary", "")
        vary_ok = has_vary_accept(md_vary)
        missing_md_texts = [
            needle
            for needle in (expect_texts or [])
            if normalize_whitespace(needle) not in normalize_whitespace(md_body)
        ]
        md_errors: List[str] = []
        if md_resp["decompression_error"]:
            md_errors.append(md_resp["decompression_error"])
        if md_resp["status"] != 200:
            md_errors.append(f"HTTP {md_resp['status']} (expected 200)")
        if not allow_cross_origin_redirect and md_resp["cross_origin_redirect"]:
            md_errors.append(f"cross-origin redirect to {md_resp['final_url']}")
        if md_media != "text/markdown":
            md_errors.append(f"Content-Type {md_ct!r} (expected text/markdown)")
        if not md_stripped:
            md_errors.append("empty Markdown body")
        if looks_html:
            md_errors.append("body begins with HTML markup (after stripping leading comments)")
        if not vary_ok:
            md_errors.append(f"Vary header missing Accept (got {md_vary!r})")
        if missing_md_texts:
            md_errors.append(f"missing expected text(s): {missing_md_texts}")

        checks.append(
            {
                "id": "markdown_negotiation",
                "passed": len(md_errors) == 0,
                "detail": (
                    f"Valid text/markdown response ({len(md_stripped)} chars, Vary={md_vary})"
                    if not md_errors
                    else "Markdown negotiation failed: " + "; ".join(md_errors)
                ),
                "status": md_resp["status"],
                "contentType": md_ct,
                "vary": md_vary,
            }
        )

    # Unauthenticated POST revalidate fail-closed check (401/403 pass; 503 requires opt-in flag).
    if revalidate_path is not None:
        reval_url = build_target_url(origin, revalidate_path)
        reval_resp = fetch_http(
            reval_url,
            method="POST",
            headers={"Content-Type": "application/json"},
            data=b"{}",
            timeout=timeout,
            max_bytes=min(max_bytes, 65536),
            follow_redirects=False,
            user_agent=user_agent,
        )
        timings["revalidate_ttfb_ms"] = reval_resp["ttfb_ms"]
        timings["revalidate_total_ms"] = reval_resp["total_ms"]
        r_status = reval_resp["status"]
        if r_status in (401, 403):
            reval_ok = True
            reval_detail = (
                f"Unauthenticated POST {revalidate_path} rejected with HTTP {r_status} "
                "(fail-closed auth active; still run an authenticated HIT->POST 200->MISS->HIT "
                "loop in preview/staging before production cutover)"
            )
        elif r_status == 503 and allow_unconfigured_revalidate:
            reval_ok = True
            reval_detail = (
                f"Unauthenticated POST {revalidate_path} failed closed with HTTP 503 "
                "(unconfigured secret allowed via --allow-unconfigured-revalidate; "
                "configure secret and verify authenticated purge before production cutover)"
            )
        elif r_status == 503:
            reval_ok = False
            reval_detail = (
                f"POST {revalidate_path} returned HTTP 503 (secret unconfigured): fail-closed, "
                "but live revalidation is NOT operational for production cutover "
                "(pass --allow-unconfigured-revalidate only for early pre-secret preview)"
            )
        else:
            reval_ok = False
            reval_detail = (
                f"Unauthenticated POST {revalidate_path} returned HTTP {r_status} "
                "(expected 401 or 403)"
            )

        checks.append(
            {
                "id": "revalidate_fail_closed",
                "passed": reval_ok,
                "detail": reval_detail,
                "status": r_status,
                "configured": r_status in (401, 403),
            }
        )

    # Same-origin build assets check: real bounded GET, MIME + non-HTML sniff, long TTL, hash heuristic.
    assets_discovered_total = 0
    assets_examined = 0
    if check_assets:
        assets, assets_discovered_total = discover_same_origin_assets(
            detail_html.asset_urls,
            detail_resp["final_url"],
            detail_html.base_href,
            max_assets,
        )
        assets_examined = len(assets)
        asset_failures: List[str] = []
        asset_results: List[Dict[str, Any]] = []
        if not assets:
            asset_failures.append(
                "No same-origin .js/.mjs/.css build assets discovered in detail HTML"
            )
        for asset_url in assets:
            a_resp = fetch_http(
                asset_url,
                method="GET",
                timeout=timeout,
                max_bytes=ASSET_GET_MAX_BYTES,
                follow_redirects=True,
                user_agent=user_agent,
            )
            a_path = urllib.parse.urlsplit(asset_url).path
            a_kind = expected_asset_kind(asset_url)
            a_ct = a_resp["headers"].get("content-type", "")
            a_cc = a_resp["headers"].get("cache-control", "")
            a_cc_ok, a_cc_detail = evaluate_asset_cacheable(a_cc)
            a_mime_ok = asset_content_type_matches(a_kind, a_ct)
            a_html_spoof = bool(ASSET_HTML_SNIFF_RE.match(a_resp["body"]))
            a_hashed = has_content_hash(a_path)

            item_errors: List[str] = []
            if a_resp["decompression_error"]:
                item_errors.append(a_resp["decompression_error"])
            if a_resp["status"] != 200:
                item_errors.append(f"GET HTTP {a_resp['status']} (expected 200)")
            if not allow_cross_origin_redirect and a_resp["cross_origin_redirect"]:
                item_errors.append(f"cross-origin redirect to {a_resp['final_url']}")
            if not a_mime_ok:
                item_errors.append(
                    f"invalid Content-Type {a_ct!r} for {a_kind} asset"
                )
            if a_html_spoof:
                item_errors.append("body begins with HTML markup (SPA fallback masquerading as asset)")
            if not a_cc_ok:
                item_errors.append(a_cc_detail)
            if not a_hashed:
                item_errors.append(
                    "filename lacks content-hash fingerprint heuristic (unhashed path must not rely on long immutable caching)"
                )

            ok_item = len(item_errors) == 0
            asset_results.append(
                {
                    "url": asset_url,
                    "kind": a_kind,
                    "status": a_resp["status"],
                    "contentType": a_ct,
                    "cacheControl": a_cc,
                    "hashedHeuristic": a_hashed,
                    "passed": ok_item,
                    "errors": item_errors,
                }
            )
            if not ok_item:
                asset_failures.append(f"{a_path}: {'; '.join(item_errors)}")

        sampled_note = (
            f"sampled {assets_examined}/{assets_discovered_total}"
            if assets_discovered_total > assets_examined
            else f"{assets_examined}/{assets_discovered_total}"
        )
        checks.append(
            {
                "id": "hashed_assets_cacheable",
                "passed": len(asset_failures) == 0,
                "detail": (
                    f"All {sampled_note} discovered same-origin build asset(s) passed GET 200, "
                    "MIME/non-HTML, long-TTL Cache-Control, and content-hash heuristic checks"
                    if not asset_failures
                    else f"Asset check failed ({sampled_note} inspected): " + "; ".join(asset_failures)
                ),
                "assetsDiscoveredTotal": assets_discovered_total,
                "assetsExamined": assets_examined,
                "samplingCapped": assets_discovered_total > assets_examined,
                "assets": asset_results,
            }
        )

    # Honest HTTP-layer diagnostic signals (never claims browser waterfall causality alone).
    check_map = {c["id"]: c["passed"] for c in checks}
    empty_shell_detected = not check_map.get("root_non_empty", True)
    html_uncached_detected = not check_map.get("html_cacheable", True)
    http_shell_signals: List[str] = []
    if empty_shell_detected:
        http_shell_signals.append("empty_or_spinner_only_root_shell")
    if html_uncached_detected:
        http_shell_signals.append("uncacheable_public_html")
    if not check_map.get("distinct_title", True):
        http_shell_signals.append("generic_or_unverified_title_on_detail_route")
    if not check_map.get("canonical_single_valid", True):
        http_shell_signals.append("missing_duplicate_or_invalid_canonical")
    if "missing_route_404" in check_map and not check_map["missing_route_404"]:
        http_shell_signals.append("missing_route_not_direct_404_noindex")
    any_expect_text_failed = any(
        c["id"].startswith("expect_text_") and not c["passed"] for c in checks
    )
    if any_expect_text_failed:
        http_shell_signals.append("missing_expected_text_in_raw_html")

    requires_browser_confirmation = empty_shell_detected or (
        html_uncached_detected and bool(http_shell_signals)
    )

    passed_count = sum(1 for c in checks if c["passed"])
    failed_count = len(checks) - passed_count

    if decompression_errors:
        recommendation = (
            "Response decompression failed; inspect origin Content-Encoding before trusting HTML or cache checks."
        )
    elif empty_shell_detected and html_uncached_detected:
        recommendation = (
            "HTTP probe found both an empty/spinner shell and uncached public HTML. "
            "Confirm in a real browser Network waterfall (JS chunks + cross-origin API fetches) "
            "that this shell waterfall dominates cold latency before migrating to Edge SSR."
        )
    elif empty_shell_detected:
        recommendation = (
            "HTTP probe found an empty/spinner mount shell (though HTML carried cache headers). "
            "Confirm in a real browser Network waterfall whether client JS/API fetches dominate "
            "cold opens before choosing Edge SSR vs client hydration fixes."
        )
    elif failed_count > 0:
        recommendation = (
            "SSR HTML is present, but one or more edge delivery invariants failed; "
            "fix the failed check(s) before cutover."
        )
    else:
        recommendation = (
            "All checked HTTP/HTML edge delivery invariants passed. Complete Gate B "
            "(real browser no-app-bundle interactive CTA test + live authenticated revalidation loop) "
            "before production cutover."
        )

    return {
        "url": origin,
        "route": route,
        "finalUrl": detail_resp["final_url"],
        "redirectChain": detail_resp["redirect_chain"],
        "truncated": detail_resp["truncated"],
        "decompressionErrors": decompression_errors,
        "examinedCount": len(checks),
        "passedCount": passed_count,
        "failedCount": failed_count,
        "assetsDiscoveredTotal": assets_discovered_total,
        "assetsExaminedCount": assets_examined,
        "ceilingVerdict": {
            "empty_shell_detected": empty_shell_detected,
            "html_uncached_detected": html_uncached_detected,
            "http_shell_signals": http_shell_signals,
            "requires_browser_waterfall_confirmation": requires_browser_confirmation,
            "recommendation": recommendation,
        },
        "timings": timings,
        "checks": checks,
    }


def format_human_report(report: Dict[str, Any]) -> str:
    lines: List[str] = []
    lines.append(
        f"Edge Delivery Check [{report['mode']}] — {report['url']}{report['route']}"
    )
    if report.get("finalUrl") and report["finalUrl"] != build_target_url(report["url"], report["route"]):
        lines.append(f"Final URL: {report['finalUrl']} ({len(report.get('redirectChain', []))} redirect(s))")
    lines.append(
        f"Summary: {report['passedCount']}/{report['examinedCount']} passed "
        f"({report['failedCount']} failed)"
    )
    cv = report["ceilingVerdict"]
    lines.append(
        f"HTTP shell clues: empty_shell={cv['empty_shell_detected']}, "
        f"html_uncached={cv['html_uncached_detected']}, "
        f"browser_waterfall_confirmation_required={cv['requires_browser_waterfall_confirmation']} "
        f"({', '.join(cv['http_shell_signals']) if cv['http_shell_signals'] else 'none'})"
    )
    lines.append(f"Recommendation: {cv['recommendation']}")
    timings = report.get("timings", {})
    if timings:
        timing_parts = [
            f"first_ttfb={timings.get('detail_first_ttfb_ms')}ms",
            f"first_total={timings.get('detail_first_total_ms')}ms",
        ]
        if timings.get("detail_first_cache_status"):
            timing_parts.append(f"cache={timings['detail_first_cache_status']}")
        if timings.get("detail_first_server_timing"):
            timing_parts.append(f"server-timing={timings['detail_first_server_timing']}")
        if "detail_repeat_total_ms" in timings:
            timing_parts.append(f"repeat_ttfb={timings.get('detail_repeat_ttfb_ms')}ms")
            timing_parts.append(f"repeat_total={timings.get('detail_repeat_total_ms')}ms")
            timing_parts.append(
                f"observed_cold_to_warm={timings.get('observed_cold_to_warm')}"
            )
        lines.append("Timings: " + ", ".join(timing_parts))

    lines.append("")
    for chk in report["checks"]:
        marker = "PASS" if chk["passed"] else "FAIL"
        lines.append(f"  [{marker}] {chk['id']}: {chk['detail']}")

    baseline = report.get("baselineComparison")
    if baseline:
        lines.append("")
        lines.append(f"Baseline comparison ({baseline['url']}{baseline['route']}):")
        lines.append(
            f"  Baseline: {baseline['passedCount']}/{baseline['examinedCount']} passed, "
            f"empty_shell={baseline['ceilingVerdict']['empty_shell_detected']}, "
            f"html_uncached={baseline['ceilingVerdict']['html_uncached_detected']}, "
            f"first_ttfb={baseline['timings'].get('detail_first_ttfb_ms')}ms, "
            f"first_total={baseline['timings'].get('detail_first_total_ms')}ms"
        )
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Inspect public SPA HTTP shell clues and gate Edge SSR HTTP/HTML "
            "delivery invariants using Python 3.9+ stdlib only."
        )
    )
    parser.add_argument(
        "--url",
        required=True,
        help="Target origin URL (http or https, e.g. https://example.com)",
    )
    parser.add_argument(
        "--route",
        required=True,
        help="Public detail route path to inspect (e.g. /packages/sample-widget)",
    )
    parser.add_argument(
        "--home-route",
        default="/",
        help="Homepage route for distinct-title comparison (default: /)",
    )
    parser.add_argument(
        "--mount-id",
        action="append",
        default=None,
        help="Custom mount element ID(s) to inspect instead of default root/app (repeatable)",
    )
    parser.add_argument(
        "--missing-route",
        default=None,
        help="Nonexistent route path verified for direct HTTP 404 + noindex (no redirects/soft-404)",
    )
    parser.add_argument(
        "--bypass-route",
        action="append",
        default=[],
        help="Private/auth bypass route (e.g. /auth) verified for Cache-Control: no-store and non-HIT/STALE edge status (repeatable)",
    )
    parser.add_argument(
        "--expect-text",
        action="append",
        default=[],
        help="Repeatable visible text string required in raw no-JS HTML (and Markdown when checked)",
    )
    parser.add_argument(
        "--expect-canonical",
        default=None,
        help="Exact canonical URL expected in the single <link rel=canonical> tag",
    )
    parser.add_argument(
        "--check-markdown",
        action="store_true",
        help="Verify Accept: text/markdown returns text/markdown non-HTML content with Vary: Accept and expected text",
    )
    parser.add_argument(
        "--revalidate-path",
        default=None,
        help="On-demand revalidate path (e.g. /_edge/revalidate) verified to reject unauthenticated POST (401/403)",
    )
    parser.add_argument(
        "--allow-unconfigured-revalidate",
        action="store_true",
        help="Allow HTTP 503 (unconfigured secret) on --revalidate-path during early pre-secret preview only",
    )
    parser.add_argument(
        "--allow-cross-origin-redirect",
        action="store_true",
        help="Permit detail/asset redirects to a different origin (disallowed by default)",
    )
    parser.add_argument(
        "--check-assets",
        action="store_true",
        help="Discover same-origin JS/CSS build assets and verify GET 200, MIME/non-HTML, long-TTL Cache-Control, and hash heuristic",
    )
    parser.add_argument(
        "--max-assets",
        type=int,
        default=12,
        help="Maximum number of discovered build assets to fetch and verify (default: 12)",
    )
    parser.add_argument(
        "--baseline",
        default=None,
        help="Optional live baseline origin URL for side-by-side comparison",
    )
    parser.add_argument(
        "--warm-probe",
        action="store_true",
        help="Send a repeat GET to the detail route, verify HTTP 200, and report first/repeat TTFB, total ms, and observed_cold_to_warm",
    )
    parser.add_argument(
        "--mode",
        choices=("diagnose", "gate"),
        default="diagnose",
        help="Execution mode: diagnose (exit 0 on completed audit) or gate (exit 1 on any violation)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=15.0,
        help="Per-request network timeout in seconds (default: 15.0)",
    )
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=2 * 1024 * 1024,
        help="Maximum response body bytes to read per HTML/Markdown request (default: 2097152)",
    )
    parser.add_argument(
        "--user-agent",
        default=DEFAULT_USER_AGENT,
        help="Custom User-Agent header for HTTP probes",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output machine-readable JSON",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    try:
        origin = validate_origin_url(args.url, "--url")
        route = normalize_route(args.route, "--route")
        home_route = normalize_route(args.home_route, "--home-route")
        missing_route = (
            normalize_route(args.missing_route, "--missing-route")
            if args.missing_route is not None
            else None
        )
        bypass_routes = [
            normalize_route(r, "--bypass-route") for r in (args.bypass_route or [])
        ]
        revalidate_path = (
            normalize_route(args.revalidate_path, "--revalidate-path")
            if args.revalidate_path is not None
            else None
        )
        baseline_origin = (
            validate_origin_url(args.baseline, "--baseline")
            if args.baseline is not None
            else None
        )
        if args.timeout <= 0:
            raise ValidationError("--timeout must be > 0")
        if args.max_bytes <= 0:
            raise ValidationError("--max-bytes must be > 0")
        if args.max_assets <= 0:
            raise ValidationError("--max-assets must be > 0")
    except ValidationError as exc:
        if args.json:
            print(json.dumps({"error": str(exc), "exitCode": 2}, ensure_ascii=False))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    try:
        result = inspect_origin(
            origin,
            route,
            home_route=home_route,
            mount_ids=args.mount_id or (),
            missing_route=missing_route,
            bypass_routes=bypass_routes,
            expect_texts=args.expect_text,
            expect_canonical=args.expect_canonical,
            check_markdown=args.check_markdown,
            revalidate_path=revalidate_path,
            allow_unconfigured_revalidate=args.allow_unconfigured_revalidate,
            allow_cross_origin_redirect=args.allow_cross_origin_redirect,
            check_assets=args.check_assets,
            max_assets=args.max_assets,
            warm_probe=args.warm_probe,
            timeout=args.timeout,
            max_bytes=args.max_bytes,
            user_agent=args.user_agent,
        )
        baseline_result = None
        if baseline_origin is not None:
            baseline_result = inspect_origin(
                baseline_origin,
                route,
                home_route=home_route,
                mount_ids=args.mount_id or (),
                missing_route=missing_route,
                bypass_routes=bypass_routes,
                expect_texts=args.expect_text,
                expect_canonical=None,
                check_markdown=args.check_markdown,
                revalidate_path=None,
                allow_cross_origin_redirect=args.allow_cross_origin_redirect,
                check_assets=args.check_assets,
                max_assets=args.max_assets,
                warm_probe=args.warm_probe,
                timeout=args.timeout,
                max_bytes=args.max_bytes,
                user_agent=args.user_agent,
            )
    except (FetchError, ValidationError) as exc:
        if args.json:
            print(json.dumps({"error": str(exc), "exitCode": 2}, ensure_ascii=False))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    report: Dict[str, Any] = {
        "schemaVersion": SCHEMA_VERSION,
        "mode": args.mode,
        **result,
    }
    if baseline_result is not None:
        report["baselineComparison"] = baseline_result

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_human_report(report))

    if report["decompressionErrors"]:
        return 1 if args.mode == "gate" else 2
    if args.mode == "gate" and report["failedCount"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
