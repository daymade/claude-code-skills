# Blind perceptual review

1. **Layer 0 · Repair the design system.** Trace recurring seams, control sizing, or density defects to the shared token or component. Fix that owner before changing page-local CSS.
2. **Layer 1 · Execute a state and cardinality matrix.** List affected routes, populated branches, roles and overlays. Set meaningful record floors and drive the ordinary UI to each state.
3. **Layer 2 · Capture DPR-2 evidence.** Generate full viewport PNGs and native 1:1 semantic crops. Open the contact sheet to check coverage. Follow a preview link to inspect its source PNG.
4. **Layer 3 · Gate on isolated critique.** Give a fresh reviewer only the blind brief and referenced PNGs. Run the gate on its verdict. Fix blocking findings, recapture, and repeat the isolated review.

## Capture and verify

Make Playwright available from the audited project or its module search path.
Run from that project and use an empty output directory.

```sh
node <skill-root>/scripts/visual_review_packet.mjs --spec matrix.json --out review
node <skill-root>/scripts/visual_review_gate.mjs verify --spec matrix.json --packet review/review-packet.json --verdict blind-critique-verdict.json --json
```

Use the gate exit status for acceptance. Exit 0 passes, exit 1 blocks with
reasons, and exit 2 identifies malformed input. Use `template --packet
review/review-packet.json` to inspect the verdict shape and bindings. Keep this
initially failing template outside the blind handoff.

```json
{
  "schema_version": 1,
  "states": [{
    "id": "open-menu",
    "label": "Populated workspace with menu open",
    "baseUrl": "https://example.test",
    "path": "/workspace",
    "viewports": ["1440x900", "1280x800"],
    "actions": [
      {"type": "click", "selector": "button[aria-haspopup=menu]"},
      {"type": "waitForSelector", "selector": "[role=menu]"}
    ],
    "cardinality": {"selector": "table tbody tr", "min_count": 10, "label": "Records"},
    "extra_zones": [{"name": "table", "selector": "table", "pad": 8}]
  }]
}
```

Supply `url` or `baseUrl` plus `path`. Omit `viewports` to use the two
sizes above. Use `fill` with `selector` and `value`, `press` with `selector`
and `key`, and `waitMs` with `ms`. Count visible rendered records, including
those below the fold. Set a floor that reflects virtualization where applicable.
Add explicit zones when semantic discovery misses a surface. For one page, use
`--url https://example.test --out review --viewports 1440x900,1280x800`.

Set optional top-level `storage_state` to a Playwright storage-state file
relative to the matrix. Use a read-only session and actions that preserve
application data. Inspect screenshots for visible sensitive content before
sharing. Keep author rationale, source, diffs, matrix, and contact sheet out of
the reviewer context. The isolation flag records the reviewer's attestation.

Include every full viewport and zone crop in `reviewed_images` with its image
ID and exact SHA-256. Attach each finding to an image ID and describe the
visible defect in at least four characters. The gate checks image integrity,
state results, physics, and findings. Matrix captures record the expected
state and viewport pairs and density floors. Supply the original `--spec` to
verify those requirements independently of the packet metadata. For a quick
single-page capture, omit `--spec` from verification.

## Redesign baseline-parity gate (existing-surface overhauls)

Apply this gate to any visual, layout, or information-architecture overhaul of
an already-used product surface (such as an active workbench or dashboard). Do
not require it for greenfield pages or pure bugfixes on an unchanged layout.

An isolated candidate-only review paired with the mechanical packet/gate checks
can verify zero overlap, zero console errors, and clean surface craft while
approving a redesign that silently replaced the user's primary visual scanning
paradigm or dropped high-frequency power workflows. Close that blind-review
echo chamber without leaking author intent:

1. **Extend the blind brief with explicitly paired pre-change baselines and observed workflow outcomes.**
   Run the affected [Refactor Preservation](journey-and-page-contracts.md#refactor-preservation)
   Level A/B journeys first so their neutral workflow-parity outcomes are ready
   for the handoff. Start from a copy of the generated `blind-critic-prompt.md`
   (leaving `review-packet.json` and the candidate image list, IDs, SHA-256
   digests, and existing verdict JSON keys unchanged) and append a neutral
   `## Redesign baseline-parity addendum` whose header records (a) that
   packet's exact `packet_sha256` (extracted by the auditor from
   `visual_review_gate.mjs template --packet <review-packet.json>` while
   keeping the failing template itself out of the blind handoff) and (b)
   `addendum_body_sha256` (the SHA-256 digest computed by the auditor over the
   neutral addendum body below before prepending the header lines). That
   addendum must explicitly (i) authorize inspecting the addendum and paired
   baseline PNGs as part of the blind brief (superseding the default template's
   candidate-only `Use only these images` note), (ii) instruct the reviewer to
   still return only `blind-critique-verdict.json`, keep `reviewed_images`
   strictly limited to that candidate packet's full views and zone crops, add
   top-level `"packet_sha256"` (echoing the header digest so
   `visual_review_gate.mjs` blocks cross-packet verdict reuse) and
   `"baseline_parity": {"addendum_body_sha256": "<header digest>",
   "reviewed_baselines": [{"path": "<baseline PNG path>", "sha256":
   "<SHA-256>", "candidate_image_id": "<candidate full-view image_id or null
   when marked no candidate image_id>"}],
   "workflow_rows_reviewed": ["<row_id>", ...]}` (echoing every baseline PNG
   with its pairing target or `null` and every workflow observation `row_id`
   listed in that packet's addendum), and bind every parity finding's `image_id` to a real candidate
   full-view `image_id` from the table below — allowing a workflow-parity
   finding's `description` to report an observed Level A/B interaction failure
   even when resting PNGs look visually unchanged (or, when an unapproved
   removal has no suitable candidate anchor in the packet, setting
   `"status": "fail"` without emitting an unbound finding ID, while the auditor
   records the removal reason in the audit report from the pairing table and
   journey evidence), and (iii) contain the neutral addendum body:
   - an explicit pairing table: **across all packet addenda and direct
     audit-report entries combined**, cover **both** the **ordinary default
     entry** and **every other affected pre-change state/route** (including the
     former default view whenever an approved default-view swap changes the
     landing view without approving retirement of that former view) at every
     affected viewport. **Within each packet's addendum**, include only the
     mapped rows whose candidate view is captured in **that exact packet**
     (bound by that packet's `state_id`, viewport, and full-view `image_id`),
     plus any unapproved-removal rows anchored to a full-view `image_id` in
     that same packet — never mix IDs from another packet even when two packets
     share the same `storage_state`/profile. Record rows with no candidate
     successor (approved retirements, zero-view scopes, or unanchored removals)
     and surviving non-packet states explicitly in the audit report, and where
     a packet's reviewer needs retirement/removal context for that surface,
     list those rows in that packet's addendum marked `no candidate image_id`.
     Each **pre-change baseline full-viewport PNG** is stored at a distinct
     path outside the candidate packet directory and captured at the pre-change
     route/state (matching the candidate's populated data state, actor role,
     viewport, and DPR), with every row assigned one of three dispositions:
     - **mapped successor** — for a packet-captured candidate view:
       `pre-change state/route -> candidate state/route (same or explicitly
       mapped successor in an IA overhaul) & viewport -> baseline PNG path &
       sha256 -> candidate packet state_id & full-view image_id` (plus scope
       and approval authority for any explicitly user-approved default-view or
       paradigm change); for a surviving non-packet candidate view (`file://`,
       native shell, or held-pointer drag state): `pre-change state/route ->
       candidate state/route & viewport -> baseline PNG path & sha256 ->
       candidate PNG path & sha256 (direct audit report; no packet image_id)`
       (plus scope and approval authority for any approved change). For every
       **ordinary default-entry** row with this disposition, **both** the
       pre-change baseline and the candidate capture must enter each build's
       ordinary surface entry with **no view-specific deep link, query
       override, saved view/layout preference in `storage_state` or profile
       state, or view-switching setup action** (retaining authentication,
       actor-role, and populated fixture/workspace data state while clearing
       only view- or layout-selection preferences; because
       `visual_review_packet.mjs` applies one top-level `storage_state` to
       every state in a packet, capture saved-view restoration when promised —
       or any state requiring a different `storage_state` or actor role — in
       separate packets, each with its own pairing rows, `packet_sha256`-bound
       candidate-only verdict, and `visual_review_gate.mjs` invocation), so an
       unapproved default-view swap at any viewport cannot hide behind per-view
       `A -> A` and `B -> B` rows or a persisted preference; explicit ID
       pairing is required across all packet rows because
       `blind-critic-prompt.md` lists paths, digests, and positional full-view
       IDs without state labels;
     - **approved retirement** — `pre-change state/route (or ordinary default
       entry at a retired viewport) & viewport -> baseline PNG path & sha256
       (or unavailable — retired, non-blocking when approval authority is
       recorded) -> retired (scope & approval authority)`; or
     - **unapproved removal (no successor)** — `pre-change state/route (or
       ordinary default entry) & viewport -> baseline PNG path & sha256 (or
       immutable pre-change commit/journey evidence if PNG unavailable) -> none
       (unapproved); anchor P0 finding to the candidate landing/navigation
       full-view image_id` (when no suitable candidate landing/navigation
       anchor exists in the packet, set verdict `"status": "fail"` without an
       unbound finding ID; the auditor records the blocking removal reason
       directly in the audit report from the pairing table and journey
       evidence);
   - a neutral **pre-change capability & spatial-paradigm inventory** naming the
     primary canvas grammar (for example, a dense multi-column visual calendar
     matrix versus a horizontal task board), default visible density and
     fit-to-screen overview mode, high-frequency power interactions (such as
     drag-to-reschedule/merge, keyboard shortcuts, or bulk controls), and any
     explicitly user-approved paradigm/default-view changes or retirements
     (each paired with its scope and approval authority); and
   - neutral **Level A/B workflow-parity observations** recorded by the auditor
     for non-visual or interactive power workflows (scoped to that packet's
     views inside each packet addendum, and covering every affected workflow
     across the full audit), each row keyed explicitly as:
     `row_id | workflow | affected state/route & viewport | candidate full-view
     image_id (or candidate PNG path / no candidate anchor) | pre-change |
     observed in candidate | approved change/retirement scope & authority if
     any`, because resting screenshots alone cannot prove whether shortcuts,
     drag actions, or bulk controls still work, and the explicit candidate
     target lets the reviewer bind a workflow finding to the exact affected
     view even when a workflow passes in one state and fails in another.
   Continue keeping author rationale, source code, diffs, matrix specs,
   persuasive prose, and the contact sheet out of the reviewer context. Because
   the addendum supplies only neutral baseline visuals, opaque packet/addendum
   digests, and factual parity observations inside the blind brief, the
   reviewer still attests `reviewer_context_isolated: true` when no excluded
   author context was seen.
2. **Add baseline-vs-candidate parity as a blocking critique axis.** Instruct
   the isolated reviewer to compare each explicitly paired baseline and
   candidate view (starting with the ordinary default-entry pairs) on
   (a) primary spatial scanning paradigm and visible control affordances from
   the paired PNGs, (b) default visible information and visual density across
   every affected ordinary default-entry viewport (primary and secondary widths
   alike), and (c) preservation of high-frequency power interactions from the
   observed Level A/B workflow outcomes outside explicitly user-approved
   changes or retirements. Treat any **unapproved replacement of an existing
   primary canvas paradigm (including an unapproved default-view swap) or
   unapproved removal of high-frequency power workflows** as a **P0 Blocker
   (`NO_GO`, encoded in `blind-critique-verdict.json` as `"status": "fail"`
   with a `"P0"` finding when a candidate anchor view exists, or `"status":
   "fail"` with the auditor recording the removal reason directly in the audit
   report when no suitable candidate anchor exists — never literal `"NO_GO"`,
   which fails schema validation with exit 2)**, even when candidate telemetry
   and screenshots show zero layout bugs, zero console errors, and strong
   surface polish. For a non-visual power-workflow removal (such as a dropped
   shortcut or drag action whose resting PNGs match), state the observed
   Level A/B workflow failure in the finding's `description` and use
   `image_id` to locate the affected candidate view.
3. **Keep verdict bindings aligned with the mechanical gate and missing-baseline limits.**
   `visual_review_packet.mjs` captures candidate screenshots and browser
   telemetry, and `visual_review_gate.mjs` validates candidate packet integrity,
   physics, `"packet_sha256"` (only when present, failing with `packet_digest`
   on mismatch), and blocking findings; it permits extra top-level verdict keys
   such as `"baseline_parity"`, but neither script enforces whether
   `"packet_sha256"`, baseline PNGs, explicit pairings, an inventory, or
   workflow observations were handed off or reviewed. Keep `review-packet.json`,
   `reviewed_images`, and every finding's `image_id` bound strictly to the
   candidate packet's IDs and SHA-256 digests so a `P0` parity finding with
   `"status": "fail"` (or `"status": "fail"` when no candidate anchor exists)
   makes `visual_review_gate.mjs` exit 1 (`image_coverage` validates
   `reviewed_images` entry shape, 64-lowercase-hex digest format, total array
   length, and unique `image_id` count against the candidate packet;
   `image_proof` validates that every required candidate `image_id` is present
   with its expected digest; and `invalid_finding` validates finding object
   shape, candidate ID membership via `image_id` or fallback `crop_id`, and a
   trimmed description of at least four characters — because a baseline
   captured with `visual_review_packet.mjs` reuses positional full-view IDs
   such as `view-1-1`, refer to baseline PNGs by their distinct file paths and
   digests rather than packet IDs). Before treating a `0` exit from
   `visual_review_gate.mjs` as a completed redesign parity check, the auditor
   must positively verify that `blind-critique-verdict.json` includes BOTH
   (a) `"packet_sha256"` matching that exact packet and (b) `"baseline_parity"`
   matching that packet addendum's exact `addendum_body_sha256`, every baseline
   entry `{path, sha256, candidate_image_id}` listed in that packet's addendum,
   and every workflow observation `row_id`. If either confirmation is absent or mismatched (for
   example, when the unmodified `blind-critic-prompt.md` was accidentally sent
   or a verdict from another packet was reused), or if any non-retired row in
   the pairing table (ordinary default entry or another affected state/route at
   any affected viewport) lacks a paired pre-change baseline capture, a `0`
   exit from `visual_review_gate.mjs` accepts only the candidate packet,
   telemetry/physics checks, and submitted verdict — mark each missing pair,
   unconfirmed packet, and overall redesign baseline parity explicitly as
   **unverified** (leaving overhaul verification `partial`, not `verified`); an
   approved retirement row with recorded scope and authority does not fail for
   lacking an archived baseline PNG or successor capture. Across all
   dispositions, when an entire actor role, profile, or audited surface has
   zero surviving candidate views (an empty packet exits 2 with
   `invalid_packet`), omit `visual_review_gate.mjs` for that zero-view scope
   and record its disposition rows directly in the audit report: non-blocking
   only when every removed view carries recorded approved-retirement scope and
   approval authority, and an immediate blocking `NO_GO` parity failure at the
   audit completion gate whenever any removal lacks approval, even if packets
   for surviving roles exit 0. For affected states outside
   `visual_review_packet.mjs`'s HTTP(S) and discrete-action capture scope (such
   as `file://` artifacts, native shells, or held-pointer drag states —
   including an overhaul made solely of such views), omit
   `visual_review_gate.mjs` for those non-packet states and satisfy redesign
   parity directly through the audit report using scale-matched Level A/B
   baseline/candidate captures, an isolated reviewer's parity verdict
   positively confirming its `addendum_body_sha256`, each paired
   baseline/candidate PNG path + SHA-256, and each workflow observation
   `row_id`, and the exact same `NO_GO` blocking rule, approved-retirement
   rule, and missing-baseline (`partial`) rule rather than fabricating a packet
   `image_id`.
4. **Compose with `Refactor Preservation` without duplicating it.**
   [Refactor Preservation](journey-and-page-contracts.md#refactor-preservation)
   owns Level A/B verification of operational, interactive-workflow,
   data-record, consumer-filter, and route parity against an immutable
   pre-change commit. This gate feeds those neutral workflow-parity facts plus
   paired baseline screenshots into isolated review so a polished replacement
   layout cannot pass craft critique while discarding a user-validated visual
   paradigm or power workflow. Explicitly user-approved paradigm changes,
   default-view changes, or retirements govern only their recorded scope and
   approval authority across both gates; every view, chart, control, and
   workflow outside that recorded scope remains bound to the pre-change
   baseline.

## Symptom-heuristic freeze policy

Freeze new one-off CSS style regexes in `visual_layout_audit.mjs`. Limit new
DOM checks to universal layout physics. Use crop review to judge surface craft,
hierarchy, and family coherence. Preserve existing audit regression coverage.
