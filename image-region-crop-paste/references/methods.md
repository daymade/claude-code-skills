# Methods — full recipes

Companion to SKILL.md. Load the section you need at action time.

## Contents

1. [Toolchain pitfalls](#toolchain-pitfalls)
2. [Crop contract details](#crop-contract-details)
3. [Alignment: ECC affine registration](#alignment-ecc-affine-registration)
4. [Region color matching: three generations](#region-color-matching-three-generations)
5. [Smear cleaning: generation 4](#smear-cleaning-generation-4)
6. [Text projection helpers](#text-projection-helpers)
7. [Verification recipes](#verification-recipes)

---

## Toolchain pitfalls

Every one of these was hit for real during scanned-document region-crop work
(from real-scan testing); they are the failure modes, not speculation.

| Pitfall | Symptom | Fix |
|---|---|---|
| System python3 lacks PIL/numpy/cv2 | `ModuleNotFoundError` | `uv run --no-project --with pillow --with numpy --with opencv-python-headless python3 -I script.py` |
| CJK / non-ASCII path in `cv2.imread` | silently returns `None`, no error | `cv2.imdecode(np.fromfile(path, np.uint8), flags)`; write with `cv2.imencode(".png", img)[1].tofile(path)` |
| ImageMagick without HEIC delegate | `magick in.heic out.png` fails | `sips -s format png in.heic --out out.png`; remember orientation (`-auto-orient` when rotating) |
| `cv2.threshold` on float64 | raises (needs 8-bit) | `np.rint(gray).astype(np.uint8)` first |
| cv2 BGR vs PIL RGB | per-channel values reported flipped | flip with `arr[::-1]` when printing RGB; cv2 arrays are BGR end to end |
| Untrusted downloaded data directory | interpreter imports planted `json.py` from cwd | `python3 -I`, paths as arguments, never `cd` into the data dir |
| zsh `===` / words starting with `=` | zsh `=command` expansion error in echo | quote it: `echo "===" ` |

Geometry record convention (from the original crop-parameter handoff):
`WxH+X+Y` with top-left origin; when a human states the right-bottom corner,
ask whether it is inclusive or exclusive — "右下 (360,340) 不含边界" ≡ geometry
`160x40+200+300` ends at (359,339) inclusive. Height edits matter too: a 36px
crop that clips the next text line's top should be recorded at 32px.

## Crop contract details

```bash
magick "$SRC" -crop 160x40+200+300 +repage 01-region.png   # no rotation, no scaling
```

- `+repage` resets the virtual-canvas offset; without it, later operations may
  honor the crop offset.
- The crop is **lossless PNG** from a possibly-lossy JPEG source; keep it PNG
  through the edit stage. Re-encode to JPEG only at final delivery if required.
- Backup convention: generate the crop first, then copy the original crop file
  aside (`01-region.png` → `01-region-original.png`) before any process
  may overwrite it. Another session/process can replace a crop file at any
  time — check mtime for liveness evidence before trusting a crop's provenance,
  and rebuild the reference from the untouched `-original` copy when in doubt.
- Reproduce-verify is the integrity gate: re-crop from the recorded geometry and
  diff against the stored crop; `max diff = 0` (or a stated small tolerance if
  a re-encode happened in between) proves record ↔ crop agreement.

## Alignment: ECC affine registration

When SRC and REF show the same content at different scale/session/resolution
(e.g. a date crop from another document must match a bold reference crop
upscaled ×10), register SRC onto REF's geometry.

Full pipeline (`scripts/align_crop.py`):

1. **Common canvas**: REF resized to the target size (e.g. 160×40 → 1600×400,
   ×10 INTER_CUBIC). The upscale is only a comparison canvas — never treat it
   as ground-truth detail.
2. **Text masks**: `GaussianBlur((5,5))` + `THRESH_BINARY_INV + THRESH_OTSU`.
3. **Group split**: column projection → segments → drop segments thinner than
   2% of the widest → sort gaps → cut at the two largest gaps → 3 groups (for
   date strings like "12 MAR 25"). Either side yielding **no** group (a uniform
   or solid crop, or text too faint for Otsu) is checked first and reported as
   such; only when both sides found groups must the counts match, and a mismatch
   then means the layouts differ and the wrong group was selected.
4. **Initial estimate** from matching bbox of the selected group:
   `sx = ref_w/src_w`, `sy = ref_h/src_h`, `tx = ref_x − sx·src_x`, same for y.
   Build the dst→src sampling matrix with `WARP_INVERSE_MAP` semantics:
   `M0inv = [[1/sx, 0, −tx/sx], [0, 1/sy, −ty/sy]]`.
5. **Coarse warp**: `warpAffine(src, M0inv, (W,H), INTER_CUBIC | WARP_INVERSE_MAP,
   BORDER_REPLICATE)`.
6. **ECC refine**: `findTransformECC(ref_gray, coarse_gray, unit_2x3, MOTION_AFFINE,
   (EPS|COUNT, 300, 1e-7), None, gaussianSigma=5)`. Composite the final transform
   as `T = [[M0inv,0],[0,0,1]] @ [[M_corr,0],[0,0,1]]`, take the top 2 rows.
   ECC failure is non-fatal: keep the coarse transform and report.
7. **Final warp** with the same flags.

Verification (all three, in order):

- **NCC** on the matched group's bbox ±5px padding: target ≥ 0.99 (measured
  0.9968 on the reference scan case). Below threshold → the coarse init or group
  matching is wrong; do not raise ECC iteration count.
- **Red/cyan overlay**: `R = ref_gray`, `G = B = out_gray`. Coincident edges →
  black; colored fringes → residual misregistration.
- **Corner-bounds assert**: map the four dst corners through the final inverse
  transform; all must land inside the source bounds, else `BORDER_REPLICATE`
  is fabricating edges.

## Region color matching: three generations

The edited region (e.g. "12 MAR 24" from one source) and its anchor ("12 MAR 25"
reference look) differ in ink darkness and paper tone. Anchors on both:

```python
def anchors(img):  # float64 BGR
    g = img.mean(axis=2)
    lo, hi = np.percentile(g, 10), np.percentile(g, 90)
    return img[g <= lo].mean(axis=0), img[g >= hi].mean(axis=0)  # dark=ink, bright=paper
```

### Gen 1 — full-region dual-anchor linear map

`gain = (B_ref − D_ref)/(B_src − D_src)`, `bias = D_ref − D_src·gain`,
`out = clip(src·gain + bias)`. Measured example: src dark RGB(66.4,54.9,33.5) vs
ref (73.6,63.1,38.8); gain ≈ 0.96, bias +7…+11 per channel; after:
(73.1,62.6,38.3) — 7–9 levels of correction.

Fails when: the region's **background** also gets remapped (noise texture,
guilloche pattern shifts). Acceptable only when the whole region is being
replaced anyway.

### Gen 2 — hard ink-only mask

Mask = Otsu ink core, dilated 7×7 (3px), intersected with "significantly darker
than background" (`t2 = bg_mean − 3·bg_std`, bg = top-10% gray pixels) and a
column-projection allow-region (text groups ±10px). Same gain/bias applied
inside the mask only; outside must be byte-identical (assert both `diff & ~mask`
count = 0 and `array_equal`).

**Halo incident (real-scan failure mode — visible watermark-like ring around glyphs)**:
the mask interior is brightened but the exterior is identity, so the mask
boundary becomes a visible contour around the text — a watermark-like ring.
Diagnosis signature: changed-pixel highlight shows a ring hugging the glyphs
while the glyph interiors and the far background both look fine. This is a
boundary-continuity defect, not a calibration defect.

### Gen 3 — continuous ink-subtraction (default)

```
d     = B − p                    # per-channel ink depth vs bright anchor B
lift  = k · max(0, d − τ)        # τ = 12 (noise tolerance; bg std ~1.3)
out   = p + lift                 # only inside region = dilate(ink, 11×11 ≈ 5px)
k_c   = (target_dark_c − src_dark_c) / ((B_c − src_dark_c) − τ)
target_dark = ref_dark + lift    # lift ∈ {15, 25} offered as two strengths
```

Measured k (BGR) for the reference scan case: 0.167 / 0.177 / 0.162. Properties:

- `d ≤ τ` (background noise) → lift = 0 **strictly**, so paper texture is
  untouched even inside the region.
- Near the region boundary, `d` falls toward the background value, so lift → 0
  **continuously** — no mask edge, no halo.
- Asserts: region-exterior changed = 0; quiet-pixel changed = 0; core anchor
  after ≈ target.

Choosing τ: background gray std was ~1.3; τ = 12 is far above 3σ. If τ is too
small, background noise starts getting lifted (faint mottling); too large, faint
ink edges stop being corrected. Start at 12.

Dilate radius: 11×11 kernel (5px) for gen 3 — wider than gen 2's 3px because
the continuity property makes extra radius harmless, and it guarantees the
anti-aliased glyph edges (which extend past the Otsu core) are covered.

## Smear cleaning: generation 4

When gen 3 removed the halo ring but the glyphs still carry smear clumps,
vertical streaks or a mottled fog (the model's output artifact, not a color
calibration problem), run `scripts/region_clean.py` on the gen-3 toned output.
Validated on a scanned-document "12 MAR 24" case: smear-band
highpass energy 5.33 → 4.22, core anchor preserved at the lift target,
zero changed pixels beyond dist 42.

### Model

```
toned = gen-3 output (region_edit.py)
B     = paper field: per-channel robust quadratic fit over clean pixels
        (dist > 20 from the Otsu ink core AND gray > 175), 3 rounds of 3σ
        rejection; evaluated over the whole canvas
dist  = distanceTransform(1 - ink, L2)
S     = toned*(1-f) + bilateral(toned)*f,   f = smoothstep((dist-1.5)/2)
        (bilateral d=17, σcolor=35, σspace=8: flat smears average out,
         glyph-edge gradients survive)
a     = ink retention: core 1 → smear band s (default 0.45) via
        smoothstep(down: dist 2-16, up: dist 24-40), then GaussianBlur σ2
out   = B - (B - S)*a, then final band: smoothstep blend back to base over
        dist 36-42; dist > 42 is the base image, byte-exact (hard assert)
```

The final band (dist 36-42) is what makes the far lock hold: the retention
mask `a` already returns to 1 by dist 40, and the band guarantees a smooth
handoff to the exact base pixels instead of a second edge at the lock radius.

### Failure history (each variant is diagnosable)

| Variant | Failure | Lesson |
|---|---|---|
| Paper field by morphological closing (51×51) + Gaussian (σ8) instead of the robust quadratic fit | Gray improved but highpass energy **rose** — the closing boundary became new contour texture around the glyphs | Gray metrics lie; measure highpass energy alongside |
| Hard distance window (retention on/off by dist band, no feathering) | Visible band edge | Transitions must be smoothstep, not step |
| Full-strength cleaning (retention 0 outside the core) | The natural glyph-edge falloff disappears → white outline | Retention s > 0 is what keeps a glyph edge looking like an edge |

### Honest limit (recorded, not a defect)

The halo fog and the glyph edge are one continuous field in the source image.
Pushing cleaning to zero necessarily changes the natural glyph-edge shape;
the accepted residue is a uniform faint fog. If the user rejects the residue,
the question is retention strength (`--retain`), not more cleaning passes.

### Acceptance views (the trio)

Reviewers routinely request diff and overlay views — generate all three when
accepting a gen-4 (or any region-edit) output; `scripts/check_views.py` writes
them in one call:

- `--overlay` (R = reference, G = B = output): coincident edges read black;
  residual misregistration reads as colored fringes; background match gray.
- `--diff` (R = base, G = B = output): cyan = brightened pixels — shows exactly
  what the edit changed; untouched background stays gray.
- `--diffheat` (|out − base| × gain, Turbo): where the change lives and how
  hard; dark = zero change.

Companion diagnosis: `scripts/region_diag.py --band-stats` prints the
two-layer ring-band statistics (near-ring 2-4px, outer-halo 4-11px around the
Otsu core — measured spans; the labels name the 3×3-kernel dilate-difference
convention, not an exact ring width) with brighter/darker-than-background
percentages; `--highpass` renders the 2× emboss view. Use band-stats to locate
the residue, highpass to judge whether the texture is right.

## Text projection helpers

`scripts/text_region.py` exposes the mask/projection/bbox chain standalone:

```
GaussianBlur(5×5) → Otsu inverse → column projection → segments
→ drop thin (<2% widest) → two largest gaps → groups → per-group bbox
```

Use for: locating a text region inside a crop when geometry is unknown;
matching groups across two images (alignment); building the allow-region for
gen-2 diagnosis.

## Verification recipes

**Repro (crop integrity)**: re-crop from record, `max diff` vs stored crop = 0.

**Region edit (color)**: three numbers — changed total, outside-region changed
(must be 0), quiet changed (must be 0); plus core-anchor after vs target.
Changed-highlight diagnostic (base tinted red where changed) exposes rings,
strays and missed edges.

**Smear cleaning (gen 4)**: far-lock changed (must be 0 beyond dist 42),
core-anchor after vs lift target, and the smear-band highpass energy pair
(base → out; a gray win with a highpass loss is a reject). Then the
acceptance trio (`check_views.py`) plus band-stats/highpass from
`region_diag.py`.

**Alignment**: NCC ≥ 0.99 on group bbox ±5px; red/cyan overlay; corner assert.

**Paste-back**: exterior byte-identical (hard assert); border-ring continuity
proxy (collar mean|diff| vs interior mean|diff|, ratio < 3); side-by-side
(base crop vs patch) and 40px seam strip for the human eye.

**Final acceptance is the human eye at 10×**: after all deterministic gates
pass, produce the upscaled side-by-side. If the user still sees a difference,
it is a calibration question (lift/anchors/τ), not a geometry question — do
not stack more transforms.