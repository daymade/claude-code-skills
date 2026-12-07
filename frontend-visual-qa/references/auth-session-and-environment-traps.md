# Authenticated-SPA Driving And Environment Hijack Traps

Load this reference when the audit must sign in to a SPA (Supabase/OAuth/token
auth), when scripted login fails or bounces, or when the target runs on
localhost behind a developer machine with shell proxies. Every trap below burned
a real audit; each one masquerades as either "the login is broken" or "the
product is broken" when the defect is in the driving harness or the
environment.

## Contents

- Login Driving Traps
- Post-Login Navigation Contract Drift
- Environment Hijack Diagnostics
- Unit-Test Blind Spots That Pass While Production Breaks
- Fixed-Overlay Screenshot Collapse

## Login Driving Traps

### 1. Rendered button text may not equal source text

Component libraries restyle short CJK labels: antd inserts a space between the
two characters of a two-character button, so the rendered text of a 登录 button
is 登 录 and a locator like `getByRole('button', { name: /登录/ })` times out.
Prefer partial or whitespace-tolerant matching for short CJK controls:

    page.locator('button:has-text("登")')          // partial
    page.getByRole('button', { name: /登\s*录/ })   // whitespace-tolerant

The same applies to any library that letter-spaces, uppercases, or otherwise
transforms label text at render time. When a locator times out on a control you
can see in the screenshot, diff the rendered text against the source text
before blaming the page.

### 2. waitForURL substring matches lie on auth redirects

A guarded route bounces to `/auth?redirect=%2Faccounts%3Fpage%3D1...`. That URL
*contains* the target path as a query parameter, so a substring or regex match
like `waitForURL(/accounts/)` reports success while the browser is still
sitting on the login page — the audit then screenshots the login form and
labels it the accounts page. Assert on the pathname, never the full URL:

    await page.waitForURL((u) => !u.pathname.startsWith('/auth'), { timeout: 25000 });

### 3. Hard navigation races the freshly written session

After a scripted login succeeds, `page.goto(...)` loads a brand-new document,
which re-runs the SPA's session-restore flow from storage. If the auth
provider's token write or the restore round-trip has not settled, the route
guard sees "no session" and bounces to login — the audit concludes "login does
not persist" when the product is fine. Prefer in-app navigation (click the nav
link) to move between pages; it keeps the live session and mirrors real usage.
When a hard reload is itself the thing under test, wait for the restore to
converge before judging:

    await page.waitForURL((u) => !u.pathname.startsWith('/auth'), { timeout: 15000 });

### 4. The session-restore interstitial is not evidence

SPAs commonly render a "restoring session…" splash for a second or two after
load. A screenshot taken during it proves nothing about the page. Wait for a
required state marker (H1, table, workspace rail) or for the interstitial text
to disappear before capturing. Fresh headless profiles have no stored session
at all, so an unauthenticated headless hit on a guarded route always shows
either the interstitial or the login page — that is the guard working, not a
defect.

## Post-Login Navigation Contract Drift

A successful login does not prove that a remembered sidebar item exists on the
landing page. Products add home cards, rename entries, or mount navigation only
after entering a workspace. A hard-coded label can therefore time out while the
product is healthy.

Before filing a missing-navigation finding, capture the post-login contract:

    () => ({
      href: location.href,
      visibleText: document.body.innerText.replace(/\s+/g, " ").trim().slice(0, 600),
      entries: [...document.querySelectorAll('a[href],button')]
        .filter((element) => {
          const rect = element.getBoundingClientRect();
          const style = getComputedStyle(element);
          return rect.width > 0 && rect.height > 0
            && style.display !== 'none' && style.visibility !== 'hidden';
        })
        .map((element) => element.textContent?.replace(/\s+/g, " ").trim())
        .filter(Boolean)
        .slice(0, 40),
    })

Follow the visible canonical entry path, then prove the target with its pathname
and a state marker. If the expected locator is absent but another visible entry
reaches the target, the harness was stale. If no visible entry or direct route
can reach the promised workspace, then the product has a navigation defect.

## Environment Hijack Diagnostics

Environment problems impersonate product bugs. The tell: the failure message
blames the network or the product while the same request succeeds from a
different client. Run these checks before filing any "login/network broken"
finding from a scripted browser.

### 1. Shell and OS system proxy inheritance hijacks requests

A Playwright/Puppeteer-launched Chromium inherits `http_proxy`/`https_proxy`
from the shell—and on macOS, both Chromium and Python's `urllib` (including
`verify_delivery.py`) also read macOS SystemConfiguration proxy settings
(`scutil --proxy`) even after `unset HTTP_PROXY HTTPS_PROXY`. That can route
`http://127.0.0.1:<port>` API calls through a proxy that cannot reach them, or
silently hang/time out against public origins that answer direct `curl` in
under a second. Discriminator: the same URL answers direct `curl` quickly but
fails or stalls inside Python or the scripted browser. Fix at launch time:

    chromium.launch({ args: ['--no-proxy-server'] })
    # For Python/Node scripts that must reach a public or local origin directly:
    env -u HTTP_PROXY -u HTTPS_PROXY NO_PROXY='*' no_proxy='*' <command>
    # Or keep proxy vars for external targets while bypassing loopback only:
    env NO_PROXY=localhost,127.0.0.1 <command>

When multiple Playwright suites must route through a single local proxy to reach
external targets, run them serially rather than concurrently; proxy contention
can cause intermittent `waitForEvent('page' | 'popup')` timeouts that disappear
on a standalone run.

### 2. The build's entry point is a contract — audit through it

A production SPA build bakes in its API/auth base URL and ships a CSP whose
`connect-src` matches that origin. Serving the same static bundle from a
different port or host (a replica server, a copied dist/) renders fine — until
the first auth call, which the CSP blocks. Login then fails on an otherwise
healthy stack. Read the console error: a CSP violation names the blocked URL
and the allowed list, which tells you the entry point the build expects.
Audit through the gateway/origin the build was configured for; any other entry
is a fresh-session diagnostic at best.

### 3. Triangulate browser events against server logs

Wire listeners before reproducing a login/network failure, but never log raw
credential, query, or fragment values. Keep the exact URL in browser memory;
persist only a redacted structural URL plus a hash when identity comparison is
needed:

    const safeUrl = (raw) => {
      try {
        const u = new URL(raw);
        const keys = [...new Set(u.searchParams.keys())];
        const query = keys.length
          ? '?' + keys.map((key) => `${encodeURIComponent(key)}=<redacted>`).join('&')
          : '';
        return `${u.origin}${u.pathname === '/' ? '/' : '/<redacted-path>'}${query}${u.hash ? '#<redacted-fragment>' : ''}`;
      } catch { return '<redacted-url>'; }
    };
    const safeText = (text) => text.replace(/https?:\/\/[^\s"'<>]+/g, safeUrl);
    page.on('console',       m => m.type() === 'error' && console.log('CONSOLE:', safeText(m.text())));
    page.on('requestfailed', r => console.log('FAILED:', r.failure()?.errorText, safeUrl(r.url())));
    page.on('request',       r => console.log('REQ:', r.method(), safeUrl(r.url())));

Then check the backend/gateway access log for the same window. The decisive
signal is an *absence*: if the server log shows zero auth requests arriving
while the browser fired one, the request went somewhere else entirely (proxy,
wrong origin, CSP kill) — the product's auth code never ran, so no product
finding can be filed from that run.

### 4. Production telemetry beacons and client-localized text traps

On live public origins with third-party analytics or telemetry beacons (such as
Cloudflare Web Analytics), `page.goto(url, { waitUntil: 'networkidle' })` can
time out on a completely healthy page because beacon connections remain open or
retry in automated browsers. Prefer `waitUntil: 'domcontentloaded'` paired with
an explicit readiness assertion (hydrated attribute, visible landmark, or target
state marker).

Similarly, when asserting visible copy on a page that localizes in client-side
JavaScript by hiding alternate-language sibling spans (common on static
multilingual `404.html` pages), read `innerText` rather than `textContent`:
`textContent` concatenates hidden sibling spans and produces false mismatches.

### 5. External-volume dev-server stalls, virtual HTML preambles, and lazy-image deadlocks

On large workspaces or external drives, launching an in-process dev server
(`vite.createServer` with file watching) for headless component screenshots can
stall during directory scanning before the first page load. Use these harness
practices to eliminate that failure class:

- **Prefer static SSR + compiled production CSS for pure layout/visual checks.**
  When the visual audit targets a React component or view whose compiled CSS is
  already built, render markup with `react-dom/server` (`renderToStaticMarkup`),
  serve the built CSS bundles plus local media fixtures over a minimal
  `node:http` server, and capture in headless Chromium. This avoids file-watcher
  hangs and guarantees CSS parity with the production build.
- **Transform virtual HTML when using Vite dev middleware.** Any custom
  middleware HTML entry served through Vite + React Fast Refresh must pass
  through `server.transformIndexHtml(url, html)`; raw HTML responses trigger
  `@vitejs/plugin-react-swc can't detect preamble` and leave the root unmounted.
- **Scope image-readiness waits to the visible region with decode and a bounded fallback.**
  `Promise.all(Array.from(document.querySelectorAll('img'))...)` deadlocks on
  pages with offscreen `loading="lazy"` images that never start loading until
  scrolled into view. Query only the visible/audited container (for example,
  above-the-fold landmarks), await `img.decode().catch(() => {})` after `load`
  so `decoding="async"` raster sprites finish painting before capture, and
  attach a per-image timeout fallback so stalled assets are classified as
  `still loading` rather than conflated with `broken` (`naturalWidth === 0` or
  failed decode) or hanging the capture script.

## Unit-Test Blind Spots That Pass While Production Breaks

Green component tests (Level D) routinely miss two runtime-only failures that
only surface in a real browser against real data:

### 1. Test-harness context providers mask missing page-owned providers

When a shared test helper wraps every rendered component in a context provider
(such as a query client, theme, or router provider) that the production app
shell does not mount globally on that route, unit tests pass while the real
route crashes on cold load (for example, `No QueryClient set`). Always enter
the audited route cold through the production app shell and check console/page
errors; when writing regression tests for a route page, render the page bare
without synthetic outer providers that the real shell does not guarantee.

### 2. Low-cardinality mock fixtures hide real-database toolbar overflow

Unit and fixture tests commonly seed 2–3 tenants, organizations, or categories,
where a horizontal segmented switcher or chip bar fits cleanly on one line.
Against a populated production database with 10+ active entities (many having
zero items in the current view), the same bar wraps into multiple rows or
overflows the topbar. Verify horizontal filter bars and segmented switchers
against realistic entity counts in the real browser, and keep read-side filters
(populated entities plus any URL-active item) separate from create/write
selectors (all authorized active entities).

## Fixed-Overlay Screenshot Collapse

Element-scoped screenshots of `position: fixed` overlays (drawers, modals,
full-viewport scrims) can collapse to a sliver: inside a transformed ancestor —
which screenshot harnesses commonly introduce — `fixed` resolves against that
ancestor, whose height is content-sized. If an overlay renders correctly live
but captures collapsed, wrap the capture target in an explicit-height container
that deliberately becomes the containing block:

    <div style="height: 560px; position: relative; transform: translateZ(0); overflow: hidden">

Whole-page screenshots are unaffected; this only bites per-element captures.
