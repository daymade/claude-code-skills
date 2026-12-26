#!/usr/bin/env python3
"""Deterministic Edge SSR delivery diagnostic and fail-closed verification gate.

Pure Python 3.9+ standard library tool (zero third-party dependencies) that
inspects any public web origin for Edge SSR invariants:
  - Non-empty rendered HTML inside #root/#app (no blank/comment/spinner shells)
  - Expected visible text present in raw no-JS HTML (scripts/styles stripped)
  - Single exact <link rel="canonical"> (rejects missing or duplicate tags)
  - Distinct per-route <title> compared to homepage /
  - Cacheable public HTML Cache-Control (rejects no-cache/no-store/private/0)
  - Real HTTP 404 on missing routes (rejects HTTP 200 soft-404s)
  - Optional Accept: text/markdown negotiation parity
  - Optional fail-closed POST revalidate check (requires 401 or 503)
  - Optional hashed /assets/* immutable or long max-age cache verification
  - Optional side-by-side comparison against a baseline origin

Modes:
  diagnose  Emit findings and structural-ceiling verdict; exit 0 unless bad
            arguments or target transport failure (exit 2).
  gate      Fail closed: exit 0 only if every check passes, 1 on any invariant
            failure, 2 on bad arguments or transport failure.
"""

from __future__ import annotations

import argparse
import gzip
from html.parser import HTMLParser
import json
import re
import sys
import time
from typing import Any, Dict, List, Optional, Set, Tuple
import urllib.error
import urllib.parse
import urllib.request
import zlib


SCHEMA_VERSION = "1.0.0"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 EdgeDeliveryGate/1.0"
)
MAX_REDIRECTS = 5
LOADING_ONLY_RE = re.compile(
    r"^(?:loading(?:\.\.\.|…)?|please wait(?:\.\.\.|…)?|initializing(?:\.\.\.|…)?)$",
    re.IGNORECASE,
)
HTML_DOC_PREFIX_RE = re.compile(
    r"^\s*(?:<!doctype\s+html\b|<html\b|<head\b|<body\b)",
    re.IGNORECASE,
)
WHITESPACE_RE = re.compile(r"\s+")
SKIP_TEXT_TAGS = frozenset({"script", "style", "template"})
MOUNT_IDS = frozenset({"root", "app"})
ASSET_EXTENSIONS = (".js", ".mjs", ".css")


class FetchError(RuntimeError):
    """Raised when an HTTP request fails at the network/transport/validation layer."""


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


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follow bounded HTTP/HTTPS-only redirects while recording redirect count."""

    def __init__(self, max_redirects: int = MAX_REDIRECTS) -> None:
        super().__init__()
        self.max_redirects = max_redirects
        self.redirect_count = 0

    def http_error_302(self, req, fp, code, msg, headers):
        location = headers.get("location") or headers.get("uri")
        if location:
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
        return super().http_error_302(req, fp, code, msg, headers)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Do not follow redirects (used for POST fail-closed checks)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def decode_body_bytes(raw_bytes: bytes, content_encoding: str, max_bytes: int) -> bytes:
    enc = content_encoding.strip().lower()
    if not enc or enc == "identity":
        return raw_bytes
    max_decompressed = max_bytes * 4
    if "gzip" in enc:
        decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
    elif "deflate" in enc:
        decompressor = zlib.decompressobj(zlib.MAX_WBITS)
    else:
        return raw_bytes
    try:
        out = decompressor.decompress(raw_bytes, max_decompressed + 1)
        if len(out) > max_decompressed:
            out = out[:max_decompressed]
        return out
    except zlib.error:
        if "deflate" in enc:
            try:
                raw_decomp = zlib.decompressobj(-zlib.MAX_WBITS)
                out = raw_decomp.decompress(raw_bytes, max_decompressed + 1)
                return out[:max_decompressed]
            except zlib.error:
                return raw_bytes
        if "gzip" in enc:
            try:
                return gzip.decompress(raw_bytes)[:max_decompressed]
            except OSError:
                return raw_bytes
        return raw_bytes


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
        handler = SafeRedirectHandler(MAX_REDIRECTS)
        opener = urllib.request.build_opener(handler)
    else:
        handler = None
        opener = urllib.request.build_opener(NoRedirectHandler())

    started = time.perf_counter()
    status = 0
    resp_headers: Dict[str, str] = {}
    final_url = url
    raw_bytes = b""

    try:
        with opener.open(req, timeout=timeout) as resp:
            status = int(resp.getcode())
            final_url = resp.geturl()
            resp_headers = aggregate_headers(resp.headers)
            if method != "HEAD":
                raw_bytes = resp.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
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

    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 1)
    truncated = len(raw_bytes) > max_bytes
    if truncated:
        raw_bytes = raw_bytes[:max_bytes]

    decoded_bytes = decode_body_bytes(
        raw_bytes, resp_headers.get("content-encoding", ""), max_bytes
    )
    charset = extract_charset(resp_headers.get("content-type", ""))
    try:
        text = decoded_bytes.decode(charset, errors="replace")
    except LookupError:
        text = decoded_bytes.decode("utf-8", errors="replace")

    return {
        "url": url,
        "final_url": final_url,
        "method": method,
        "status": status,
        "headers": resp_headers,
        "body": text,
        "bytes": len(decoded_bytes),
        "truncated": truncated,
        "elapsed_ms": elapsed_ms,
        "redirects": handler.redirect_count if handler is not None else 0,
    }


class EdgeHTMLInspector(HTMLParser):
    """Spec-tolerant stdlib HTML parser extracting SSR, SEO, and asset signals."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.titles: List[str] = []
        self._in_title = False
        self._current_title: List[str] = []

        self.canonicals: List[str] = []
        self.robots_contents: List[str] = []
        self.asset_urls: List[str] = []

        self._skip_depth = 0
        self._in_body = False
        self.body_text_parts: List[str] = []
        self.all_visible_text_parts: List[str] = []

        self.mount_found = False
        self.mount_id: Optional[str] = None
        self._mount_tag: Optional[str] = None
        self._mount_depth = 0
        self.mount_text_parts: List[str] = []
        self.mount_child_tags: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        tag_l = tag.lower()
        attr_map: Dict[str, str] = {}
        for k, v in attrs:
            if k is not None:
                attr_map[k.lower()] = "" if v is None else v

        if tag_l == "title":
            self._in_title = True
            self._current_title = []
        elif tag_l == "body":
            self._in_body = True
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

        if tag_l in SKIP_TEXT_TAGS:
            self._skip_depth += 1

        if self._mount_depth > 0:
            if tag_l == self._mount_tag:
                self._mount_depth += 1
            if tag_l not in SKIP_TEXT_TAGS:
                self.mount_child_tags.append(tag_l)
        elif not self.mount_found:
            el_id = attr_map.get("id", "").strip().lower()
            if el_id in MOUNT_IDS:
                self.mount_found = True
                self.mount_id = el_id
                self._mount_tag = tag_l
                self._mount_depth = 1

    def handle_startendtag(
        self, tag: str, attrs: List[Tuple[str, Optional[str]]]
    ) -> None:
        tag_l = tag.lower()
        attr_map: Dict[str, str] = {}
        for k, v in attrs:
            if k is not None:
                attr_map[k.lower()] = "" if v is None else v

        if tag_l == "link":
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
        elif not self.mount_found:
            el_id = attr_map.get("id", "").strip().lower()
            if el_id in MOUNT_IDS:
                self.mount_found = True
                self.mount_id = el_id
                self._mount_tag = None
                self._mount_depth = 0

        if self._mount_depth > 0 and tag_l not in SKIP_TEXT_TAGS:
            self.mount_child_tags.append(tag_l)

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l == "title" and self._in_title:
            self._in_title = False
            self.titles.append(normalize_whitespace("".join(self._current_title)))
        elif tag_l == "body":
            self._in_body = False

        if tag_l in SKIP_TEXT_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1

        if self._mount_depth > 0 and tag_l == self._mount_tag:
            self._mount_depth -= 1
            if self._mount_depth == 0:
                self._mount_tag = None

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._current_title.append(data)
            return
        if self._skip_depth > 0:
            return
        if self._mount_depth > 0:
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
        return normalize_whitespace(" ".join(self.mount_text_parts))

    @property
    def visible_body_text(self) -> str:
        if self.body_text_parts:
            return normalize_whitespace(" ".join(self.body_text_parts))
        return normalize_whitespace(" ".join(self.all_visible_text_parts))

    @property
    def has_noindex_meta(self) -> bool:
        for content in self.robots_contents:
            tokens = [t.strip().lower() for t in content.split(",")]
            if "noindex" in tokens:
                return True
        return False


def parse_html(html_text: str) -> EdgeHTMLInspector:
    parser = EdgeHTMLInspector()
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
    if not cache_control_header.strip():
        return False, "Missing Cache-Control header on public HTML"
    directives = parse_cache_control(cache_control_header)
    forbidden = [d for d in ("no-cache", "no-store", "private") if d in directives]
    if forbidden:
        return (
            False,
            f"Disallowed directive(s) {', '.join(forbidden)} in Cache-Control: {cache_control_header}",
        )
    s_maxage = parse_nonneg_int(directives.get("s-maxage"))
    max_age = parse_nonneg_int(directives.get("max-age"))
    if (s_maxage is not None and s_maxage > 0) or (max_age is not None and max_age > 0):
        return True, f"Cacheable public HTML ({cache_control_header})"
    return (
        False,
        f"No positive max-age or s-maxage in Cache-Control: {cache_control_header}",
    )


def evaluate_asset_cacheable(cache_control_header: str) -> Tuple[bool, str]:
    if not cache_control_header.strip():
        return False, "Missing Cache-Control header"
    directives = parse_cache_control(cache_control_header)
    forbidden = [d for d in ("no-cache", "no-store", "private") if d in directives]
    if forbidden:
        return (
            False,
            f"Disallowed directive(s) {', '.join(forbidden)} ({cache_control_header})",
        )
    max_age = parse_nonneg_int(directives.get("max-age"))
    s_maxage = parse_nonneg_int(directives.get("s-maxage"))
    is_immutable = "immutable" in directives
    if is_immutable and ((max_age is None or max_age > 0) or (s_maxage is not None and s_maxage > 0)):
        return True, cache_control_header
    if (max_age is not None and max_age >= 86400) or (
        s_maxage is not None and s_maxage >= 86400
    ):
        return True, cache_control_header
    return (
        False,
        f"Expected immutable or max-age>=86400, got: {cache_control_header}",
    )


def discover_hashed_assets(
    asset_urls: List[str], origin: str, max_assets: int
) -> List[str]:
    origin_parts = urllib.parse.urlsplit(origin)
    discovered: List[str] = []
    seen: Set[str] = set()

    for raw in asset_urls:
        resolved = urllib.parse.urljoin(origin + "/", raw)
        parts = urllib.parse.urlsplit(resolved)
        if parts.scheme.lower() not in ("http", "https"):
            continue
        if parts.netloc.lower() != origin_parts.netloc.lower():
            continue
        path_lower = parts.path.lower()
        if "/assets/" not in path_lower:
            continue
        if not path_lower.endswith(ASSET_EXTENSIONS):
            continue
        canonical_asset = f"{parts.scheme.lower()}://{parts.netloc}{parts.path}"
        if parts.query:
            canonical_asset += "?" + parts.query
        if canonical_asset not in seen:
            seen.add(canonical_asset)
            discovered.append(canonical_asset)
            if len(discovered) >= max_assets:
                break
    return discovered


def check_root_content(parsed_html: EdgeHTMLInspector) -> Tuple[bool, str]:
    if parsed_html.mount_found:
        mount_text = parsed_html.mount_visible_text
        if not mount_text:
            return (
                False,
                f"Mount container #{parsed_html.mount_id} has no visible rendered content (empty/comment/script-only shell)",
            )
        if LOADING_ONLY_RE.match(mount_text):
            return (
                False,
                f"Mount container #{parsed_html.mount_id} renders only a loading placeholder ({mount_text!r})",
            )
        return (
            True,
            f"Mount container #{parsed_html.mount_id} contains rendered text ({len(mount_text)} chars)",
        )
    body_text = parsed_html.visible_body_text
    if not body_text:
        return False, "HTML body has no visible rendered text"
    if LOADING_ONLY_RE.match(body_text):
        return False, f"HTML body renders only a loading placeholder ({body_text!r})"
    return True, f"HTML body contains rendered text ({len(body_text)} chars)"


def inspect_origin(
    origin: str,
    route: str,
    *,
    home_route: str = "/",
    missing_route: Optional[str] = None,
    expect_texts: Optional[List[str]] = None,
    expect_canonical: Optional[str] = None,
    check_markdown: bool = False,
    revalidate_path: Optional[str] = None,
    check_assets: bool = False,
    max_assets: int = 12,
    warm_probe: bool = False,
    timeout: float = 15.0,
    max_bytes: int = 2 * 1024 * 1024,
    user_agent: str = DEFAULT_USER_AGENT,
) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []
    timings: Dict[str, Any] = {}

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
    timings["detail_first_ms"] = detail_resp["elapsed_ms"]
    timings["detail_first_server_timing"] = detail_resp["headers"].get("server-timing")
    timings["detail_first_cache_status"] = (
        detail_resp["headers"].get("x-edge-cache")
        or detail_resp["headers"].get("cf-cache-status")
    )

    if warm_probe:
        warm_resp = fetch_http(
            detail_url,
            method="GET",
            headers={"Accept": "text/html,application/xhtml+xml"},
            timeout=timeout,
            max_bytes=max_bytes,
            follow_redirects=True,
            user_agent=user_agent,
        )
        timings["detail_warm_ms"] = warm_resp["elapsed_ms"]
        timings["detail_warm_server_timing"] = warm_resp["headers"].get("server-timing")
        timings["detail_warm_cache_status"] = (
            warm_resp["headers"].get("x-edge-cache")
            or warm_resp["headers"].get("cf-cache-status")
        )

    detail_ct = detail_resp["headers"].get("content-type", "")
    detail_is_html = "text/html" in detail_ct.lower() or "application/xhtml+xml" in detail_ct.lower()
    checks.append(
        {
            "id": "detail_http_200",
            "passed": detail_resp["status"] == 200 and detail_is_html,
            "detail": (
                f"HTTP {detail_resp['status']} ({detail_ct or 'missing Content-Type'})"
            ),
            "status": detail_resp["status"],
            "contentType": detail_ct,
        }
    )

    detail_html = parse_html(detail_resp["body"])

    root_ok, root_detail = check_root_content(detail_html)
    checks.append(
        {
            "id": "root_non_empty",
            "passed": root_ok,
            "detail": root_detail,
            "mountFound": detail_html.mount_found,
            "mountId": detail_html.mount_id,
        }
    )

    # Canonical check: exactly one non-empty canonical, matching expected if provided.
    canonicals = detail_html.canonicals
    if len(canonicals) == 0:
        canon_ok = False
        canon_detail = "Missing <link rel=\"canonical\"> tag"
    elif len(canonicals) > 1:
        canon_ok = False
        canon_detail = f"Duplicate <link rel=\"canonical\"> tags found ({len(canonicals)}): {canonicals}"
    elif not canonicals[0].strip():
        canon_ok = False
        canon_detail = "Single <link rel=\"canonical\"> has empty href"
    elif expect_canonical is not None and canonicals[0].strip() != expect_canonical.strip():
        canon_ok = False
        canon_detail = (
            f"Canonical mismatch: expected {expect_canonical.strip()!r}, got {canonicals[0].strip()!r}"
        )
    else:
        canon_ok = True
        canon_detail = f"Single exact canonical: {canonicals[0].strip()}"
    checks.append(
        {
            "id": "canonical_single_valid",
            "passed": canon_ok,
            "detail": canon_detail,
            "canonicals": canonicals,
        }
    )

    # Distinct title check against homepage when route != home_route.
    detail_title = detail_html.primary_title
    home_title: Optional[str] = None
    norm_route = route.rstrip("/") or "/"
    norm_home = home_route.rstrip("/") or "/"
    if not detail_title:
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
        timings["home_ms"] = home_resp["elapsed_ms"]
        home_html = parse_html(home_resp["body"])
        home_title = home_html.primary_title
        if home_title and detail_title == home_title:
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
        }
    )

    # Cache-Control check on public detail HTML.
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

    # Expected visible text checks (scripts/styles stripped).
    visible_body = detail_html.visible_body_text
    for idx, needle in enumerate(expect_texts or [], start=1):
        norm_needle = normalize_whitespace(needle)
        found = bool(norm_needle) and (norm_needle in visible_body)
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

    # Missing route real HTTP 404 check.
    if missing_route is not None:
        missing_url = build_target_url(origin, missing_route)
        missing_resp = fetch_http(
            missing_url,
            method="GET",
            headers={"Accept": "text/html,application/xhtml+xml"},
            timeout=timeout,
            max_bytes=max_bytes,
            follow_redirects=True,
            user_agent=user_agent,
        )
        timings["missing_route_ms"] = missing_resp["elapsed_ms"]
        missing_html = parse_html(missing_resp["body"])
        x_robots = missing_resp["headers"].get("x-robots-tag", "")
        noindex_present = missing_html.has_noindex_meta or ("noindex" in x_robots.lower())
        is_404 = missing_resp["status"] == 404
        checks.append(
            {
                "id": "missing_route_404",
                "passed": is_404,
                "detail": (
                    f"Real HTTP 404 on {missing_route} (noindex={noindex_present})"
                    if is_404
                    else f"Expected HTTP 404 on {missing_route}, got HTTP {missing_resp['status']} (soft-404 or redirect)"
                ),
                "status": missing_resp["status"],
                "noindexPresent": noindex_present,
            }
        )

    # Accept: text/markdown negotiation check.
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
        timings["markdown_ms"] = md_resp["elapsed_ms"]
        md_ct = md_resp["headers"].get("content-type", "")
        md_media = md_ct.split(";", 1)[0].strip().lower()
        md_body = md_resp["body"]
        md_stripped = md_body.strip()
        looks_html = bool(HTML_DOC_PREFIX_RE.match(md_stripped))
        missing_md_texts = [
            needle
            for needle in (expect_texts or [])
            if normalize_whitespace(needle) not in normalize_whitespace(md_body)
        ]
        md_errors: List[str] = []
        if md_resp["status"] != 200:
            md_errors.append(f"HTTP {md_resp['status']} (expected 200)")
        if md_media != "text/markdown":
            md_errors.append(f"Content-Type {md_ct!r} (expected text/markdown)")
        if not md_stripped:
            md_errors.append("empty Markdown body")
        if looks_html:
            md_errors.append("body begins with HTML document markup")
        if missing_md_texts:
            md_errors.append(f"missing expected text(s): {missing_md_texts}")

        md_vary = md_resp["headers"].get("vary", "")
        vary_note = f", Vary={md_vary}" if md_vary else ""
        checks.append(
            {
                "id": "markdown_negotiation",
                "passed": len(md_errors) == 0,
                "detail": (
                    f"Valid text/markdown response ({len(md_stripped)} chars{vary_note})"
                    if not md_errors
                    else "Markdown negotiation failed: " + "; ".join(md_errors)
                ),
                "status": md_resp["status"],
                "contentType": md_ct,
                "vary": md_vary,
            }
        )

    # Unauthenticated POST revalidate fail-closed check.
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
        timings["revalidate_ms"] = reval_resp["elapsed_ms"]
        reval_ok = reval_resp["status"] in (401, 503)
        checks.append(
            {
                "id": "revalidate_fail_closed",
                "passed": reval_ok,
                "detail": (
                    f"Unauthenticated POST {revalidate_path} failed closed with HTTP {reval_resp['status']}"
                    if reval_ok
                    else f"Unauthenticated POST {revalidate_path} returned HTTP {reval_resp['status']} (expected 401 or 503)"
                ),
                "status": reval_resp["status"],
            }
        )

    # Hashed /assets/* cacheability check.
    assets_examined = 0
    if check_assets:
        assets = discover_hashed_assets(detail_html.asset_urls, origin, max_assets)
        assets_examined = len(assets)
        asset_failures: List[str] = []
        asset_results: List[Dict[str, Any]] = []
        if not assets:
            asset_failures.append(
                "No same-origin /assets/*.{js,mjs,css} links discovered in detail HTML"
            )
        for asset_url in assets:
            a_resp = fetch_http(
                asset_url,
                method="HEAD",
                timeout=timeout,
                max_bytes=4096,
                follow_redirects=True,
                user_agent=user_agent,
            )
            if a_resp["status"] in (405, 501):
                a_resp = fetch_http(
                    asset_url,
                    method="GET",
                    timeout=timeout,
                    max_bytes=4096,
                    follow_redirects=True,
                    user_agent=user_agent,
                )
            a_cc = a_resp["headers"].get("cache-control", "")
            a_cc_ok, a_cc_detail = evaluate_asset_cacheable(a_cc)
            ok_item = a_resp["status"] == 200 and a_cc_ok
            asset_results.append(
                {
                    "url": asset_url,
                    "status": a_resp["status"],
                    "cacheControl": a_cc,
                    "passed": ok_item,
                }
            )
            if not ok_item:
                asset_failures.append(
                    f"{urllib.parse.urlsplit(asset_url).path}: HTTP {a_resp['status']} ({a_cc_detail})"
                )

        checks.append(
            {
                "id": "hashed_assets_cacheable",
                "passed": len(asset_failures) == 0,
                "detail": (
                    f"All {assets_examined} discovered /assets/* file(s) return HTTP 200 with immutable/long-TTL caching"
                    if not asset_failures
                    else "Asset caching check failed: " + "; ".join(asset_failures)
                ),
                "assetsExamined": assets_examined,
                "assets": asset_results,
            }
        )

    # Structural-ceiling diagnosis.
    check_map = {c["id"]: c["passed"] for c in checks}
    ceiling_reasons: List[str] = []
    if not check_map.get("root_non_empty", True):
        ceiling_reasons.append("empty_or_spinner_only_root_shell")
    if not check_map.get("html_cacheable", True):
        ceiling_reasons.append("uncacheable_public_html")
    if not check_map.get("distinct_title", True):
        ceiling_reasons.append("generic_spa_title_on_detail_route")
    if not check_map.get("canonical_single_valid", True):
        ceiling_reasons.append("missing_or_duplicate_canonical")
    if "missing_route_404" in check_map and not check_map["missing_route_404"]:
        ceiling_reasons.append("soft_404_on_missing_route")
    any_expect_text_failed = any(
        c["id"].startswith("expect_text_") and not c["passed"] for c in checks
    )
    if any_expect_text_failed:
        ceiling_reasons.append("missing_expected_text_in_raw_html")

    structural_ceiling_hit = (not check_map.get("root_non_empty", True)) or (
        (not check_map.get("html_cacheable", True))
        and (
            any_expect_text_failed
            or (not check_map.get("distinct_title", True))
            or (
                "missing_route_404" in check_map
                and not check_map["missing_route_404"]
            )
        )
    )

    passed_count = sum(1 for c in checks if c["passed"])
    failed_count = len(checks) - passed_count

    if structural_ceiling_hit:
        recommendation = (
            "Structural SPA ceiling detected: stop micro-patching client JS or relying on "
            "synthetic loopback proxies, and migrate public read-heavy routes to Edge SSR HTML delivery."
        )
    elif failed_count > 0:
        recommendation = (
            "SSR HTML is present, but one or more edge delivery invariants failed; "
            "fix the failed check(s) before cutover."
        )
    else:
        recommendation = "All checked edge delivery invariants passed."

    return {
        "url": origin,
        "route": route,
        "examinedCount": len(checks),
        "passedCount": passed_count,
        "failedCount": failed_count,
        "assetsExaminedCount": assets_examined,
        "ceilingVerdict": {
            "structural_ceiling_hit": structural_ceiling_hit,
            "reasons": ceiling_reasons,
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
    lines.append(
        f"Summary: {report['passedCount']}/{report['examinedCount']} passed "
        f"({report['failedCount']} failed)"
    )
    cv = report["ceilingVerdict"]
    lines.append(
        f"Structural ceiling hit: {cv['structural_ceiling_hit']} "
        f"({', '.join(cv['reasons']) if cv['reasons'] else 'none'})"
    )
    lines.append(f"Recommendation: {cv['recommendation']}")
    timings = report.get("timings", {})
    if timings:
        timing_parts = [f"first={timings.get('detail_first_ms')}ms"]
        if timings.get("detail_first_cache_status"):
            timing_parts.append(f"cache={timings['detail_first_cache_status']}")
        if timings.get("detail_first_server_timing"):
            timing_parts.append(f"server-timing={timings['detail_first_server_timing']}")
        if "detail_warm_ms" in timings:
            timing_parts.append(f"warm={timings['detail_warm_ms']}ms")
            if timings.get("detail_warm_cache_status"):
                timing_parts.append(f"warm-cache={timings['detail_warm_cache_status']}")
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
            f"structural_ceiling_hit={baseline['ceilingVerdict']['structural_ceiling_hit']}, "
            f"first={baseline['timings'].get('detail_first_ms')}ms"
        )
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Diagnose public SPA structural ceilings and gate Cloudflare Workers "
            "Edge SSR delivery invariants using Python stdlib only."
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
        "--missing-route",
        default=None,
        help="Nonexistent route path to verify real HTTP 404 (rejects HTTP 200 soft-404)",
    )
    parser.add_argument(
        "--expect-text",
        action="append",
        default=[],
        help="Repeatable text string required in raw no-JS visible HTML (and Markdown when checked)",
    )
    parser.add_argument(
        "--expect-canonical",
        default=None,
        help="Exact canonical URL expected in the single <link rel=canonical> tag",
    )
    parser.add_argument(
        "--check-markdown",
        action="store_true",
        help="Verify Accept: text/markdown returns text/markdown non-HTML content with expected text",
    )
    parser.add_argument(
        "--revalidate-path",
        default=None,
        help="On-demand revalidate path (e.g. /_edge/revalidate) verified to fail closed with 401 or 503",
    )
    parser.add_argument(
        "--check-assets",
        action="store_true",
        help="Discover same-origin /assets/* JS/CSS links and verify immutable or long max-age caching",
    )
    parser.add_argument(
        "--max-assets",
        type=int,
        default=12,
        help="Maximum number of discovered /assets/* files to check (default: 12)",
    )
    parser.add_argument(
        "--baseline",
        default=None,
        help="Optional live baseline origin URL for side-by-side comparison",
    )
    parser.add_argument(
        "--warm-probe",
        action="store_true",
        help="Send a second GET to the detail route to record both first-request and warm timings",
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
        help="Maximum response body bytes to read per request (default: 2097152)",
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
            missing_route=missing_route,
            expect_texts=args.expect_text,
            expect_canonical=args.expect_canonical,
            check_markdown=args.check_markdown,
            revalidate_path=revalidate_path,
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
                missing_route=missing_route,
                expect_texts=args.expect_text,
                expect_canonical=None,
                check_markdown=args.check_markdown,
                revalidate_path=None,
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

    if args.mode == "gate" and report["failedCount"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
