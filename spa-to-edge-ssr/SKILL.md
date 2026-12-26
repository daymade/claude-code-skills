---
name: spa-to-edge-ssr
description: >-
  Migrates public read-heavy SPAs (Vite/CRA/Lovable + Supabase/REST) to
  Cloudflare Workers Edge SSR + Static Assets, keeping DB/Auth untouched. Use
  for slow cold opens, no-cache HTML, spinners, soft-404s, duplicate canonicals,
  blank #root/OG, or SPA 边缘 SSR、白屏转圈、Lovable 迁移 Workers. Not for auth-only
  dashboards, Next/Astro/SvelteKit, Wrangler (cloudflare/skills), SSL/DNS
  (cloudflare-troubleshooting), or SEO (seo-expert).
---

# SPA to Edge SSR

Move public, read-heavy Single Page Applications onto Cloudflare Workers Edge SSR + Native Static Assets with real-network latency proofs, zero-JS first-paint utility, and instant rollback — without rewriting your database or auth backend.

## Scope & Non-Goals (Route Out Immediately)

| Request shape | Action |
|---|---|
| Authenticated-only internal dashboard / admin console | **Keep SPA and stop.** Edge HTML caching adds complexity with no public cold-load win. |
| Already on Next.js, Astro, SvelteKit, or Remix | Route to official `cloudflare/skills` (`frameworks-on-cloudflare`) or native host adapter. |
| Generic Wrangler / `cf` CLI / Workers runtime API syntax | Delegate to official `cloudflare/skills` (never duplicate Cloudflare reference docs here). |
| Cloudflare SSL, redirect loop, Email Routing, or DNS outage | Route to `cloudflare-troubleshooting`. |
| SEO keyword strategy or audit-only (no edge delivery work) | Route to `seo-expert`. |
| Self-hosted OpenResty / Caddy / GitHub Pages static sites | Use their dedicated hosting skill. |

## Step 0 — Structural-Ceiling Diagnostic (Run Before Coding)

Never start by tweaking client bundles, splitting chunks, or benchmarking against a synthetic loopback proxy. Measure the **live public origin** first:

```bash
python3 scripts/verify_edge_delivery.py \
  --url https://example.com \
  --route /packages/sample-widget \
  --missing-route /nonexistent-edge-check \
  --expect-text "Sample Widget" \
  --mode diagnose --json
```

**Hard stop rule:** When `ceilingVerdict.structural_ceiling_hit` is `true` — a public read-heavy route serves `no-cache` HTML with an empty `#root` shell, heavy JS waterfall, and uncached cross-origin API reads driving most cold latency — **stop micro-patching client JS** and **reject synthetic loopback fixtures** (such as `--entry-delay-ms` proxies). Present the structural ceiling and move directly to edge HTML delivery.

## Outcome North Star vs. Proxy-Metric Theater

| Real Outcome North Star (Optimize These) | Rejected Proxy-Metric Theater (Stop Here) |
|---|---|
| Real-network Cold Edge MISS + Warm Edge HIT TTFB and zero-JS first-paint primary CTA | Client JS micro-patching / chunk splitting while HTML stays `no-cache` and `#root` stays empty |
| Real HTTP `404` (`noindex`), single exact canonical, per-route OG/JSON-LD, and `Accept: text/markdown` parity | Build-time `vite-plugin-prerender` snapshots, HTTP 200 soft-404s, or `react-helmet-async` duplicate canonicals |
| Side-by-side real-network comparison reporting both Cold MISS and Warm HIT + `Server-Timing` | Synthetic loopback proxy benchmarks (`--entry-delay-ms`) or Warm-HIT-only cherry-picked numbers |

- **Invariant Core:** The 7 edge delivery mechanics below must hold on every migrated public app.
- **Surface Variables:** CSS stack, upstream DB/REST API (Supabase, PostgREST, D1, custom REST), exact TTL/SWR durations, slug schema, and Markdown template layout stay project-specific.

## Execution Modes

| Mode | CLI flag | Exit codes | Purpose |
|---|---|---|---|
| **Diagnose** | `--mode diagnose` | `0` completed report, `2` bad args / network failure | Step 0 baseline audit; classifies `structural_ceiling_hit` without blocking on legacy failures. |
| **Gate** | `--mode gate` | `0` all invariants pass, `1` any invariant violated, `2` bad args / network failure | Fail-closed acceptance on preview (`*.workers.dev`) and production cutover. |

## The 7 Invariant Mechanics

Keep surface choices flexible (CSS stack, upstream DB/REST API, TTL tuning, slug format), but enforce all seven causal invariants:

| # | Invariant | Non-negotiable contract | Deep reference |
|---|---|---|---|
| 1 | **Zero-JS First-Paint Core Action** | Semantic SSR HTML + critical inline CSS + `<1 KB` inline handler so the primary CTA works with `/assets/*.js` aborted; hydrate React synchronously from embedded JSON with `0` duplicate core fetches and zero spinner flash. | [edge-ssr-architecture.md](references/edge-ssr-architecture.md#1-zero-js-first-paint-core-action) |
| 2 | **Deterministic Edge SWR + Auth Bypass** | `caches.default` does not auto-run HTTP SWR: store `X-Edge-Fresh-Until`, serve `HIT`/`STALE` immediately, trigger singleflight `ctx.waitUntil(...)` refresh; always `BYPASS` + `Cache-Control: no-store` on `/auth`, `/admin`, `Cookie`, and `Authorization`. | [edge-ssr-architecture.md](references/edge-ssr-architecture.md#2-deterministic-edge-swr--auth-bypass) |
| 3 | **Deploy-Safe Asset-Hash Cache Keys** | Include the current built entry JS/CSS hash in every HTML cache key so redeploys immediately serve fresh HTML pointing to new hashed assets — eliminating post-deploy asset 404 cliffs. | [edge-ssr-architecture.md](references/edge-ssr-architecture.md#3-deploy-safe-asset-hash-versioned-html-cache-keys) |
| 4 | **Fail-Closed On-Demand Revalidation** | `POST /_edge/revalidate` returns `503` when secret is unset, constant-time `401` on missing/wrong bearer token, and `200` targeted purge (`MISS → HIT`) wired into publish/sync hooks. | [edge-ssr-architecture.md](references/edge-ssr-architecture.md#4-fail-closed-on-demand-revalidation) |
| 5 | **Same-Origin Edge Read API + Idle Preload** | Serve edge-cached same-origin JSON (`/api/item`, `/catalog.json`) over the existing H2/H3 connection + idle detail-chunk preload to drop in-site clicks from ~1.9s cross-origin DB calls to ~100–150ms, with clean local-dev/E2E fallback. | [edge-ssr-architecture.md](references/edge-ssr-architecture.md#5-same-origin-edge-read-api--idle-preload) |
| 6 | **Non-SPA & AI-Agent Parity** | Real HTTP `404` (`noindex`, zero primary CTA) on missing slugs; single exact `<link rel="canonical">` (strip static duplicates under `react-helmet-async`); per-route `<title>`/OG/Twitter/JSON-LD; `Accept: text/markdown` + `.md` + dynamic `/llms.txt` & `/sitemap.xml`; 301 legacy redirects. | [edge-ssr-architecture.md](references/edge-ssr-architecture.md#6-non-spa--ai-agent-first-class-support) |
| 7 | **Preview-First Cutover & 1-Line Rollback** | Keep DB/Auth untouched; verify on `*.workers.dev` first; report **both** Cold Edge MISS and Warm Edge HIT + `Server-Timing` on real networks; use least-privilege scoped API Token; handle apex `error 100117` while keeping MX/NS/SPF/DKIM & old verification TXT ≥7 days for 1-line rollback. | [zero-downtime-cutover-and-rollback.md](references/zero-downtime-cutover-and-rollback.md) |

## End-to-End Delivery Sequence

1. **Diagnose live origin** (`--mode diagnose --json`); confirm public read-heavy traffic and structural ceiling before editing code.
2. **Implement Mechanics 1–6** following [references/edge-ssr-architecture.md](references/edge-ssr-architecture.md). Build and verify zero-JS primary action locally (block `/assets/*.js` in DevTools or `curl` raw HTML).
3. **Deploy isolated preview (`*.workers.dev`)** with a least-privilege Cloudflare API Token; never cut over DNS before preview clears the strict gate.
4. **Run strict gate + real-network comparison** (see [references/zero-downtime-cutover-and-rollback.md](references/zero-downtime-cutover-and-rollback.md) for Cold MISS vs Warm HIT protocol):
   ```bash
   python3 scripts/verify_edge_delivery.py \
     --url https://preview.example.workers.dev \
     --baseline https://example.com \
     --route /packages/sample-widget \
     --missing-route /nonexistent-edge-check \
     --expect-text "Sample Widget" \
     --expect-text "pkg install sample-widget" \
     --expect-canonical "https://example.com/packages/sample-widget" \
     --check-markdown \
     --revalidate-path /_edge/revalidate \
     --check-assets \
     --warm-probe \
     --mode gate --json
   ```
5. **Cut over custom domain & re-run `--mode gate`** against the live apex hostname; confirm `exit 0`, non-zero `examinedCount`, real TLS, and preserved mail/verification DNS records.

## Stop Conditions

- **Never** declare victory from Warm-HIT-only latency, synthetic loopback proxy timings, or client-only bundle diffs while HTML remains uncached or `#root` stays empty.
- **Never** attach a Workers Custom Domain by deleting non-conflicting DNS records (MX, NS, SPF, DKIM, or old-host verification TXT).
- **Never** expose `POST /_edge/revalidate` without a fail-closed secret check (`503` unconfigured, `401` unauthorized) or cache responses carrying `Cookie`/`Authorization` headers.
