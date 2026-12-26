# Edge SSR Architecture (Mechanics 1–6)

Actionable patterns for moving a Vite/React/Lovable public SPA onto Cloudflare Workers + Native Static Assets while keeping your existing database (Supabase, PostgREST, REST API) and client Auth untouched.

> **Platform syntax boundary:** For generic `wrangler.jsonc` schema details, Workers runtime APIs, or CLI flags, consult the official `cloudflare/skills` bundle. This reference covers the six causal architecture invariants that fail silently during SPA → Edge SSR migrations.

---

## 1. First-Paint Core Content & Action

**Failure mode:** Server-rendering a shell that still displays `"Loading..."` until React downloads, shipping a disabled button (`<button disabled>`) that passes raw HTML text checks while remaining unusable, or assuming `curl` proves inline scripts execute.

**Distinguish two levels clearly:**
- **Strict Zero-JS (browser JavaScript completely disabled):** All core content, headings, descriptions, selectable command text (`<code>`/`<pre>`), and native navigation/actions (`<a href>`, `<form>`) render directly inside `<div id="root">` with critical inline CSS.
- **Zero-App-Bundle-JS (external app JS bundles like `/assets/*.js` or `/static/js/*.js` blocked or still downloading):** An optional small inline progressive-enhancement handler (for example, `<1 KiB` as an illustrative size budget, adjusted to project CSP/needs) wires the primary CTA (such as copying a `data-copy` attribute via `navigator.clipboard.writeText`) without waiting for React hydration.

**Invariant contract:**
1. **Inject visible semantic SSR HTML inside the mount container** (`#root` / `#app`) with critical inline CSS so layout and typography paint immediately without waiting for deferred JS. Never spoof content with `<noscript>`, `hidden`, or `display:none` wrappers.
2. **Keep primary actions genuinely executable** — prefer native `<a href>`/`<form>` where possible (works in strict Zero-JS), and use lightweight inline progressive enhancement only for JS-dependent actions like clipboard copy (works in Zero-App-Bundle-JS).
3. **Embed the serialized route payload** in a safe JSON script element (`<script id="__EDGE_DATA__" type="application/json">`) with `<` escaped as `\u003c` (plus `>`, `&`, `\u2028`, `\u2029` escaped) to prevent script-breakout XSS.
4. **Hydrate synchronously with zero duplicate core fetch:** Read `__EDGE_DATA__` synchronously when initializing React state / React Query (`initialData`) so mounting renders the matching DOM with zero spinner flash and zero redundant client call to the upstream DB for data already delivered in HTML.

**Verification test (Gate B — real browser required):**
- `curl` verifies raw SSR HTML presence only; it **cannot** execute inline scripts or prove button interactivity.
- Open the page in a real browser with external app bundles blocked (e.g., DevTools request blocking on `/assets/*.js` or `/static/js/*.js`): confirm the primary CTA actually executes (real clipboard write, link navigation, or form submit) and is not `disabled`.
- With JS enabled, confirm zero initial client fetch to upstream DB for the SSR-delivered record and zero `"Loading..."` frame during mount.

---

## 2. Deterministic Edge SWR + Auth Bypass

**Failure mode:** Storing `Cache-Control: public, max-age=30, stale-while-revalidate=300` directly in Cloudflare Workers `caches.default` and expecting `caches.default.match()` to return stale entries after 30 seconds. **Cloudflare's Cache API (`caches.default`) ignores the HTTP `stale-while-revalidate` directive** — once `max-age` (30s) expires, `caches.default.match()` returns `undefined` and your application-level `STALE` branch will never execute! A second failure mode is leaking authenticated responses into shared cache.

**Invariant contract:**
1. **Always bypass private/authenticated traffic BEFORE cache lookup:**
   - Any route under `/auth`, `/admin`, `/account`, `/dashboard`, or non-`GET`/`HEAD` methods.
   - Any request carrying `Authorization` or session `Cookie` headers (check exact auth cookie names, or bypass on any `Cookie` if public pages need no cookies).
   - Return `Cache-Control: private, no-store` (containing `no-store` with no positive `s-maxage`) and `X-Edge-Cache: BYPASS` so neither edge nor browser stores private data.
2. **Separate Cache API hard storage TTL from client-facing `Cache-Control`:**
   - Pick a soft freshness window `softTtl` (e.g., `30s`) and stale grace window `staleWindow` (e.g., `300s`). Compute `hardTtl = softTtl + staleWindow` (e.g., `330s`).
   - **Stored copy in `caches.default`:** Stamp `Cache-Control: public, max-age=<hardTtl>` (so `caches.default` actually retains the object for the entire `softTtl + staleWindow` duration!) along with `x-cached-at: <unix-ms>` and `x-soft-expires-at: <unix-ms>`.
   - **On `caches.default.match()` hit:**
     - Compute `ageMs = Date.now() - cachedAt`.
     - If `ageMs <= softTtlMs`: clone the response, set the **client-facing** `Cache-Control` (e.g., `public, max-age=30, stale-while-revalidate=300` or `s-maxage=30, stale-while-revalidate=300`), set `X-Edge-Cache: HIT`, and return.
     - If `softTtlMs < ageMs <= hardTtlMs`: clone the response with client-facing `Cache-Control` and `X-Edge-Cache: STALE`, return immediately, AND trigger background refresh via `ctx.waitUntil(...)` deduplicated with an **isolate-local** `Map<string, Promise<void>>`.
   - **On cache miss:** Fetch upstream, render HTML, store the hard-TTL copy via `ctx.waitUntil(cache.put(...))`, and return the client-facing copy with `X-Edge-Cache: MISS` and `Server-Timing: origin;desc="upstream";dur=..., edge;desc="MISS";dur=...`.
3. **Explicit scope boundary:** An isolate-local `Map` deduplicates concurrent refreshes **within one Worker isolate only** — separate isolates or other Cloudflare PoPs still refresh independently when their own local cache entries go stale.

```ts
// Conceptual Cache API SWR pattern separating hard storage TTL from client TTL
const inflight = new Map<string, Promise<void>>(); // isolate-local deduplication only

function refreshOnce(cacheKey: string, job: () => Promise<void>, ctx: ExecutionContext): void {
  if (inflight.has(cacheKey)) return;
  const run = job().finally(() => inflight.delete(cacheKey));
  inflight.set(cacheKey, run);
  ctx.waitUntil(run);
}

function makeCacheCopy(html: string, softTtlSec: number, staleWindowSec: number): Response {
  const now = Date.now();
  const hardTtlSec = softTtlSec + staleWindowSec;
  return new Response(html, {
    status: 200,
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": `public, max-age=${hardTtlSec}`, // hard retention in caches.default
      "x-cached-at": String(now),
      "x-soft-expires-at": String(now + softTtlSec * 1000),
      "Vary": "Accept",
    },
  });
}

function makeClientCopy(stored: Response, statusLabel: "HIT" | "STALE" | "MISS", clientCC: string): Response {
  const cloned = stored.clone(); // independent stream so caches.default.put never invalidates client read
  const headers = new Headers(cloned.headers);
  headers.set("Cache-Control", clientCC); // e.g. "public, max-age=30, stale-while-revalidate=300"
  headers.set("X-Edge-Cache", statusLabel);
  headers.delete("x-cached-at");
  headers.delete("x-soft-expires-at");
  return new Response(cloned.body, { status: cloned.status, headers });
}

// MISS path usage (never share a single uncloned body between cache.put and client return):
// const stored = makeCacheCopy(html, 30, 300);
// ctx.waitUntil(caches.default.put(cacheKey, stored.clone()));
// return makeClientCopy(stored, "MISS", "public, max-age=30, stale-while-revalidate=300");
```

---

## 3. Deploy-Safe Asset-Hash-Versioned HTML Cache Keys

**Failure mode (post-deploy 404 cliff):** A new build changes `/assets/index-OLDHASH.js` (or `/static/js/main.oldhash.js`) to a new content hash. Old SSR HTML cached in `caches.default` still references the deleted filename, breaking hydration and styles until TTL expires — or worse, serving a `200 text/html` SPA fallback masquerading as a JS/CSS asset.

**Invariant contract:**
1. At build time (or template extraction time), read the built `index.html` asset manifest and compute a short deterministic **asset revision key** (for example, the content hash extracted from the primary entry JS and CSS filenames).
2. **Include that asset hash directly in every synthetic cache-key URL** stored in `caches.default`:
   ```ts
   const cacheKeyUrl = new URL(request.url);
   cacheKeyUrl.searchParams.set("__asset_rev", BUILD_ASSET_HASH);
   const cacheKey = new Request(cacheKeyUrl.toString(), { method: "GET" });
   ```
3. Serve fingerprinted build assets with explicit long TTL + `immutable` (for example, `Cache-Control: public, max-age=31536000, immutable`) and accurate MIME types (`application/javascript` / `text/css`), returning real `404` — never `200 text/html` — for missing asset files. Never attach long `immutable` caching to unhashed filenames (such as `/assets/live.js`).

**Result:** The instant a new Worker version activates, every HTML lookup shifts to the new `__asset_rev` keyspace and renders fresh HTML referencing the new hashed bundles — zero stale-asset 404 window on deploy.

---

## 4. Fail-Closed On-Demand Revalidation

**Failure mode:** Waiting blindly for cache TTLs after publishing a record, exposing an unauthenticated purge endpoint when a secret is unset, comparing tokens with naive `===`, or mistaking a single-PoP `caches.default.delete()` call for global multi-PoP cache invalidation.

**Invariant contract:**
1. Expose a dedicated route such as `POST /_edge/revalidate` (never `GET`), always returning `Cache-Control: no-store`.
2. **Fail closed when unconfigured:** If `env.REVALIDATE_SECRET` is unset or empty, return `503 Service Unavailable` immediately. Never fall back to a default token or open access. (Note: default `verify_edge_delivery.py --mode gate` treats `503` as a failure for production readiness; pass `--allow-unconfigured-revalidate` only during early pre-secret previews.)
3. **Constant-time bearer verification:** Compare the `Authorization: Bearer <token>` header against `env.REVALIDATE_SECRET` using constant-time byte comparison (`crypto.subtle.timingSafeEqual` on SHA-256 digests so lengths match without leaking length timing); return `401 Unauthorized` (or `403 Forbidden`) on missing or mismatched tokens.
4. **Targeted purge across variants:** Delete the cache keys for every negotiated variant of the affected slug (for example, HTML route, Markdown `Accept: text/markdown` variant, optional `.md` route, same-origin JSON API route, and catalog/sitemap/llms indexes) using the current `BUILD_ASSET_HASH`.
5. **Explicit multi-PoP scope honesty & convergence bounds:**
   - **`caches.default.delete()` only clears the cache in the single Cloudflare data center (PoP) that received the `POST` request.**
   - Therefore, testing `HIT → POST 200 → MISS → HIT` against one endpoint verifies the **local PoP** revalidation loop only — never infer simultaneous global eviction across every PoP from one local probe.
   - **Honest worst-case natural convergence upper bound:** When only running single-PoP `caches.default.delete()`, remote PoPs can continue serving stale objects for up to **`softTtl + staleWindow`** (for example, `30s + 300s = 330s`) while background refresh has not yet succeeded or fails, **plus** any downstream browser or CDN cache lifetime (`max-age` / `s-maxage`). Never claim remote PoPs inevitably converge within `softTtl` alone.
   - When your product requires **stronger cross-PoP invalidation**, weigh the real consistency trade-offs explicitly:
     1. **Cloudflare Zone Cache Purge API**: purges Cloudflare's zone/CDN edge cache layer globally by URL, prefix, or tag (aligned with zone cache keys / cache rules).
     2. **Versioned cache-key coordinator**:
        - **Cloudflare Workers KV** is **eventually consistent** (global propagation can take up to ~60 seconds and is further bounded by read `cacheTtl`) — never treat KV version keys as instant global invalidation.
        - For strongly consistent global version flips, coordinate reads/increments through a **single Durable Object**, explicitly weighing its single-location latency and request cost.
     3. **Bounded natural convergence**: keep `softTtl` and `staleWindow` sized to your staleness budget and explicitly document the `softTtl + staleWindow` (+ downstream cache) upper bound.
   - **Strict global freshness verification:** When global invalidation is a product requirement, verify **each cache layer separately** (Worker `caches.default`, Cloudflare Zone/CDN cache, and browser cache) and sample across **multiple PoPs** rather than trusting one local `MISS → HIT`.
6. **Verify end-to-end before cutover:** Run an authenticated `HIT → POST 200 → MISS → HIT` loop in an authorized preview/staging environment before going live (only run mutating production verification inside a specifically authorized window).

```ts
async function timingSafeTokenEqual(provided: string, expected: string): Promise<boolean> {
  const enc = new TextEncoder();
  const [a, b] = await Promise.all([
    crypto.subtle.digest("SHA-256", enc.encode(provided)),
    crypto.subtle.digest("SHA-256", enc.encode(expected)),
  ]);
  return crypto.subtle.timingSafeEqual(a, b);
}
```

---

## 5. Same-Origin Edge Read API + Idle Preload

**Failure mode:** First load is fast via Edge SSR, but every subsequent in-site SPA navigation triggers a fresh cross-origin TLS + DB query to a distant regional upstream origin, making client browsing feel sluggish compared to cold opens.

**Invariant contract:**
1. **Proxy public read endpoints through same-origin edge routes** (for example, `GET /api/item/<slug>` and `GET /api/catalog.json`) backed by the same deterministic edge SWR layer (Mechanic 2).
   - Browsers reuse the already-open HTTP/2 or HTTP/3 connection to `example.com` (zero extra DNS/TLS handshake) and hit the local PoP cache (for example, dropping cross-region clicks from `~1.9s` direct DB roundtrips to `~100–150ms` in typical setups — exact numbers depend on origin distance and query complexity).
2. **Preload detail JS chunks on idle / hover:** Use `requestIdleCallback` (with `setTimeout` fallback) or link hover/focus to warm the detail route chunk so in-site clicks have both code and data ready immediately.
3. **Preserve clean local-dev and mocked E2E fallback:** When running under local Vite dev (`localhost`) or browser tests without the Worker in front, automatically fall back to the direct upstream client SDK or test fixture without failing on 404s from `/api/*`.

---

## 6. Non-SPA & AI-Agent First-Class Support

**Failure mode:** SPA fallback rules serve HTTP `200` (or redirect `302` to `/404`) for nonexistent routes, `react-helmet-async` appends a second `<link rel="canonical">` alongside static `index.html`, social share unfurlers see generic homepage metadata, and `curl` / AI agents get an empty `#root` or HTML masquerading as Markdown.

**Invariant contract:**
1. **Direct HTTP `404` on missing records:**
   - Return status `404` directly (never `200` soft-404 and never `301`/`302` redirect to `/404`).
   - Emit `<meta name="robots" content="noindex, follow">` and/or `X-Robots-Tag: noindex`.
   - Omit `<link rel="canonical">` and omit the primary install/purchase CTA on 404 pages so crawlers and agents never treat missing slugs as valid items.
2. **Single valid absolute canonical per public route:**
   - Remove any hardcoded `<link rel="canonical">` from static `index.html`, or replace it cleanly on the server before sending HTML, and mark SSR head tags (`data-rh="true"`) so `react-helmet-async` updates them in place instead of appending a duplicate.
   - Always emit an absolute `https://` (or `http://` in local dev) URL — never a relative path — and verify exact canonical count `=== 1`.
3. **Per-route head metadata:**
   - Render unique `<title>` (never identical to `/` on detail routes), `<meta name="description">`, Open Graph (`og:title`, `og:description`, `og:url`, `og:image`), Twitter Card tags, and JSON-LD structured data directly in the SSR HTML.
4. **AI-agent & Markdown parity:**
   - Negotiate `Accept: text/markdown` on public routes with **`Vary: Accept`** (and a separate cache-key variant so Markdown and HTML never poison each other!), returning `Content-Type: text/markdown; charset=utf-8` with clean non-HTML Markdown containing the core content and primary command/action.
   - Optionally expose explicit `<route>.md` suffix URLs if your consumers expect bookmarkable Markdown paths.
   - Serve dynamic, edge-cached `/llms.txt` and `/sitemap.xml` generated from live upstream catalog data instead of stale build-time snapshots (`vite-plugin-prerender`).
5. **Clean `301` legacy redirects:**
   - Redirect deprecated URL shapes or trailing-slash variants with HTTP `301` to the canonical same-origin route so link equity and agent fetches consolidate cleanly.
