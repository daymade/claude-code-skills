#!/usr/bin/env python3
"""Fetch public Antigravity reset discovery signals and verify first-party X posts.

Zero external dependencies (Python 3.9+ stdlib only).
Separates discovery indexes (resetnow.ai, antigravityreset.org) from verified
first-party full text (api.fxtwitter.com or authenticated twitter-cli).
Never hides source failures: failed legs report status='failed_unknown'.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import html
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BEIJING_TZ = timezone(timedelta(hours=8))
USER_AGENT = "Mozilla/5.0 (compatible; varun-reset-antigravity/1.0)"
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
RESETNOW_URL = "https://resetnow.ai/agent/index.json"
SECONDARY_HISTORY_URL = "https://antigravityreset.org/quota-reset-history"
FXTWITTER_BASE = "https://api.fxtwitter.com"

HANDLE_RE = re.compile(r"^[A-Za-z0-9_]{1,32}$")
STATUS_ID_RE = re.compile(r"^[0-9]{10,25}$")
X_STATUS_URL_RE = re.compile(
    r"https?://(?:x|twitter)\.com/([A-Za-z0-9_]{1,32})/status/([0-9]{10,25})(?=$|[/?#\s\"'<>])"
)

# First-party official handles tracked for Antigravity resets.
OFFICIAL_HANDLES = ("_mohansolo", "antigravity", "kevinhou22")


class SignalFetchError(RuntimeError):
    """Explicit fetch or validation error."""


def fmt_utc(dt_obj: datetime | None) -> str | None:
    if dt_obj is None:
        return None
    return dt_obj.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fmt_bj(dt_obj: datetime | None) -> str | None:
    if dt_obj is None:
        return None
    return dt_obj.astimezone(BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S CST")


def parse_x_created_at(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    try:
        dt_obj = parsedate_to_datetime(raw)
        if dt_obj.tzinfo is None:
            dt_obj = dt_obj.replace(tzinfo=timezone.utc)
        return dt_obj.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        pass
    try:
        iso_raw = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
        dt_obj = datetime.fromisoformat(iso_raw)
        if dt_obj.tzinfo is None:
            return None
        return dt_obj.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def http_get_text(url: str, timeout: float, retries: int) -> tuple[int, str]:
    if not url.startswith("https://"):
        raise SignalFetchError(f"Only HTTPS URLs are permitted: {url!r}")
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json,text/html,*/*"})
        try:
            with urlopen(req, timeout=timeout) as resp:
                code = int(getattr(resp, "status", 200))
                raw_bytes = resp.read(MAX_RESPONSE_BYTES + 1)
                if len(raw_bytes) > MAX_RESPONSE_BYTES:
                    raise SignalFetchError(f"Response from {url} exceeded {MAX_RESPONSE_BYTES} bytes")
                body = raw_bytes.decode("utf-8", errors="replace")
                if code == 200 and body.strip():
                    return code, body
                last_err = SignalFetchError(f"HTTP {code} or empty body from {url}")
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            last_err = exc
        if attempt < retries:
            time.sleep(min(2.0 * attempt, 4.0))
    raise SignalFetchError(f"GET {url} failed after {retries} attempt(s): {last_err}")


def parse_x_status_url(url: str) -> tuple[str, str] | None:
    if not isinstance(url, str):
        return None
    m = X_STATUS_URL_RE.search(url)
    if not m:
        return None
    return m.group(1), m.group(2)


def classify_post_hints(text: str) -> dict[str, Any]:
    """Deterministic lexical hints from verified full text.

    Hints never replace reading full text or running reset_attribution.py.
    """
    low = text.lower()
    has_reset = bool(re.search(r"\breset(?:ting|s)?\b", low))
    has_negated_reset = bool(
        re.search(
            r"\b(?:no\s+reset|not\s+resetting|(?:will\s+not|won['’]?t|didn['’]?t|not\s+going\s+to)\s+reset)\b",
            low,
        )
    )
    has_quota = bool(re.search(r"\b(quota|quotas|limit|limits|rate limit)\b", low))
    is_teaser = bool(
        has_reset
        and not has_negated_reset
        and re.search(
            r"\b(will\s+(?:issue|do|trigger|run|reset)|going\s+to\s+reset|reset\s+after|once\s+.*done|later\s+today|tomorrow|upcoming\s+reset|plan\s+to\s+reset)\b",
            low,
        )
    )
    is_completed = bool(
        has_reset
        and not has_negated_reset
        and not is_teaser
        and re.search(
            r"\b(resetting|just\s+reset|have\s+(?:now\s+)?reset|we['’]?ve\s+(?:also\s+)?(?:gone\s+ahead\s+and\s+)?reset|reset\s+everyone|rolled\s+out\s+quota\s+resets|reset\s+gemini|reset\s+argon|quotas?\s+(?:have\s+been\s+)?reset)\b",
            low,
        )
    )

    all_models = re.search(r"\b(?:across\s+)?all\s+models\b", low)
    negated_all_models = re.search(r"\bnot\s+(?:across\s+)?all\s+models\b", low)
    if all_models and not negated_all_models:
        model_scope = "all_models"
    elif "argon" in low and "gemini" in low:
        model_scope = "gemini_and_argon"
    elif "gemini" in low:
        model_scope = "gemini_only"
    else:
        model_scope = "unspecified"

    if re.search(r"\b(for\s+everyone|all\s+antigravity\s+users|all\s+users|everyone['’]?s|for\s+all\s+users)\b", low):
        user_scope = "all_users"
    elif re.search(r"\b(all\s+paid\s+plans|paid\s+tiers|paid\s+pro|pro\s+and\s+ultra)\b", low):
        user_scope = "paid_plans"
    else:
        user_scope = "unspecified"

    return {
        "mentions_reset": has_reset,
        "mentions_quota": has_quota,
        "reset_teaser_hint": is_teaser,
        "reset_completed_hint": is_completed,
        "model_scope_hint": model_scope,
        "user_scope_hint": user_scope,
        "warning": "Heuristic hint only; verify original wording and run reset_attribution.py before making scope claims.",
    }


def parse_resetnow_payload(raw_json: str, limit: int, lang: str = "en") -> dict[str, Any]:
    data = json.loads(raw_json)
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise SignalFetchError("resetnow.ai index missing 'entries' array")
    entries = data["entries"]
    selected = [
        e for e in entries
        if isinstance(e, dict)
        and str(e.get("product") or "").lower() == "antigravity"
        and e.get("type") in ("event", "news")
        and (not lang or e.get("lang") == lang)
    ]
    if not selected and lang:
        selected = [
            e for e in entries
            if isinstance(e, dict)
            and str(e.get("product") or "").lower() == "antigravity"
            and e.get("type") in ("event", "news")
        ]

    selected.sort(key=lambda e: (str(e.get("published") or ""), str(e.get("id") or "")), reverse=True)
    normalized: list[dict[str, Any]] = []
    for e in selected[:limit]:
        src = str(e.get("source") or "")
        x_ref = parse_x_status_url(src)
        normalized.append({
            "id": e.get("id"),
            "type": e.get("type"),
            "published": e.get("published"),
            "updated": e.get("updated"),
            "title": e.get("title"),
            "summary": e.get("summary"),
            "source_url": src or None,
            "x_handle": x_ref[0] if x_ref else None,
            "x_status_id": x_ref[1] if x_ref else None,
            "tracker_url": e.get("url"),
            "markdown_url": e.get("markdown_url"),
        })

    return {
        "status": "checked",
        "same_family_aggregator": True,
        "discovery_only": True,
        "url": RESETNOW_URL,
        "generated_at": data.get("generated_at"),
        "total_antigravity_entries": len(selected),
        "entries": normalized,
    }


def parse_secondary_history_html(raw_html: str, limit: int) -> dict[str, Any]:
    x_matches = X_STATUS_URL_RE.findall(raw_html)
    seen: set[str] = set()
    refs: list[dict[str, str]] = []
    for handle, sid in x_matches:
        if sid in seen:
            continue
        seen.add(sid)
        refs.append({
            "x_handle": handle,
            "x_status_id": sid,
            "source_url": f"https://x.com/{handle}/status/{sid}",
        })
    refs.sort(key=lambda r: int(r["x_status_id"]), reverse=True)

    stripped = re.sub(r"<script.*?</script>|<style.*?</style>", "", raw_html, flags=re.S)
    stripped = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", stripped))).strip()
    dates = re.findall(r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2},\s+20\d{2}\s+·\s+\d{2}:\d{2}\s+UTC", stripped)

    return {
        "status": "checked",
        "same_family_aggregator": True,
        "discovery_only": True,
        "lag_warning": "antigravityreset.org has empirically lagged by 10+ days; never treat absence here as no reset.",
        "url": SECONDARY_HISTORY_URL,
        "latest_listed_timestamp": dates[0] if dates else None,
        "total_status_links": len(refs),
        "refs": refs[:limit],
    }


def parse_fxtwitter_payload(raw_json: str, handle: str, status_id: str) -> dict[str, Any]:
    data = json.loads(raw_json)
    tweet = data.get("tweet") if isinstance(data, dict) else None
    target = f"@{handle}/status/{status_id}" if status_id else "fixture post"
    if not isinstance(tweet, dict):
        raise SignalFetchError(f"fxtwitter returned no tweet object for {target}")
    text = tweet.get("text")
    if not isinstance(text, str) or not text.strip():
        raise SignalFetchError(f"fxtwitter returned missing or empty tweet.text for {target}")
    actual_id = str(tweet.get("id") or "")
    if not STATUS_ID_RE.fullmatch(actual_id) or (status_id and actual_id != status_id):
        raise SignalFetchError(f"fxtwitter returned missing or mismatched tweet.id for {target}")
    created_dt = parse_x_created_at(tweet.get("created_at"))
    if created_dt is None:
        raise SignalFetchError(f"fxtwitter returned missing or invalid tweet.created_at for {target}")
    quote = tweet.get("quote") if isinstance(tweet.get("quote"), dict) else None
    author = tweet.get("author") if isinstance(tweet.get("author"), dict) else {}
    author_handle = author.get("screen_name")
    if not isinstance(author_handle, str) or not HANDLE_RE.fullmatch(author_handle):
        raise SignalFetchError(f"fxtwitter returned missing or invalid author.screen_name for {target}")
    return {
        "status": "checked",
        "verified_full_text": True,
        "authority": "first_party" if author_handle.lower() in OFFICIAL_HANDLES else "third_party",
        "handle": author_handle,
        "status_id": actual_id,
        "url": f"https://x.com/{author_handle}/status/{actual_id}",
        "created_at_raw": tweet.get("created_at"),
        "created_at_utc": fmt_utc(created_dt),
        "created_at_bj": fmt_bj(created_dt),
        "replying_to": tweet.get("replying_to"),
        "replying_to_status": tweet.get("replying_to_status"),
        "quote": (
            {
                "id": quote.get("id"),
                "url": quote.get("url"),
                "text": quote.get("text"),
            }
            if quote
            else None
        ),
        "text": text,
        "hints": classify_post_hints(text),
    }


def fetch_fxtwitter_post(handle: str, status_id: str, timeout: float, retries: int) -> dict[str, Any]:
    if not HANDLE_RE.fullmatch(handle):
        raise SignalFetchError(f"Invalid X handle: {handle!r}")
    if not STATUS_ID_RE.fullmatch(status_id):
        raise SignalFetchError(f"Invalid X status ID: {status_id!r}")
    url = f"{FXTWITTER_BASE}/{handle}/status/{status_id}"
    _, body = http_get_text(url, timeout=timeout, retries=retries)
    return parse_fxtwitter_payload(body, handle, status_id)


def fetch_twitter_cli_timeline(handle: str, count: int, timeout: float, twitter_bin: str) -> dict[str, Any]:
    if not HANDLE_RE.fullmatch(handle):
        raise SignalFetchError(f"Invalid X handle: {handle!r}")
    resolved = shutil.which(twitter_bin) if "/" not in twitter_bin else twitter_bin
    if not resolved or not Path(resolved).exists():
        return {
            "status": "failed_unknown",
            "handle": handle,
            "reason": f"twitter CLI ({twitter_bin!r}) not installed",
            "posts": [],
        }
    try:
        proc = subprocess.run(
            [resolved, "user-posts", handle, "-n", str(count), "--json"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return {"status": "failed_unknown", "handle": handle, "reason": str(exc), "posts": []}

    raw = proc.stdout.strip()
    try:
        parsed = json.loads(raw) if raw else None
    except json.JSONDecodeError as exc:
        if proc.returncode == 0:
            return {"status": "failed_unknown", "handle": handle, "reason": f"invalid JSON: {exc}", "posts": []}
        parsed = None

    if isinstance(parsed, dict) and parsed.get("ok") is False:
        err = parsed.get("error") or {}
        code = (err.get("code") if isinstance(err, dict) else None) or "unknown"
        return {
            "status": "failed_unknown",
            "handle": handle,
            "reason": f"twitter-cli error: {code}",
            "posts": [],
        }
    if proc.returncode != 0:
        return {
            "status": "failed_unknown", "handle": handle,
            "reason": f"twitter-cli exited {proc.returncode}", "posts": [],
        }
    if not raw:
        return {"status": "failed_unknown", "handle": handle, "reason": "empty stdout (rc=0)", "posts": []}

    items: Any = parsed.get("data", parsed) if isinstance(parsed, dict) else parsed
    if isinstance(items, dict):
        for key in ("tweets", "posts", "items", "data"):
            if isinstance(items.get(key), list):
                items = items[key]
                break
    if not isinstance(items, list):
        return {"status": "failed_unknown", "handle": handle, "reason": "unexpected timeline payload", "posts": []}

    posts: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "")
        created_dt = parse_x_created_at(item.get("createdAtISO") or item.get("createdAt"))
        sid = str(item.get("id") or "")
        posts.append({
            "id": sid,
            "url": f"https://x.com/{handle}/status/{sid}" if sid else None,
            "created_at_utc": fmt_utc(created_dt),
            "created_at_bj": fmt_bj(created_dt),
            "text": text,
            "hints": classify_post_hints(text),
        })

    return {
        "status": "checked",
        "coverage_scope": "main_posts_only_replies_uncovered",
        "handle": handle,
        "count": len(posts),
        "posts": posts,
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Fetch Antigravity reset discovery indexes and verify first-party X posts."
    )
    p.add_argument("--limit", type=int, default=10, help="Max tracker entries to return (default: 10)")
    p.add_argument("--verify-top", type=int, default=3, help="Verify top N discovered X posts via fxtwitter (default: 3; 0 to skip)")
    p.add_argument("--status-id", action="append", default=[], help="Explicit X status ID(s) to verify via fxtwitter")
    p.add_argument("--handle", default="_mohansolo", help="X handle for explicit --status-id or --twitter-cli (default: _mohansolo)")
    p.add_argument("--include-secondary", action="store_true", help="Also fetch antigravityreset.org/quota-reset-history")
    p.add_argument("--twitter-cli", action="store_true", help="Also query authenticated twitter-cli user-posts timeline")
    p.add_argument("--twitter-bin", default="twitter", help="Path/name of twitter-cli binary (default: twitter)")
    p.add_argument("--twitter-count", type=int, default=20, help="Number of main posts for --twitter-cli (default: 20)")
    p.add_argument("--timeout", type=float, default=15.0, help="Per-request HTTP/CLI timeout in seconds (default: 15)")
    p.add_argument("--retries", type=int, default=2, help="HTTP retry attempts (default: 2)")
    p.add_argument("--skip-resetnow", action="store_true", help="Skip fetching resetnow.ai")
    p.add_argument("--fixture-resetnow", type=Path, help="Offline fixture JSON for resetnow.ai")
    p.add_argument("--fixture-secondary", type=Path, help="Offline fixture HTML for antigravityreset.org")
    p.add_argument("--fixture-fxtwitter", type=Path, help="Offline fixture JSON for fxtwitter single-post verification")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.limit < 1 or args.limit > 100:
        print(json.dumps({"ok": False, "error": "--limit must be in [1, 100]"}), file=sys.stderr)
        return 2
    if args.verify_top < 0 or args.verify_top > 20:
        print(json.dumps({"ok": False, "error": "--verify-top must be in [0, 20]"}), file=sys.stderr)
        return 2
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        print(json.dumps({"ok": False, "error": "--timeout must be a finite positive number"}), file=sys.stderr)
        return 2
    if args.retries < 1 or args.retries > 5:
        print(json.dumps({"ok": False, "error": "--retries must be in [1, 5]"}), file=sys.stderr)
        return 2
    if not HANDLE_RE.fullmatch(args.handle):
        print(json.dumps({"ok": False, "error": f"Invalid --handle: {args.handle!r}"}), file=sys.stderr)
        return 2
    for sid in args.status_id:
        if not STATUS_ID_RE.fullmatch(sid):
            print(json.dumps({"ok": False, "error": f"Invalid --status-id: {sid!r}"}), file=sys.stderr)
            return 2

    now = datetime.now(timezone.utc)
    result: dict[str, Any] = {
        "ok": True,
        "fetched_at_utc": fmt_utc(now),
        "fetched_at_bj": fmt_bj(now),
        "official_handles": list(OFFICIAL_HANDLES),
        "sources": {},
        "verified_posts": [],
        "coverage": {
            "replies": "uncovered",
            "status_page": "none_official_antigravity_status_page",
        },
    }

    candidate_posts: list[tuple[str, str]] = []
    seen_ids: set[str] = set()

    def queue_candidate(handle: str, sid: str) -> None:
        if sid not in seen_ids and HANDLE_RE.fullmatch(handle) and STATUS_ID_RE.fullmatch(sid):
            seen_ids.add(sid)
            candidate_posts.append((handle, sid))

    for sid in args.status_id:
        queue_candidate(args.handle, sid)

    # 1. Primary structured discovery index: resetnow.ai
    if not args.skip_resetnow:
        try:
            if args.fixture_resetnow is not None:
                raw_rn = args.fixture_resetnow.read_text(encoding="utf-8")
            else:
                _, raw_rn = http_get_text(RESETNOW_URL, timeout=args.timeout, retries=args.retries)
            rn = parse_resetnow_payload(raw_rn, limit=args.limit)
            result["sources"]["resetnow"] = rn
            queued = 0
            for entry in rn["entries"]:
                if queued >= args.verify_top:
                    break
                if entry.get("x_handle") and entry.get("x_status_id"):
                    queue_candidate(entry["x_handle"], entry["x_status_id"])
                    queued += 1
        except (SignalFetchError, OSError, json.JSONDecodeError) as exc:
            result["sources"]["resetnow"] = {
                "status": "failed_unknown",
                "url": RESETNOW_URL,
                "reason": str(exc),
            }
    else:
        result["sources"]["resetnow"] = {"status": "skipped"}

    # 2. Optional secondary discovery index: antigravityreset.org
    if args.include_secondary or args.fixture_secondary is not None:
        try:
            if args.fixture_secondary is not None:
                raw_sec = args.fixture_secondary.read_text(encoding="utf-8")
            else:
                _, raw_sec = http_get_text(SECONDARY_HISTORY_URL, timeout=args.timeout, retries=args.retries)
            sec = parse_secondary_history_html(raw_sec, limit=args.limit)
            result["sources"]["antigravityreset"] = sec
            if args.verify_top > 0 and not candidate_posts:
                for ref in sec["refs"][: args.verify_top]:
                    queue_candidate(ref["x_handle"], ref["x_status_id"])
        except (SignalFetchError, OSError) as exc:
            result["sources"]["antigravityreset"] = {
                "status": "failed_unknown",
                "url": SECONDARY_HISTORY_URL,
                "reason": str(exc),
            }
    else:
        result["sources"]["antigravityreset"] = {"status": "skipped"}

    # 3. Optional authenticated main timeline via twitter-cli
    if args.twitter_cli:
        tl = fetch_twitter_cli_timeline(
            args.handle,
            count=args.twitter_count,
            timeout=args.timeout,
            twitter_bin=args.twitter_bin,
        )
        result["sources"]["twitter_cli"] = tl
        result["coverage"]["main_posts"] = tl["status"]
    else:
        result["sources"]["twitter_cli"] = {"status": "skipped"}
        result["coverage"]["main_posts"] = "uncovered"

    # 4. Verify queued first-party X posts via fxtwitter (or offline fixture)
    targets = candidate_posts
    if args.fixture_fxtwitter is not None:
        targets = candidate_posts[:1] or [(args.handle, "")]
    for handle, sid in targets:
        try:
            if args.fixture_fxtwitter is not None:
                post = parse_fxtwitter_payload(args.fixture_fxtwitter.read_text(encoding="utf-8"), handle, sid)
            else:
                post = fetch_fxtwitter_post(handle, sid, timeout=args.timeout, retries=args.retries)
        except (SignalFetchError, OSError, ValueError, TypeError) as exc:
            post = {
                "status": "failed_unknown",
                "handle": handle,
                "status_id": sid or None,
                "url": f"https://x.com/{handle}/status/{sid}" if sid else None,
                "reason": str(exc),
            }
        result["verified_posts"].append(post)

    all_failed = all(
        s.get("status") in ("failed_unknown", "skipped")
        for s in result["sources"].values()
    ) and not any(p.get("status") == "checked" for p in result["verified_posts"])
    if all_failed:
        result["ok"] = False

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
