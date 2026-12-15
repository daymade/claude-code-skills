# Pre-build interaction craft contract

Freeze these five decisions before writing HTML, CSS, React, or Electron UI for a
workbench, canvas, or client decision surface.

1. **Actor and attention.** Name the primary actor, the immediate decision, and
   the landing lens that lets them make it within three seconds. Reserve one
   high-energy accent for the decision signal. Keep excluded, out-of-scope, and
   disabled surfaces purely achromatic across rest, hover, selection, detail,
   footer, controls, SVG, and PNG exports. Require `max(R,G,B) - min(R,G,B) === 0`.
2. **Stationary camera.** Keep drift at `0.00 px` and scale delta at zero when
   selecting, filtering, switching lenses, searching, inspecting detail,
   stamping a decision, or toggling tools. Protect stable anchors from reflow.
   Move the camera only on explicit pan, zoom, or locate. Sample animation
   frames through each response and verify the intended state change.
3. **Topology and disclosure.** Preserve the hierarchy and left-to-right
   direction on a spacious full-scale world canvas. Keep siblings aligned in
   one column and accept a partial view at working scale. Drive disclosure from
   live scale in both directions. Show macro landmarks and enlarged single-line
   titles at LOD 0, with progress, metrics, and empty zeroes hidden. Show compact
   two-line cards at LOD 1, using a separate second line below the title. Show
   full detail and active non-zero counts at LOD 2. Suppress empty-count labels
   such as `0 items` throughout.
4. **Typography and manipulation.** Keep `maxTitleLines === 1`, use one title
   size per tier, and eliminate CJK orphans and line collisions. Verify actual
   Latin and CJK faces with Chromium CDP `CSS.getPlatformFontsForNode`, including
   the target OS offline. Keep whiteboards freeform and editable with drag,
   edit, stickies, ink, arrows, undo, persistence, and export. Dock contextual
   bars clear of protected content (`0 px²`). Use paired edge markers for
   distant relationships, omit cross-board wires, and keep both markers after
   drag and reload. Place adjacent connector labels in clear space by expanding
   the search ring and attach a leader line. Embed identity portraits for
   offline delivery with zero HTTP/HTTPS requests.
5. **Executable acceptance.** Author `craft.json` alongside the candidate using
   the [Frontend Visual QA contract format](https://github.com/daymade/claude-code-skills/blob/main/frontend-visual-qa/references/canvas-craft-audit.md).
   Pass it directly to `frontend-visual-qa/scripts/canvas_craft_audit.mjs`. Inspect
   its telemetry and screenshots, then observe a representative actor attempting
   the first decision and the declared editing journey.
