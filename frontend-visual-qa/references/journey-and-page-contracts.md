# Journey, Browser-Output, And Page-Type Contracts

Load this reference only when the audit includes state transitions, routes,
overlays, browser-owned output, native shells, complex page types, maps, or
review/annotation workflows, including summary-to-detail disclosure.

## Evidence Boundary

Use the visible surface that owns the behavior.

- Use real browser or native GUI evidence for browser chrome, downloads,
  clipboard, popup blocking, print preview, permissions, drag regions, and
  native-window interactions.
- Use same-state DevTools or project E2E for routes, DOM geometry, focus order,
  overlays, and repeatable interaction states.
- Use fresh headless runs only as mechanical diagnostics. They cannot prove an
  authenticated, seeded, or native state unless the project harness reproduces
  that state.
- Mark unavailable GUI-owned checks unverified. Do not silently substitute a
  handler call, source inspection, or headless click.

Keep authentication state inside the project's fixture, storage-state, or test
harness. Do not load a user's personal browser profile into the bundled script.

## Journey And State Matrix

Write the affected transition before clicking:

    entry -> ready -> active -> processing -> success/error -> recovery -> ready

For each relevant state, verify:

- the visible trigger has one clear owner;
- the state name and current work are understandable;
- global, floating, and page-local surfaces agree;
- long-running work exposes progress or a safe escape;
- error copy preserves feature context and gives the next safe action;
- retry/cancel/recovery returns to a usable state;
- stale async completion cannot overwrite a newer state;
- advanced modes show a one-step path back to the default workflow.

Do not require every possible state for a local visual-only change. Cover the
states affected by the implementation or explicitly requested by the user.

### Shared-view comparisons

Use only when switching between states, configurations or revisions that share
a viewpoint. Skip this check for a static page.

1. Wait on first open and after each switch until the intended object's
   distinctive features are visible and stable across frames. Reject a blank
   canvas or stale frame even if the viewer exists, a request returned 200 or
   a fixed delay elapsed.
2. Capture each state alone in full, then each supported split or overlay at
   the same camera angle, framing and zoom. Check unchanged landmarks for
   alignment and spacing. Flag any automatic recentering or fit that changes
   the comparison scale or viewpoint.
3. Check each full view against its own reference. Count repeated features
   such as holes and map their positions from a fixed landmark. Trace each
   side of the split or overlay back to its full view. Inspect both edges of
   every seam for missing or doubled holes, even when the total matches.
   Move the divider where possible. If the discrepancy follows it, report a
   rendering defect. Rule out occlusion, viewport clipping and stitching by
   repeating the comparison from a shared unobstructed angle before attributing
   a difference to the object.
4. On mobile, exercise each supported two-pane layout. Read both settled pane
   bounds together with `getBoundingClientRect()` or inspect the screenshot.
   Verify vertical separation for stacked panes and horizontal separation for
   side-by-side panes, including which state comes first. Reject overlap or
   reversed order against the layout contract. Never infer the arrangement
   from viewport width or a CSS breakpoint alone.

### Operational Asset Review: Select, Understand, Resolve

When the user disputes a workspace's hierarchy, start from their original task,
not the current tabs or the author's checklist. Separate stored facts, the
person's intended decision and computed attention reasons before judging the
grouping. For example, a renewal plan, a registrar's auto-renew setting and an
unresolved usage conflict are different facts; acknowledging a warning does not
resolve the conflict. Ask a reader unfamiliar with the implementation to identify
the object, present state, available action and expected result from the screen.

If the hierarchy remains unsettled, use the existing `interaction-design-board`
workflow to compare viable interaction models before another structural patch.
If the user's latest instruction already settles the behavior, implement and
audit that decision without reopening the choice or requesting approval again.
Keep layout decisions with the project's product contract.

For a changed asset ledger and inspector, exercise the applicable sequence:

    ordinary entry -> select A -> select B -> filter/page -> Back -> refresh

Observe the selected identity, visible highlight, detail content, URL, draft and
focus together. Follow the product's selection and draft policy rather than
inventing one. If whole-row selection is supported, exercise ordinary cells,
keyboard activation, repeated selection, text selection and nested controls;
checkboxes, buttons and links must retain their own actions. Cover empty results
and explicit object links when selection or filtering changes.

Compare the whole workspace before and after opening or switching details at
the requested desktop widths. Record actual viewport and pane widths, header
positions, column readability, unused space, overflow and scroll owners. A wider
pane alone does not pass if it reflows navigation, obscures the next row or leaves
a short ledger stretched across an unnecessarily wide canvas. A persistent
selected-object inspector can suit repeated review; an overlay can suit brief
inspection. Neither is a universal default, and neither desktop case introduces
mobile work outside the user's scope.

Follow an issue action through resolution, not merely navigation. In a fixture,
an asset planned for retirement can still be an application's active address.
Open its specific issue, identify the exact address and supported correction,
cancel once to verify no mutation, then save the authorized correction. Read back
the affected records and the original asset's attention reasons. Opening a
generic application page, hiding a row or changing a count without removing the
actual conflict does not establish completion. Use isolated data for writes;
visual review does not authorize changing real renewal or ownership decisions.

For independent review, supply the raw user request, immutable candidate and
relevant observed sequence. The reviewer must be able to reject the task model
or composition as well as individual controls. Preserve a healthy control, such
as a readable persistent inspector or a valid unresolved warning, so an audit
does not reject a pattern simply because it is permanent or still needs work.

For changed asynchronous loading or saving, the executing auditor uses the
authorized project harness to distinguish success, a delayed response, an explicit
failure, no response headers, and headers followed by a body that never completes.
An eventual error does not exercise permanent waiting. Observe the visible exit
and usable recovery under the product's declared deadline or cancellation contract;
do not import a universal timeout. Preserve already-readable content where promised.
For an uncertain write, verify the existing readback/idempotency path before any
retry; a timeout does not establish that the write failed. Release a held response
after recovery or navigation and check that it cannot overwrite current work or
repeat completion feedback. Keep a normal-success control. This is a journey the
auditor must exercise; the generic visual sweep does not simulate these failures.

For a changed multi-item read or batch result, the executing auditor uses the
authorized project harness to fail one known item while the enclosing request
succeeds. Reconcile the expected identities with the visible successes, failures
and unread items; failed items must not disappear or be labelled complete. Read
the failure and its safe next action from the ordinary render, not a hidden DOM
node. If the product permits retry, trigger it and verify it targets the original
failed selection, replaces the failure with the correct content, and preserves
successful work. Keep uncertain writes behind the project's existing recovery
contract; this recipe does not authorize resubmission. Exercise an all-success
control as well. No generic sweep determines per-item completeness or safe retry;
retain the exact selection, visible outcome and recovery observations in the audit.

### Long-running upload/AI modals and facet-to-list parity

Opening an upload or AI-assisted search dialog to its idle dropzone proves only
that the trigger mounts; it misses client-side fetch aborts, backend timeout
cliffs, and broken result rendering that surface only under a real payload.
When auditing a changed multimodal or long-running modal workflow:

- Submit a real representative asset through the ordinary file input or drag
  target and observe the complete `upload -> processing -> settled results`
  transition against the live backend rather than a mocked stub.
- Confirm the SPA/client request deadline for that route accommodates the real
  model plus retrieval latency and that timeout/failure banners render localized
  actionable copy rather than a raw global HTTP-client timeout string.
- Visually inspect the settled screenshot and verify rendered thumbnails load
  (`img.complete && img.naturalWidth > 0`), refinement chips/actions stay inside
  the dialog bounds, and `scrollWidth <= innerWidth`.

On filterable libraries and dashboards that display both a summary/facet count
and a filtered list on the same scope, verify numerical parity between the
summary/facet counter and the rendered list total for the tested filter, and
visually spot-check real production-shaped filtered results rather than empty
or synthetic fixtures so severe under-recall or false-positive exclusions are
caught directly on screen.

### Collection readiness and retained context

For a collection that opens reports or keeps unfinished work, bind the expected
answers and preservation policy before driving it. Use this concrete matrix to
separate outcomes that a row-count or DOM-presence assertion conflates:

| State or action | Observe through the ordinary UI | Counterexample to reject |
|---|---|---|
| Collection rows have arrived | Read the promised summary for each expected item; distinguish true missing data from a failed read. | Rows exist, but their summaries say the read failed. This is neither usable summary content nor a healthy empty collection. |
| Open a report with a repeated title | Check the requested report identity, its readable body and addressability where promised. | A readable report with the same title belongs to another record. |
| Return to the collection | Compare the selected record, filter, actual scroll owner and focus against the bound return policy. | The exact report opens correctly, but returning clears the filter and moves the reader to the top. |
| Close, discard, then change scope | Exercise each action separately under the product's draft policy. | Closing loses unfinished input; explicit discard resurrects it; another scope inherits it. Preserving everything indiscriminately also fails. |
| Leave an inactive view mounted, then press Escape in the active view | Deliver the real key with ordinary focus; observe dismissal, focus and preserved context. | An invisible cached dialog node causes a global modal-presence check to swallow Escape. |
| Assert current visible content | Read the active rendered surface and check hidden retained nodes separately. | `textContent` or an unscoped text locator finds an old report still mounted under `display:none` and declares it current or duplicated. |

Retention is a useful healthy control: an inactive mounted view may legitimately
keep drafts or reading state. DOM presence alone proves neither a visible defect
nor an active modal. Conversely, an accessible role or visible box alone does not
establish that its content answers the actor's question. Preserve separate verdicts
for collection readiness, exact reading, return and unfinished-work boundaries.

Source-checkout calibration: `evals/files/collection-context-fixture.html` is a
self-contained synthetic collection with repeated report titles, a scrolled list,
scope-bound drafts and a hidden retained dialog. From an **existing Playwright
project** with an installed Chromium, run
`node --test <skill-root>/tests/test_collection_context.mjs`; the test resolves that
project's `playwright`, `@playwright/test` or `playwright-core` dependency from the
working directory. Missing renderer/dependency fails explicitly; this command does
not install one. Set `COLLECTION_CONTEXT_EVIDENCE_DIR` to retain screenshots and
observations. The same output-level assertions distinguish healthy journeys from
deliberately faulty controls. The fixture declares its draft policy;
it does not impose that policy on another application or certify its semantics.
These source-development resources are excluded from the runtime package and are
not prerequisites for ordinary audits or evidence of a deployed product passing.

For nested zoomable workspaces, the executing auditor treats the ordinary entry,
enlarged mode, affected zoom levels and return-to-ordinary as separate states.
An enlarged canvas cannot certify the shallow ordinary pane. Record its rendered
node set, pane dimensions and settled viewport before judging fit; an empty or
transient canvas leaves that state unobserved. When sizing or fit changed, resize
the pane itself, including a resize that keeps the same column count.

For fixed cards with inverse-scaled text, inspect every visible title, date and
preview field. A contained box can still paint half a line. The sweep's
`paintedText` observation detects substantial vertical fragment clipping; whole
omitted lines, horizontal ellipsis, scroll windows and clip-paths need separate
pixel/journey judgement. Transparent captions can cover control icons while
clicks succeed: compare painted bounds, inspect the crop, then trigger the real
control. These checks support geometry, not comprehension or semantic fidelity.

Keep each state's verdict and limitations when composing the result. A passed
child return or enlarged view does not upgrade another state's partial verdict.
No automatic tool enforces this scope comparison; the executing auditor must
apply SKILL.md's completion gate to the original user contract.

### Operational attention across views

When a change affects live status or attention, the executing auditor follows
one authorized object from the ordinary list into its attention filter, group,
detail and original record. Bind the same source identity and observation;
compare all affected surfaces against the project's existing state interpreter.
A job's running lifecycle may coexist with native waiting; a correct badge does
not establish that the user can find the pending action.

Use an actual waiting object when available. Enter through the ordinary filter,
read its context, and, only with existing write authorization, answer through its
bound original input. Verify the same object updates and leaves attention when
the project's contract says the pending action is resolved. An unavailable input
keeps that transition unverified; do not restart the task or resend an uncertain
answer to manufacture completion. Keep nonwaiting and invalid/stale-evidence
controls: they must not gain verified attention merely to make waiting visible.
Check incomplete detail counts separately from confirmed complete zero counts.
Retain the observed identities, filter membership and transition results; this
recipe supplies no generic state classifier or additional write authority.

When the project distinguishes observed condition from attention or retention
intent, compare two objects with the same adverse condition but different
confirmed intent. Check default ordering, attention membership/counts and
list-to-detail wording against that contract; an accurate failure badge alone
does not pass. Verify the existing route for finding excluded records. If
restoration is supported and authorized, verify the same object returns to the
expected attention position. Reopen the original route and check persistence.

Do not infer intent from expiry, disabled automatic renewal or absence from a
provider inventory. Use declared decisions; keep unknown intent on the project's
existing review path. Excluding intentional retirements must preserve attention
for a still-retained failing control.

### Continuous zoomable maps

Use this recipe when the product promises an overview and deeper workflow or
task detail through continuous zoom on the same map. A map that intentionally
uses discrete levels has a different contract; do not invent continuous LOD as
a universal requirement. Reuse the existing camera and input harness.

Before driving, take the accepted pre-change map and the user's corrections as
the reference for protected grouping, node identity, relationships and return
behavior. Record what the actor must learn at each promised reading level. For
example: the overview explains the business loop; a closer view explains a
workflow; detail identifies its inputs, outputs and associated work. The newest
candidate alone cannot define what survived.

Exercise the affected sequence in the actual application and viewport:

1. Establish the entry, actor and active map revision using the target and
   freshness checks in the main workflow. Capture the ordinary shell and map
   together before inspecting a standalone or enlarged rendering.
2. Move over a named map feature and deliver small wheel or pinch increments
   through the authorized input channel. Inspect intermediate frames around each
   disclosure boundary, then reverse direction. Record visible new information,
   camera state when available, and the corresponding feature's position.
   Larger text or a smooth camera animation alone does not establish LOD.
3. Where the contract promises pointer-anchored zoom, follow the same named
   content point under the pointer. Check for unexpected recentering, detached
   labels, stale completion after reversed input, and rapid appearance/disappearance
   around a boundary. Judge gain against browser-received input using the linked
   wheel recipe, not the automation request's delta.
4. Read the newly disclosed relationship at the intended level. Follow an input
   into an action and its output, or explain the task's relationship to the
   workflow, using visible evidence. Look for overlapping layers, faded duplicate
   labels and detail clipped by the real host's navigation or toolbar. A wide
   concept image or an open-state flag cannot clear these failures.
5. Exercise the affected existing controls: pan, fit/return to overview,
   region navigation, task search and its return path. Check historical-version
   opening and return only when that is a supported affected journey. Confirm
   the selected object, source and relevant reading state rather than merely
   observing that another view opened.

Use these counterexamples to calibrate the verdict:

| Rendered behavior | Judgment under a continuous same-map contract |
|---|---|
| Buttons or scale thresholds swap independent overview and detail diagrams. | Discrete switching; it does not demonstrate continuous LOD. |
| The camera moves continuously, but every detail layer appears together and becomes unreadable. | Camera continuity passes; useful disclosure fails. |
| The standalone map is readable, but the ordinary embedded map clips the required detail behind the host chrome. | Standalone evidence does not pass the consuming surface. |
| Detail is deferred at far zoom, becomes readable while zooming, and disappears predictably on reversal while spatial context survives. | Healthy disclosure, provided the actor's promised questions are answered at their intended levels. |

Retain only the affected states, visible answers and reference comparisons in
the existing report. Do not turn the recipe into a camera rewrite, force every
detail into the overview, or claim physical trackpad feel from synthetic input.

### Embedded readers and semantic zoom

Use this bounded recipe when an affected workspace moves from cards or summaries
into an embedded reader. Load the browser-observation traps before running it;
this is a journey through the existing harness, not a replacement camera or parser.

- Record the selected object's source identity, filter/query, loaded range,
  actual body scroll position and focus before entering. Assert the visible new
  information at each semantic layer; larger empty geometry is not disclosure.
- Put real keyboard focus inside the iframe and deliver actual key down/up for
  Escape. Check the visible upper layer and its usable focus target. Testing only
  the parent document misses keyboard ownership across documents.
- Return and reenter the same object; compare reader/document identity where
  retention is promised, range, scroll, expanded content and current find state.
  Use the actual scroll owner, not a guessed body/document scroll property.
- For bounded Find, qualify a no-match result by the loaded range and use the
  existing history/pagination path before inferring whole-document absence.
  Read the product's Find contract before prescribing state changes: when its
  scope hint is active for focus or a nonempty query, test empty-but-focused,
  nonempty-but-collapsed and clear-then-blur separately. Clearing the query alone
  does not end focus. Keep the required scope explanation visible at the point
  of search, not only in a disclosure that closes on focus. For a shared Reader,
  include a host without the optional scope declaration as a healthy control;
  preserve its query, pagination, scroll and return behavior rather than imposing
  the scoped host's hint or inventing new clear/scroll semantics.
- Hide the selected object with an authorized filter or no-match query, then
  trigger its retained reading action. Check that it reads the same object and
  preserves the filter; disabling the action or clearing the query cannot certify
  a contract that promises reading outside the filtered list. While reading,
  change the affected filter/layout and check the promised viewport preservation.
- Reverse input during entry/exit, then select another object and wait for the
  old completion. It must not reopen the retired layer, bind the old source or
  steal focus. Include ordinary current input and repeated entry as healthy
  controls; blocking every completion is not a fix.
- If gesture policy changed, exercise the relevant mouse/continuous/pinch
  sequence and a zero-input control. Check both hint and viewport. Plain reader
  scrolling stays with the reader when promised. Synthetic wheel events or CDP
  modifier gestures do not prove physical trackpad feel or hardware identity.

Record only affected states and the actual results. Missing source, unavailable
body or a hidden/throttled test target keeps the dependent verdict unverified;
preserve the product's own unknown/read-only boundary.

#### Long-document reading positions

For timed course prose with an original-video player, also use
[course video reading](course-video-reading.md) for real playback, fixed-area
offsets and orientation/state-retention checks. It includes healthy and injected-failure controls.

When a change affects a long document's outline, active-section cue or source
sidebar, the executing auditor selects relevant positions through the existing
project harness. Keep the same document/version and actual scroll owner; use
representative uneven short/long sections instead of testing only equal-height
fixtures. This recipe adds observations, not a required sticky layout or a
generic active-section algorithm.

- At the top, where several headings may share a viewport, compare the active
  cue with the content actually being read. A later section's greater visible
  area alone does not establish the intended reading position. Use the product's
  navigation contract and record ambiguity rather than inventing one.
- Follow an explicit outline jump, then ordinary scrolling and the return from
  original evidence. Verify the cue, heading/focus and document identity after
  each transition. A cue that immediately snaps away from the chosen section
  needs explanation even when the destination exists in the DOM.
- Open a late citation after deep scrolling, including an expanded adjacent
  form or panel when that changes the available space. Read the source title and
  context, use its primary inspection action, then close and return. Inspect
  visibility and hit ownership of the actual controls; focus on an offscreen
  title or a programmatic click cannot prove a usable path.
- At the document's final paragraph and affected compact/large desktop sizes,
  inspect the text, wrapping highlights and sidebar overflow. Verify that
  necessary context and actions remain reachable, any extra scrolling is
  discoverable, and the sidebar does not conceal document actions below it.

Keep a healthy ordinary reading/return control alongside the reproduced defect.
For a promised Reader return, leave a nonempty Find query and scroll the actual
reading container away from zero before leaving. Reopen the same document and
version through ordinary controls; compare its identity, query, visible passage
and scroll owner. Wait for the Reader to be visible with nonzero layout before
measuring: a retained hidden pane reporting zero scroll does not by itself prove
lost position. Keep a visible reset-to-top as the failing control and a restored
passage as the healthy control; switching documents tests a different contract.
Retain screenshots of the failing and repaired positions with their version
identities, and record the observed cue, visible heading, controls and return
target. Reuse unaffected evidence; do not run a full viewport/state Cartesian
product or claim physical-device behavior from desktop captures. Existing
source-inspection checks still decide original-content fidelity and misbinding.

#### Reader usability counterexamples

When reader sizing, surrounding navigation, selection or overlays change, use these observed
failure shapes to choose the affected checks. Retention alone does not establish
reader usability; neither build success nor a matching iframe resolves these failures.

| Observation | What the executor must establish |
|---|---|
| The document, Find and scroll survive return, but the body has zero height or only a clipped sliver beneath a long title. | Inspect the ordinary, populated page with its actual navigation and title; read the body and use its controls. Measure the body rather than the iframe shell. A larger frame is not a pass if the prose remains unreadable. |
| A status bar outside the Reader's bounded layout preserves the document, Find and scroll but pushes the final record beyond the parent clip. | With the failure visible, ordinarily scroll the actual body to its end and read the final prose and footnote through the parent clipping boundary. Check the same state after recovery; hiding the failure or retaining the iframe alone does not establish usability. |
| A new global action changes the mobile grid, or a relationship overlay stays above the original-text control. | Inspect the complete header and reader together, then use the ordinary visible control. Compare the hit owner at the pointer with the promised action; DOM presence or a forced/programmatic click cannot clear an intercepted control. |
| The original-text request succeeds, but the reader closes when the list and the reader identify the same record by different handles. | Open the ordinary list item and check that the correct body remains readable after the response and selection update settle. Return and reopen the same item. In isolation, pair the same-record alias with a real source change and verify that only the new source can supply the current body. |
| Returning appears to recreate the reader, but the driver changed viewport or emulation between observations. | Mark that comparison inconclusive, bind the same settled viewport and repeat only the affected journey before attributing the recreation to the product. Refresh element references after a driver operation invalidates them. |

Keep a healthy same-target reading/return control alongside the failure case.
Preserve the promised document, query, range and actual scroll owner while also
reading usable body content. Use the project's reading requirement; an observed
pixel height is not a universal minimum. A narrow-browser result does not supply
unperformed physical-phone, keyboard or native-intervention evidence.

Source-checkout calibration: `evals/files/reader-status-bar-fixture.html` and
`tests/test_reader_status_bar.mjs` pair retained-but-clipped and bounded status-bar
layouts. The fixture is a reduced synthetic example, not a deployed Reader;
the test runs through an existing project's Playwright dependency. It checks
geometry and literal source preservation, not semantic copy necessity.

Treat these as Major unless the project taxonomy says otherwise:

- a primary action blocks indefinitely with no recovery;
- success is shown when the operation failed or produced the wrong artifact;
- the UI returns to an unrelated feature or mode after error;
- a user can enter an advanced mode but cannot identify or leave it.

Before closing a nontrivial journey audit, repeat the main path without
developer context and ask what a tired or first-time user will misunderstand
first. Check trigger ownership, return-to-default, recovery, runtime truth,
internal language, manual burden, and which regression guard catches the miss.

### Inline previews on a shared canvas

When the task is to compare and operate source pages in place, match the visible
cards to the requested source set. In the delivered canvas, keep two cards
visible and exercise ordinary wheel and click input on the live previews.

1. Record both previews' actual scroll positions and the canvas transform.
   Wheel over the first preview. Verify content below the initial viewport
   becomes readable and that its neighbor and canvas transform stay put.
2. Use a source-page control in the second preview, then wheel over it. Verify
   the control result and the second scroll position. Check that the first
   preview stays where you left it and both cards remain visible on the canvas.
3. Wheel over confirmed blank canvas and check the promised pan or zoom. If the
   feature has a toggle, exercise the original mode as a control. When promised,
   check annotation and focus or zoom in place as well.

Record the actual input target and observed state. For scaled iframe previews,
locate the rendered hit point before sending input. Opening a single-page
reader or a separate comparison layout does not exercise the shared canvas.

### Refactor Preservation

Apply this recipe only to affected UI refactors, category splits, or navigation
changes. The auditor performs it through the existing project harness and
authorized Level A/B journeys; the bundled layout sweep does not inventory old
capabilities or decide data preservation. A copy-only edit does not require it.

1. Resolve a full immutable pre-change commit or release and read its relevant
   routes, controls, and consumers, for example with `git show <commit>:<path>`.
   List the original user operations and outputs in the existing audit contract.
   Compare product names and labels with the latest approved naming authority
   outside the refactor's write scope; neither old implementation labels nor new
   defaults can overturn an approved rename. An unavailable baseline leaves
   preservation unverified rather than letting the new UI define the old scope.
2. For each affected consumer, name its inclusion rule and expected record IDs
   from independent project data. A browsing list, source review, domain check,
   and relationship lookup may consume different sets. Trace a changed shared
   filter to each of those consumers; hiding a category from one list does not
   authorize removing its records from every check or query. Verify default and
   affected combined filters with a representative included/excluded record.
   For paginated or bounded views, include a known required record outside the
   initial or newest window and exercise its normal read path. Derive the expected
   set from the selected scope's authoritative record, not the returned page or
   visible list. A missing body may remain unknown only after its read coverage is
   established; inability to read is not evidence that the body does not exist.
3. Map each original operation to its current visible entry and exercise it.
   Confirm the resulting answer or output and reconcile record identities,
   relevant fields, relationships, and retained drafts through the ordinary
   read/reopen path. Compare IDs and values, not only counts or label matches.
   Mark approved retirements with their authority; an unreachable old action or
   an omitted record remains a regression even when the new screen looks clean.
4. For a confirmed regression, run the smallest project probe against saved old
   evidence or an authorized isolated faulty version, then the repair. Include a
   healthy near-boundary control. Inspect the same affected journey on the real
   current page at Level A/B; source, build, and handler assertions alone cannot
   close the rendered finding. Leave unavailable page or write evidence explicit.

For an iteration on an approved dashboard, open the fixed entry at the
audience's normal zoom and intended viewport. When deep links exist, open one
in a fresh context. Compare the default visible charts and controls with the
approved baseline. A chart reachable only under a new disclosure fails when the
approved view showed it by default, unless that visibility change is explicitly
user-approved with recorded scope and authority. If source-backed covers are present, follow
one to its source and verify its identity and framing. For linked views, switch
a representative time or scope selection through the ordinary controls and
verify that the selected period, affected charts, and the opened record agree. A build, a screenshot, or a chart count
alone cannot establish this combination.

For a message reader, use one archived reply whose source contains an attachment
or a forwarded bundle. Follow the reply to its source, open the nested item,
verify the actual attachment opens or plays, then close the detail and confirm
return to the originating message. If the reader offers a thread view, repeat
from that reply and reconcile the discussion root, original content, and reply
relationships against the source. Include the original link or media card when
it starts the discussion.

For a virtualized list or a list performance fix, pick a target near the end of a
representative real large list from authoritative data. Open its deep link and
find it through ordinary search. Check the same item identity and visible content
after both actions. Measure any claimed speedup from the user action until the
correct item is usable. Report an isolated function timing as a component measure.

For a catalog or topology refactor, apply the same preservation recipe to these
representative reading tasks:

- Read each relationship's role from authoritative data. Distinguish a production
  deployment from a machine used for maintenance and a runner used for standard
  CI. Verify that the visible labels and detail view let the reader identify
  which machine hosts the service; a shared "related" label must not turn all
  three roles into deployment claims. Keep an unknown host unknown.
- Use a query with a known match initially below nonmatching records. Verify the
  task's promised search priority in the visible list; highlighting a match in
  place does not prove it was brought forward. Open that result and verify its
  identity, relationship role and selection context in the detail view. Change
  or clear the query and follow the promised return path; compare the visible
  selection and context with the pre-change contract rather than requiring a
  new retention behavior.
- Keep a genuine production-host record as a healthy control. Check the mixed
  roles and search/detail journey as separate outcomes; a correct total or an
  intact diagram cannot establish either one. Retain necessary provenance and
  uncertainty while removing redundant explanation.

Retain a compact map in the existing report:
`old operation -> current entry -> expected IDs/values -> observed result -> evidence/verdict`.
Reuse unchanged passing checks bound to the same content and inputs; rerun only
changed or failed checks, unresolved cases, and repository-required checks. Stop
when the affected operations, consumer sets, and retained work are accounted for;
this recipe does not require a full-product regression on every edit.

### Delayed Completion And Reopened Work

Use these recipes when an affected editor or batch workflow can outlive a
selection, navigation, or component instance. Cover the affected journey, not
every asynchronous operation in the product. Use an authorized isolated project
fixture with synthetic objects A and B and the existing response-holding harness.
Hold delivery of a response without cancelling or replaying the submitted write;
record its original target, request identity, and server result. If that harness
or write authority is unavailable, specify the missing prerequisite and leave
execution unverified. Do not manufacture races in production.

**Editor save, leave, and reopen**

1. Open A through the visible control, enter a recognizable first draft, and
   submit once. Hold its success response after the fixture server accepts the
   write. Record the original object target and submitted value.
2. Before releasing it, navigate A -> B -> A, reopen the editor, and enter a
   distinct second draft for the same A. Separately exercise browser Back out
   of the pending editor and reopening that same object; matching object IDs
   alone must not make the old editor own the new draft.
3. Release the old response. Inspect the actual current page: its selected
   object, route, editor, and second draft must remain the newer state. Close
   and reopen through the product's draft-preserving path and verify the second
   draft is still visible. Do not use an explicit discard action for this check.
   Read the fixture server independently: the already submitted write may
   finish on its original A, but must not target B or be submitted again.
4. Repeat the late-response branch with a real fixture failure or conflict.
   Its stale error must not replace the new editor or erase its draft. Confirm
   a normal, still-current save succeeds and clears only its own accepted draft;
   a current failure retains editable input and an actionable recovery path.

**Batch preparation, leave, and recover**

1. Start maintenance of a selected synthetic batch and hold its preparatory
   GET. Leave that workflow, reopen it, and enter a new batch. Submit the new
   batch once, capturing its text, request identity, and real server result;
   hold its response as needed to keep recovery pending.
2. Release the old GET. It must not initiate a POST for the retired preparation,
   overwrite the new batch text, or replace the new pending request identity.
   Observe emitted requests as well as the current page; an unchanged draft
   can hide an unintended server write.
3. Leave and reopen while the new POST is pending, then release its response.
   Inspect the displayed batch and resume through the normal recovery control.
   Read back the original request identity from the fixture server and verify
   its result belongs to the submitted new batch. Recovery must not create a
   fresh identity or duplicate an already submitted POST.
4. Exercise ordinary batch preparation and recovery without delayed responses
   as a healthy control. Where the component runs under React StrictMode,
   also use its actual setup -> cleanup -> setup lifecycle and confirm the
   second live setup still permits a current save or preparation. A permanently
   retired guard that blocks all writes does not pass either recipe.

Retain a compact map of `held response -> navigation/new input -> release ->
current visible state -> reopened draft -> server readback`. Handler tests,
storage contents, DOM flags, and request counts support this map; none alone
proves that the user's reopened editor displays the correct work. For fix
closure, use the same bounded recipe against saved old evidence or an isolated
old implementation as a negative control. Keep server-side object-period/version
write contracts in the project's own specification and tests.

## Summary-To-Detail Disclosure

When an affected control reveals an explanation, breakdown, inspector, or other
detail, audit the questions each state lets the actor answer. The auditor executes
this through the authorized Level A/B interaction and the project's independent
reference; no bundled text-count or DOM-node metric decides whether detail is useful.

1. Freeze the actor's question for the collapsed view and the question promised
   by the expanded view from the user/task contract, before clicking. Keep facts
   needed for the ordinary task visible initially; a concise disclosure label
   should identify what the secondary view adds.
2. Inspect the collapsed render and answer its question from that render alone.
   Record the visible values, relationships, or evidence used. A correct grand
   total cannot establish that a requested contribution breakdown is visible.
   For contribution views, quote the visible work or result that answers who did
   what. Names, lifecycle events and repeated missing-content warnings cannot
   establish that answer. A verified source gap may be shown with an actionable
   coverage state; record the unanswered question rather than granting a pass.
   When the brief asks readers to distinguish collaborators' responsibilities,
   compare their visible original work or results at the intended reading level
   and state what each contributed without relying only on opaque identifiers.
   Shared roles and repeated layouts are healthy when the work supports them;
   a far-zoom overview may defer that detail to the promised reading level.
3. Trigger the actual control, then read and extract the newly visible granular
   rows, relationships, explanations, or supporting evidence. Answer the expanded
   question using that evidence, naming what was unavailable while collapsed.
   An open flag, changed text, extra nodes, or more pixels cannot supply the answer.
   Nonfinancial detail may supply an explanation or source evidence rather than a table.
4. Reconcile the observed answers against an independent project-authoritative
   fixture, record, or calculation. For quantitative breakdowns, check component
   identities, exact quantities, units, inclusion rules, and time ranges/cutoff,
   as well as their relationship to the summary. Distinguish each period's value
   from a cumulative value and an unfinished period from a complete one. Agreement
   between two UI states is not independent evidence; unavailable reference
   leaves that claim unverified.
5. Close and reopen as relevant, and retain a compact evidence map:
   `state -> actor question -> observed answer/evidence -> reference -> verdict`.
   Fail the promised detail when it merely repeats the summary and leaves its
   question unanswered. Retain a repeated summary/total when it anchors the new
   breakdown or permits reconciliation; repetition alone is not a defect.

For fix closure, exercise the rejected old state as a negative control and a
healthy near-boundary case: a real breakdown that also repeats its total should
pass. Use saved old evidence or an authorized isolated fixture when needed, label
synthetic evidence, and do not mutate the live target to manufacture the defect.
Stop after the affected questions and relevant existing journey regressions are
resolved; do not turn this check into a whole-page redesign.

The split and expectation checks apply
[NN/g's progressive-disclosure guidance](https://www.nngroup.com/articles/progressive-disclosure/).
The essential-content boundary follows
[GOV.UK's details guidance](https://design-system.service.gov.uk/components/details/).
These sources do not prescribe one detail format or prove this target's correctness.

### Nonblocking diagnostics during refresh and return

When secondary diagnostics share a surface with ordinary work, the auditor
separately checks the data condition, the user's disclosure choice and the
component lifecycle through authorized Level A/B interaction. Bind the expected
initial state, refresh behavior and return policy to the product contract before
testing; an error count alone does not decide which panel should open.

| Transition | Inspect in the actual render |
|---|---|
| Open the ordinary collection while another source is unavailable | Required uncertainty stays visible, the main work remains reachable, and secondary reasons follow the contracted default. |
| Explicitly expand diagnostics, then receive a real data refresh | The complete reasons remain readable and the disclosure follows the contracted update policy; test both continuing errors and recovery. |
| Explicitly collapse diagnostics, then receive a new failure | The summary updates without unexpectedly reclaiming the main work area when the contract gives the user control. |
| Enter a task, then return to the collection | Check the promised object and reading context plus the diagnostic state. Distinguish a retained component from a remount: preserving a choice during refresh does not prove that choice survives navigation. |

Use a blocking failure of the selected task as a healthy boundary control:
its essential explanation and safe next action must remain visible according to
the recovery contract. Do not prescribe universal default collapse or persistent
expansion across remounts. Read the collapsed summary, expanded causes and main
work after the affected transitions; an `open` flag alone cannot establish their
usability. Reuse the rejected old evidence for fix closure, keep refresh and
return verdicts separate, and stop after the affected lifecycle cases are resolved.
These are auditor checks; the generic layout sweep does not enforce them.

## Authorization, Mode, And Runtime Truth

Apply these checks only when authorization, modes, providers, or runtime status
are affected, or when the user requests a broad gate.

- Test signed-in-but-unauthorized separately from logged-out and privileged.
  Use a genuinely role-less, membership-less, tenant-less, or permission-less
  fixture/account; seeded admin accounts often hide this branch.
- A rejected data request does not prove the UI fails closed. An unauthorized
  user must not receive the privileged shell, entries, and actions only to hit a
  dead end on every click. Show a plain actionable no-access/request-access or
  contact-admin surface instead.
- List mutually exclusive modes and the owner of each trigger. The same key,
  button, or gesture must not silently mean unrelated actions unless the current
  mode is unmistakable, switching is explicit, and default recovery is one step.
- Compare visible provider, model, hardware/runtime, progress, and blocker copy
  with the authoritative selected configuration plus current status payload or
  logs. A label cannot verify itself. After switching, stale async completion
  must not overwrite the newer path.
- Keep raw paths, stage codes, and machine identifiers in diagnostics. User
  status should say what is actually selected, what is happening, and the next
  safe action.

## Route And Addressability

### Default entry and late-arriving data

When the claim concerns what users see on opening the product, test the ordinary
entry separately from an explicit object deep link. Record the expected startup
state from the product contract, including saved-selection policy. Open the
canonical URL in its intended authentication state without adding an object ID,
preselecting content or clicking into the improved view to rescue the result.
A successful detail view does not settle the default-entry claim.

For an affected multi-source or staged-loading entry, use the existing isolated
harness to control response order, then verify the representative real entry:

| Synthetic sequence | Observation to decide against the product contract |
|---|---|
| Fresh empty first source, then valid work from another source | Does the later work reach the promised startup view without a manual rescue? |
| The same sequence after an explicit deep link or user navigation | Does the original selection or user-chosen view retain precedence? |
| Complete fresh empty results from every contracted source | Is the legitimate empty state usable without invented work? |

Record visible state and route at each relevant arrival. Do not treat one
source's successful empty response as proof the full inventory is ready, or
prescribe automatic selection for products that do not promise it. An isolated
replay establishes the arrival mechanism; it does not replace live-entry evidence.

### Navigation and occurrence preservation

For every real page, tab, workspace, or map view under review:

1. Record the initial URL and visible active item.
2. Click the navigation control.
3. Confirm both the visible workspace and URL/hash changed coherently.
4. Refresh and confirm the same workspace returns.
5. Open the URL directly in a new tab or clean test context.
6. Use browser back and forward and verify the visible state follows.

When a product offers a share or copy-link control, open its actual output in a
fresh browser context with an authorized recipient role. Compare the sender's
visible selection and address bar with what the recipient opens. Check the
workspace, object, and any version or source position the link promises.

Start with a precise link to object A. Switch to B through each affected entry
that can select it independently, such as search, related records, or batch
results. Copy and reopen the link after each switch. If an entry can select an
item whose position is unavailable, check that the address clears the previous
position and the share control follows the current item's fallback behavior.

When the product promises to retain a position in an ordered journey or history,
visit the **same object at two different occurrences**. For example, follow
`home → list → detail → list → home`, select the final home, then refresh,
open its address in a fresh context and exercise back/forward. Compare the
selected occurrence, visible content, step indicator and previous/next actions;
matching the page ID alone can hide a reset to the first home. Test an existing
address without occurrence information if compatibility is promised. Determine
its expected state from the product contract, not from whichever state renders.
Do not prescribe a universal `visit` parameter or require occurrence persistence
for a product that promises only object-level navigation.

Do not demand a route for a deliberately temporary component-state demo.
Document that contract instead. A visible product workspace that cannot survive
refresh or deep linking is route-state drift.

## Transient UI

A late screenshot cannot prove a toast, snackbar, inline validation message, or
short animation never appeared. For DOM-rendered feedback, arm observation before
the trigger:

    () => {
      window.__visualQaTransient = [];
      const selector =
        '[role="alert"], .toast, .snackbar, .notification, [class*="toast"]';
      const record = () => {
        document.querySelectorAll(selector).forEach((element) => {
          const text = element.textContent?.replace(/\s+/g, " ").trim();
          if (text && !window.__visualQaTransient.includes(text)) {
            window.__visualQaTransient.push(text);
          }
        });
      };
      record();
      new MutationObserver(record).observe(document.body, {
        childList: true,
        subtree: true,
      });
      return "observer armed";
    }

Trigger the authorized action once, then read `window.__visualQaTransient`.
Repeat only when the product's recovery contract and a safe test state permit it;
use the specific confirmation or game-feedback recipe below for save operations.

For native and hybrid feedback, the DOM observer cannot establish that a native toast, bridge error or
out-of-renderer request succeeded. The auditor uses the project's canonical
native harness, bound to the installed artifact and app process, and arms its
supported request, notification and runtime-error observation before the action.
Continue through the required child controls and recovery until requests settle;
a successful main response cannot cancel a failed child request or an earlier
unexpected message. Interpret business success using that API's actual schema.

Calibrate observation inside the same delivery build: release settings may
suppress a JavaScript console channel that worked in development. In an isolated
authorized fixture, trigger a known harmless prompt/error and verify the native
observation records it. Then run the healthy journey separately and retain both
results. Keep expected validation feedback distinct from unexpected errors; do
not make every toast a universal release failure. Missing events, process changes
or incomplete collection leave that claim unverified, even when the final screen
looks correct. Reuse the project's collector and evidence policy; this recipe
does not install a global observer or grant access to private request bodies.

Distinguish the observed outcomes:

- nothing appeared — handler/event path may be broken;
- the expected message appeared and persisted — behavior verified;
- the expected message appeared but vanished too quickly — persistence defect;
- a raw, wrong-language, or contextless message appeared — copy/mapping defect.

For actionable failures, prefer persistent inline placement or a notification
that remains long enough to act. Check role=alert, focus behavior, localization,
and whether fields requiring re-entry return to a legible state.

### Action targets after confirmation

When a save or confirmation replaces controls with a receipt, test the transition
with the pointer left at the original click position. Arm observation before the
click; inspect the transition and settled result, not just two isolated screens.
Record which element occupies that viewport point before and after, together with
the affected controls' geometry. Does collapsing feedback pull a different action
under the stationary pointer, or move the intended next action away?

Use hit testing and the inspected frames to distinguish a changed click target
from harmless decoration. A new action under the pointer is an accidental-click
risk; call an unintended activation observed only if the safe, authorized journey
actually reproduces it. Do not submit again or trigger a destructive action just
to prove the risk. Judge required stability from this task's action sequence and
hit areas, rather than imposing a universal pixel threshold or banning all motion.
After a repair, repeat the same transition, including the affected reduced-motion
path, and stop once the intended action remains usable and the observed risk is
resolved. See [coordinate diagnosis](browser-driving-and-observation-traps.md#separate-viewport-movement-from-layout-movement)
before attributing displacement to layout.

### Game and expressive feedback

For game or expressive feedback, the executing auditor uses the authorized
project harness to capture and inspect the visible sequence: before the action,
at impact, through intermediate frames, and at the stable final state. Arm
recording or sampling before the trigger. Check what action the feedback
acknowledges and whether its final outcome is clear without debugger context.

When the action saves participation, exercise confirmed, delayed and failed
saves. Pending or failed saves must not announce success; inspect their visible
state and the project's safe recovery path. Confirmed participation may receive
vivid feedback. Claims such as “correct” or a correctness-based streak require
the product's reliable decision criterion; saving alone does not establish correctness.

For rewards the product defines as one-time completion events, refresh, revisit
and safely retry the same completed action; verify these paths do not grant the
reward again or count it twice. Distinguish explicitly supported animation
playback from a new reward. Follow the project's existing recovery contract for
an uncertain write rather than resubmitting to obtain evidence.
Repeat the affected journey with reduced motion and confirm that a clear final
acknowledgment remains when motion is shortened or removed.

Separate observed timing, legibility and outcome truth from subjective impact.
Pixels, DOM presence, frame counts and reviewer scores do not establish that
feedback feels satisfying or that a person approved it. Leave human acceptance
unknown until observed. No bundled checker decides emotional quality; the
auditor records the inspected sequence and the limits of that judgment.

## Drawers, Modals, Popovers, And Focus

Decide whether the overlay is blocking before reviewing it.

For non-modal inspectors:

- keep the primary workspace usable;
- avoid a hit-test mask;
- tie the panel to a selected object;
- provide a clear close path;
- give the panel one explicit scroll owner.

For modal decisions:

- trap focus intentionally;
- expose a visible title and close/cancel path;
- restore focus to the trigger;
- prevent background action intentionally rather than accidentally.

For every relevant overlay, record:

- trigger and selected object;
- rendered width and viewport;
- mask count and background pointer behavior;
- initial focus, keyboard traversal, Escape behavior, and restored focus;
- page and panel scroll width/height;
- mobile open-state screenshot.

Use rendered geometry, not wrapper props, as evidence. Sticky headers, footers,
notifications, and non-modal dialogs must not entirely hide focused controls.

When an action in a modal with a fixed footer reveals the next control, replay the
disclosure at a short viewport. The overlay can look correct before the click
while the new control sits partly behind the footer. Inspect the post-click
render, confirm the whole control is visible and reachable by keyboard, and
verify that any scroll stays within the overlay while the underlying list keeps
its position.

### Scoped Styles And Portal Content

When shared controls or their help move into a portal, inspect that actual
mounting location. A visually-hidden class defined under `@scope` for the main
workspace will not style a modal mounted outside it: explanatory text can become
visible and overflow even while the control's accessibility reference remains
valid. Compare the same control inside and outside the scope. Verify the hidden
description's computed geometry and clipping, the visible button treatment,
modal overflow and the accessible description's presence; do not hide the help
with `display: none` merely to repair the screenshot.

Exercise hover and keyboard focus help on the rendered control, including the
unavailable-control explanation where applicable. Let the transition settle
before judging contrast or clipping. A mid-fade tooltip can look low-contrast;
confirm its final opacity, computed colors and outstanding animations before
changing shared styles. A settled healthy tooltip is the counterexample to keep.

## Browser-Integrated Outputs

### Cited Source Inspection

When a citation marker promises original evidence, inspect what the reader can
actually read after opening it. Compare the displayed source with the citation's
bound identity and locator; a visible surface or loaded frame alone is insufficient.

- Text: read the cited original wording and surrounding context at the promised
  speaker, timestamp, clause or message locator.
- Image: inspect the bound original or explicitly named quality variant, original
  message/batch/ordinal and proportions. A filtered gallery's first item must not
  silently become the original's first image.
- PDF: read the actual cited document and page, including the relevant words or
  marks at usable size. A filename, iframe chrome, matching bytes or a page-count
  label does not prove the page content is readable. Exercise the preview's scroll
  or zoom when the whole page does not fit.

Close the source and verify focus returns to its marker and the page and scrolling
ancestors retain the reading position. For hover/focus previews, exercise pointer
movement into the card, Escape dismissal without immediate reopening, activation
that hides the preview, and a fresh focus that can reopen it. If an adapter partly
opens and fails, verify its surface and background lock are cleaned up before
reporting the failure.

Use a synthetic empty or wrong source to prove this inspection can reject a
misbinding. Run only affected source types. Mark unavailable original-content or
native-viewer evidence unverified; a successful DOM sweep cannot replace it.

Review the recipient artifact, not only the event handler.
Unless the product explicitly promises a technical audit artifact, the exported
HTML, PDF, or share page should preserve a human-readable path comparable to the
in-app view.

### Download Or Export

1. Click the visible control through the user gesture.
2. Confirm the browser reports completion or the expected file appears.
3. Record the final filename, type, and nonzero size.
4. Open the file and inspect its first viewport plus representative later pages
   or sections.
5. Compare the recipient reading path with the in-app artifact.

### Share

1. Create or copy the share URL through the visible control.
2. Paste/open the actual URL.
3. Refresh it and verify its route/state is self-contained as promised.
4. Confirm read-only versus editable behavior.
5. Inspect the recipient desktop and relevant mobile rendering.

### Print Or PDF

1. Click the real print/PDF control in visible Chrome.
2. Confirm Chrome print preview opens rather than about:blank or a blocked popup.
3. Confirm the preview contains nonblank pages and an expected page count.
4. Check page breaks, clipped content, repeated headers/footers, and orientation.
5. Do not claim a saved PDF exists unless it was actually saved and inspected.

### Clipboard, Popup, Or New Tab

Verify the visible result. Paste and open copied URLs or text. Confirm the popup
or tab has the intended URL, content, title, and recovery/close path.

### File Picker Or Browser Dialog

Open the real picker/dialog from the visible trigger. Verify the accepted file
types, single/multiple/directory contract, cancel recovery, and—using a safe
project fixture—the selected-file state the app renders. Playwright
`setInputFiles` or direct input assignment can verify post-selection app logic;
it cannot prove the OS/browser dialog, its filters, or cancel path.

## Electron And Native Shells

Use the project's canonical app harness. A renderer dev-server URL proves only
that the renderer can load.

Verify:

- the app process and real window exist;
- the intended renderer route is visible inside that window;
- title bar, traffic-light/safe areas, drag and non-drag regions work;
- menus, permissions, global shortcuts, IPC-backed controls, and overlays are
  exercised where affected;
- window resize, compact state, and sidebar collapse preserve controls;
- native dialogs or settings links open from the real app;
- the app returns to a usable state after cancel, denial, or error.

Do not report a native-shell pass from DOM screenshots alone.

### Remote Electron CDP and macOS locale verification

- When SSH `screencapture` is blocked by macOS Screen Recording TCC, launch the
  packaged Electron binary with an isolated `--user-data-dir` and
  `--remote-debugging-port=<port>`, then capture `Page.captureScreenshot` PNGs
  and assert DOM geometry (`scrollWidth <= innerWidth`, visible CTA bounding
  rects inside viewport bounds, zero console/runtime errors) over loopback CDP.
- When cold launch creates multiple windows (for example, an onboarding window
  and a background workspace window), filter `/json/list` by the exact target
  URL rather than attaching to the first `type === 'page'` entry.
- On macOS, Electron resolves locale from Cocoa defaults rather than `LANG` or
  `--lang`; pass `-AppleLanguages '(zh-Hans)'` (or the target language code) to
  verify non-English onboarding and workspace screens.

## Landing, Deck, And Browser Tool/Game Artifacts

Use the artifact's real job rather than dashboard conventions.

- A landing page is not an internal dashboard. Do not import KPI strips,
  persistent work rails, or admin-shell density unless the landing job requires
  them.
- Landing pages should make the value, identity, and primary action legible
  before decorative depth, and preserve that path on the intended phone width.
- When a landing page passes mechanical checks yet still reads like an internal
  manual, slide deck, or generic AI template, pair deterministic Track B checks
  (including self-hosted font actual-load verification via
  `silent_degradation_probe.mjs font` and asserting zero unintended third-party
  or cross-border font requests) with an independent blind Track A critique
  ([double-blind visual critique](history-derived-checklist.md#double-blind-visual-critique-and-convergence-stop-gate))
  that inspects only full-page screenshots and the project's design contract
  (`DESIGN.md` or equivalent) for brochure bloat, boilerplate copy, and
  misplaced compliance or operational disclosures.
- HTML decks/slides must be inspected page by page at the exact projection or
  delivery canvas; a clean first slide or a 1440 desktop screenshot cannot prove
  a 1920 by 1080 presentation.
- Browser tools/games should privilege the primary interaction, controls, HUD,
  or work surface over marketing explanation. Exercise the affected state and
  recovery at the intended play/tool viewport.

## Dashboard And Enterprise Admin

Judge repeated operational use, not marketing polish.

Expected:

- a task-first table, matrix, queue, map, form, timeline, or inspector;
- compact filters and actions near the data they affect;
- overview metrics only where they help triage;
- addressable workspaces;
- details tied to the selected object, with a persistent inspector when the
  repeated-review task calls for it rather than a permanent generic rail;
- one intentional scroll owner per region;
- mobile alternatives preserving identity, status, decision fields, and action.
- charts and KPI views that expose units, data source/provenance, selected time
  range, and distinct loading, empty, permission, and error states.
- data-boundary or constraint copy attached to the affected data as a terse chip,
  column label, status tag, or inline note rather than a paragraph wall.
- status chips whose tone comes from the project's status dictionary, with
  alarm/error tones reserved for genuine failures.

Flag:

- explanatory card waterfalls before the work surface;
- the same KPI strip copied onto every workspace;
- navigation that changes content but not addressable state;
- a generic permanent side rail that steals canvas width;
- a desktop table merely squeezed into a phone viewport;
- a drawer that blocks unrelated work by accident.

Also audit **status-semantic density** on list/queue pages — each row can pass
its own component checks while the page reads as a disaster:

- an alarm-toned (red/error) chip repeated on most rows. Either the fleet is
  genuinely on fire, or a neutral fact was misclassified upstream into a failure
  state — "the platform does not provide this metric" is `not supported`, not
  `check failed`. Read the chip's copy against what actually happened and trace
  the classification before treating the styling as correct; a page of red reads
  as an incident and trains users to ignore alarms.
- the same global fact (data not yet imported, module not connected, feature
  flag off) re-rendered as a per-row chip on every row. One page-level notice or
  a column-header annotation carries the same information without turning a
  ledger into a wall of warnings.
- a numeric or graphic cell with no visible label — sparkline triplets, bare
  counts, unlabeled gauges. An aria-label satisfies the accessibility tree but
  not the sighted reader; if the audit cannot say what a number means from the
  rendered page alone, neither can the user.

### Long lists and first-viewport controls

When the task promises first-viewport discovery or controls that remain available
while browsing a long list, name those controls before auditing: for example, a
fold/expand action and its count. Do not require every list item above the fold.
Use representative long data and the agreed viewport. At the ordinary entry,
before any scrolling or automatic positioning, inspect the named controls' full
labels, current bounds, clipping ancestors and topmost hit targets. DOM presence
alone cannot pass a control buried after the last row. Do not assign `scrollTop`
or call `scrollIntoView()` to manufacture a first-viewport pass.

When continued availability during scrolling is promised, use the
[nested-list input check](browser-driving-and-observation-traps.md#nested-vertical-lists-use-the-same-fresh-input-target-check)
to reach the actual list end through ordinary scrolling and inspect the named
controls there. When a declared control folds or expands items, exercise it and
reconcile its displayed counts with the represented subsets. Keep a healthy long
list whose ordinary rows extend below the viewport as a control. Reject a
promised entry control placed after those rows; making it visible only after
scrolling does not repair the entry failure. If a scroll attempt that should move
the list has no verified displacement, keep that reached-state check unverified
instead of reporting that the bottom has lost its controls.

## Design-System Artifacts

First distinguish a static reference from a live artifact.

A static reference should expose scope, current version/artifact status when
claimed, principles, foundations/tokens, component anatomy, variants, states,
usage, do/don't, responsive behavior, accessibility, and governance. Include
motion, content, and data-visualization rules when they are in scope.

A live artifact may use tabs, drawers, forms, charts, or filters when each
interaction is framed as a specimen, pattern, state demo, or component contract.
Exercise at least one representative interaction per affected specimen family.

Flag:

- a specification that reads like a fake product dashboard;
- a live artifact stripped of useful interactivity;
- interactive modules with no specimen/state/usage framing;
- sample data presented as if the production workbench were complete;
- repeated cards replacing anatomy, rules, and comparison.

Do not apply a generic anti-card rule. Cards are legitimate for component
specimens, repeated items, and modal surfaces when they have a clear job.

## Map And GIS Workbenches

Treat the map as an interactive control, not a decorative image.

Verify:

- zoom in/out, wheel or gesture zoom, pan, reset/fit, and clear selection;
- marker/region hit targets and spacing at dense locations;
- hover, selected, focused, and disabled states;
- labels, legends, toolbars, popovers, and inspectors do not cover the clicked
  geography or nearby next targets;
- selection coordinates with adjacent table/inspector state;
- mobile drawer geometry and close/recovery behavior;
- route/deep-link behavior when the map is a real workspace.

Use a real device when gesture, performance, or device-specific map behavior is
material. Chrome Device Mode is only an approximation.

### Same-Page Scope Switches

Use this recipe when one map switches between customers, organizations or other
authorized data scopes. Keep the existing account and permissions; do not acquire
a broader role to make the journey pass.

1. Choose two permitted scopes, A and B, and identify one real selectable object
   in each by its stable identity. Record its location and detail identity; do not
   infer identity from a label, marker count or empty ID.
2. Open A's object and detail, then switch to B through the ordinary same-page
   control. Verify B's actual geography renders, its object is visible and
   clickable, and the opened detail belongs to B. Confirm A's exact object and
   detail disappear during loading as well as after B succeeds. Repeat B → A,
   including the product's selection, return and camera behavior.
3. Through an authorized test harness, hold an A response until after switching
   to B, then release it while B remains current, without switching back to A.
   Verify it cannot restore A's markers, density, detail
   or actions. Exercise the affected failure exits: on denial or revoked access,
   remove protected content for the denied scope; on an ordinary network failure,
   retain only B content that remains authorized under the product's recovery
   contract. Expose the failure and keep A's old objects and detail invisible and
   inoperable in the current B view. Preserve normal return to A when A remains
   authorized. Bind concurrent reads with the existing
   [parallel response check](browser-driving-and-observation-traps.md#bind-parallel-responses-to-the-action);
   do not equate the first completed request with the selected scope.
4. When the product explicitly promises public basemap or renderer reuse, verify
   that contract separately from private data replacement, using actual canvas
   identity and relevant resource/render observations. Do not require reuse for
   products that make no such promise, or treat a retained canvas as proof that
   the new map rendered correctly.

Use A's known exact object as the negative control. A cluster, coverage marker or
marker without an entity ID is not evidence that A leaked into B: inspect its
members or compare the known object's geographic position and opened identity.
Likewise, a missing DOM marker alone does not prove old canvas geometry or click
actions disappeared. Preserve an unknown result when the harness cannot observe
the relevant layer safely.

If switch latency is in scope, bind timings to the same action and target:
selection → target data → visible target marker → successful detail click. Report
complete-map readiness separately; an early marker does not prove the basemap was
complete then. Use the project's timing contract and evidence owner rather than
adding a universal threshold or a second performance SOP.

### Relationship Maps With Semantic Zoom

Use this bounded recipe when the map explains work, dependencies or handoffs.
The auditor follows the existing browser journey; these checks are not enforced
by the generic layout sweep. Use the agreed desktop viewport and actual inspector
geometry. Add a mobile matrix only when that surface is affected or requested.

Start from the reader's question: can they identify the selected task, the work
it belongs to, its relevant upstream/downstream relationships and the next action?
At each detail level, inspect new meaning and its visible parent association.
Larger labels or a task grid covering the relationship network do not establish
semantic disclosure. A task-association line must not silently become a new
prerequisite arrow.

Exercise the affected counterexamples with a healthy control:

| Observed failure shape | Journey and passing evidence |
|---|---|
| A minimum camera scale and an open inspector put both a distant task and its corresponding work outside the visible canvas; only their connecting line remains. | Select a distant task through ordinary search with the inspector open, then compare a nearby task. The selected task title must remain readable. If both real objects fit legibly, show them; otherwise expose an explicit, named offscreen-work anchor, open the real corresponding object, and return to the task. Do not report the offscreen-anchor case as two objects visible together. Verify that the nearby task does not retain the distant task's anchor. |
| Entering a module clips its name beneath the toolbar even though its internal nodes appear. | Enter from overview and read the module name, current location and core internal relationships without first dragging the canvas. Then return to the same overview. |
| A search-results panel overflows the viewport, or a failed query leaves an empty, unfocused search showing “not found.” | Use a failing query, clear it, blur the input, and recover with a known task. Check the actual viewport/panel bounds and document scroll, neutral empty state and selectable recovered result. Preserve any product-specific empty-but-focused contract. |
| Clicking a relationship's label does nothing while clicking its bare line opens an explanation. | Trigger both visible targets through the ordinary browser path and compare the opened relationship identity and explanation. If the label is intentionally not actionable, its affordance must make that distinction clear. |

Use source-bound task fields when reading the inspector: unknown follow-up stays
unknown, and an observed handoff does not become a completed downstream action.
Keep the camera, selected object and relationship identity bound to the evidence.
Stop after the named failing journeys and healthy controls pass; do not repeat
unchanged zoom/search checks or claim that map usability proves business results.

## Review And Annotation Tools

Review tools are user workflows even when they began as internal diagnostics.
Apply product standards to temporary scaffolds that may become lasting
infrastructure; “internal for now” does not excuse hostile defaults or raw
machine language.

Verify:

- primary labels use human nouns rather than raw clusters, IDs, JSON, or gate
  terminology;
- machine predictions appear as editable defaults, not work the user must repeat;
- the highest-value context, transcript, crop, or time range is visible before
  asking for a label;
- save, skip, finish-current-work, and resume paths are explicit;
- partial work persists;
- corrections feed a reusable supervision/preference path when the product
  promises learning;
- technical files and commands remain available in a secondary handoff surface,
  not as the primary completion action.

### Reopen a pinned annotation

Use only when users can place a note on the scene and return to it through
another entry, link or artifact. Require authorization for the test write.
Without it, leave the round trip unverified.

1. Click, tap or drag in the viewer to place one pin off center and away from
   the default anchor, for example just above and left of a unique notch. Enter
   distinctive text such as `note-1` and save through the UI. Capture the pin
   and its asymmetric landmark together. Record the content revision, part or
   spatial anchor, camera view and configuration or expanded state.
2. Start a fresh load or session for each applicable path. Use the ordinary
   user entry, each supported historical link and each actual recipient output
   promised to carry annotations. Open the copied share link, downloaded export or
   offline package itself. Follow the normal control to locate the note.
3. Verify the visible text and all four recorded values on each path. Compare
   the pin's horizontal and vertical offsets from the landmark at matching
   scale. Fail a missing note or any mismatch, including a fallback revision,
   a reset view or state, or a pin on a mirrored or adjacent part. Mark untested
   paths unverified.

Treat injected JavaScript or `localStorage` records, HTTP 200 and saved backend
rows as diagnostics only. Require both UI creation and visible readback after
reopening.
