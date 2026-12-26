# Edge SSR Architecture (Mechanics 1–6)

Actionable patterns for moving a Vite/React/Lovable public SPA onto Cloudflare Workers + Native Static Assets while keeping your existing database (Supabase, PostgREST, REST API) and client Auth untouched.

> **Platform syntax boundary:** For generic `wrangler.jsonc` schema details, Workers runtime APIs, or CLI flags, consult the official `cloudflare/skills` bundle. This reference covers the six causal architecture invariants that fail silently during SPA → Edge SSR migrations.

---

## 1. Zero-JS First-Paint Core Action

**Failure mode:** Server-rendering a shell that still displays `"Loading..."` until React downloads, or rendering static HTML whose primary CTA button (for example, copying an install command) is dead until hydration completes.

**Invariant contract:**
1. **Inject semantic SSR HTML inside `<div id="root">`** with critical inline CSS so layout and typography paint immediately without waiting for deferred JS.
2. **Make the single primary CTA work with zero bundle JS** via a `<1 KB` inline progressive-enhancement handler (for example, `onclick` / event-delegated click listener copying a `data-copy` attribute via `navigator.clipboard.writeText`).
3. **Embed the serialized route payload** in a safe JSON script element (`<script id="__EDGE_DATA__" type="application/json">`) with `<` escaped as `\u003c` (plus `>`, `&`, `\u2028`, `\u2029` escaped) to prevent script-breakout XSS.
4. **Hydrate synchronously with zero duplicate core fetch:** Read `__EDGE_DATA__` synchronously when initializing React state / React Query (`initialData`) so mounting renders the exact same DOM with zero spinner flash and zero redundant client call to the upstream DB for data already delivered in HTML.

**Verification test:**
- Abort `/assets/*.js` in browser DevTools (or inspect raw `curl` output): page content, headings, and primary CTA work cleanly with zero JS loaded.
- With JS enabled, confirm zero initial client fetch to upstream DB for the SSR-delivered record and zero `"Loading..."` frame during mount.

---

## 2. Deterministic Edge SWR + Auth Bypass

**Failure mode:** Relying on Cloudflare's `caches.default` to execute HTTP `stale-while-revalidate` automatically (it does **not** automatically refresh stale objects in the background), or accidentally caching authenticated/personalized responses in shared edge cache.

**Invariant contract:**
1. **Always bypass private/authenticated traffic BEFORE cache lookup:**
   - Any route under `/auth`, `/admin`, `/account`, `/dashboard`, or non-`GET`/`HEAD` methods.
   - Any request carrying `Authorization` or session `Cookie` headers (check exact auth cookie names or bypass on any `Cookie` if public pages need no cookies).
   - Return `Cache-Control: no-store` and `X-Edge-Cache: BYPASS` on bypassed responses so neither edge nor browser stores private data.
2. **Implement explicit freshness timestamps in `caches.default`:**
   - Store a synthetic header such as `X-Edge-Fresh-Until: <unix-ms>` on cached responses, paired with a longer `Cache-Control: public, max-age=30, stale-while-revalidate=300` (or `s-maxage=60, stale-while-revalidate=300`) so the object remains retrievable from `caches.default` during the stale window.
   - On cache hit:
     - If `Date.now() < freshUntil`: return immediately (`X-Edge-Cache: HIT`, `Server-Timing: edge;desc="HIT";dur=...`).
     - If `Date.now() >= freshUntil`: return the stale response immediately (`X-Edge-Cache: STALE`) AND trigger a **singleflight** background refresh via `ctx.waitUntil(...)` deduplicated by an isolate-level `Map<string, Promise<void>>` so concurrent requests during stale windows do not stampede the upstream DB.
   - On cache miss: fetch upstream, render HTML, stamp `X-Edge-Fresh-Until`, write to `caches.default` via `ctx.waitUntil(cache.put(...))`, and return (`X-Edge-Cache: MISS`, `Server-Timing: origin;desc="upstream";dur=..., edge;desc="MISS";dur=...`).

```ts
// Conceptual singleflight SWR guard (generic Workers pattern)
const inflight = new Map<string, Promise<void>>();

function refreshOnce(cacheKey: string, job: () => Promise<void>, ctx: ExecutionContext): void {
  if (inflight.has(cacheKey)) return;
  const run = job().finally(() => inflight.delete(cacheKey));
  inflight.set(cacheKey, run);
  ctx.waitUntil(run);
}
```

---

## 3. Deploy-Safe Asset-Hash-Versioned HTML Cache Keys

**Failure mode (post-deploy 404 cliff):** A new build changes `/assets/index-OLDHASH.js` to `/assets/index-NEWHASH.js`. Old SSR HTML cached in `caches.default` still references `index-OLDHASH.js`, which no longer exists in Static Assets — breaking hydration and styles until TTL expires.

**Invariant contract:**
1. At build time (or template extraction time), read the built `index.html` asset manifest and compute a short deterministic **asset revision key** (for example, the content hash extracted from `/assets/index-<hash>.js` and `/assets/index-<hash>.css`).
2. **Include that asset hash directly in every synthetic cache-key URL** stored in `caches.default`:
   ```ts
   const cacheKeyUrl = new URL(request.url);
   cacheKeyUrl.searchParams.set("__asset_rev", BUILD_ASSET_HASH);
   const cacheKey = new Request(cacheKeyUrl.toString(), { method: "GET" });
   ```
3. Serve immutable long-TTL caching on hashed `/assets/*` files (`Cache-Control: public, max-age=31536000, immutable`), while non-hashed entry HTML uses short TTL + SWR + asset-hash cache keys.

**Result:** The instant a new Worker version activates, every HTML lookup shifts to the new `__asset_rev` keyspace and renders fresh HTML referencing the new hashed bundles — zero stale-asset 404 window and zero manual global cache purge required on deploy.

---

## 4. Fail-Closed On-Demand Revalidation

**Failure mode:** Either waiting blindly for cache TTLs after publishing a new package/doc, or exposing a purge endpoint that succeeds when an environment secret is missing or compares secrets with naive `===`.

**Invariant contract:**
1. Expose a dedicated route such as `POST /_edge/revalidate` (never `GET`), always returning `Cache-Control: no-store`.
2. **Fail closed when unconfigured:** If `env.REVALIDATE_SECRET` is unset or empty, return `503 Service Unavailable` immediately. Never fall back to a default token or open access.
3. **Constant-time bearer verification:** Compare the `Authorization: Bearer <token>` header against `env.REVALIDATE_SECRET` using constant-time byte comparison (`crypto.subtle.timingSafeEqual` on SHA-256 digests so lengths match without leaking length timing); return `401 Unauthorized` on missing or mismatched tokens.
4. **Targeted purge across variants:** Delete the cache keys for every negotiated variant of the affected slug (for example, HTML route, Markdown `Accept: text/markdown` / `.md` route, same-origin JSON API route, and catalog/sitemap/llms indexes) using the current `BUILD_ASSET_HASH`.
5. **Wire cleanly into publish/sync pipelines:** After a record is created or updated in the upstream DB, call `POST https://example.com/_edge/revalidate` with the scoped bearer token and confirm `200` + targeted purge (`MISS → HIT` on next reads).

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

**Failure mode:** First load is fast via Edge SSR, but every subsequent in-site SPA navigation triggers a fresh cross-origin TLS + DB query (for example, ~1.5–2.0s to a distant regional Supabase/REST origin), making client browsing feel sluggish compared to cold opens.

**Invariant contract:**
1. **Proxy public read endpoints through same-origin edge routes** (for example, `GET /api/item/<slug>` and `GET /api/catalog.json`) backed by the same deterministic edge SWR layer (Mechanic 2).
   - Browsers reuse the already-open HTTP/2 or HTTP/3 connection to `example.com` (zero extra DNS/TLS handshake) and hit the local PoP cache (~100–150ms vs. ~1.9s cross-origin origin roundtrips).
2. **Preload detail JS chunks on idle / hover:** Use `requestIdleCallback` (with `setTimeout` fallback) or link hover/focus to warm the detail route chunk so in-site clicks have both code and data ready immediately.
3. **Preserve clean local-dev and mocked E2E fallback:** When running under local Vite dev (`localhost`) or browser tests without the Worker in front, automatically fall back to the direct upstream client SDK or test fixture without failing on 404s from `/api/*`.

---

## 6. Non-SPA & AI-Agent First-Class Support

**Failure mode:** SPA fallback rules serve HTTP `200` for nonexistent routes (soft-404s indexed by search engines), `react-helmet-async` appends a second `<link rel="canonical">` alongside the static `index.html` canonical, social share unfurlers see generic homepage metadata, and `curl` / AI agents get an empty `<div id="root"></div>`.

**Invariant contract:**
1. **Real HTTP `404` on missing records:**
   - Return status `404` (never `200` or `302` to `/`).
   - Emit `<meta name="robots" content="noindex, follow">` (or `X-Robots-Tag: noindex`).
   - Omit `<link rel="canonical">` and omit the primary install/purchase CTA on 404 pages so crawlers and agents never treat missing slugs as valid items.
2. **Single exact canonical per public route:**
   - Remove any hardcoded `<link rel="canonical">` from static `index.html`, or replace it cleanly on the server before sending HTML, and mark SSR head tags (`data-rh="true"`) so `react-helmet-async` updates them in place instead of appending a duplicate.
   - Verify exact canonical count `=== 1` on every public route.
3. **Per-route head metadata:**
   - Render unique `<title>` (never identical to `/` on detail routes), `<meta name="description">`, Open Graph (`og:title`, `og:description`, `og:url`, `og:image`), Twitter Card tags, and JSON-LD structured data directly in the SSR HTML.
4. **AI-agent & Markdown parity:**
   - Negotiate `Accept: text/markdown` on public routes (with `Vary: Accept` and separate cache-key variant!) and optionally support explicit `<route>.md` URLs returning `Content-Type: text/markdown; charset=utf-8` with clean non-HTML Markdown containing the core content and primary command/action.
   - Serve dynamic, edge-cached `/llms.txt` and `/sitemap.xml` generated from live upstream catalog data instead of stale build-time snapshots (`vite-plugin-prerender`).
5. **Clean `301` legacy redirects:**
   - Redirect deprecated URL shapes or trailing-slash variants with HTTP `301` to the canonical route so link equity and agent fetches consolidate cleanly.
