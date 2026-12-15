# Canvas craft browser audit

Freeze UI Designer's [interaction craft contract](https://github.com/daymade/claude-code-skills/blob/main/ui-designer/references/interaction-craft-contract.md)
before building. Run this audit against the rendered handoff using a fresh
Chromium context. Supply a project Playwright installation or set
`PLAYWRIGHT_MODULE` to its package directory. Use Playwright's Chromium by
default, set `CHROMIUM_PATH` to a compatible executable, or attach to a running
Chromium with `--cdp-url`.

```sh
node frontend-visual-qa/scripts/canvas_craft_audit.mjs \
  --target file:///path/to/board.html --contract craft.json --out ./craft-evidence
```

## Contract version 1

Use the [bundled synthetic contract](../assets/canvas-craft.example.json)
as a complete example. Bind selectors to the actual rendered targets. Use CSS
selectors in the main document. Supply one selector for each unique action target,
camera, anchor, font probe, and relationship endpoint. Coverage selectors for
titles, exclusion regions, and obstacles may match multiple elements.

Supply `version` and `viewport` and at least one applicable law section. For a
stationary regression, supply the camera, both action lists, and the fit action.
For a static workbench, combine `exclusions`, `titleProbes`, and `docks` without
requiring zoom disclosure. Include the fields needed by each declared law. Read
`laws` in the receipt to confirm the executed scope.

| Field | Required coverage |
| --- | --- |
| `version`, `viewport`, optional `timeoutMs` | Set version to `1`, bind width and height in CSS px, and keep the default action timeout of 3000 ms or supply 100–60000 ms. |
| `camera` | Supply the live projection selector and `mode` (`css` for the transform-owning world or `svg` for the projected group). Supply protected `anchors` for the stationary journey. Use an axis-aligned projection with observable screen position and scale. Set `settleFrames` from 3 to 120 for intentionally animated camera controls. |
| `stationaryActions` | List `{id, action, expect}` in replay order. Start every action with its postcondition unsatisfied. Cover each relevant selection, filter, lens, search, inspection, decision, and tool state. Bind anchors that stay present while those states change. |
| `explicitCameraActions`, `fitAction` | Supply positive controls that each move the camera. Supply the fit action that restores the same initial fit position, scale, and anchors. |
| `exclusions` | Supply `rest` selectors and a `hover` action with `regions`. Supply a `selected` action with `expect` and `regions` covering the selected detail, footer, and controls. Start this action with its postcondition unsatisfied. For each `exports` entry, supply either a single `action` or ordered `actions` ending in the download trigger, plus `crops` with integer `x`, `y`, `width`, and `height` in PNG pixels. Include every excluded region in the shipped raster. Bind regions that fit inside the viewport, including their neutral painted backdrop. |
| `topology` | Supply `edges` with `parent`, `child`, and `direction` (`rightward` or `downward`), single-column `siblings` groups of at least two nodes, and `epsilonPx` from 0 to 1. Use world pixels with a `camera` and CSS pixels for a static projection. Bind nodes that have geometry at fit. |
| `titleProbes` | Supply a selector array for static title geometry. Use `{titles, latin, cjk}` with `fonts` to also verify platform fonts on a static surface. |
| `lod` | Start at tier 0 after the exclusion journey. Supply three `tiers` with `visible`, `hidden`, and `titles` selector arrays and unique `latin` and `cjk` title selectors. Supply four camera `steps` for 0 → 1 → 2 → 1 → 0. Give `zeroScope` and a Unicode `zeroPattern` such as `^(任务0\|0 items)$`. Include a visible non-zero detail count at tier 2 and bind hidden targets that appear at another tier. |
| `fonts` | Specify allowed actual CDP family names for `latin` and `cjk` and list `banned` families. Use `{"family":"Example Sans","custom":true}` to require the custom face flag for a bundled font. Select one representative single-script title for each probe. Run on each target platform where font availability matters. |
| `docks`, `drag` | Supply dock `{selector, against}` entries and a drag action, moving `target`, and `undo` action. Supply `markers` as pairs of `{selector, owner, against}`, selectors in `forbiddenWires`, and `labels` as `{selector, leader, against}`. Set `maxEdgeGapPx` per marker to override its default 12 CSS px docking radius. Include protected objects and neighboring content as obstacles. Keep required inspection targets visible during the fit, drag, undo and reload checkpoints. |
| `markers` | For a focused marker snapshot, supply `pairs` and `forbiddenWires` using the drag marker format. Add ordered `actions` when needed to reveal the paired markers. |
| `offline`, `images` | Identify HTML `img` and SVG `image` elements. Require a decoded source and a visible box on the element or on an SVG `use` instance referring to its definition. For `offline: true`, use a file URL and embed portraits using image data URLs or blobs created from bundled data. HTTP/HTTPS attempts fail the offline gate, including requests the audit intercepts. Set `offline: false` for an HTTP target. |

Use actions of type `click`, `hover`, `fill`, `select`, `press`, `wheel`, or
`drag`. Provide a selector except when `press` targets the current focus. Pass
`value` for fill/select, `key` for press, and CSS-pixel `dx` and `dy` for pointer
wheel/drag. Drag starts at the handle center. Express a state assertion as
`{selector, read, equals}` with `read` set to `visible`, `text`, `value`, `count`,
or `attribute`. Add `name` for attribute reads.

## Read the result

- Exit **0** after all declared checks pass. Open `audit_results.json` and inspect
  landing, both zoom directions, exclusion crops and the PNG export, and drag
  and reload captures. Confirm that the selectors and actions cover the first
  decision and ordinary editing workflow.
- Exit **1** when covered checks measure a violation. Match each `gate` and
  `stage` to its metrics and screenshot. Keep the exact channel spreads, camera
  maxima, font families, line counts, and overlap areas.
- Exit **2** when the input or browser cannot supply required coverage, including
  an unresolved selector, unavailable renderer, or an out-of-bounds PNG crop.
  Read `coverageErrors` and retain any findings observed before the error.
  Repair the evidence input and resume against the same target.

Sample camera position on rAF through the expected UI response and eight further
frames. Bind the expected state to completion of asynchronous actions. Inspect
long-running transitions separately. Read title and clearance geometry from the
declared DOM and SVG elements, and bind separate obstacle selectors wherever
bounding boxes overlap by design. Use the actual screenshot and the app's PNG
download for channel proof. Exercise remaining medium affordances and first-view
comprehension with a representative reader.
