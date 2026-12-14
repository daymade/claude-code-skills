# Core Visual And Responsive Checks

This path is retained for compatibility. It now contains only the common visual,
responsive, typography, and composition checks. Load the journey/page-contract
reference separately when the audit includes routes, overlays, browser outputs,
native shells, GIS, or review tools.

## Standards-Backed Baseline

Use these standards as tests, not as decoration:

- WCAG 2.2 Reflow 1.4.10:
  https://www.w3.org/WAI/WCAG22/Understanding/reflow.html
  Check that content intended to scroll vertically can reflow to 320 CSS pixels
  without losing information/functionality or requiring two-dimensional scroll,
  except where a two-dimensional layout is essential.
- WCAG 2.2 Text Spacing 1.4.12:
  https://www.w3.org/WAI/WCAG22/Understanding/text-spacing.html
  Check that user overrides for 1.5 line height, 2x paragraph spacing, 0.12em
  letter spacing, and 0.16em word spacing do not clip or hide content.
  These are override-survivability values, not recommended authored defaults.
- WCAG 2.2 Focus Not Obscured 2.4.11:
  https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum.html
  Check that sticky headers, footers, notifications, and non-modal overlays do
  not entirely hide the focused control.
- WCAG 2.2 Target Size 2.5.8:
  https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html
  Check for at least 24 by 24 CSS pixels or sufficient spacing, while respecting
  the criterion's inline, equivalent-control, user-agent, and essential-layout
  exceptions.
- Chrome Device Mode limitations:
  https://developer.chrome.com/docs/devtools/device-mode#limitations
  Treat emulation as a first-order approximation. Use a real device when CPU,
  input, browser chrome, or device-specific behavior matters.
- Playwright visual comparisons:
  https://playwright.dev/docs/test-snapshots
  Keep baseline and comparison environments stable; OS, browser version, fonts,
  hardware, power state, and headless mode can change rendered pixels.

This checklist is not a WCAG conformance claim and does not replace an
established accessibility tool such as axe plus keyboard/assistive-technology
testing.

## Evidence Order

Inspect in this order:

1. Prove the exact route, conditional state, data, and viewport.
2. Open a whole-page or whole-window screenshot and judge macro composition.
3. Open local screenshots for disputed regions.
4. Use DOM geometry/computed styles to explain the visible defect.
5. Use mechanical findings as candidates and triage false positives.

Do not reverse the order by starting from selector warnings and then inventing a
visual defect to justify them.

## Viewport And Responsive Checks

Choose widths from the product contract. A useful default matrix is a common
desktop around 1440 by 900, a wide desktop only when wide composition matters,
and a phone viewport around 390 by 844. Add 320 CSS pixels when WCAG reflow is in
scope and a real target device when device behavior matters.

For a projection, demo, or HTML deck, also use the exact delivery canvas from
the contract. Do not substitute the default desktop size for a specified
projection size such as 1920 by 1080. Inspect every slide/frame at that size for
crop, overflow, readable type, and visual density; add mobile only when the deck
is also meant to be read there.

For each relevant viewport, record:

- requested viewport versus actual inner/visual viewport;
- outer window dimensions when the user sees a real browser window;
- viewport meta content and device scale factor;
- document clientWidth, scrollWidth, and horizontal overflow;
- title, H1, route, and required state markers;
- first-viewport content bounds and left/right blank space;
- computed body and key-heading family, size, weight, line height, and tracking,
  plus relevant control/text-column/rail widths and smallest important text;
- screenshot path and a short observation after opening it.

Flag:

- missing or ineffective viewport meta that leaves a nominal phone run at about
  980 CSS pixels and scales it down;
- desktop emulation inside a much wider visible window;
- stale zoom/emulation after display or scale changes;
- page-level or section-level horizontal overflow;
- a desktop table squeezed into a phone without a usable row alternative;
- hidden identity, status, decision fields, or primary actions on mobile;
- two competing scroll owners or a panel whose scroll is visually ambiguous;
- sticky/floating elements covering content or focused controls.

Zero page overflow is necessary but not sufficient. A phone table can remain
unusable while document overflow is zero.

## Typography And Line Breaks

Judge font family, size, weight, line height, tracking, text-column width, and
copy together.

When DOM/computed-style evidence exists, record the actual values for the body,
key headings, affected controls or text columns, and smallest important text.
For reference comparisons, measure both artifacts in the same state and
viewport. A static screenshot supports visual observations only; do not invent
pixel values or impose a universal minimum type size from it.

Flag:

- headings with a final line of one or two visible characters;
- high-visibility CJK copy that splits a semantic two-character phrase;
- product names, dates, labels, or domain terms broken character-by-character;
- buttons, tabs, tags, pills, or navigation labels wrapping unexpectedly;
- short table labels broken across lines;
- clipped text or hidden overflow that removes meaning;
- tiny important text used to compensate for a narrow layout;
- text-spacing overrides that cause clipping, overlap, or missing controls.

Do not mechanically eliminate every two- or three-character final line in
ordinary body copy. Prioritize headings, controls, labels, first-viewport copy,
repeated component text, and obvious semantic breaks.

Prefer:

- rewriting or shortening copy;
- widening or restructuring the semantic column;
- intentional phrase spans or balanced heading wrapping;
- stable control dimensions;
- a responsive layout change.

Do not globally shrink type or hide overflow.

### Complete Operational Table Rows

Use this case for request, log or audit tables whose identifiers and counts must
remain exact. Treat the row as the reading unit: request object, result, source
time, version, traffic label, original-record action and count meaning must stay
associated after wrapping. Preserve the supplied values; shortening an identifier
or dropping the subject of a zero count does not repair readability.

For maintainer calibration, compare healthy and fixed-height rows with the same
long path and count text only when the task supplies or authorizes that control.
An ordinary read-only audit does not require creating a fault version. On the
actual populated page, check rendered text fragments against both horizontal
and vertical cell bounds, then inspect the screenshots. Wrapping can fix
horizontal overflow while the next line remains clipped by a row or inner wrapper.
Use the longest real field and a multi-digit count, not only the first short row.
Keep normal vertical table scrolling distinct from clipping inside a cell: scroll
to the remaining records before judging a partially visible viewport-edge row.

Execute the original-record action and compare its selected identity and time
range with that row. Wait for the matching record body, not merely its URL or
query editor. A model readback, an enabled wrapping option or an HTTP 200 response
does not complete this reading and handoff check. Stop when the populated rows
and handoff satisfy the existing page contract; do not widen a table repair into
unrelated auth, deployment or backend work.

## Layout And Composition

Judge the whole page before local pixel alignment.

Check:

- whether the first viewport communicates the actual actor, object, and task;
- whether visual weight is balanced rather than dumped in one corner;
- whether the shell/chrome and canvas belong to one product;
- whether the same context is repeated in title, header, sidebar, and cards;
- whether repeated modules express hierarchy or merely copy one card template;
- whether the primary work surface appears before explanation and decoration;
- whether persistent rails have a named role;
- whether same-row fields share label, control, helper/error, and action axes;
- whether repeated specimens share widths, baselines, and edge alignment — when
  sibling cards sit in one horizontal row, give variable-length inline elements
  (such as status pills alongside titles) dedicated row tracks instead of
  relying on inline `flex-wrap`, which causes some cards to wrap to two lines
  and stair-step every row baseline beneath them across viewports;
- whether visual legends use verified real product/asset sprites when those
  assets already exist in the repository instead of hand-drawn cartoon SVGs,
  and whether corner micro-badges overlap sprite edges;
- whether fixed heights clip content after localization or data changes;
- whether dense calendars, timelines, event blocks, labels, tags, or annotation
  lanes overlap one another, obscure adjacent targets, or become inoperable with
  representative worst-case data;
- whether whitespace is intentional and symmetric rather than a broken grid.

Measure local alignment after the screenshot shows a real mismatch. Compare
bounding boxes for sibling label top, control top/bottom, helper top, field
height, and left/right edges. Reserve helper/error slots when fields must remain
on the same visual row.

Cards are not inherently wrong. Flag card piles when they replace information
architecture, not when they represent genuine repeated items, specimens, or
modal surfaces.

## Toolbar Geometry, High-Cardinality Branch & 1:1 Header Crop Gate

1. Open every conditional toolbar branch with representative high-cardinality
   data. Include secondary tenants or roles that reveal additional dropdowns
   or actions.
2. Run `visual_layout_audit.mjs` at supported desktop widths of 1024px and above,
   including `1440×900` when in scope. Resolve `wrapped-toolbar-row` when a
   single row has room for all its items. Check sibling control height parity
   with `toolbar-control-height-mismatch`. Treat a spread of 4px to under 6px as
   a warning and 6px or more as an error. A spread under 4px clears the check.
   Check the declared row count and measure the total height from the header top
   to the primary canvas against the vertical chrome budget.
3. Inspect a tight header and toolbar crop at 1:1 for every distinct
   live-populated branch before approval. Use full-page thumbnails for context.

## Information necessity before layout

Run this check for whole-surface composition/density review, when the user
rejects clutter, repeated context, explanations or wasted space, and before a
release-ready claim for rendered UI. The auditor owns it before local typography
work. A local audit retains its declared scope; release review covers its declared
shipped surface. Stop when that surface and the
same failure class have been examined; do not expand into unrelated workflows.

1. State the actor's immediate reading/decision task and the information that
   would cause a wrong decision if absent. Start from the user contract, not a
   list of existing components. A title/helper/status slot in a template is not
   a requirement to fill it.
2. Inventory the whole visible composition. For a release review, include shared
   header/footer and template copy plus affected disclosure, search, empty,
   error and other conditional states that actually exist in the declared
   surface. Open the relevant states; a source string or default screenshot does
   not prove what readers see. Identify unvisited states as missing coverage.
   Use the sweep's `attentionInventory`
   plus its screenshot, or an equivalent DOM/visible-window inventory from the
   canonical harness. Each text item has a structural selector and coordinates;
   JSON hashes labels rather than exporting private page text. Use those
   coordinates to read the screenshot/DOM. Exact repeats and label echoes are
   leads, not an exhaustive or semantic redundancy detector. Record uninspected
   frames/shadow content, input values, pseudo-content and occluded areas.
3. Group the observed items by the information they convey, across component
   boundaries. Inspect brand versus product identity, repeated axes and units,
   section titles that restate visible objects, status words echoing navigation,
   explanatory subtitles, provenance/process descriptions and permanent footer
   bands. Watch specifically for incremental-patch duplication — appending a
   second comparison strip or legend band below an existing switcher to answer a
   new requirement instead of fusing the useful visual cue into the primary
   switcher, which repeats the same comparisons and pushes the core work surface
   below the fold. Include producer notes, audit claims, implementation
   identifiers and self-defense about what the page is or is not doing. Inspect
   all groups, including ones the script did not flag. These are review
   candidates, not a forbidden-word list: assess their function in the actor's
   task. Also inspect two high-frequency failure classes that mechanical layout
   checks (`0 console errors`, `0 broken images`, `scrollWidth <= clientWidth`)
   silently pass: (a) **badge/pill confetti and cross-pane verbatim echo** —
   dozens of non-actionable status pills crowding the canvas or the same quote/
   paragraph duplicated verbatim across list, main canvas, and inspector panes;
   and (b) **multi-page deliverable suite drift** — sibling HTML pages shipped
   as one pack diverging in background surface, typography scale, border/card
   weight, header rhythm, or `390×844` mobile overflow when audited only in
   isolation. Treat both as information-hierarchy and visual-consistency defects,
   not taste.
4. For each ancillary group, ask the falsifiable counterfactual: **what specific
   mistake would this actor make if it were absent here?** Check whether another
   visible encoding already supplies that information. “It explains the section”,
   “it has a role”, and “it fits on one line” do not answer the question. Compare
   a deletion/relocation variant using the same data, viewport and reading task
   when the answer is disputed. In audit-only mode use a diagnostic copy only
   when authorized; otherwise describe the counterfactual and leave it unknown.
5. Record retain / relocate / remove / uncertain with the concrete task-loss
   observation and screenshot/selector evidence. Distinguish observation from
   a predicted loss: "might help" or "could cause confusion" is a hypothesis,
   not evidence that the current placement is necessary. A static artifact
   cannot establish that moving a label makes a task slower; mark that claim
   uncertain until the relevant comparison or interaction has been observed.
   Measure the reclaimed space
   and verify that core values, relationships, warnings and actions remain
   usable. Do not count reduced lines, less text or a larger chart as acceptance
   by themselves. A failed explicit requirement remains failed until the actual
   layout changes or the user changes the requirement. Before a release-ready
   claim, give every ancillary group a disposition and its concrete reading or
   action consequence in the existing audit report. An unexamined group or an
   unresolved task-relevant uncertainty leaves the claim partial. Fix/remove
   confirmed needless copy only within source authority, then inspect the
   resulting target under its separate lifecycle authority.

For a density/layout comparison, the auditor records which task-relevant objects
and comparison fields are visible together in the initial working viewport, with
opened before/after screenshots. Hold real data, conditional state, filters/order,
viewport, zoom and required text size constant; otherwise leave the density
benefit unknown. Include priorities required by the task contract, such as
imminent deadlines, and inspect whether the reader can identify and compare them
with their values, warnings and actions intact. Do not credit hidden risk or
smaller text as reclaimed space. Judge against that task, not a target row count.
Evaluate an authorized business-scope or priority change under its own contract;
different object membership alone does not establish a layout regression.

Keep necessary labels, units, dangerous-state warnings and unfamiliar controls
at the point of use. Repeated labels can be necessary in independently scrolling
or independently consumed views; shared, visibly aligned regions may need only
one axis. Neither “always explain” nor “remove every caption” is a general rule.
Do not trade needless prose for unlabeled icons, hidden risk or lost provenance.

Keep explanations that change the reader's action or understanding. A statement
that the producer preserved evidence or completed checks does not earn a slot
merely by being true; use the actual citation, version or source action where
those facts support the task. Keep machine-consumed digests and build metadata
in their delivery contract unless the reader needs them to distinguish artifacts.

For explanatory figures, preserve the truth boundary with a concise explicit
label such as “Mechanism illustration” when that prevents reading a schematic
as measured evidence. Retain an additional scope limitation only when the short
label leaves a specific misreading possible; do not delete scientific scope,
units, comparison labels or provenance to shorten copy. Recheck nearby controls'
visible labels and accessible names after removing helper text.

After a structural rejection, validate the **class**, not only named instances:
retain the rejected page as a negative control, check an unmentioned occurrence
of the same class, and include a near-boundary healthy case where the context is
actually necessary. Give reviewers the primary task and original requirements,
not the author's list of supposedly necessary bands. Do not turn a rejected
candidate into a healthy control or soften the evaluator to preserve it.

The inventory cannot judge business relevance. Its verdict remains
`not_evaluated` even with complete coverage. The auditor must
perform the counterfactual reading check; this is not a machine guarantee of
design quality, and the Skill being loaded does not prove this step happened.

Basis: [NN/g's aesthetic and minimalist design heuristic](https://www.nngroup.com/articles/aesthetic-minimalist-design/)
requires enough information for the task without competing irrelevant detail;
[GOV.UK's details guidance](https://design-system.service.gov.uk/components/details/)
supports disclosure for information only some users need, not hiding information
most users need. Apply those task-dependent boundaries, not a minimalism style.

### Established methods

Select the method that answers the observed failure; do not install or run every
tool. These adapted checks work without upstream CLIs. For a full named command,
load its current entry and keep this audit's authorization and evidence boundary.

| Observed failure | Apply the established method |
| --- | --- |
| Generic composition despite clean lint | [Impeccable critique](https://github.com/pbakaus/impeccable/blob/936867543ac2576920d663cc9803597f6044f3ac/skill/reference/critique.md): judge product specificity and cognitive load before seeing detector output; reconcile both against rendered evidence. A detector's clean result does not decide necessity or user acceptance. |
| Explanations and controls compete with the work | [Impeccable distill](https://github.com/pbakaus/impeccable/blob/936867543ac2576920d663cc9803597f6044f3ac/skill/reference/distill.md) and [clarify](https://github.com/pbakaus/impeccable/blob/936867543ac2576920d663cc9803597f6044f3ac/skill/reference/clarify.md): remove obstacles rather than functionality; say each idea once, keep the fact and available action at the relevant state, and disclose uncommon detail. Apply the counterfactual above before shortening. |
| A dashboard reads like a template or instruction sheet | [Taste Skill's app-screen method](https://github.com/Leonxlnx/taste-skill/blob/12af471f627f866411b4bd785b19646d3672784c/skills/taste-skill/references/app-screens.md): use the work screen's task, objects and data; localize a failure with a useful retry and last-good time when known. Keep missing values distinct from zero without narrating every absent field. Do not import marketing-page hero or word-budget rules into an operating screen. |
| Technical truth produces an overloaded status surface | [Product Writing](https://github.com/scarletkc/agents/blob/3be29ae86c2eb29a220cc2f11c8ba21228387fbb/skills/product-writing/SKILL.md): give a summary and diagnostics distinct jobs; retain decision-relevant failure, scope and recovery while moving investigative detail to its inspection view. Judge product-authored guidance separately from attributed original content; do not rewrite source quotes to pass a copy check. |

## Images And Media

Verify:

- image request/load state and nonzero natural dimensions;
- displayed ratio versus natural ratio;
- intentional object-fit and focal position;
- crop severity at each relevant viewport;
- text/badge/caption collision with important image content;
- asset relevance to the product/domain;
- use of approved logo, imagery, and design-system assets.

For a repeated list or table with optional media, inspect real rows with media,
without media, and with a failed load, alongside a long title or description.
Compare the media slot and text bounds across those rows at the same viewport.
If imagery is a stable identity cue, missing media needs an intentional visible
state or an explicitly chosen reflow; a blank gap or text crossing into the next
column is not a healthy empty state. A successful image request in other rows
does not verify the missing-media branch.

### Optional Visual Assets Must Collapse

When a thumbnail, avatar, cover, icon, or other visual asset is optional, the
no-asset branch must collapse the reserved visual slot rather than preserve a
blank hole. Inspect a real populated row, a row without the asset, and a failed
asset at the same viewport and with long adjacent text. The text must reflow into
the freed width or into an intentional compact slot; it must not cross columns,
leave a misleading empty frame, or expose a broken-image control. If the product
instead reserves space for alignment, that choice needs a visible intentional
empty state and must still keep labels, actions, and row height stable. A loaded
asset elsewhere in the list does not verify this branch.

For a hardware catalog or topology that prefers real photographs, exercise the
existing media checks with these cases:

- Resolve the recorded model and variant from the project's authoritative data.
  Look for a matching product photograph in approved or authoritative sources
  before accepting that none is available. Verify its identity and provenance;
  visual resemblance or a nearby model name does not establish a match. Preserve
  a verified photograph as the preferred view; cut out its background only when
  permitted and the crop retains identifying features.
- Keep an explicitly labeled schematic when the exact photograph is unavailable,
  the model is unknown, or the photograph cannot decode. Do not substitute a
  similar device or remove the existing illustration merely because no matching
  photograph was found. Retain necessary unknown-model and source information.
- Inspect a normal photograph and the no-photo/unknown-model branches. In an
  authorized isolated target, also fail the photograph's actual browser decode
  or request, then inspect the visible fallback. A manually selected schematic
  does not test the image-error branch. Preserve the original target in audit-only
  mode and mark that branch unverified when no safe probe is authorized.
- Open the resulting screenshots at the required widths. Check that each image
  or schematic remains recognizable and its caption stays inside its allocated
  area without overlapping the image or adjacent text. Use geometry to explain
  a visible collision; a successful request or nonzero image size cannot prove
  the right model or a usable fallback.

Classify media before calling it broken:

- **not requested** — a rendered but offscreen lazy image has not entered its
  loading threshold; visit the audited row/section before judging the asset;
- **still loading** — a requested image has not completed at capture time;
  record incomplete evidence rather than inventing a network or asset cause;
- **broken** — the request completed but the image has zero natural dimensions
  or cannot decode.

Responsive implementations may keep desktop and mobile branches in the DOM at
the same time. Scope image readiness, geometry, scrolling, and interaction to
the branch that is CSS-rendered at the current viewport. Do not wait for or
scroll to images inside display:none, visibility:hidden, zero-size, or otherwise
inactive alternatives. Audit hidden alternatives separately only when they can
remain focusable or intercept input.

For a full-page media audit, scroll the relevant rendered rows or sections to
trigger lazy loading, wait for those requests to settle, then inspect completion
and natural dimensions. A blanket document.images.every(img => img.complete)
wait is invalid because offscreen lazy media may correctly remain untouched.

Flag default stretching and accidental heavy crop. Do not infer safe crop from
object-fit: cover alone; inspect the focal content.

## Reference Parity And Taste

When the user names a reference, open both artifacts in comparable states and
viewports. The specific reference outranks generic taste advice.

Compare measurable parameters:

- content bounds and visual center;
- heading/body size and weight;
- spacing rhythm and density;
- chrome/body color temperature;
- card, rule, and border treatment;
- image scale/crop;
- repeated component geometry;
- chart and status color semantics.

Preview subjective alternatives in the browser before editing shared tokens.
Compare rendered candidates on both the reported screen and a dense specimen.

Treat these as conditional taste findings, not universal errors:

- purple/blue gradients, glass, glow, or floating blobs;
- decorative left rails on cards;
- rounded-card repetition;
- a reporting layout that feels “one tier lower”;
- resemblance to another brand's signature motif.

They become defects when they conflict with the named reference, brand system,
product domain, actor's job, or established project rules.

### Double-blind visual critique and convergence stop gate

When a rendered page passes mechanical checks but still looks templated or generic,
pair a blind Track A visual critique with Track B deterministic browser geometry
assertions. Give the fresh-context Track A critic only the design contract and
rendered PNGs. Keep source code and Track B reports out of that context. Run both
tracks independently and open the PNGs directly as the orchestrator before
reconciling findings.

**Anti-oscillation stop gate.** Once P0/P1 defects, applicable domain anti-pattern
checklist items, and user-visible flaws are cleared, stop iterating and ship.
Disagreement between fresh critics over subjective shades or design tokens does
not justify another round.

### Visual and responsive craft checks

- **Floating or percent-translated active indicators.** Compare each active tab
  plate or step accent bar with its trigger's `getBoundingClientRect()`. Assert
  `delta <= 1px` on the intended edges across locales and dynamically expanded
  row heights. Prefer styling the active trigger directly.
- **Mid-glyph clipping in fixed-`max-height` code or export specimens.** When
  `scrollHeight > clientHeight`, check whether the clip edge cuts through the
  bottom visible line. Let short specimens expand to the closing token, or show
  a complete focused slice with an explicit expand control.
- **Synthetic CJK italics and split display words.** Assert
  `getComputedStyle(el).fontStyle === "normal"` for upright `:lang(zh)` and other
  CJK prose. Reserve italic for fonts with a true italic face. Use
  `Range.getClientRects()` to verify that both characters of a two-character CJK
  display compound share one rendered line. Chromium treats `word-break: auto-phrase`
  as `normal` for Chinese.
- **Duplicated interactive evidence across breakpoints.** Flag CSS-hidden
  desktop/mobile copies that disrupt single-match DOM or accessibility queries
  and can let state drift. Reposition one DOM node with CSS Grid or `order`.

## Mechanical Finding Triage

| Candidate | Confirm with | Typical root fix |
|---|---|---|
| orphan heading line | opened screenshot + rendered lines | copy, width, intentional wrap |
| wrapped control | screenshot + line boxes | label, control width, layout |
| clipped text | scroll/client geometry + screenshot | remove bad fixed height or provide intentional scroll |
| horizontal overflow | document and section geometry | correct min-width, grid, or responsive alternative |
| wrong scroll owner | wheel/keyboard journey | min-height contract and scoped overflow |
| same-row drift | sibling bounding boxes | shared anatomy or reserved helper slot |
| dense-item collision | opened dense-state screenshot + affected bounding boxes | collision-aware layout, reserved lanes, stacking, or a responsive alternative |
| deferred/broken image | request state + visible-branch screenshot + natural dimensions | trigger the lazy row, then repair the actual asset or loader |
| image ratio/crop | natural/display ratio + screenshot | matching aspect ratio and deliberate object-fit |
| underfilled first viewport | inner/outer widths + content bounds | reset emulation or repair container/grid |
| focus obstruction | keyboard traversal + screenshot | scroll-padding, overlay position, or modal contract |
| repeated-card density | whole-page comparison | stronger information architecture |

The script reports candidates. Confirm their user-visible effect before
assigning impact. Aesthetic heuristics should normally remain warnings.

## Invalid Fixes

Reject these responses to a finding:

- rename a class to evade the detector;
- add overflow: hidden to erase evidence;
- shrink all type until it fits;
- remove a feature to make a snapshot pass;
- update every visual baseline without isolating the intended change;
- accept a fresh empty state as proof of the populated branch;
- claim a screenshot was reviewed without opening it;
- replace a real GUI requirement with a handler call or headless click;
- fix one occurrence without scanning the repeated component family;
- apply a universal aesthetic rule when the project reference says otherwise.
