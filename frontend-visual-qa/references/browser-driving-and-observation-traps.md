# Browser-Driving And Observation Traps

Failure modes that belong to *the auditor*, not to the page. Each one makes a
healthy page look broken or a broken page look healthy, and every one of them has
produced a wrong verdict: at best a wasted round, at worst an "fix" applied to
code that was already correct.

Read this before driving a real browser, and again whenever an observation
surprises you.

## 1. "Clicked, nothing happened" is not evidence of a broken feature

When a click produces no visible change, check the following causes:

1. **The click missed.** Inline targets (a `<span>` inside a paragraph, an icon,
   a short link) are a few pixels tall. A coordinate derived from a screenshot is
   often just outside them, and the click silently lands on the parent.
2. **The handler threw.** Visible only in the console.
3. **The element was replaced** between the screenshot and the click (re-render,
   HMR reload, async data arrival), so the coordinate now points at nothing.
4. The feature really is broken.

**Order of investigation — cheapest and most-likely first:**

```
1. Read the console for errors      → rules out cause 2
2. Re-target by element reference   → rules out causes 1 and 3
   (resolve the element by role/text/accessible name, click that reference,
    not an x/y pair)
3. Only now suspect the code
```

Skipping to step 3 leads to editing code that was already correct. Prefer
reference-based clicking over coordinates for anything smaller than a large
button — coordinates are for canvas, maps, and drag paths, where no element
reference exists.

For a long request or title inside a fixed reading pane, keep the **same full
input and normal viewport**. Inspect the actual content height and clipping
ancestors: a positive outer height can consist entirely of padding. Use ordinary
scrolling until the source entry and at least one complete body line are readable,
then click normally and follow the existing
[source identity and return contract](journey-and-page-contracts.md). A short-input
pass or hit-test is auxiliary evidence; a click attempted before scrolling the
entry into view cannot refute the candidate repair. The repository-only synthetic
control is `evals/files/nested-source-return-fixture.html`; from an existing
Playwright project, run `node --test <skill-source>/tests/test_nested_source_return.mjs`.
These development files are excluded from the installed bundle; obtain them from
this Skill's public source checkout. This control covers long faulty, long repaired
and short healthy inputs; it does not verify a live product or physical device.

## 2. The page you are looking at may not be the page you just changed

For a source-change or deployment claim, visual verification is a chain:

    source edit → built artifact → deployed runtime → exact URL → inspected pixels

Each arrow can be stale while the previous step is correct. A passing test or
correct dev server proves neither the deployed runtime nor the user-supplied
URL. Preserve its full query and fragment in browser memory, but persist only
URLs with path/query values/the entire fragment redacted, plus stable
target-string fingerprints and query-key lists for the requested URL, redirects,
and final URL. Hash rendered labels and scrub target-derived values from errors
or metadata before persistence. Another port or local server changes the target.

Other targets use other identities:

- single file/image: canonical path + content hash + actual renderer;
- multi-resource HTML/deck: canonical entry + authoritative resource manifest
  or dependency-closure digest + renderer;
- native app: installed artifact fingerprint/code signature + build/version +
  running process/window + renderer route.

These identities prove what was inspected. They do not require a deployment
chain when the claim is only “this exact target currently renders this way.”
The bundled layout sweep computes the web target-string fingerprint and
single-file byte hash only; it cannot infer a resource-closure or native identity.

For authorized target mutation, collect identity before and after. Prefer two
independent signals where the project exposes them:

- **runtime identity** from the canonical status/lifecycle command: source
  revision or working-tree fingerprint, release/image/container identity, and
  whether it reports stale;
- **data-plane identity** from the exact target: assets mapped to an expected
  manifest, a release header/version endpoint, or a visible build stamp.

If they do not match the expected source, the **source-fix closure** is **partial
— source fixed, verification target stale** and delivery is mismatched. The
older target's current-render verdict remains independently scoped to what was
actually inspected. Source-edit permission does not authorize target mutation.
Only separately authorized target mutation may run the named canonical
lifecycle; if ownership is unresolved, the mutation path is blocked. If no
identity mapping exists, report delivery identity unprovable while keeping the
current-render visual verdict scoped to what was actually observed.

Browsers cache aggressively, and **`file://` is cached too** — reloading the tab
after editing the file frequently re-renders the *old* build. This produces the
worst class of QA error: "I fixed it, but the screenshot still shows the bug",
which sends you chasing a phantom.

Two habits remove it:

- **Prefer a cache-disabled reload or fresh context.** Append a changing query
  only when the project declares it semantically inert; preserve the original
  query/fragment and make the final evidence pass on the original exact URL.
- **Use a visible freshness anchor as a cue, never identity proof.** Check the
  version/build/generation stamp before judging content, then corroborate it
  against the release contract and runtime/manifest mapping.

The anchor has to be one you actually keep current. A stamp that is updated in
one place (say, an on-page badge) but not another (the `<title>`) creates a
second-order trap: the reader checks the *stale* one, concludes "this is the old
version", and dismisses a change that did ship. If an artifact carries a version
in more than one place, they must be written together.

### Cold entry before warm return

For an unstyled-page complaint or a change to shared route styles, have the auditor
open the exact target first through the project's authorized browser harness,
then compare a return after visiting an adjacent route. Keep the actor, data,
viewport and source identity fixed. Here "cold entry" means the target has not
inherited another feature route's styles; it does not claim every HTTP cache is cold.

**Failing case:** a shared navigation renders as plain text on direct entry, but
looks correct after another page has loaded its stylesheet. A screenshot taken
only after that visit masks the defect. CSS rules existing in the bundle, all
links appearing in the DOM, or a successful warm return cannot clear direct entry.

Record the first-entry pixels and the affected region's computed layout before
visiting another feature. Then visit the adjacent consumer, return, and compare
the same region. If styling appears only on return, inspect stylesheet ownership
and imports; after an authorized fix, rerun direct entry before the warm path.
Do not navigate around until the target looks right and preserve only that result.

**Healthy control:** direct entry already has the intended navigation, spacing and
current-item treatment, and the same relationships survive the adjacent-route
return. That supports the observed visual contract; clicks, permissions and delivery
identity retain their separate checks. Stop at the reported target and affected
shared consumers, without turning this into every-route cache testing.

Record this state from the rendered page:

```js
() => ({
  href: location.href,
  title: document.title,
  h1: document.querySelector("h1")?.textContent?.replace(/\s+/g, " ").trim() || null,
  inner: [innerWidth, innerHeight],
  outer: [outerWidth, outerHeight],
  clientWidth: document.documentElement.clientWidth,
  scrollWidth: document.documentElement.scrollWidth,
  overflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  visualViewport: visualViewport
    ? [visualViewport.width, visualViewport.height, visualViewport.scale]
    : null,
  dpr: devicePixelRatio,
  metaViewport: document.querySelector('meta[name="viewport"]')?.content || null,
})
```

Compare outerWidth, innerWidth, visualViewport, and clientWidth before blaming
CSS for blank space or mobile layout. Reset stale zoom/device emulation and
re-capture after display or scale changes. Restore the user's expected viewport
when finished.

### Separate freshness checks from performance comparisons

When the task includes loading speed, name the user-visible endpoint before measuring: for example,
the requested task's readable body, rather than a successful HTML request or an empty shell. Record
the route/action, device/browser, build identity and cache conditions with that observation. Keep
those conditions comparable across runs; for a version comparison, identify the intended build
difference explicitly. A cache-disabled freshness check is a different condition from ordinary use.

For a blank or slow first open, navigate in the real browser to the exact reported URL,
including its query and fragment. For a comparison, hold the actor, data state, access path,
and HTTP cache policy fixed unless one is the explicit change under test. If the URL opens an
item inside a list or board, time until the requested item is visible and the intended action is
usable. Record warm return separately. When the first open times out, retain the visible state
and the elapsed lower bound until which it stayed that way.

Use the browser request timeline to report separately the navigation document's response time,
the scripts and styles needed to render, and the data requests needed for the selected item.
Use their ordering and timings to narrow the delay. A healthy service endpoint confirms only
its own response. If a request category cannot be observed, leave its contribution unknown.

Inspect the whole resource path needed to reach that endpoint, including the main application and
later lazy-loaded reader resources. Retain observed transferred bytes and the browser/tool's cache
indicators when available; missing timing/cache evidence stays unknown. A warm reader resource says
nothing about whether the main application was fetched over the network. A fresh browser context
also does not establish that intermediary or server caches were cold.

Separate measured application/resource timings from total automation wall time, which can include
operator delays, polling and tool waits. Keep the first failure or timeout alongside a later success;
do not replace it with the fastest retry or infer its cause without a discriminating observation.
Stop at the measured condition: do not claim an all-cold journey or a release speedup from unlike
cache states, devices, routes or timing endpoints.

For a timed search or jump, start at the user's input or click, including debounce.
Name the exact record, occurrence and text or status the user must read. Verify
that occurrence inside the intended pane after layout settles. Check an inspected
frame or the [text range](https://developer.mozilla.org/en-US/docs/Web/API/Range/getClientRects)
against the viewport, clipping ancestors and overlays. A visible card can contain
an offscreen match. A duplicate in the results list cannot satisfy a jump into
the original. If formatting hides the match, include the action that reveals it.
If visibility is uncertain, report the last proven stage and leave the finish time unknown.

Measure the full journey on one clock. Keep sums of individual waits and overlapping
server stages separate. Check that both versions cover the same records, including a
known failure beyond the first page when relevant. If a shortcut or a saved data
source changes the work, report that combined gain with its coverage. For repeated
runs show sample size, median and spread, including slower steps. Do not generalize
the fastest case to the whole product.

Synthetic counterexample: the application script is fetched over the network, then a reader module
is served from browser cache and its body becomes readable. Report that mixed journey and its
observed body-ready time. Do not label the whole visit warm/cold or compare its reader-only time
with another visit's application startup time. If both visits instead measure the same body-ready
endpoint under matched, evidenced conditions, report that scoped comparison without requiring
unrelated performance experiments.

Timed map/canvas example: declare a five-second budget for a usable map, then record navigation
start as `t0`. Capture a frame with a timestamp on the same clock; an inspected frame at
`t0 + 4.6 s` showing the real base map or reference linework, readable labels and actual data
markers establishes an upper bound of 4.6 seconds for that visible endpoint. A shell, canvas-ready
event or markers on a blank background does not pass it. A first passing frame after the budget
cannot establish an earlier pass. Preserve the timed frame even if human inspection happens later.

Time the intended marker click separately: record click dispatch and the resulting readable detail
state, without including the auditor's screenshot-review delay. For comparisons, keep actor,
viewport, data, route and stated HTTP cache policy fixed; disabled HTTP cache does not establish
that every cache was cold. If the request timeline omits worker-fetched tiles or other assets,
leave their timing and cache contribution unknown. Stop at the named journey and conditions;
this example does not require benchmarking every session.

## 3. `file://` is not drivable by browser-extension tooling

Extension-based browser automation generally cannot navigate to `file://` URLs
(the extension has no host permission for the scheme). Headless CLI browsers
*can* open `file://`, so a local artifact is inspectable but not necessarily
*interactive* through the same channel.

When an audit needs real interaction on a local file, serve it only under
explicit isolated-diagnostic authority:

Set `preview_port` to a caller-selected available port for the owned preview.

```bash
# from the artifact's directory
python3 -m http.server "$preview_port" --bind 127.0.0.1
# Drive the selected artifact's URL under this same origin.
```

One caveat: this server is fine for pages, scripts, and images, but it does **not**
support HTTP Range requests — a page containing `<video>` can stall on it while
everything else loads (see trap 11 before concluding the player is broken).

`file://` has distinct CORS behavior, so a page that fetches anything at runtime behaves
differently under these schemes. State which scheme the evidence came from.

## 4. A headless screenshot is a viewport, not the page

`--window-size=W,H` sets the **viewport**; the screenshot is that rectangle.
Content below `H` is not captured — it is not "the full page scaled down". A tall
page screenshotted at a normal height silently drops everything past the fold,
and a section audited that way was never audited at all.

Three ways out, in order of preference:

1. **Isolate the region** — render a copy of the artifact with the other
   sections hidden, then screenshot at a normal viewport. This preserves
   realistic `vh` units and scroll containers, so what you see matches what a
   user sees.
2. **Segment** — screenshot at a normal height, scroll, repeat, and inspect the
   segments.
3. **One tall viewport** — simplest, but distorts anything sized in `vh` or any
   internal `max-height` scroll container: a panel that scrolls in reality will
   appear fully expanded, so scroll-dependent defects become invisible.

Also note anchors: navigating to `#section` does not scroll a headless capture
into view the way it does interactively. Don't assume the anchor took.

## 5. Resizing a headless window is not device emulation

A narrow `--window-size` triggers width-based media queries, which is enough to
check that a breakpoint's layout rules fire. It is **not** mobile emulation: no
device pixel ratio, no touch flags, and — critically — no check of whether the
document declares a viewport meta tag at all.

Consequence: a page can look perfect at a 390px-wide headless window and still be
unusable on a real phone, because without `<meta name="viewport">` the device
renders it at desktop width and scales it down. Width-resize testing cannot
detect that class of defect; a real emulation profile (or the bundled sweep,
which asserts the meta tag and effective-viewport agreement) can.

State which one produced your evidence. "Checked at 560px" and "checked on a
mobile profile" are different claims.

## 6. Default state hides whole categories of defect

A screenshot captures one state: loaded, idle, mouse-driven, default user
preferences. Defects living in the *other* states survive every visual pass:

| State | Defect it hides | How to surface it |
|---|---|---|
| Keyboard focus | Focus ring suppressed (`outline:none`) with no replacement — element is focusable but the user cannot see where they are | Tab through and screenshot; or audit stylesheets for `outline:none` with zero `:focus`/`:focus-visible` rules |
| Reduced-motion preference | Animation with no degraded path | Check for an `@media (prefers-reduced-motion: reduce)` block; emulate the preference |
| Narrow viewport, selected item | Only the *selected* item carries a border/background, so in a wrapped horizontal layout it becomes a raised outlier and rows stop aligning | Screenshot the narrow breakpoint *with a selection active* — the default screenshot has selection on the first item, which often hides the misalignment |
| Long-content scroll containers | Scrollbar styling that clashes with the surface; scroll affordance invisible | View at a height that forces the container to scroll |
| Hover | Hover-only affordances unreachable by keyboard/touch | Inspect the rule, not just the rendering |

The bundled sweep automates `focus-indicator-suppressed`,
`focus-indicator-default-only` and `motion-without-reduced-motion-fallback`. The
rest still need a deliberately constructed state — the point is to *know that
default-state evidence is partial* and say so, rather than reporting "audited"
after one screenshot.

For time-sensitive populated fixtures, the auditor rechecks the rendered state
mix at capture and review time, including the timestamps or expiry policy that
select it. A fixture intended to show active, waiting and unknown items may have
expired into all-unknown; that image cannot verify the intended mixed states.
Refresh timestamps only in an authorized isolated harness, then recapture and
inspect the resulting states. Preserve genuine production unknowns and report
missing state coverage when an isolated replay is unavailable. This is an
auditor-run check; the default sweep does not establish the intended state mix.

### Data-bearing Demo states

When a requested Demo promises existing business activity but the selected views
show zero or empty results, first bind the actual actor and demonstrated record:
record its identity, state and absolute transaction date. Inspect the record row
area rather than treating a no-more-data footer as an empty list, and check the
current date, status and store filters.

Select a read-only range that covers the real existing record; a relative window
such as "today" can age out of historic activity. Never seed data, create a
payment or edit timestamps solely to make a screenshot look populated.

Compare filter states from the same observation window. If underlying records
changed between captures, label that change separately instead of attributing it
to the filter.

Keep healthy empty and net-zero states intact: populated rows above a
no-more-data footer are not empty, and fully refunded gross-paid activity can
legitimately net to zero. Do not impose a permanent record-count or
nonzero-amount gate. Give distinct demonstrated records or states distinct
screenshots and evidence nodes; never mix another actor's order into the
selected record. Inspect the final delivered artifact, not only the source
image, before accepting the result.

**A note on what should not become an automated check:** a custom scrollbar, a
missing hover style, an unusual focus color — these are design choices, and
flagging them mechanically produces false positives on healthy pages. A check
earns automation only when its failure state is unambiguous (suppressed focus
with no replacement is; "uses the default scrollbar" is not). Misfiring on healthy
input trains people to ignore the whole gate, which is worse than not having it.

## 7. Mid-run state is not final state

### Establish the view and request before waiting

Before timing a load, record the selected object, active tab/read mode and the
request that this view is supposed to issue. A report tab showing “No report”
may be a healthy empty state; it does not establish that the full conversation
failed to load. Use the ordinary control for the required view, then observe its
request and rendered content. Keep no-request, failed-request and successful
empty-response observations distinct; a missing request alone does not identify
a server defect.

For a claimed in-flight screenshot, arm request observation before the action
and retain the request identity plus a common-clock ordering:
`requestStart < capture < responseEnd`. If capture spans an interval, keep that
interval inside the request interval. A screenshot during debounce, before the
request starts, is only pre-request evidence. If the response wins the race,
retain the settled result and leave the in-flight state unverified; use an
authorized isolated delay only as diagnostic evidence, not as the live journey.
Inspect both the captured state and the settled content; neither replaces the
other when a stale-result transition is the behavior under test.

When a multi-step process is running (a batch sweep, a sync, a queued render),
reading its state file or its output directory *while it runs* shows whichever
items it has reached so far. Items not yet processed look identical to items that
were processed and found empty.

Before concluding "these were skipped / found nothing", wait for the process to
exit and check its exit status. "Not reached yet" and "no result" are
indistinguishable from the outside, and reporting the former as the latter is a
fabricated negative.

### Bind parallel responses to the action

When one gesture queries several sources through one endpoint, arm the wait
before the gesture and match the request that serves the active view. Match the
origin, method, path and distinguishing query or body fields. Include the
submitted term, source mode or selected object when they determine the result.
Read back the rendered outcome for that view and identity.

For a known matching item, exercise the case where an auxiliary search returns
HTTP 200 with an empty list before the active search returns the item. The wait
must stay open for the active search. Use an empty response from the active
source to verify the real empty case. If the active request cannot be
identified, leave that response assertion unverified and inspect the view
before judging the application.

### Background screenshot failure does not establish a page failure

When a screenshot times out or a hidden native-window capture is blank, the
executing auditor first checks control of the same target, its URL, viewport,
device scale and visibility through the current harness. Keep the failed capture
and its parameters. A readable DOM alone is not visual acceptance; a blank native
window capture alone does not establish that the page rendered blank.

Within that owned target, use the harness's documented screenshot operation and,
when it fails, a bounded supported raw capture such as CDP
`Page.captureScreenshot`. Inspect the resulting pixels and the affected business
state. If the driver changed viewport/emulation, compare against its recorded
baseline and restore only its own settings when authorized; do not prescribe a
blanket device-metrics reset. If capture still fails, keep visual acceptance
unverified and continue independent work. Do not raise a window, send global
input, change permissions or upgrade the browser as an automatic recovery. A
background-only instruction excludes foreground recovery. Later successful
capture proves that path works now, not the unique cause of the earlier failure.

### Check layout and selection during a pending response

In an isolated browser regression, reproduce the user's starting viewport,
scroll position, and selected object. Hold only the next view's relevant
request before switching the date, object, or view. Once the new selection is
visible and the request is pending, check the scroll position or anchor,
selection, and which content is shown against the expected interaction.
For example, stable date navigation can keep the review position and selected
variant while displaying the new date's loading state.

Release the request in test cleanup even if the pending assertion fails. On a
passing run, check the same layout and selection again after the response and
verify that the result belongs to the new selection. Report the viewports and
the two observed states. Keep the isolated delay as regression evidence, and
use the live journey for any claim about production behavior or speed.

## 8. A hidden tab defers media loads — the request is never sent

Driving a tab through extension tooling usually means the tab is **not visible**
(`document.visibilityState === "hidden"`): the window is behind others, minimized,
or belongs to a browser instance that is not frontmost. Chrome defers `<video>` /
`<audio>` loading in hidden tabs — the media request is **never issued at all**.

The signature is distinctive, and reads exactly like a broken player if you don't
know it: `video.networkState = 2` (LOADING) forever, `readyState = 0`,
`video.error = null`, the request **absent from the network log** — while a
page-context `fetch()` of the same URL succeeds instantly. Every component of the
stack is healthy; the scheduler simply hasn't started the load.

Order of investigation: check `document.visibilityState` **first**, before any
server-side or codec theory. If it is `hidden`, verify media in a context actually
observed as visible. Headless mode alone does not establish visibility: a headless
Chrome page can become hidden and defer animation frames too. For an owned,
isolated Chromium CDP target, supported focus emulation
(`Emulation.setFocusEmulationEnabled`, `enabled: true`) can restore its active
state when the current task permits that emulation. Use `Page.bringToFront` only
when foreground operation of that exact target is authorized; target ownership
alone does not authorize it. Read visibility and actual frame/state progress
again before judging the product. Record visibility before
the action and at the settled observation; an unfinished hidden capture is not
evidence that an animation is stuck. While escaping, OS-level
scripting (e.g. AppleScript's application object) may not see the automation
window at all when it belongs to another profile/instance — don't burn rounds
trying to raise it; and per trap 9, don't verify the escape under virtual time.

### Verify polling stops in a genuinely hidden page

Focus emulation remains useful for the media check above; it cannot prove a
hidden-page polling policy. When the product contract says to pause queries while
hidden, the executing auditor follows this **READ-DO** sequence in an isolated
or explicitly authorized owned target, using the existing request observer:

1. Record the target, selected view, original visibility/emulation state and
   visible-resume behavior from the current product contract. Read the actual
   query eligibility and next-due state, including cache freshness, backoff and
   pending work; the nominal interval alone does not establish a query is due.
   Define the counter/filter and its layer: logical poll/query invocation or
   browser network request start. Server logs establish arrivals only.
   Cache/deduplication can hide logical work from the network; zero network
   starts does not prove zero logical queries. Retain request identities so
   earlier completions are not counted as new starts.
2. Observe an eligible query through the original scheduling chain while the
   page is visible, at the same observation layer. Record its due/eligibility
   state, timestamps and positive start delta as the healthy control. A control
   that never reaches that layer cannot establish a hidden-policy pass.
3. Disable focus emulation for this target through the current harness; for an
   isolated Chromium CDP target, use `Emulation.setFocusEmulationEnabled` with
   `enabled: false`. Make the page genuinely hidden through an authorized tab or
   window action, then corroborate the harness's target state with the page's
   unmodified `document.visibilityState` and `document.hidden`. Overriding either
   property or dispatching a synthetic visibility event is replay evidence only.
4. At the confirmed hidden boundary, record real time, the counter and the
   actual eligibility/next-due state. Within a bounded window, establish either
   an eligible opportunity reaching the **original polling timer/trigger** and
   being suppressed for hidden state, or the product's hidden handler actually
   canceling that armed timer/trigger. Bind cancellation evidence to the original
   scheduled work and its pre-cancellation due point; a declaration that it
   stopped is insufficient. Verified cancellation is the alternative to an
   eligible callback: do not require waiting for its former due point or keeping
   polling callbacks running. Require zero new starts at the contracted layer
   while hidden; a forbidden start fails that claim. An independent heartbeat
   or advancing clock does not prove that the polling chain could run. Without
   verified product cancellation, if the actual due point was not reached,
   other eligibility conditions prevented work, or
   the polling chain was suspended, report **unverified**, even with zero
   starts. Extend only within the declared budget; do not change due times,
   clear caches, release pending work or force a query to create an opportunity.
5. Return the same page to visible and observe recovery according to the
   original product contract. Do not require an immediate refresh or invent a
   new interval. Keep an unconfirmed original request unconfirmed; do not resend
   it to obtain cleaner evidence.
6. Restore only this audit's changed settings/state and retain the visible
   control, visibility transitions, times, eligibility/next-due state, original
   scheduling or cancellation evidence, counter layer and deltas. Report
   real-target, isolated diagnostic and synthetic replay evidence
   separately; a replay cannot certify the live hidden-page behavior.

This is an auditor-run acceptance check; the layout sweep does not enforce it.
If the harness cannot establish real hiding and the relevant scheduling or
cancellation evidence, report the gap. Do not close the user's production
browser or alter network settings to manufacture the condition.

### Verify background-tab work survives real throttling and paused BeginMainFrame

- **Headless tab switches produce a false green on timer throttling.** In headless
  Chromium, activating another tab (`chrome.tabs.update(..., { active: true })` or
  opening a second tab) often leaves `document.hidden === false` and does **not**
  trigger Chromium's 1s / 60s Intensive Wake Up Throttling. Overriding
  `Object.defineProperty(document, 'hidden', ...)` only fakes JS property reads
  and still leaves background timers unthrottled. To falsify content-script timer
  throttling deterministically, wrap `globalThis.setTimeout` in an isolated test
  harness to clamp delays (e.g., 60s) and assert the out-of-band scheduler (such
  as a Manifest V3 service-worker port, including bounded reconnect/replay across
  MV3's ~5-minute port disconnect and proactive rotation) still wakes on time.
- **Hidden-tab paused `BeginMainFrame` breaks scroll-driven lazy loading.** In a
  genuinely hidden tab, Blink pauses or throttles `BeginMainFrame`, which can
  defer native `scroll` events after programmatic `scrollTop`/`scrollTo` updates
  and stretch wake intervals past fixed poll deadlines. Infinite-scroll or history
  pagination loops and their settle checks must re-read the settled DOM snapshot
  after waking near a deadline rather than assuming programmatic scroll always
  fires a native `scroll` event immediately while hidden.

### Long commands through a terminal can be truncated

When a selected browser harness accepts JSONL, drive it from a file through
non-TTY stdin rather than pasting long command lines into an interactive PTY.
Truncation, altered fields or terminal overflow are harness failures; they do
not prove that a button or camera failed. Preserve the complete input and its
paired response. Do not assume a portable terminal byte limit.
Keep command/response traces in private scratch; apply the Skill's existing
redaction contract before sharing a derivative.

The Node helper [journey_input.mjs](../scripts/journey_input.mjs) feeds complete
JSON objects to the existing authorized adapter, serially, and stops on parsing,
adapter or evidence-recording errors. It opens no browser, executes no commands
itself and grants no action authority. The adapter must check protocol errors
and required observations and throw before a later dependent action can run.

```js
import { runJsonlJourney } from '<resolved-skill-root>/scripts/journey_input.mjs';
// dispatch and saveEvidence belong to the already-selected browser harness.
await runJsonlJourney(process.stdin, dispatch, saveEvidence);
```

Run that harness as `node "$journey_harness" < "$journey_steps"`, with both
variables set to the owned harness and private JSONL file, through a
non-TTY command runner. A zero-step result is empty coverage, not a passed journey.

### Lazy images can move after you scroll

For a long reader, wait for the target image to be attached, scroll its message
into view, then wait for `complete && naturalWidth > 0` before calling `decode()`.
Waiting for visibility before scrolling can time out on healthy deferred media;
decoding before its lazy request starts can raise `EncodingError`.

After decoding, re-position the message: neighboring lazy images can change its
vertical position after the first scroll. Check the final geometry, capture,
and inspect the whole image together with its message identity, speaker/time
and uncertainty notice. A loaded image or passing bounds assertion cannot
substitute for that inspected frame. If the group cannot fit, use overlapping
normal-viewport captures that preserve the association.

Trigger the actual enlargement control and bind the resulting request bytes to
the selected image. Enlarging a thumbnail does not establish that the original
was obtained. Preserve visible thumbnail/original-unverified/low-confidence
labels; an image description is not a verified fact about its contents.

### Horizontal PRE reading needs a fresh input target

For a horizontally overflowing `<pre>`, the auditor brings the intended block
into view and measures its current bounding rectangle immediately before input.
Check `elementFromPoint` at the wheel position: the hit must be that block or a
child whose closest `<pre>` is the intended block. If it hits an image or another
block, stop input and re-target. That observation proves a miss; it does not
establish lazy loading or any other cause of the position change.

After scrolling, re-rendering or layout changes, discard the old coordinates
and repeat the geometry and hit check. Use normal horizontal wheel input, then
read back movement and inspect the visible text at the start, middle and end
of the affected block. A blank screenshot does not count as a read position;
reacquire an inspected frame or keep that position unverified. Observe offsets;
do not assign `scrollLeft` or `currentTime`, or change CSS to stage a result.
This is a journey-specific auditor check, not an automatic sweep verdict.

### Nested vertical lists use the same fresh input-target check

Apply the geometry and hit check above to the intended list and its actual
scroll owner; the `closest <pre>` predicate remains specific to PRE reading.
Record the list and relevant scrolling ancestors' `scrollTop`, `scrollHeight`
and `clientHeight` before and after ordinary vertical wheel input at an explicit
in-bounds point. A hit inside the list does not prove that this scroll owner
moved: a nested child or the page can receive the movement instead. Discard old
coordinates after scrolling or layout changes and inspect the reached content.

For an attempt that should move the list within its range, a successful tool
receipt with unchanged offsets leaves the input unverified. It does not prove
that a bottom control disappeared, nor establish a bottom-state test: the actual
owner's offsets must establish the reached position. Re-target from fresh
geometry, retry ordinary input and read back the result before judging that
state. If a retry changes both the pointer position and wheel delta, its success
does not isolate hover or delta size as the cause. Observe offsets; do not assign
`scrollTop` to stage the journey.

### Separate viewport movement from layout movement

For confirmation transitions and moving click targets, compare observations in
the same coordinate system. Record the pointer's viewport position, target
identity, bounding rectangle, document scroll offset, relevant scrolling ancestor
offsets and whether entrance transforms have settled. Compare like states after
natural settling; do not change CSS to manufacture stability. Inspect intermediate
frames separately when the transition itself can affect input.

Synthetic coordinate example: an ordinary document-flow control has `rect.y = 620`
at `scrollY = 180`, then `rect.y = 580` at `scrollY = 220`. Its document position
can be compared using `rect.y + scrollY`; compute it from these samples rather
than treating the viewport delta as evidence of a layout collapse. It is not a universal
correction for nested scrollers, fixed or sticky elements, or transformed targets;
identify their scroll owner and positioning behavior before selecting a reference
frame. A small residual while an entrance transform is still running is likewise
not enough to diagnose layout movement.

Keep cause and interaction consequence separate: scrolling or animation may still
replace the hit target under a stationary pointer. Check that risk in viewport
coordinates using the [confirmation-transition journey](journey-and-page-contracts.md#action-targets-after-confirmation),
even when stable document geometry rules out a layout defect. Stop diagnosis when
the comparable observations identify the cause, or report it as unknown if the
needed frame or scroll evidence is unavailable.

### Wheel requests are not browser-received wheel events

When judging wheel-driven pan or zoom sensitivity, reuse the fresh geometry and
hit-target checks above for the intended pan/zoom surface; the `closest <pre>`
predicate applies only to PRE reading. Observe the event stream **at the browser's actual target**. Record
received `deltaX`, `deltaY`, `deltaMode`, modifier keys and event count alongside
camera/scroll state before and after. A harness request can be scaled or split
before delivery; its requested delta is not the denominator for product gain.
For example, a request of 40 units, a received pixel delta of 80 and a camera
movement of −80 do not establish doubled product sensitivity.

Compare against the product's declared transform, including sign, gain, bounds,
zoom level and any inertia settling; one-to-one movement is not universal.
Keep line/page deltas distinct from pixel deltas rather than assuming a unit
conversion. Include zero input and a known ordinary gesture as controls. For
anchored zoom, compare the content point under the pointer as well as scale.
If received events cannot be observed, leave the sensitivity cause unverified;
do not alter product gain to compensate for the driving harness. The gesture
recipe in [Embedded Readers And Semantic Zoom](journey-and-page-contracts.md#embedded-readers-and-semantic-zoom)
owns the separate physical-trackpad evidence boundary.

### Mobile secondary views must preserve live access to persistent navigation

Passing contrast, overflow, and touch-target checks on a mobile home/list screen
does not prove the interactive journey works. Secondary views, full-screen
readers, and drawers routinely trap narrow viewports (`390×844`, `320×568`) via
two stacked defects that static screenshots hide: a `position: fixed` overlay
physically covering the top navigation bar, and background-isolation code
marking the persistent navigation slot `inert` or `aria-hidden="true"`.

After clicking from a list/home view into a secondary view or reader on a narrow
viewport, verify all three properties on the persistent navigation/exit control
before calling the flow green:

1. **Hit-target check**: `document.elementFromPoint(cx, cy)` at the control's
   visible center resolves to the control itself (or its descendant), not a
   fixed backdrop or reader container.
2. **Interactivity check**: neither the control nor any ancestor carries
   `inert` or `aria-hidden="true"`.
3. **Behavioral exit**: clicking the control actually opens the navigation
   drawer/menu or returns cleanly to the prior view with zero console/page
   errors.

## 9. Virtual time fast-forwards timers, not I/O

`--virtual-time-budget=N` makes `setTimeout`-based test scripts complete
instantly — and starves everything that needs **wall-clock** time: network
transfers, disk reads, media buffering. An injected probe that waits 3 virtual
seconds and then reads `video.readyState` gets `0` on a perfectly healthy video,
because zero real milliseconds of buffering have happened. That is a fabricated
negative, produced by the harness (one real session shipped exactly this wrong
verdict before catching it interactively).

Rule of thumb: **virtual time for DOM-and-interaction assertions** (clicks,
dialog open/close, class toggles, counters, `src` swaps — all synchronous or
timer-driven); **real time and a visible context for anything that loads**
(media readiness, lazy images, network-dependent states).

## 10. `--dump-dom` captures at load, not after your injected test

Headless `--dump-dom` serializes the DOM when the page finishes loading. An
injected async test that runs after a delay and writes its verdict later (a
common pattern: `document.title = "RESULT:" + JSON.stringify(state)`) finishes
*after* the dump — so the dump contains the test's **source code**, and a grep
for the marker happily matches the marker inside your own `<script>` text. The
output looks like a result and is nothing of the sort.

Choose the observation method using trap 9's rule: a virtual-time budget (DOM-only
tests), or arranging the test to finish inside the load window (real-time tests —
lazy-loading assets conveniently extend it). And make the grep match something
only the **executed** result can contain — `RESULT:{"` with the opening brace —
never the bare marker that the source also contains.

Used correctly this title-encoding pattern is the cheapest interaction probe
available without a debugging protocol: inject script → perform interactions →
assert on **state** (`dialog.open`, counter text, `src` changed — a dispatched
click alone proves nothing, per trap 1) → encode the assertion results into
`document.title` → dump and grep the marker-plus-brace.

For Playwright on macOS, use **Chrome for Testing** or Playwright's bundled
Chromium for one-shot automation. Regular `/Applications/Google Chrome.app`
creates a per-launch `code_sign_clone`; if the process is terminated before
`browser.close()`, that clone remains. The bundled resolver never silently falls
back to regular Chrome: `CHROME_PATH` is explicit, and regular Chrome also needs
`FRONTEND_VISUAL_QA_ALLOW_CLONING_CHROME=1`. Do not add
`--disable-features=MacAppCodeSignClone` to Playwright launch args: Chrome keeps
only the last `--disable-features` value, so this can replace Playwright's own
list. Prefer a non-cloning executable and still close the browser in `finally`
with a hard timeout.

For a direct Chrome CLI command, pass
`--disable-features=MacAppCodeSignClone`: every launch otherwise copies the
Chrome app into a temporary directory, and a Chrome that gets killed leaves the
copy behind. Avoid `--user-data-dir` on a one-shot `--dump-dom`: with it,
headless Chrome 154 can print the complete dump and then keep running. If a
profile is unavoidable, read the output until it contains `</html>`, then stop
Chrome, with a timeout.

## 11. A media stall may be the test server: Range support × moov position

MP4s whose `moov` atom sits at the **tail** (common for phone recordings and
editor exports) require byte-range access before metadata can be read. Browser
media stacks fetch them with Range requests; `python3 -m http.server` — the very
server trap 3 recommends — **ignores Range and returns 200 with the whole
body**, and the media element stalls at `readyState 0` indefinitely. Meanwhile
`fetch()` with a bounded Range header "succeeds" (the server just ignores the
header), and a full GET downloads fine — every probe short of the media stack
itself says the server is healthy. The page gets blamed; nothing on the page is
wrong.

Set `media_url` to the exact media request URL and probe a GET response:

```bash
curl -sS -D - -o /dev/null -H 'Range: bytes=0-100' "$media_url"
```

Check the actual response status and `Content-Range`: `206` with the requested
range demonstrates partial delivery; `200` means this request returned the full
representation. Other statuses or an unexpected range leave support unconfirmed.
Do not use `curl -I` for this verdict: servers ignore Range on non-GET methods
under [RFC 9110 §14.2](https://www.rfc-editor.org/rfc/rfc9110.html#section-14.2).
Then locate `moov` vs `mdat` byte offsets in the file; tail-moov without partial
delivery can delay playback and is not proof that every browser will stall.
Escapes: a range-capable static server (many exist; verify with the same
curl — expect `206` and a `Content-Range`), or `file://` for pure rendering
checks (native random access, no server), or serving faststart-remuxed copies.
Keep the original files untouched; remux copies are a serving concern, not an
asset edit.

### Native PDF: original bytes and painted pages are separate evidence

When testing a PDF link, arm the popup and actual clicked-request response
observers before the click; use the selected link's resolved URL rather than a
guessed attachment path. Bind the response to the intended original's identity,
status, byte length, `%PDF-` signature and SHA. Separately inspect a screenshot
showing painted document content, its visible title and page count. An embed,
toolbar or gray viewer shell alone proves no readable page.

For an isolated Playwright Chromium check, the full browser launched with
`chromium.launch({headless: true, channel: 'chromium'})` has rendered the native
viewer where the default headless shell stalled. Record the actual executable
and launch mode; do not turn a harness timeout into a serving defect. Use bounded
`response.finished()` and paint observation rather than waiting indefinitely
for the viewer's `load` event. This check does not certify another browser or
the user's visible OS/browser chrome.

Native PDF navigation can expose viewer HTML through `response.body()` even
after HTTP 200 and completion: a 345-byte shell has been observed while the
original PDF was megabytes. Inspect the returned content before comparing its
hash; shell bytes neither prove a corrupt original nor establish its identity.
If that ambiguity remains, an authorized diagnostic context can capture the
exact clicked GET with `route.fetch()`, inspect that upstream body, and fulfill
with the unmodified upstream response. Keep this byte proof distinct from an
ordinary direct-click screenshot, since interception changes the driving path.
Keep read-only probes GET-only and close their own browser/resources.

Stop at the named representative's byte identity and visible reading result.
Neither proves every page's extraction fidelity, OCR, chart understanding or
availability of missing originals; retain the reader's partial/missing notices.

## 12. Calibrate capture and inspect the minimum surface

Capture the whole visible composition before zooming into a local defect. Then
inspect the affected component and at least one relevant responsive width.
Include lower sections for long pages; a clean hero does not validate the rest.

Open every screenshot with an image viewer and record what you saw. Use DOM
geometry to explain a visible problem, not to replace visual judgment.

**Calibrate the instrument before you trust it — a capture can both invent a
defect and hide one.** A screenshot is not a neutral window onto the page: pixel
evidence is notoriously noisy from anti-aliasing, sub-pixel positioning and font
smoothing, and a frame captured at a different device scale factor than the
viewport it claims to represent will crop or letterbox what you see.

- **Before attributing clipping to the capture, inspect the text's actual
  clipping and paint boundaries.** The auditor uses browser inspection and an
  opened capture to distinguish these observations:
  - **Complete text:** inspect the expected string and rendered text fragments
    (`Range.getClientRects()` or SVG text geometry), including transforms. DOM
    text presence alone does not prove that every character paints.
  - **Within boundaries:** compare those fragments with the viewport and every
    applicable ancestor's clipping area: `overflow-x/y`, legacy `clip`,
    `clip-path`, masks and SVG viewports. A page with no horizontal overflow can
    still crop a label inside a smaller SVG or card. When that crop removes
    required characters, report a product defect even if the entire text box
    lies inside the browser window. Intentional ellipsis or a scroll window
    needs its own reading/expansion journey, not an automatic clipping failure.
  - **Actually readable:** inspect the painted label for markers, paths, other
    text or overlays covering characters. Full text inside every boundary is
    still insufficient. Hit testing can corroborate ordinary overlays; SVG
    graphics with `pointer-events:none` can cover glyphs without winning a hit
    test. Do not call the label legible from geometry or hit testing alone.
  - **Capture calibration:** compare image dimensions/device scale with the
    claimed viewport, then re-capture the same settled state with the intended
    engine and fonts when the image and browser observation disagree. Attribute
    the defect to capture only with evidence of that discrepancy; a fitting
    page or bounding box cannot establish it. Keep an unresolved discrepancy
    unverified rather than dismissing the visible crop.
- **Pin the scale factor** (`--force-device-scale-factor=1`) so the captured
  frame and the CSS viewport agree, and capture only after fonts have loaded and
  animation/network have settled; those are the standard sources of diff noise.
- **A false pass is the worse failure, so the engine you capture with must be the
  engine the reader will view in.** Headless rendering follows standardized
  software paths while headed rendering uses host GPU and OS font hinting, so
  subtle layout shift, font substitution, z-index and animation defects are
  exactly the class headless most reliably *hides*. Never accept a thumbnailer or
  preview renderer whose layout engine differs from the target application as
  evidence — a green check on the wrong engine manufactures confidence, which is
  worse than having run no check at all.

Check at minimum:

- macro hierarchy, balance, density, repeated context, and page-type fit;
- type family, size, weight, line height, tracking, column width, and semantic
  line breaks;
- computed body/key-heading typography, relevant control/text-column/rail
  widths, and the smallest important text when DOM evidence is available;
- wrapped controls, clipped content, unexpected overflow, competing scroll
  owners, sticky overlap, dense data-driven collisions, and same-row alignment;
- image load, crop, natural/display ratio, focal point, and overlay collisions;
- mobile preservation of identity, status, decision fields, and primary action;
- status-semantic density on list/queue pages: alarm-toned chips repeated across
  rows, one global fact re-rendered per row, and unlabeled numeric/graphic cells
  (contract details in the journey/page-contract reference);
- keyboard focus visibility, focus obstruction, and target size/spacing when
  accessibility is in scope. A default screenshot cannot show this: an element
  can pass "is it focusable" and still leave the user lost, because a global
  `outline:none` suppressed the ring and nothing replaced it. The sweep reports
  `focus-indicator-suppressed` (error) and `focus-indicator-default-only`
  (warning); confirm visually that the focus state is also distinguishable from
  the *selected* and *hover* states, which a stylesheet audit cannot judge;
- motion that ignores user preference — the sweep reports
  `motion-without-reduced-motion-fallback` when the page animates but declares no
  `@media (prefers-reduced-motion: reduce)`. Degrading means keeping the end
  state and dropping the travel (keep the highlight, drop the flash), not
  removing the feedback;
- states that only exist off the default path: a wrapped narrow-viewport row
  screenshotted *with a selection active*, a scroll container at a height that
  actually scrolls, an expanded/error/empty variant. Default-state evidence is
  partial evidence — say which states the report covers;
- parity with the named reference and the project's tokens/assets before
  applying generic taste rules.

## 13. Container-level horizontal overflow and sibling overlap

Passing a document-level check (`document.documentElement.scrollWidth <= document.documentElement.clientWidth`)
does not prove that internal flex or grid toolbars are free of clipping or
sibling overlap. For example, `flex-wrap: nowrap` paired with a mismatched
`@container` or viewport breakpoint can silently collide controls inside a panel
without triggering page horizontal scroll.

Explicitly assert container overflow (`container.scrollWidth <= container.clientWidth`)
and sibling separation (`leftBox.right + gap <= rightBox.left`, where `gap` is
the minimum intended separation) on dense toolbars across both desktop
(`1440px`) and tablet/narrow-desktop (`1024px`) viewports. Inspect the opened
screenshot alongside the DOM geometry rather than trusting the document scroll
width alone.

## 14. Async layout-settle and observer reconnect races in Playwright assertions

Never compare two sequential `await locator.boundingBox()` calls immediately
after a state change, filter reset, or viewport resize: transient reflow
between the two awaits produces false overlap or drift flakes. Sample
co-dependent geometry together inside a single polling snapshot until settled:

```ts
await expect
  .poll(async () => {
    const [leftBox, rightBox] = await Promise.all([
      left.boundingBox(),
      right.boundingBox(),
    ]);
    return Boolean(leftBox && rightBox && leftBox.right + gap <= rightBox.left);
  })
  .toBe(true);
```

Likewise, when testing infinite scroll or lazy pagination after a filter or
query reset, await the re-attached `IntersectionObserver` or settled sentinel
state before dispatching the next scroll step; scrolling while the previous
observer is still detaching drops the trigger and looks like broken pagination.
