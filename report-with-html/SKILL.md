---
name: report-with-html
description: >-
  Produces standalone reader-facing HTML reports/dashboards and review workbenches — evidence-backed,
  browser-verified. Use for a visual HTML report or requests for “可视化报告”“图表报告” or a
  standalone HTML dashboard; load data-visualization-discipline before charts. Not for product UI,
  chat or Markdown unless asked to become a report, or PowerPoint.
---

# report-with-html

Create a reader-facing HTML artifact whose information architecture follows the
reader's question—not the author's implementation checklist.

## Trigger boundary

Use this skill when the requested artifact is itself a visual HTML report or
interactive information tool. Typical outputs include:

- a system, architecture, journey, causal, decision, comparison, or gap view;
- a client-facing data report or one-pager;
- a data/archive browser or review workbench;
- an explicitly requested HTML/web presentation.

**If the user asks for a “可视化报告”“图表报告” or a standalone HTML dashboard,
load this skill even when the request also sounds like frontend design. Load
`data-visualization-discipline` before designing any chart. Product UI and React/
Vue dashboards stay with their product design-system owner; this skill owns only
the standalone HTML report artifact.**

Do not trigger it for a normal status reply, generic review, code diff, issue list,
or Markdown document. Those tasks may be reported in chat unless the user explicitly
asks to turn the result into a visual HTML artifact.

For restoring or hosting an existing HTML page without changing its content,
take [Existing HTML restoration](references/local-http-preview.md#existing-html-restoration)
and stop after its delivery checks. This transport-only route does not enter the
new-report design, masked-render or reader-review workflow below. If the request
also changes the report's conclusions, layout or interactions, use the applicable
authoring/maintenance workflow for those changes.

For a local report that needs HTTP preview, use
`references/local-http-preview.md` and its bundled `scripts/preview_report.py`.
Serve only the reviewed explicit file
snapshot; verify its HTTP readiness and rendered content/action in the permitted
browser.

For a course/archive browser, use the [hierarchical reader](references/archive-reader.md)
and its reusable builder/PDF adapter. Preserve current source navigation, historical
nodes and stable material IDs; verify lesson resources, actual PDF pages and media
play/seek through the existing source-owned asset server.

For bookmark, annotation or passage readers, follow
[reading-surface disclosure](references/reading-surface-disclosure.md).

The default delivery is the verified HTML opened in a browser. A PNG is a QA artifact
and is delivered only when the user asks for an image. If the user needs editable
PowerPoint, finish and verify the HTML first, then use `deck-creator` (Route C).

When the delivered HTML will be hosted inside a sandboxed share container
(`<iframe sandbox="allow-scripts">` without `allow-same-origin`, or a host-enforced
strict-CSP share route), keep the artifact sandbox-portable: inline all data bundles
with zero external `<script src>`, zero local filesystem paths (`/Users/`, `file://`),
no reliance on `localStorage`, `sessionStorage`, `document.cookie`, or same-origin
`fetch()` (which fail under an opaque `null` origin), readable body text (`≥13px`),
`object-fit: contain` for portrait media, and any host-required provenance JSON block;
run the host's share linter before publication. Under strict HTTP security headers
(such as Helmet defaults), enforce three additional hosting contracts: (1) host
media endpoints serving opaque-origin `srcDoc` frames must emit
`Cross-Origin-Resource-Policy: cross-origin` (with the wrapper resolving root-relative
media paths against `window.location.origin`), or browsers fail image loads with
`ERR_BLOCKED_BY_RESPONSE.NotSameOrigin`; (2) if the page opens scans or attachments in
new tabs (`target="_blank"`) while the host emits `Cross-Origin-Opener-Policy: same-origin`,
add `allow-popups allow-popups-to-escape-sandbox` to the iframe `sandbox` while
continuing to omit `allow-same-origin` — otherwise Chromium aborts popups to
`chrome-error://chromewebdata/`; (3) place per-request signed media URLs and page data
inside `<script type="application/json" id="...">` while keeping executable `<script>`
blocks free of inline `on*=` handlers and byte-immutable so static CSP `'sha256-...'`
hashes stay valid without loosening to `'unsafe-inline'`. When one source pack serves
both clean print/PDF delivery and internal review, keep the printable pages
self-contained and isolate reviewer notes and full-page source scans inside non-print
interactive drawers (`@media print` hidden).

## SSOT map

**Visualization judgment lives in another skill — load it before designing any chart or
geometry.** `data-visualization-discipline:data-visualization-discipline` owns which form
fits the content, which chart type and summary statistic to use, whether segments may be
aggregated, how many categorical colors are allowed, cross-view color identity, table
discipline, the antipattern list, and the pre-delivery self-check gate. This skill does not
restate those rules; a second copy would drift. This skill owns the report page itself:
register calibration, the component shelf, the approved corpus, page order, the decision-card
contract, interaction contracts, and browser verification.

- Reader-facing principles, content boundary, decision-card contract, accessibility:
  `references/design-principles.md`
- **Layout density (铺满画布 / 消灭空洞), page order as narrative rhythm, the HTML table
  micro-spec, and form → component implementation:** `references/visualization-patterns.md`.
  **Not conditional on having already chosen a form** — most of it applies to every page
  regardless of what you draw.
- Skill, agent-workflow, or rule-system audit workbenches (3-layer causal replay,
  paper-vs-enforced rule ledger, and inline source drawer):
  [Rule-Trace and Inline-Source Review Workbench](references/visualization-patterns.md#rule-trace-and-inline-source-review-workbench).
- Approved corpus and register calibration:
  `references/approved-examples.md`
- Reusable interactions and their keyboard contracts:
  `references/interaction-components.md`
- Parameter exploration, selected-record follow-up and recoverable workbench state:
  `references/interactive-analysis.md`. Load before authoring those interactions;
  keep static reports on the ordinary path.
- Numbered hover/focus source previews and original-content adapters:
  `references/citation-source-preview.md` (candidate/pilot; load when citations use previews).
- Photos, screenshots and explanatory diagrams: `references/visual-evidence.md`.
  Load before authoring when objects, physical choices, visual defects or relationships
  need to be seen; do not wait until images have already been selected.
- Long-lived/generated-page maintenance:
  `references/long-lived-report-maintenance.md`
- Version-comparison reading order, paired evidence and full-text inspection:
  `references/version-comparison-reading.md`. Load when the page explains what
  changed between editions; keep source interpretation separate from presentation.
- Fresh-context review payload:
  `references/independent-review-prompt.md`
- Warm-paper starter implementation:
  `assets/report-template.html`

**Read these before authoring** — the principles, the patterns file, the closest
approved example, and `data-visualization-discipline`. The rest are activated by what the
artifact actually contains.

Do not let "read only what's activated" decide the required sources above. That filter operates over needs
you already know you have, so it is structurally unable to surface *a step you don't know
exists* — and it hands the skip a legitimate-sounding rationale, which is worse than forgetting.
These are the sources that tell you which steps exist.

## Product contract

### Reader and evidence first

Write down the audience, the decision or understanding the page must enable, and the
authoritative sources before choosing components. Retrieve current facts during this
session. Every number needs a unit, date/window, and traceable source; unknown values
stay unknown.

Screen copy may contain a factual takeaway when the same page visibly supports it
with data, mechanism, or primary evidence. Remove unsupported value judgments,
slogans, maxims, superlatives, and unproven causal claims. A grep pattern such as
`不是.*是` only surfaces *candidates*; its presence alone is never a failure. Judge each
candidate with the test in `design-principles.md` §3 — delete the sentence, and ask
whether the reader loses a fact they could have checked on this page, or only an opinion.
The first stays, the second goes.

Use complete, audience-readable language. Internal codes, private shorthand, naked
algorithm scores, and unexplained abbreviations do not belong on the page.

### Let the question choose the skeleton

- “How does it work?” → journey, architecture, or mechanism.
- “What should we decide?” → options, trade-offs, decisive unknowns, recommendation.
- “Why did it happen?” → timestamped causal chain plus falsifying evidence.
- “Which is better?” → entities × criteria on a common baseline.
- “Let me inspect this collection.” → list/detail, search/filter, state, provenance,
  deep links, and review-output return path.

Implementation state is a badge on that skeleton, not the skeleton itself. A missing
dependency, unverified result, or unknown must remain visible.

For technical selection or purchase comparisons, use the concrete-plan reading order
in `references/visualization-patterns.md` before arranging sections. Distinguish choosing
what to investigate next from authorizing a purchase or deployment. For auditing a Skill,
agent workflow, or rule system, follow
[Rule-Trace and Inline-Source Review Workbench](references/visualization-patterns.md#rule-trace-and-inline-source-review-workbench)
instead of an abstract box diagram with bare filenames.

### Geometry and real evidence

Follow `data-visualization-discipline` for quantitative encoding, chart form,
color, statistics, and table discipline; do not restate those rules here. For UI
or visual-product review, real screenshots are the primary evidence: crop the
exact defect with enough surrounding context and keep before/after crops
identical.

Use an installed mature charting capability or the current project's declared
chart stack for statistical charts. If neither exists, research and select a
maintained library before implementing; do not hand-build a chart engine.

**Media walls and thumbnail grids encode data, not decoration.** When a page
renders per-item thumbnails, covers, or visual cards inside category or ratio
buckets, bind every tile to its own verified, entity-scoped asset. Never
backfill missing assets by cycling a placeholder pool or borrowing visuals from
another category or entity — readers visually count thumbnails as ground truth.
When an original asset is unavailable, render an explicit neutral missing-asset
text tile (or mark the exact provenance boundary) instead of substituting a
lookalike image.

**Concept mockups before coding novel visual structures.** When a requested
layout has no established template (for example, a target-vs-actual proportional
rail or custom multi-stage visual diagram), present 2–4 lightweight visual
concept options for user selection before writing HTML/CSS. Once the user
approves a layout option, lock its geometry and visual styling on subsequent
data or accuracy fixes unless layout changes are explicitly requested.

### Interaction and accessibility

For calculators or workbenches that continue from the reader's parameters or
selection, load `references/interactive-analysis.md` before implementing controls,
state recovery or the return to the conversation. Keep context preparation,
state saving and an explicit message send distinct; use a manual handoff in a
standalone browser. For interactive media-triage or sequence-reordering
workbenches, keep every cited media item playable in place with full
speaker-distinguished transcripts, prevent scroll-to-top jumps or button
coordinate shifts when toggling play/selection state, and use compact single-line
drag-sort strips (~36–42px rows) rather than tall cards when the reader must
reorder items across a sequence (details in `references/interactive-analysis.md`).

When a human reviewer must inspect and approve at least five text or media
drafts across review rounds, prefer an interactive batch-review workbench to
reviewing the drafts in chat. Follow the
[batch approval workflow](references/interactive-analysis.md#multi-round-batch-approval-workbenches).

**Evidence comes to the reader; the reader does not travel to the evidence.** When the
page cites a clause, a screenshot, or a source passage, embed it at the point of citation
— an in-place overlay or drawer that returns the reader to where they were. An anchor
that throws the reader elsewhere on the page and expects them to navigate back is
prohibited, not merely discouraged; `design-principles.md` §13 holds the rule and the
user's own words for it. Hash anchors remain correct for nav and for external deep links:
what is banned is being forced to leave mid-read.

Copy approved interactions from `assets/components/` instead of rebuilding them.
Behavior is part of the component contract; register-specific styling may change.
Copy each component through its complete contract:

1. Read the component file's own header contract — it states prerequisites the registry
   table does not repeat (required CSS tokens, required DOM structure, which element
   types it scans). `citation-drawer`, for instance, only linkifies inside `<section>`
   elements and needs a generator-produced `#s9`.
2. Make those prerequisites true in your page.
3. **Click the component's primary interaction in a real browser before delivery.** A
   component can be present, id-unique, tag-balanced and completely inert — every static
   check passes while the feature does nothing. Only the click distinguishes those two
   worlds.

Every interaction must work without a pointer:

- use native buttons, links, and dialogs when available;
- provide a visible close control and Escape handling for modal surfaces;
- keep focus inside an open modal and restore it to the invoker on close;
- expose names, states, and relationships with semantic HTML and ARIA;
- preserve visible focus, logical tab order, and usable narrow-screen geometry.

## Workflow

Choose verification from the actual changed axes and still-valid evidence, not from the
number of edits. For the first delivery of a complex report, retain both independent
reader comprehension (step 9) and load-bearing source checks (step 10). They need not
always be two agents: one independent agent may first return and freeze a genuinely
page-only blind read, using the canonical prompt verbatim, and only then receive the
sources and acceptance packet. Never expose author findings, conclusions, or proposed
fixes to that agent before its blind read is frozen.

For a later delta to an accepted report, invalidate only evidence covering changed
claims, visual encoding, layout, interactions, or decision structure. When input,
configuration, criterion, and relevant state are unchanged and no new failure signal
exists, keep unrelated evidence valid. Re-render and recheck affected axes after chart,
layout, or interaction changes. Repository-required checks remain required. Stop when
the named result is decided; do not add a reviewer merely because a small fix landed.

1. **Define success.** Record audience, question, source set, required evidence,
   delivery form, and what would make the artifact fail. The gate template (step 5) also
   always carries a `读者已知清单` slot — fill it when the declared audience is narrower than
   "any reader" (an internal, already-informed reader rather than a stranger): the specific
   terms, scripts, or systems that audience is assumed to already know, in checkable
   backtick-quoted form. When the audience genuinely is a stranger, write
   `不适用: <why>` — the slot still has to be filled, just with that answer. Write this before
   step 9's first review, not after one returns findings — see `references/audience-triage.md`
   for why the ordering is load-bearing and how step 9 uses this list.

   For an interactive decision workbench or canvas, freeze the UI Designer
   [interaction craft contract](https://github.com/daymade/claude-code-skills/blob/main/ui-designer/references/interaction-craft-contract.md) before building.

   Resolve the actual reader and intended use from the original request, later corrections,
   and the current project contract. Distinguish a publication-ready draft from an actual
   external publication, and distinguish a **one-off static report** from a **recurring live
   decision cockpit**: aesthetic polish loops must never downgrade a recurring live tool into a
   hardcoded dead snapshot, and every interactive control must map to a concrete reader decision
   rather than demo chrome (such as replay players or ungrounded sliders) added to chase a
   visual score. Set evidence precision for that use: for private investigation,
   retain traceable original identifiers, paths, and logs rather than silently substituting
   a public, redacted edition. Follow the authorized project's existing delivery directory
   or document library; a scratch directory is a working location. If no destination is
   established, choose a reversible local default and state it. Ask only for missing inputs
   that materially affect the result and cannot reasonably be defaulted. For an investigation,
   record complete readability and proof of the core causal claim as separate acceptance
   results. A readable report does not close the investigation while necessary, authorized
   actions can still advance that claim; unavailable historical evidence remains unknown.
2. **Calibrate.** Read the mandatory sources — `design-principles.md`,
   `references/visualization-patterns.md`, the closest entry in `approved-examples.md`, and
   `data-visualization-discipline` — then any component reference the artifact activates.
   Use the nearest approved register; do not copy a skin blindly.
3. **Plan visual evidence and 造量纲 — before a line of HTML.** First follow
   `references/visual-evidence.md` for sections about concrete objects, physical choices,
   visual defects or relationships. Put representative images at the relevant options
   and explain connections with diagrams; identify unavailable evidence explicitly.
   Record the selected visuals in the existing page intent, not a second inventory.
   Section by section, name what in the content is
   **ordered / has magnitude / has direction / has a counterpart**, and write that quantity
   down. Each geometry then carries it in the markup:

   ```html
   <div data-geometry="退款家数刻度轴"
        data-derived-from="退款家数（0–30 家线性，共同基线；位置=家数÷30）"> … </div>
   ```

   **No supported quantity or relationship means no invented geometry.** Keep that
   content as prose; a verified photo or screenshot can still show the object or evidence.
   Wrapping a sentence in a coloured box does not make it a diagram.

   **A number and the coordinate that encodes it come out of the same script.** As soon as
   any geometry is positioned by a computed value — a bar length, a tick at `left:30.80%`,
   an axis label, a line's endpoints — write a small no-dependency script that prints *both*
   the finding and the coordinates, paste from its output, and ship the script next to the
   page. Computing the value in prose and then hand-writing the SVG attribute is a two-copy
   fact with no `grep` that can catch the drift: it is how the same quantity ends up rounded
   two different ways in two sections, and how an axis label lands at the position of a
   smaller number — a lie factor authored by the very page arguing against lie factors.
   Shipping the script also makes the drawing auditable: a reader re-runs it and diffs.
   Step 5's gate asks for that script's path and stats the file, so this rule has a machine
   consumer rather than being one more thing only you referee.
4. **Author.** If a calling Skill supplies a user-approved local report form that still
   fits this report's output contract, use that form as the starting point. Otherwise
   start from `assets/report-template.html` or an approved example. The calling Skill
   owns template approval and storage; this Skill owns report generation and visual QA.
   Keep customer facts and conclusions tied to current evidence, and do not copy the
   caller's template into this Skill's update-owned `assets/`. Before updating an accepted
   report's facts or content, follow the [incremental maintenance recipe](references/long-lived-report-maintenance.md#63-已验收报告的有界增量更新).
   Use actual shelf components for new or changed interactions; retain the approved
   embedded implementation during a data-only update. If the page embeds mutable source documents, follow the long-lived-report
   reference and keep generated and authored regions separate.

   **Multi-page or delegated suites:** when producing multiple sibling HTML pages
   together (especially via parallel subagents or worker teams), freeze ONE shared
   surface-token contract (background, typography, border/shadow discipline, accent
   roles, header rhythm) and explicit per-page density budgets (visible word count,
   pill/badge ceiling, zero cross-pane verbatim duplication, progressive disclosure
   for secondary detail, and zero raw filesystem paths, audit row counts, or draft
   `[TBD]` placeholders) *before* dispatching writers. When a deliverable in the
   suite is a standalone interactive product demo rather than a narrative report,
   keep it in a genuine app-workspace shell (compact chrome, primary canvas visible
   above the fold at `1440×900`, clean `390×844` mobile reflow) instead of stacking
   report summary cards and status-pill walls on top of the workspace.
5. **Run the delivery gate — it produces the artifacts the judgment steps otherwise skip.**

   ```bash
   uv run <skill-dir>/scripts/delivery_gate.py init  page.html [--height 9600]
   #   → renders page.png AND page--masked.png (all text transparent — the squint test,
   #     headless; see the script header for the technique's provenance)
   #   → scans for ≥120 CSS px whitespace voids (visualization-patterns.md 版面填充纪律)
   #   → writes page.html.gate.md: the delivery gates + the stage-1 questions
   #     (`STAGE1` in delivery_gate.py owns the exact list), every slot empty
   # Read the masked PNG segment by segment, fill every slot, then:
   uv run <skill-dir>/scripts/delivery_gate.py check page.html   # exit 1 until it passes
   ```

   `check` fails on: a missing or stale masked render (so 遮字自测 cannot be claimed without
   the evidence), a percentage-driven visual with no `data-geometry`/`data-derived-from` (so
   造量纲 cannot be skipped — pure-layout boxes opt out **visibly** with `data-layout`), any
   unfilled slot, and a gate file older than the page (so "filled the checklist, then kept
   editing" cannot pass). It asserts these steps **happened**; it says nothing about whether
   the conclusions are right — that is still steps 9 and 10.
6. **Render a fresh artifact.** Step 5 already produced `page.png` at the height you passed
   it; re-render here only when you changed the page since, and **pass the same height** —
   `render_report.sh` overwrites in place, so a shorter H silently replaces a good render with
   a truncated one.

   ```bash
   <skill-dir>/scripts/render_report.sh page.html page.png 1300 2400   # H is an example, not a default
   ```

   `<skill-dir>` is this skill's own directory — its absolute path is given to you when
   the skill loads. Bare relative paths like `report-with-html/scripts/…` only resolve
   from one particular parent directory and fail with exit 127 anywhere else.

   The renderer fails without a new valid PNG and never treats an existing output as
   success. Set `CHROME_BIN` to an explicit managed Chrome/Chromium executable in CI
   or a shared-browser environment; an invalid override is a hard failure.

   Then split it and read every segment — a tall PNG exceeds what one Read can resolve:

   ```bash
   uv run <skill-dir>/scripts/crop_segments.py page.png --segments 5
   ```

   **That step is also where truncation is caught.** Chrome screenshots exactly the
   `--window-size` you passed and never grows to fit, while the renderer's PNG check only
   proves the bytes are a valid image — so a page taller than your H loses its tail
   silently, and §6 of `design-principles.md` puts the strongest conclusion last. The
   splitter warns when content runs to the final canvas row, which means the canvas cut
   through the page rather than the page ending inside it. It is checked here rather than
   in the renderer because the only non-mutating way to measure page height is a second
   `--dump-dom` call, and that hangs on some pages — a gate that can never measure is a
   gate that always skips.

   **That warning has one false positive, and its obvious remedy does not terminate under
   it — so read the warning's own two branches before you re-render.** If the page sizes
   anything in `vh` (a scrolling panel at `max-height:78vh` is the common case), headless
   `1vh` is `H/100`, so raising H grows that element too and content stays pinned to the
   canvas bottom at *every* H. Discriminate once by rendering at a clearly different H and
   comparing the reported content bottom: unchanged means it was real truncation and is now
   fixed; still ≈ the new canvas height means it is the `vh` loop. Do not keep doubling H —
   an operator who sees the same warning at 3000 and at 40000 learns to ignore it, and a
   gate trained into noise no longer catches the real truncation it exists for.

   **A third failure mode is a blank tail on an ultra-tall single-shot render — and
   it trips neither the splitter warning nor the void count.** At large `H` (tens
   of thousands of CSS px; observed at `--window-size=1300,24720` with
   `--force-device-scale-factor=2`, i.e. a `2600×49440` PNG), headless Chrome can
   write a structurally valid PNG whose normal (unmasked) pixels stop far above
   the page bottom — in one reproducible run, the last non-background row was at
   physical `y=3570` (CSS `1,785px`) while the page and its masked render ran to
   ~24,661 CSS px. `crop_segments.py` stays silent because content does not reach
   the canvas bottom, and `delivery_gate.py init` prints `空洞 0 处` because
   `scan_voids` drops every band after `last_ink` (its "background below content
   bottom" cutoff). `delivery_gate.py check` does not catch it either: it checks
   PNG/gate mtimes against `page.html` and filled slots, not voids or DOM height.

   So when you raised `H` for a tall page, verify **coverage** before filling
   slots: compare the DOM bottom (footer bounding box or
   `document.documentElement.scrollHeight`) with the last non-background row of
   `page.png` (divide physical px by the render scale). If `page.png` stops well
   above the DOM footer, treat it as incomplete screenshot rasterization, not extra
   bottom whitespace — do not keep doubling `H`. Render both `page.png` and the masked
   render (apply `delivery_gate.py`'s `inject_mask` to a temporary copy) in
   normal-height viewport slices via CDP `Page.captureScreenshot` with
   `captureBeyondViewport: true` and explicit `clip` segments (e.g. 2,000 CSS px
   each), stitch to the measured footer bottom (background fill only below the
   footer), independently verify non-background pixels in every expected
   section band, and confirm the footer text appears in the last
   `crop_segments.py` slice. Ensure `page.png` and `page--masked.png` are newer
   than `page.html` for `check`, and state in the gate file that these PNGs came
   from stitched slices and why.

   Also test the narrow-screen layout with real device emulation and measure overflow.
   Device emulation is not optional phrasing: headless Chrome clamps `--window-size` to a
   ~500 CSS px minimum width (measured 2026-09-17: asking 390 yields `innerWidth=500`;
   `--force-device-scale-factor` does not shrink the CSS viewport either). For 390-class
   phone widths use Playwright/CDP `Emulation.setDeviceMetricsOverride` (or Ego) — never
   report a `--window-size=390` run as a phone-width test.

   Measuring painted bar spans for the proportion gate: anchor on the *container* (find the
   track box first, then measure dark pixels inside it), never cluster content pixels
   globally — edge antialiasing creates phantom clusters and a long bar hides its own track
   row (two real failures from 2026-09-17).
7. **Exercise the journey.** In a real browser, follow the reader's route—not merely
   a click list. Test understanding order, the obvious next action, keyboard access,
   modal focus, deep links, filters, and error/empty states. Use
   `frontend-visual-qa` for micro, macro, and intent review. Every shelf component you
   embedded gets its primary interaction clicked here, and you write down what you
   observed — "the drawer opened and highlighted clause 7" is evidence; "the component
   is present" is not. Check that actual images load, important details are readable,
   captions remain next to their visuals, and the delivered local file has no missing assets.
8. **Reconcile and verify.**

   For a merge or a current-state update, apply the semantic acceptance contract in
   `references/long-lived-report-maintenance.md` §6.1. Keep the information-point
   mapping with the gate evidence; a source-link index is not the requested synthesis.

   - For a rewrite or merge, run:

     ```bash
     uv run --python 3.12 python <skill-dir>/scripts/reconcile_content_diff.py old.html new.html
     ```

     It opens both pages in Chrome and compares their initial, computed reader-visible
     text. This does not traverse tabs/accordions or other interaction-created states;
     cover those states in the Journey/browser harness.

     Three verified mechanics of `reconcile_content_diff.py` govern how you read
     its output (interpret in your comparison and mapping, not by hand-editing
     counts):
     - **Compare fragment sets, never net counts.** Membership is substring in
       `new_text` (`f not in new_text`), and `NUM_TOKEN` extracts standalone 3+
       digit numbers — yet `155` matches inside `2155` or a hash slice. In recorded
       runs, `502 → 486` (net −16) actually resolved 27 and **newly lost 11**, and
       a later `486 → 486` (net 0) swapped **5 out / 5 in** (outgoing items
       including bare `'155'`). Parse the `• ...` lines into sets per run and
       report `later_missing - earlier_missing` (fragments missing only in the
       later run = **newly missing** regressions — inspect these first, e.g.
       the 11 in `502 → 486` and the 5 in `486 → 486`) separately from
       `earlier_missing - later_missing` (missing only in the earlier run =
       **resolved**, e.g. the 27 and the other 5). Report CJK prose fragments
       separately from bare-number tokens. Never pad prose with numbers just
       to shrink a hit count.
     - **Equal-length lines reorder across runs on identical bytes.** `fragments()`
       returns a `set` and output sorts by length only (`key=len`), so ties follow
       per-process hash order: two runs on byte-identical HTML produced
       `SET of bullets equal? True` but `EXACT list equal? False`. Compare sets or
       sorted lines, never raw line order.
     - **Exit codes: `0` = no candidates, `1` = candidates to judge, `2` = tool
       failure (not reconciled).** In `run_in_own_process_group`'s `finally`, an
       `os.killpg` failure other than `ProcessLookupError` is re-raised when the
       run body itself did not raise; `visible_text` catches `PermissionError`
       under `except OSError`, prints the misleading line `❌ 无法创建临时浏览器副本`
       (the failure is signal cleanup, not temp-file creation), and exits `2`.
       On an affected macOS host this was **deterministic across runs** on
       unmodified code (reproduced in repeated unit tests both inside and outside
       a command sandbox, and not solved by retrying), although secondary
       `communicate`/`kill()` cleanup still reaped the process (0 leftover
       browser processes observed). Treat `2` — or any run whose output lacks
       the `=== ... 抽到 N 个可见片段` header — as **not reconciled** for step 10
       item 3, never as passed. Do not monkey-patch `os.killpg` to swallow
       `PermissionError` just to obtain a clean exit: that hides a broken gate
       dependency and bypasses cleanup intent. Record `not reconciled` with the
       stderr (and mark item 3 `CANNOT-CHECK` rather than PASS), and route the
       `killpg` cleanup defect to the skill owner to fix and test on macOS —
       Linux-only CI does not exercise this failure shape.

   - For generated long-lived pages, run the page generator and then its `--check`
     mode. Missing/duplicate anchors or stale output are failures.
   - Search for stale facts, shorthand, unsupported claims, broken file paths, and
     duplicated version/status values.
   - Audit cross-metric and interactive-model consistency before sign-off (0 JS errors and
     clean layout do not catch logic contradictions): (a) verify same-sentence arithmetic
     so adjacent yield/budget figures never contradict under their stated assumptions;
     (b) when pairing an unfiltered raw inventory count with a smaller audited-usable
     count, state the funnel boundary explicitly; (c) reconcile top hero KPIs against
     the default active scenario and reverse-deduced targets whenever they represent
     different capacity tiers; (d) ensure every comparison delta badge (`+X%` / `×N`)
     labels its exact baseline vs. target path, and ensure hypothetical preset buttons
     visibly mark the view as a scenario assumption rather than live measured stock.
9. **Independent reader review — and leave a file saying it happened.** The reviewer
   must start with no inherited conversation or author reasoning: in Codex use
   `fork_turns: "none"`; in Claude Code start a separate non-fork `general-purpose`
   agent and put all required reader context in its prompt. Give that reviewer the HTML plus its
   rendered screenshots — and nothing else (the table below says "the page and nothing else";
   screenshots are the page, a text-only reviewer answers the visual questions by reading
   source, which is indistinguishable in the write-up from having looked), using
   `references/independent-review-prompt.md` verbatim. Reader comprehension failures
   are defects — with one exception, `读者已知清单` below, that a page not declaring a
   narrow audience never gets to claim. Treat proposed implementation changes as
   hypotheses and reproduce them before changing the artifact.

   Confirm the reviewer can actually open a browser before you send it the page — several
   of the review questions are about focus, Escape and keyboard order, and a text-only
   reviewer will answer them by reading the source. You cannot introspect a subagent's
   capabilities before spawning it, so make it the reviewer's own first action: tell it to
   attempt the browser step and **report "browser unavailable — items 7 and 8 answered from source"
   in its output** if it cannot. An unmarked source-read answer is the failure; a marked one
   is a known gap you can cover another way. That answer is indistinguishable in
   the write-up from one produced by clicking, and it lands in exactly the blind spot this
   skill warns about: every static check passes while the feature does nothing.

   Write the outcome to a file next to the page (or in your review archive): **how the
   reviewer was spawned (agent type, and that it was not a fork)**, the prompt you gave,
   each finding with its disposition and reason, and what could not be checked. Record the
   spawn details because a fork's write-up reads identically to an independent one — the
   only thing that distinguishes them is a fact about how it was launched, and if that is
   never written down, the independence requirement above is unverifiable by anyone
   including you. The file itself is the point: a review that leaves nothing behind is
   indistinguishable from a review you meant to run and didn't, and that is the failure
   mode this step actually has. It is not that authors disagree with the step; it is
   that under delivery pressure the step is the cheapest thing to silently drop.

   **Triage every "I don't understand this" finding against `读者已知清单` before it counts —
   provisionally; step 10 independently re-derives it, this isn't a self-check.** The
   reviewer's zero-context persona is deliberate and does not change — but a term that is on
   the list committed in step 1 is a **phantom problem** (Sauro, MeasuringU): the reviewer
   correctly has no way to know it, and the declared audience isn't actually confused by it.
   Quote the reviewer's finding **verbatim** next to the list entry it's disposed against —
   "reduces to a known term" is an interpretive claim, not a file-exists check, and the quote
   is what lets someone other than you judge whether the reduction was honest. Log the
   disposition as `audience-declared-known` with that quote and reason; it does not count
   toward the same-axis-recurrence test below. A flagged term that is *not* on the list either
   stands as a real finding, unchanged from today, or gets added now — in which case say so
   directly in the gate file next to the entry (`补记于 cycle N 审阅之后`) rather than blending
   it into the original list silently. Do not backdate it: `init --force`'s preserved
   "上一轮的答案" appendix already carries the list as it stood before this cycle, so a
   silently-blended addition is trivially caught by diffing the current list against that
   appendix — say it plainly instead of relying on someone doing that diff. Full mechanism and
   the grounding for why this pass is provisional rather than final are in
   `references/audience-triage.md`.

   **Deciding whether to run it again is an observation about invalidated evidence, not an
   edit count.** Compare the delta with the claims and reader decisions the recorded review
   covered. A number, term, or label change triggers a fresh page-only review only when it
   invalidates the previous reader's interpretation of an affected claim, visual encoding,
   layout, interaction, or decision structure; not every number or term change does. Reuse
   unrelated review evidence when its input, configuration, criterion, and relevant state
   are unchanged and no new failure signal exists. A local NAS-name correction, a
   normalized-copy hash label, or an actionable gap-card correction requires readback of
   every affected projection and its meaning, not another unchanged full QA pass. Typo and
   punctuation fixes need only the affected readback. Chart, layout, or interaction changes
   require a fresh render and rechecks of the affected axes. Stop once the named finding is
   resolved; do not dispatch a new reviewer just because its small fix landed.

   **A required re-review has no ceiling of its own — pair it with a budget, or "any
   invalidating edit needs review" mints an unbounded stream of fresh rounds.** A local fix
   whose affected readback resolves the named finding without invalidating the blind read
   does not start another cycle. When re-review is required, a converging review and a
   runaway one are indistinguishable from inside a single round — the failure has been
   observed at both small scale (three full rounds to close one low-stakes correction) and
   large (21 rounds on a real decision document, stopped only because a human asked why).
   This is the Loop Contract from
   `claude-code-hooks`'s SKILL.md rule 7 — "If the hook demands remediation, prove the
   loop terminates"
   (`daymade-claude-code/claude-code-hooks/SKILL.md` (daymade/claude-code-skills),
   read there for the general framework and its worked failure cases) — instantiated for
   this step instead of a hook:

   ```text
   LOOP KEY: this delivery's lineage (the HTML frozen at round 1 plus every descendant
             edit) + one failure axis: can a fresh, uninformed reader use this page?
   FIRE T:   after audience triage (above), a review still answers review-prompt item 9
             "no" — or surfaces any finding that amounts to the same thing (the reader
             could not actually make the decision this page exists to produce) — on that
             same axis, using only findings that survived triage
   REMEDIATION R: reproduce the finding, apply one bounded fix, and read back every affected
                  projection and its meaning; re-run the blind review once only if that
                  delta invalidates its axis
   VARIANT V: 2 - completed review cycles for this lineage
   BUDGET:   2 cycles total — the initial review plus one narrowly scoped re-review.
             A third reviewer on this lineage is never automatic.
   SUCCESS EXIT: the affected readback resolves the named finding without invalidating
             existing blind-read evidence; otherwise the single re-review answers item 9
             "yes" on that same axis, with nothing else reopening it
   AUDIENCE-MISMATCH EXIT: EVERY SINGLE post-triage reason behind a cycle's "no" disposes as
             audience-declared-known — ship, log the disposition table, do not report this
             to the user as blocked. "Every" means every: a "no" with two reasons, one
             audience-related and one a genuine unrelated defect (a chart missing a unit, a
             broken cross-reference), is not this exit — the unrelated reason alone routes
             through ordinary REMEDIATION/CAPPED EXIT, same as if it had appeared by itself.
             This can fire after cycle 1 alone: if nothing survived triage, there is no
             finding for REMEDIATION to reproduce and fix, so a mandatory cycle 2 would just
             re-review an unchanged page for a second phantom verdict.
             (see `references/audience-triage.md`)
   CAPPED EXIT: at least one post-triage finding is real and recurring across two cycles —
             stop, report the remaining findings as a backlog, do not ship silently, and do
             not dispatch a third reviewer on your own authority
   ```

   This skill's own reviewer output has no severity vocabulary to key off — the review
   prompt (`references/independent-review-prompt.md`) returns answered questions, not
   BLOCKER/MAJOR-rated findings, and step 10's acceptance vocabulary is PASS / FAIL /
   CANNOT-CHECK — so FIRE T and SUCCESS EXIT above are keyed to review-prompt item 9's own
   "最后一问" answer (can the reader act on this page with no other explanation?) rather
   than to rule 7's example severity labels, which describe a different kind of review and
   don't otherwise appear anywhere in this skill.

   **A same-axis recurrence and a new, unrelated finding get different treatment on
   cycle 2** — conflating them is what turns a bounded loop into an expanding one. Apply
   the audience triage above to each cycle's findings first; everything below is about
   what survives it. If cycle 1's findings dispose entirely as audience-declared-known,
   take the AUDIENCE-MISMATCH EXIT right there — there is nothing left for cycle 2 to
   re-review.
   - Cycle 2 reproduces a comprehension failure **on the same axis** cycle 1 already
     named (the reader still can't use the page, even if the specific wording changed) →
     that is the CAPPED EXIT above **only if the finding survived triage**. If both
     cycles' reasons dispose entirely as audience-declared-known, that is the
     AUDIENCE-MISMATCH EXIT instead — ship, don't report blocked. When a real,
     post-triage finding does recur: stop. Report `blocked`. Do not reason "but this
     finding is real" into a third dispatch — realness was never the missing check; a new
     user-authorized task with its own predeclared budget is what's missing, and only the
     user can open one.
   - Cycle 2 surfaces something **genuinely new and unrelated** (cycle 1 was about a
     decision card's clarity; cycle 2 incidentally flags an unrelated color problem) →
     record it as a separate backlog item for a separate task. It does not consume this
     lineage's budget and, by itself, is not grounds for a cycle 3 on this lineage — ship
     what converged, and open the new item as its own review with its own budget if the
     user wants it pursued now.

   **Stop after the named result is decided.** Once steps 9/10 have returned the verdict for
   the current delta, do not reopen them merely because a small accepted fix landed. A later
   maintenance delta selects its own bounded evidence under §6.3; only invalidated axes are
   rechecked. A third reviewer on the same unresolved comprehension lineage is still never
   automatic.
10. **Independent acceptance.** Either hand the acceptance checklist below, the page and its
   sources, and the original request, later corrections, output contract and required
   acceptance criteria to a *second* fresh-context agent, or use the step 9 independent agent
   after its page-only blind read has been returned and frozen. The latter is the sequential
   route defined at Workflow entry, not permission to leak sources, author findings, or
   proposed fixes before that freeze. Keep the two phases separate because they answer
   different questions (see the table under that list). The acceptance phase returns a verdict
   and evidence per item. Its FAILs are findings you reproduce and fix, exactly like step 9's;
   its PASSes are the only thing that closes an item.
11. **Finalize after review.** Apply accepted fixes, then select only checks invalidated by
   the actual changed axes. Re-render and recheck affected visual, layout, or interaction axes
   after chart, layout, or interaction changes; rerun only affected journeys and masked/gate
   artifacts. For a local text-only delta, read back every affected projection and its meaning.
   If a particular gate or check is inapplicable to that delta, record
   `inapplicable: <reason>` and the relevant readback; never describe a stale gate as green.
   If the page contract or repository still requires a check, run it. For an invalidated
   delivery gate, re-run `init --force`, read the new masked render, carry forward only answers
   confirmed against it, then run `check` again. Reuse unrelated evidence only while its
   inputs, configuration, criteria, and relevant state remain unchanged and no new failure
   signal exists. Only then open the final HTML for the user. Do not open a pre-review draft
   as the delivered artifact.

**Where a new lesson goes — answer in this order before writing one into this skill.**

**First: was the failure *"I forgot to do it"* or *"I did it and could not see it was
wrong"*?** The first belongs in the workflow above; a reminder solves it. The second has to
become a question somebody **else** asks, because the author did not skip it — they looked
straight at it and judged it fine. Colour, terminology, whether a chart supports its own
caption, whether a decision card is missing an option: all of the second kind. Putting
those on a list the author answers is exactly how a rule ends up written down *and still
violated* — which is what happened to every rule this skill had to relearn the hard way.

**Then, if it is somebody else's question: can it be answered from the page alone?**
Yes → the reader's prompt (`references/independent-review-prompt.md`). No → the acceptance
list below. That second question is what keeps the two lists from growing copies of each
other; the table below states the same boundary from the other side.

## Delivery acceptance — an independent agent runs this list, not you

Reader review and acceptance close a delivery, and **they do not overlap**: every check lives in
exactly one of them, so there is nothing for them to drift apart on.

| | step 9 · reader review | step 10 · acceptance |
|---|---|---|
| gets | **the page and nothing else** (screenshots count as the page) | the page **plus** the original request and corrections, output contract and required acceptance, your sources, commands, review file, **and the gate artifacts** |
| asks | can you read it? can you decide from it? | does it deliver the requested result, and does what is off the page agree with what is on it? |
| its questions live in | `references/independent-review-prompt.md` — all of them, used verbatim | the items below |
| authority | everything visible on the page | original task requirements, provenance and process |

**The split rule, so a future addition lands in one place instead of both:** does answering
it require something *outside* the page? **No → it is a reader question**; add it to the
review prompt. **Yes → it belongs here.** Colour, wording, whether a chart supports its own
caption, whether a decision card is missing an option, whether the headings form an
argument — all visible on the page, all the reader's. The checks below need what the
reader does not have.

Hand this list, the page **and its gate artifacts** (`page.html.gate.md`, `page--masked.png`),
the original request and later corrections with their source coordinates, the existing output
contract and required acceptance criteria, the sources behind load-bearing facts, the commands
you ran, and the step 9 review file to the acceptance agent selected in step 10. You may walk it yourself first — it catches the
obvious misses cheaply — but *you do not get to declare the items passed.*

Why it cannot be a self-check, stated plainly because the urge to skip it peaks exactly
when delivery is close: an earlier version of this list asked the author to "be able to
point to" each item, which they could always sincerely claim. Rewriting it to demand pasted
evidence fixed half the problem — the evidence now exists — and left the other half, because
the author still ruled on whether their own evidence sufficed. The failures behind these
items were all that shape: a chart its author found perfectly clear, a colour scheme they
had considered and approved, a recommendation whose missing downside they never noticed.
None was a forgotten step. Reminders do not reach errors like these; a second pair of eyes
does.

Ask for: item number, PASS / FAIL / CANNOT-CHECK, and the specific evidence — a quoted
line, a count, a command's output. An item that cannot be checked is reported as such,
never as a pass.

0. **Requested result** — the existing acceptance agent first maps each required reader
   question or output to its answer and evidence in the delivered page, quoting the requirement
   and the page location. Missing answers or a sample/prototype substituted for a required
   report are FAILs even when interactions, rendering and gates pass. A sample-only request is
   judged against that scope; do not require a full report it never requested. Missing original
   requirements are CANNOT-CHECK; do not infer them from the author's narrower contract.
   This is semantic acceptance, not something the delivery-gate script establishes.
1. **Provenance** — every load-bearing fact traces to a source *outside* the page, with an
   as-of date: not only numbers, but quoted clauses, claims about what someone agreed to,
   statements about a dependency's status. The reader can check a page against itself;
   only this pass can check it against the world. Anything untraceable is removed from the
   page or visibly marked unknown.
   For sourced images, match the actual file to its original publisher and exact object /
   variant, then check caption limitations and permitted use for the intended delivery.
   For diagrams, trace load-bearing nodes, connections and dimensions to the sources;
   an explanatory drawing is not evidence of an assembled or deployed system.
2. **Fresh render** — the rendered PNG is newer than the page's last edit. Substitute the
   actual filenames:

   ```bash
   [ page.png -nt page.html ] && echo FRESH || echo STALE
   ```

   Use this shape rather than `find page.png -newer page.html`: when the PNG is missing or
   the name is misspelled, `find` prints an error to stderr, and "there was output" then
   reads as a pass. `-nt` collapses stale, missing and misnamed into one STALE.
3. **Content integrity** — if the page was rewritten or merged, the
   `reconcile_content_diff.py` output must be supplied; if it is generated, the generator's
   `--check` output. These detect textual omissions or generated-output drift; neither
   proves semantic completeness, reconciled contradictions, or current business status.
   For merges/current-state updates, also inspect the information-point mapping and
   evidence requested by `合并与现行事实验收` in the delivery gate. Apply §6.1 of the
   long-lived-report reference: reject an archive index offered as synthesis, a historical
   snapshot offered as current, or stored evidence offered as production adoption.
   If the author states neither applies (hand-authored,
   first version), record that answer as given — an explicit skip is auditable, an assumed
   one is not.

   Read tool output rather than wave it through. The reconciler prints **how many
   fragments it actually compared**; a near-zero count means "nothing was comparable", not
   "nothing was lost" — its extractor samples CJK-initial runs, so a non-Chinese page yields
   almost none. And if it times out — Chrome produced no complete DOM within its limit —
   record the item as **not reconciled**, never as passed. The generator's `--check` has its own blind spot it now guards against —
   it is a self-consistency comparison, so zero clause anchors would appear identically on
   both sides; it therefore asserts the anchor count separately and exits non-zero at zero.
4. **Review completion** — open the step 9 review file, quote one of the reviewer's own
   findings verbatim, and record how that reviewer was spawned. A path only proves a file
   exists and the author writes that file; the reviewer's own words and the spawn details
   are what cannot be produced without a review having run. Then check each finding has a
   disposition and compare every later change with the evidence it invalidates. Require a
   fresh page-only reviewer when a delta invalidates prior independent coverage of affected
   claims, visual encoding, layout, interactions, or decision structure; a changed number or
   term alone is not the trigger. For a local NAS-name correction, normalized-copy hash label,
   or actionable gap-card correction, verify readback of every affected projection and its
   meaning; do not demand unchanged full QA. Keep unrelated review evidence when its input,
   configuration, criterion, and relevant state are unchanged and no new failure signal exists.
   If the page declares `读者已知清单` (step 1), the author's disposition of each
   `audience-declared-known` finding is a provisional first pass, not the answer — **this is
   the independent re-derivation that makes it real, not a second look at the author's own
   conclusion**: read the reviewer's quoted finding and the list entry it was disposed
   against, and independently judge — without reading the author's stated reason first —
   whether you would classify it the same way. A finding that only *mentions* a listed term
   in passing, while its actual complaint is something else (a chart's claim, a broken
   cross-reference, a color collision), does not dispose just because the term is on the
   list — check what the reviewer's sentence is actually complaining about, not which words
   appear in it. Disagree with the author's classification → the item is undisposed, not
   passed, regardless of what the author wrote. Also confirm the declared term is something
   the page's *reader* would actually encounter — a term stuffed into a comment, `alt` text,
   `aria-hidden` content, or `display:none` markup satisfies "appears on the page" mechanically
   but was never something a reader could have already known *from reading this page*, and
   disposing a finding against it is exactly the gaming path `references/audience-triage.md`
   names. Finally, check the list's own history: if any disposed term is absent from the
   version of `读者已知清单` preserved in the gate file's "上一轮的答案" appendix from before
   this review cycle, and the gate file doesn't say so plainly next to that entry (`补记于
   cycle N 审阅之后` or equivalent), that is an unlabeled retrofit — treat it as undisposed,
   not as passed. A labeled late addition is not automatically disqualified; judge whether the
   audience really would already know it, same as any other entry.

5. **Delivery gate evidence describes this page and delta** — check the artifacts and
   independently compare their recorded answers with the rendered evidence. For first delivery
   and every delta for which the gate remains applicable:
   (a) `page.html.gate.md` and `page--masked.png` **exist**, and `check` exits 0 right now
   (paste the output). A nonzero exit is a **FAIL of this item**, not an invitation to let the
   author re-run `init --force` and try again while you wait — the gate is supposed to be green
   before the page reaches you. A local text-only delta does not make a required gate optional.
   If a particular gate or check is genuinely inapplicable to that delta, record
   `inapplicable: <reason>` and supply readback of every affected projection and its meaning;
   never pass a stale gate by citing its old green. For applicable gate evidence, (b) **count the distinct geometries visible in the masked PNG FIRST, write that
   number down, and only then open the gate table** — reading the table first makes you go
   looking for the shapes it lists, which is confirmation bias with a known direction. Then
   compare the two counts — the masked render is the ground truth here. **Before calling a mismatch:** a
   long page needs `crop_segments.py` first (a 19000px PNG is unreadable in one Read), and a
   *composite* geometry legitimately shows as several shapes — a timeline with a main axis and
   an inset, a paired before/after bar — so read the gate row's own `data-derived-from` before
   counting it twice. A real mismatch means either a visual escaped the scanner (it only reads static markup: inline percentage styles on a
   short property list, plus `<svg>`/`<canvas>` **elements** — a width set from a CSS class, a
   gradient stop, a `transform` percentage, or a chart a JS library injects at runtime are all
   invisible to it; note `<canvas>` the *element* is caught, what it *draws* is not) or a wrapper is claiming several as one; (c) pick **two** filled rows at random and check each one's "遮字后读出的关系" against the
   masked PNG yourself. One row is too thin — faking a single row survives a 1-in-N draw. And
   judge the right thing: the question is not "is this sentence true" but **"could it have been
   written from the source without opening that image?"** A claim that merely restates what the
   markup says ("six bars rising left to right") passes the first test and fails the second;
   say so when that is all you got. Where the masked PNG came from matters too — it is produced
   by the author's own run, so if anything about it looks off, re-render it yourself with
   `delivery_gate.py init --force` on a copy and compare.

   Why this item exists, stated plainly because it is the one the author has the strongest
   reason to omit: without it, steps 3 and 5 are **opt-in**. An independent review of the 2026-08
   version found the whole gate skippable at zero cost — no downstream role asked for its
   artifacts, so an author could skip 3 and 5, run 6 through 11 in full, and nothing would notice. A gate nobody is assigned to
   check is a gate that exists only for people who were going to do the work anyway.

If an item cannot be answered, the gap is written down plainly rather than the page being
declared complete. An honest gap is something the reader can act on; a green checklist
covering a check that never ran is not.

## Dependencies

- `content-writing-discipline` for the user's writing/register rules when available;
- `frontend-visual-qa` for browser and visual inspection — it ships in the sibling
  `claude-code-skills` suite, not this one, so it may not be loadable in a given session.
  If it is not available, do the inspection directly instead of skipping it: read the
  rendered PNG segment by segment for micro (typography, alignment, contrast), macro
  (page rhythm, section balance), and intent (does each view answer its sub-question);
- Google Chrome or Chromium for rendering — **step 5's gate needs it too**, plus `uv`
  (it installs `delivery_gate.py`'s `pillow` from the PEP 723 header). The old workflow could
  run start-to-finish on stdlib alone; this one cannot, because the gate's whole point is
  producing artifacts. Without them, say so in acceptance item 5 as a CANNOT-CHECK with the
  reason — do not report the item as passed, and do not silently skip steps 3 and 5;
- Python 3.10+ for PNG validation and content reconciliation — `reconcile_content_diff.py`
  is standard-library only; `delivery_gate.py` declares `pillow` via PEP 723 and `uv run`
  installs it automatically —
  `reconcile_content_diff.py` uses `X | None` annotations that raise on 3.9;
- optional `d2` for auto-layout diagrams;
- `deck-creator` (Route C) only after the HTML design is accepted and editable PPTX is required.
