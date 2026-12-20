---
name: image-region-crop-paste
description: >
  Crop a region out of an image (photo, scan, document), edit it, and paste it
  back at recorded geometry (e.g. 158x32+632+890) so the seam is invisible —
  严丝合缝, no halo ring (一圈水印). Use for crop-and-paste-back workflows,
  ECC reference alignment (像素对齐), halo/seam/smear diagnosis (涂抹/晕圈),
  smear cleaning, diff/overlay acceptance views, or reproducing recorded crop
  parameters. Not for meme compositing or generation.
---

# Image Region Crop & Paste

Cut a region out of a source image at recorded geometry, edit it, paste it
back so the seam is invisible. Three modes: **Crop** (record geometry),
**Edit** (match the edited region to its anchor), **Paste-back** (restore +
verify). Alignment is an optional fourth step when the edited image comes
from a different source or session.

## The geometry contract (invariant core)

Every region in this workflow is defined by **`WxH+X+Y`** geometry against the
source image's top-left origin — e.g. `158x32+632+890`. Rules that never bend:

- **Record, don't remember.** Persist the geometry string and source identity
  (path, dimensions) as soon as the region is cut. Everything downstream —
  re-crop, alignment, paste-back, seam verification — reads from that record.
- **Reproduce before trusting.** Re-crop from the record and compare
  pixel-by-pixel against the existing crop file; `max diff = 0` proves the
  record and the crop describe the same region.
- **Paste-back writes a new file, never the original in place.** Back up or
  write `<name>-restored.*` first; the original stays untouched.
- **Prove it at the region border and the region exterior.** A paste is only
  done when: (1) region-exterior pixels are byte-identical to the source, and
  (2) the edited region's border ring is continuous with the source background
  — no seam, no halo ring.

## Toolchain environment

System python3 on macOS usually lacks PIL/numpy/cv2. Run pixel scripts through
uv's ephemeral environment:

```bash
uv run --no-project --with pillow --with numpy --with opencv-python-headless \
  python3 -I script.py
```

- `-I` isolates site-packages; always pass paths as arguments, never `cd` into
  an untrusted data directory and run the interpreter there.
- **CJK / non-ASCII paths**: `cv2.imread` silently returns `None`. Use
  `cv2.imdecode(np.fromfile(path, np.uint8), ...)` and
  `cv2.imencode(".png", img)[1].tofile(path)` for read/write.
- **HEIC**: ImageMagick without a HEIC delegate fails. Use `sips -s format png
  in.heic --out out.png`, then add `-auto-orient` handling if the source may be
  rotated.
- **cv2.threshold requires 8-bit input**: pass `np.rint(gray).astype(np.uint8)`,
  never float64 — it raises.
- **cv2 channel order is BGR**; PIL/numpy display order is RGB. Flip before
  reporting per-channel values (`arr[::-1]`).
- **magick CLI** for the crop/verify contract itself:
  `magick src -crop WxH+X+Y +repage out.png` (no rotation, no scaling).

## Crop mode

```bash
# 1. Cut + record geometry (W=158 H=32 X=632 Y=890)
magick "$SRC" -crop 158x32+632+890 +repage 01-date-only.png
# 2. Verify against a known crop (if one exists): re-crop, max diff must be 0
python3 scripts/verify_repro.py --src "$SRC" --geometry 158x32+632+890 --crop 01-date-only.png
```

If the geometry is unknown, derive it: `identify` the source for dimensions,
then locate the region (visually, or by text projection in Edit mode's helpers)
and record `WxH+X+Y`. Watch inclusive/exclusive right-bottom boundaries when a
human states them ("右下 (790,922) 不含边界" ≡ geometry ends at 789,921).

## Edit mode — three generations of region color matching

When the edited region and its anchor (the target look) disagree in ink or
paper color, match them. The generation-3 model is the default; generations 1–2
are recorded because each fails in a specific, diagnosable way.

| Gen | Model | When it fails |
|---|---|---|
| 1 | Full-region dual-anchor per-channel linear map: `out = in*gain + bias`, dark anchor = mean of lowest-10%-gray pixels (ink core), bright anchor = mean of highest-10% (paper) | Edits background noise texture too; acceptable only when the whole region is being replaced |
| 2 | Hard-mask (ink-only): Otsu ink core dilated 3px + noise threshold + column-projection bbox allow-region; map applied inside mask only | **Halo accident**: mask interior is brightened but exterior is identity → a visible ring ("一圈水印") outlines the text |
| 3 | **Continuous ink-subtraction (default)**: `out = p + k*max(0, d − τ)` where `d = B − p` is per-channel "ink depth" vs the bright anchor `B`, τ ≈ 12 noise tolerance, active only inside a dilated ink region | Pixels with `d ≤ τ` (background noise) are strictly untouched; lift → 0 continuously at the region boundary → no halo |
| 4 | **Smear cleaning** (`region_clean.py`, optional post-step): robust quadratic paper field + edge-preserving bilateral + distance-feathered ink retention (default keep 45% of the ink depth in the smear band), far-locked beyond dist 42 | Residual smearing/halo fog around glyphs after gen 3; the honest limit is a uniform faint fog — pushing retention to 0 erases the natural glyph-edge falloff |

Calibration rule for all three: measure anchors on both images first
(`anchors()` = 10th/90th gray percentile pixel means per channel), then solve
`k_c = (target_dark_c − source_dark_c) / ((source_bright_c − source_dark_c) − τ)`
per channel so the edited ink core lands at `anchor_dark + lift`.

Verification every generation must pass: region-exterior `changed = 0`
(hard assert), background-quiet (`d ≤ τ`) pixels `changed = 0`, dark-anchor
after ≈ target. Run `scripts/region_edit.py`, which implements gen 3;
`--changed-highlight` writes a diagnostic image with changed pixels tinted red.

**Gen-4 smear cleaning** is an optional post-step for when gen 3 still leaves
smear clumps or halo fog around the glyphs (the model's output, not the
region edit, is the smear source). `scripts/region_clean.py` takes the gen-3
toned output and reconstructs a smooth paper field (robust quadratic fit over
far-from-stroke pixels), smooths the glyph neighborhood with an edge-preserving
bilateral filter, and blends with distance-feathered ink retention — core
untouched, smear band keeps ~45% of the ink depth, far background (dist > 42)
byte-identical (hard assert). It does **not** replace gen 3: it runs on top of
it. Honest limit: the halo and the glyph edge are one continuous field in the
source, so a uniform faint fog is the accepted residue; retention 0 would
remove the fog but also the natural glyph-edge falloff (a white outline).
Gray-level metrics can mislead here: a cleaner pass can fix the gray while
*raising* highpass texture energy (new contour texture around the glyphs).
Measure both when accepting a gen-4 output (`--band-stats` in
`region_diag.py`, `--highpass` in `region_clean.py`); a gray win with a
highpass loss is a reject.

## Alignment (optional) — when the edited image and reference disagree geometrically

Use when two images show the same content at different scale/session/resolution
(e.g. a crop from another passport photo must match a bold reference crop).
Recipe in [references/methods.md](references/methods.md#alignment-ecc-affine-registration):

1. Text-mask both (GaussianBlur 5×5 + Otsu inverse), split into groups by
   column projection (two largest gaps), take matching bbox.
2. Initial estimate from bbox ratios → `warpAffine` coarse alignment.
3. `cv2.findTransformECC` (MOTION_AFFINE, unit-matrix init) → composite
   transform → final `warpAffine(INTER_CUBIC | WARP_INVERSE_MAP,
   BORDER_REPLICATE)`.
4. **Verify**: NCC of the text region ≥ 0.99 on the target; red/cyan overlay
   (R = reference, G = B = output; coincident → black); assert all four
   dst-corner sample coordinates land inside the source bounds.

## Paste-back mode

```bash
python3 scripts/paste_back.py --base "$ORIGINAL" --patch "$EDITED" \
  --geometry 158x32+632+890 --out restored.png --verify
```

Steps it encodes: (1) scale the edited patch back to the recorded crop size
if it differs (`INTER_AREA` downscale, `INTER_CUBIC` upscale); (2) composite it
at `+X+Y` onto a copy of the base; (3) verify — exterior byte-identical,
border-ring continuity, and a side-by-side crop for human review. When the base
is a JPEG, keep the output PNG lossless for the final check and re-encode only
at delivery if required.

## Generative-edited patches (nano banana / image-edit model output)

When the edited region comes from a **generative** edit model instead of
`region_edit.py` (a model asked to change digits in place), the model supplies
the patch and this skill still owns the geometry. The failure mode is entirely
in the prompt, so constrain it:

- Name the exact change and nothing else: *"change `150905` to `140905`, only
  the digit 5 → 4."*
- **Unchanged dimensions** ("像素级改动，图片大小不要改动") — a same-size patch
  needs no rescale step.
- **No smearing** — repeat it; edit models smear aggressively.
- **No aspect-ratio or edge drift, nothing else moves.**
- **Generate several candidates** — generative output variance is high, so a
  candidate pool is required, not a luxury.

Then pick the best candidate against the original region (crop-level
side-by-side, not the whole image), and feed it straight to Paste-back mode.
Same size → `paste_back.py` directly, skipping Alignment and Edit mode (the
model's patch is already clean); dimensions drifted → resize to the recorded
crop size first. Verification is unchanged: exterior byte-identity plus the
border-ring check — a generative patch that fails either one is a reject, not
something to blend.

`Not for image generation` in the description still holds: the model generates,
this skill records the geometry, pastes, and verifies.

## Workflow routing

| User says / situation | Route |
|---|---|
| "Crop this region and paste it back", geometry known | Crop mode → Edit (if needed) → Paste-back |
| Geometry known, no edit needed, just restore | Crop (verify_repro) → Paste-back |
| Two images of same content, different scale/session | Alignment first → Edit → Paste-back |
| Pasted region shows a ring / halo / 水印轮廓 | Gen-3 region_edit (check `k`, `τ`, dilate radius) |
| Ink too dark/light vs reference | region_edit dual-anchor calibration; verify dark anchors |
| Color close but background texture edited | Gen-2 → Gen-3: hard mask edge is the culprit |
| Color matched but glyphs still show smear clumps / halo fog | Gen-4 region_clean (paper field + feathered retention); check highpass energy, not just gray |
| User wants diff / overlay views to check the edit | check_views.py (overlay / diff / diffheat trio) |
| Where is the halo residue / is the texture right | region_diag.py (`--band-stats`, `--highpass`) |
| Only need text bbox from a region | `scripts/text_region.py --crop ...` (Otsu + projection groups) |
| Patch came from a generative edit model, not `region_edit.py` | Constrain the prompt (size/aspect/no smear/several candidates) → Paste-back directly |

## Stop conditions

- Repro check `max diff = 0` and paste-back asserts pass → deliver the restored
  file + side-by-side; no further iteration.
- User rejects the *look* (color/weight), not the seam → that is an Edit-mode
  calibration question: change `lift` / anchors, not the paste geometry.
- Gen-4 output accepted (far-lock assert + core anchor + highpass energy not
  raised) → deliver; a residual uniform fog is the accepted limit, not a defect
  to iterate away (see the honest limit above).
- ECC NCC < 0.99 after convergence → report the measured NCC and overlay
  instead of iterating silently; the coarse bbox init or group matching is
  wrong, not the ECC iteration count.
- Alignment or color is verified but the user still sees a difference → produce
  the 10× upscaled side-by-side and let the human judge; do not stack more
  transforms.

## Progressive disclosure

- [references/methods.md](references/methods.md) — full ECC registration
  recipe, gen-1/2/3/4 math with the halo incident, text-projection helpers,
  toolchain pitfalls, verification recipes. Load when a script's parameters or
  a failure mode needs explanation.
- `scripts/region_crop.py` — crop + record + repro-verify (deterministic).
- `scripts/verify_repro.py` — standalone re-crop pixel comparison.
- `scripts/align_crop.py` — ECC affine registration to a reference.
- `scripts/region_edit.py` — gen-3 continuous ink-subtraction color match.
- `scripts/region_clean.py` — gen-4 smear cleaning (paper field + feathered retention).
- `scripts/region_diag.py` — ring-band statistics + highpass texture diagnosis.
- `scripts/check_views.py` — overlay / diff / diffheat human-review views.
- `scripts/paste_back.py` — composite + region-exterior + seam verification.
- `scripts/text_region.py` — text bbox extraction from a crop.