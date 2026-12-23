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

An isolated reviewer given only candidate screenshots can verify zero overlap,
zero console errors, and clean surface craft while approving a redesign that
silently replaced the user's primary visual scanning paradigm or dropped
high-frequency power workflows. Close that blind-review echo chamber without
leaking author intent:

1. **Extend the blind handoff with neutral pre-change baselines.** Alongside the
   candidate screenshots, provide:
   - scale-matched **pre-change baseline full-viewport PNG(s)** captured at the
     same route, populated data state, actor role, viewport(s), and DPR before
     the redesign; and
   - a neutral **pre-change capability & spatial-paradigm inventory** naming the
     primary canvas grammar (for example, a dense multi-column visual calendar
     matrix versus a horizontal task board), default visible density and
     fit-to-screen overview mode, high-frequency power interactions (such as
     drag-to-reschedule/merge, keyboard shortcuts, or bulk controls), and any
     explicitly user-approved retirements (each paired with its approval
     authority).
   Continue keeping author rationale, source code, diffs, matrix specs,
   persuasive prose, and the contact sheet out of the reviewer context.
2. **Add baseline-vs-candidate parity as a blocking critique axis.** Instruct
   the isolated reviewer to compare baseline and candidate explicitly on
   (a) primary spatial scanning paradigm, (b) default visible information and
   visual density at the primary viewport, and (c) preservation of
   high-frequency power interactions outside approved retirements. Treat any
   **unapproved replacement of an existing primary canvas paradigm or unapproved
   removal of high-frequency power workflows** as a **P0 Blocker (`NO_GO`,
   verdict `status: "fail"`)**, even when the candidate has zero layout bugs,
   zero console errors, and strong surface polish.
3. **Keep verdict bindings aligned with the mechanical gate.** `visual_review_packet.mjs`
   and `visual_review_gate.mjs` validate candidate packet integrity, physics,
   and blocking findings; they do not check whether baseline PNGs or an
   inventory were attached. The auditor supplies those neutral baseline inputs
   (marking baseline parity unverified if no pre-change capture is available),
   and the isolated reviewer adjudicates parity while keeping `reviewed_images`
   and each finding's `image_id` bound to the candidate packet's IDs so a `P0`
   parity finding with `status: "fail"` makes `visual_review_gate.mjs` exit 1.
4. **Compose with `Refactor Preservation` without duplicating it.**
   [Refactor Preservation](journey-and-page-contracts.md#refactor-preservation)
   verifies operational, data-record, consumer-filter, and route parity through
   Level A/B journeys against an immutable pre-change commit. This gate owns the
   complementary perceptual boundary so a polished replacement layout cannot
   pass isolated craft critique while discarding a user-validated visual
   paradigm.

## Symptom-heuristic freeze policy

Freeze new one-off CSS style regexes in `visual_layout_audit.mjs`. Limit new
DOM checks to universal layout physics. Use crop review to judge surface craft,
hierarchy, and family coherence. Preserve existing audit regression coverage.
