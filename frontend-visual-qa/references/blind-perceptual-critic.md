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

## Symptom-heuristic freeze policy

Freeze new one-off CSS style regexes in `visual_layout_audit.mjs`. Limit new
DOM checks to universal layout physics. Use crop review to judge surface craft,
hierarchy, and family coherence. Preserve existing audit regression coverage.
