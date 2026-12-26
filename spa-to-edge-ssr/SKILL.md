---
name: spa-to-edge-ssr
description: >-
  Migrates public read-heavy SPAs (Vite/CRA/Lovable + Supabase/REST) to
  Cloudflare Workers Edge SSR + Static Assets, keeping DB/Auth untouched. Use
  for slow cold opens, no-cache HTML, spinners, soft-404s, duplicate canonicals,
  blank #root/OG, or SPA 边缘 SSR、白屏转圈、Lovable 迁移 Workers. Not for auth-only
  dashboards, Next/Astro/SvelteKit, Wrangler (cloudflare/skills), SSL/DNS
  (cloudflare-troubleshooting), or SEO-only audits.
---

# SPA to Edge SSR

Move public, read-heavy Single Page Applications onto Cloudflare Workers Edge SSR + Native Static Assets with honest real-network latency proofs, browser-verified first-paint utility, and safe two-step rollback — without rewriting your database or auth backend.

## Scope & Non-Goals (Route Out Immediately)

| Request shape | Action |
|---|---|
| Authenticated-only internal dashboard / admin console | **Keep SPA and stop.** Edge HTML caching adds complexity with no public cold-load win. |
| Already on Next.js, Astro, SvelteKit, or Remix | Route to official `cloudflare/skills` (`frameworks-on-cloudflare`) or native host adapter. |
| Generic Wrangler / `cf` CLI / Workers runtime API syntax | Delegate to official `cloudflare/skills` (never duplicate Cloudflare reference docs here). |
| Cloudflare SSL, redirect loop, Email Routing, or DNS outage | Route to `cloudflare-troubleshooting`. |
| SEO keyword strategy or audit-only (no edge delivery work) | Use a dedicated SEO audit tool if installed, or standard crawler/SEO inspection; exit here. |
| Self-hosted OpenResty / Caddy / GitHub Pages site **staying on that host** | Keep your existing host workflow; exit only when no edge migration is requested. |

## Step 0 — Structural-Ceiling Diagnostic (HTTP Clues + Browser Waterfall)

Never start by tweaking client bundles or benchmarking against a synthetic loopback proxy. Inspect the **live public origin** first:

```bash
python3 scripts/verify_edge_delivery.py \
  --url https://example.com \
  --route /packages/sample-widget \
  --missing-route /nonexistent-edge-check \
  --bypass-route /auth \
  --expect-text "Sample Widget" \
  --mode diagnose --json
```

**Causal confirmation rule:** The HTTP probe reports initial clues (`empty_shell_detected`, `html_uncached_detected`, `http_shell_signals`, `requires_browser_waterfall_confirmation`). An HTTP probe alone cannot observe client waterfalls — **confirm in a real browser Network waterfall** (JS bundle chain + uncached cross-origin API fetches) that the client-shell waterfall drives cold latency (e.g., `>1.5s` as an illustrative target, adjusted to your SLA). Once confirmed, stop micro-patching client JS, reject synthetic loopback proxies (such as `--entry-delay-ms`), and move to edge HTML delivery.

## Outcome North Star vs. Proxy-Metric Theater

| Real Outcome North Star (Optimize These) | Rejected Proxy-Metric Theater (Stop Here) |
|---|---|
| Real-network Cold Edge MISS + Warm Edge HIT **TTFB** (separate from total body time) and real-browser first-paint primary CTA | Client JS micro-patching while HTML stays uncached and `#root` stays empty |
| Direct HTTP `404` (`noindex`), single absolute canonical, per-route OG/JSON-LD, and `Accept: text/markdown` + `Vary: Accept` parity | Build-time `vite-plugin-prerender` snapshots, HTTP 200 soft-404s, or `react-helmet-async` duplicate canonicals |
| Real-network comparison proving `MISS → HIT` + `Server-Timing` and real-browser CTA execution | Synthetic loopback proxies (`--entry-delay-ms`), `HIT → HIT` pairs sold as cold vs warm, or HTTP-only checks claiming JS works |

- **Invariant Core:** The 7 edge delivery mechanics below must hold on every migrated public app.
- **Surface Variables:** CSS stack, upstream DB/REST API (Supabase, PostgREST, D1, custom REST), exact TTL/SWR durations, latency targets, slug schema, and optional `.md` URL suffixes stay project-specific.

## Execution Modes

| Mode | CLI flag | Exit codes | Purpose |
|---|---|---|---|
| **Diagnose** | `--mode diagnose` | `0` audit complete, `2` bad args / network / corrupt decompression | Step 0 baseline clues (`empty_shell_detected`, `html_uncached_detected`); does not block on legacy failures. |
| **Gate** | `--mode gate` | `0` all HTTP/HTML invariants pass, `1` any invariant / truncation / decompression failure, `2` bad args / transport error | **Gate A** fail-closed HTTP/HTML verification (must be paired with **Gate B** real-browser & live revalidation checks). |

## The 7 Invariant Mechanics

| # | Invariant | Non-negotiable contract | Deep reference |
|---|---|---|---|
| 1 | **First-Paint Core Content & Action** | Semantic SSR HTML + critical inline CSS for strict **Zero-JS** readability/native links (`<a href>`/`<form>`/`<code>`), plus an optional lightweight inline progressive-enhancement handler (e.g., `<1 KiB` illustrative budget) for **Zero-App-Bundle-JS** actions when `/assets/*.js` bundles are blocked; hydrate React synchronously from embedded JSON with `0` duplicate core fetches and zero spinner flash. | [edge-ssr-architecture.md](references/edge-ssr-architecture.md#1-first-paint-core-content--action) |
| 2 | **Deterministic Edge SWR + Auth Bypass** | Cloudflare `caches.default` ignores HTTP `stale-while-revalidate`: store explicit hard retention (`max-age = softTtl + staleWindow`) + `x-cached-at`/`x-soft-expires-at` in Cache API, serve `HIT`/`STALE` with isolate-local singleflight `ctx.waitUntil(...)`, and set client `Cache-Control` on the cloned response; always `BYPASS` + `Cache-Control: no-store` on `/auth`, `/admin`, `Cookie`, and `Authorization`. | [edge-ssr-architecture.md](references/edge-ssr-architecture.md#2-deterministic-edge-swr--auth-bypass) |
| 3 | **Deploy-Safe Asset-Hash Cache Keys** | Include the current built entry JS/CSS hash in every HTML cache key so redeploys immediately shift to fresh HTML referencing new fingerprinted assets — preventing post-deploy asset 404 cliffs. | [edge-ssr-architecture.md](references/edge-ssr-architecture.md#3-deploy-safe-asset-hash-versioned-html-cache-keys) |
| 4 | **Fail-Closed On-Demand Revalidation** | `POST /_edge/revalidate` returns `503` when unset (fails default `gate` unless `--allow-unconfigured-revalidate` is set for early preview), constant-time `401`/`403` on missing/bad bearer token, and `200` targeted purge. Note `caches.default.delete()` purges only the handling PoP — document global invalidation trade-offs explicitly. | [edge-ssr-architecture.md](references/edge-ssr-architecture.md#4-fail-closed-on-demand-revalidation) |
| 5 | **Same-Origin Edge Read API + Idle Preload** | Serve edge-cached same-origin JSON over the existing H2/H3 connection + idle detail-chunk preload to eliminate cross-origin DB roundtrips on in-site clicks (e.g., `~1.9s → ~100–150ms` in cross-region setups), with clean local-dev/E2E fallback. | [edge-ssr-architecture.md](references/edge-ssr-architecture.md#5-same-origin-edge-read-api--idle-preload) |
| 6 | **Non-SPA & AI-Agent Parity** | Direct HTTP `404` (`noindex`, zero primary CTA, no redirect) on missing slugs; single valid absolute `<link rel="canonical">` (no `react-helmet-async` duplicates); per-route `<title>`/OG/Twitter/JSON-LD; `Accept: text/markdown` + `Vary: Accept` (plus optional `.md` suffixes); dynamic `/llms.txt` & `/sitemap.xml`; 301 legacy redirects. | [edge-ssr-architecture.md](references/edge-ssr-architecture.md#6-non-spa--ai-agent-first-class-support) |
| 7 | **Preview-First Cutover & Two-Step Rollback** | Keep DB/Auth untouched; clear **Dual Gate (A + B)** on `*.workers.dev` first; use least-privilege scoped API Token; take a **paginated** full DNS backup with ID/count/target assertions; handle `error 100117` (any conflicting `A`/`AAAA`/`CNAME`) with HTTP 2xx + `.success` checks and a stateful check-unbind-restore recovery branch; preserve MX/NS/SPF/DKIM & verification TXT for verified **two-step rollback**. | [zero-downtime-cutover-and-rollback.md](references/zero-downtime-cutover-and-rollback.md) |

## Dual-Gate Delivery Sequence

1. **Diagnose live origin** (`--mode diagnose --json`) AND inspect a **real browser Network waterfall** to verify the empty-shell waterfall dominates cold load.
2. **Implement Mechanics 1–6** following [references/edge-ssr-architecture.md](references/edge-ssr-architecture.md).
3. **Deploy isolated preview (`*.workers.dev`)** with a least-privilege scoped API Token; never cut over DNS before BOTH gates clear:
   - **Gate A — Automated HTTP/HTML Gate** (pure HTTP checks alone cannot prove interactive JS/CTA usability):
     ```bash
     python3 scripts/verify_edge_delivery.py \
       --url https://preview.example.workers.dev \
       --baseline https://example.com \
       --route /packages/sample-widget \
       --missing-route /nonexistent-edge-check \
       --bypass-route /auth \
       --expect-text "Sample Widget" \
       --expect-canonical "https://example.com/packages/sample-widget" \
       --check-markdown \
       --revalidate-path /_edge/revalidate \
       --check-assets \
       --warm-probe \
       --mode gate --json
     ```
   - **Gate B — Real Browser & Live Revalidation Gate** (required before production cutover):
     1. In a real browser with external app bundles (`/assets/*.js` or `/static/js/*.js`) blocked, execute the primary CTA end-to-end (real clipboard write, form submit, or navigation — not `curl`, not disabled markup).
     2. Inspect real browser waterfall (cold load + in-site navigation click) and verify zero spinner flash and zero duplicate core fetch on hydration.
     3. In an authorized preview/staging environment, run a real authenticated revalidation loop (`HIT → POST 200 → MISS → HIT`) confirming cache refresh works end-to-end.
4. **Cut over custom domain** using the paginated backup & stateful recovery procedure in [references/zero-downtime-cutover-and-rollback.md](references/zero-downtime-cutover-and-rollback.md), then re-run **read-only Gate A** HTTP checks plus **production browser core CTA and auth login checks** on the live hostname. Run mutating authenticated `POST /_edge/revalidate` checks only in authorized preview/staging or a specifically authorized production verification window.

## Stop Conditions

- **Never** treat Gate A (`verify_edge_delivery.py` exit `0`) alone as proof of interactive CTA usability or configured live revalidation; never ship with `POST /_edge/revalidate` returning `503` (unconfigured) on production.
- **Never** cite synthetic loopback timings, total-body time mislabeled as TTFB, or `HIT → HIT` repeat probes as Cold MISS vs Warm HIT gains.
- **Never** delete conflicting DNS records without a complete paginated backup and an immediate restore branch preserving original `type`/`content`/`ttl`/`proxied`/`comment`/`tags`.
