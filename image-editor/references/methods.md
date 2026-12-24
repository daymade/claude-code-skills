# Methods — full recipes and mathematical details

Companion to [SKILL.md](../SKILL.md). Load the section you need at action time.

## Contents

1. [Toolchain pitfalls](#toolchain-pitfalls)
2. [Everyday operations and verification gates](#everyday-operations-and-verification-gates)
3. [Crop contract details](#crop-contract-details)
4. [Alignment: ECC affine registration](#alignment-ecc-affine-registration)
5. [Region tone matching: generations 1–3](#region-tone-matching-generations-13)
6. [Smear cleaning: generation 4](#smear-cleaning-generation-4)
7. [Compositing modes and border verification](#compositing-modes-and-border-verification)
8. [Text projection and diagnostic views](#text-projection-and-diagnostic-views)

---

## Toolchain pitfalls

| Pitfall | Symptom | Fix |
|---|---|---|
| System `python3` lacks Pillow/NumPy/OpenCV | `ModuleNotFoundError` | `uv run --no-project --with pillow --with numpy --with opencv-python-headless python3 -I script.py` |
| CJK / non-ASCII paths in `cv2.imread` / `cv2.imwrite` | Silently returns `None` or fails to write | Use `_imgio.imread_unicode` (`np.fromfile` + `cv2.imdecode`) and `_imgio.imwrite_unicode` (extension-aware `cv2.imencode` + `.tofile`) |
| Extension mismatch on `cv2.imencode` | Writing PNG bytes into a `.jpg` filename | `_imgio.imwrite_unicode` dispatches by suffix (`.png`, `.jpg`/`.jpeg`, `.webp`, `.bmp`, `.tif`/`.tiff`) and flattens RGBA onto white for JPEG |
| ImageMagick without HEIC delegate | `magick in.heic out.png` fails | `img_ops.py` falls back to macOS `sips -s format png` and supports `--auto-orient` via `ImageOps.exif_transpose` |
| `cv2.threshold` on float64 | Raises OpenCV type error | Pass `np.rint(gray).astype(np.uint8)` |
| OpenCV BGR vs Pillow RGB | Reported channel order looks inverted | Keep OpenCV arrays BGR end to end; flip `arr[::-1]` when printing RGB |
| Untrusted download directory in `sys.path[0]` | Python imports shadowed module from cwd | Always run with `python3 -I` and pass explicit file paths |

Geometry convention: `WxH+X+Y` uses a top-left origin. When coordinates come
from a human stating an exclusive bottom-right corner `(x1, y1)`, the region
size is `(x1 - x0) x (y1 - y0)` and the inclusive bottom-right pixel is
`(x1 - 1, y1 - 1)` — e.g. `(200, 300)` to `(360, 340)` exclusive is
`160x40+200+300` (inclusive end `359, 339`).

---

## Everyday operations and verification gates

`scripts/img_ops.py` enforces concrete post-conditions rather than trusting exit codes:

- **EXIF / GPS stripping (`convert --strip-exif`)**: strips EXIF and ICC
  metadata when saving, then immediately re-opens the written file with Pillow
  and asserts `len(img.getexif()) == 0`.
- **Irreversible redaction (`redact`)**:
  - `solid`: fills each `WxH+X+Y` box with a flat RGB color and asserts interior
    grayscale standard deviation is strictly `0.0`.
  - `blur` / `pixelate`: applies Gaussian blur or block downscale-upscale, then
    computes normalized cross-correlation (NCC) between high-frequency edge maps
    (`gray - GaussianBlur(gray, sigma=3)`) of the original and redacted boxes.
    If the original had legible edge energy (`mean(|hp|) > 2.0`) and `|NCC| > 0.65`,
    the script rejects the output as too weak and instructs raising `--strength`
    or switching to `--mode solid`.
  - In all modes, exterior pixels outside the union of requested geometries are
    asserted strictly byte-identical (`changed == 0`).
- **Auto-trim (`trim`)**: estimates background color from the median of the four
  corner pixels, trims pixels within `--tolerance`, expands by `--margin`, and
  refuses to produce an empty crop on uniform images.

---

## Crop contract details

```bash
uv run --no-project --with pillow --with numpy --with opencv-python-headless \
  python3 -I scripts/region_crop.py --src poster.png --geometry 160x40+200+300 \
  --crop label.png --record label.json
```

- Equivalent ImageMagick command: `magick "$SRC" -crop 160x40+200+300 +repage label.png`
  (`+repage` clears the virtual-canvas offset so downstream tools do not inherit it).
- Keep intermediate crops in lossless PNG even when the source is JPEG; re-encode
  only on final delivery if a smaller format is requested.
- Save an untouched backup copy of the initial crop before handing it to any
  external editor. Use `scripts/verify_repro.py` to confirm `max diff = 0`
  between the recorded geometry and the stored crop.

---

## Alignment: ECC affine registration

When two images depict the same text/label layout at different scales, crops, or
capture sessions, `scripts/align_crop.py` registers `src` onto `ref`:

1. **Common canvas**: resize `ref` to `--width x --height` (`INTER_CUBIC`). Treat
   upscaled canvases as comparison geometry only, not ground-truth texture.
2. **Foreground masks**: `GaussianBlur(5x5)` + Otsu threshold (`THRESH_BINARY_INV`
   for `--polarity dark`, `THRESH_BINARY` for `--polarity light`).
3. **Adaptive group splitting** (`text_region.py`): project foreground columns to
   horizontal segments, drop noise slivers thinner than 2% of the widest segment,
   then split into groups:
   - `--groups auto` (default): computes `wide_floor = max(4.0, 0.35 *
     median_segment_width)`. When intra-character gaps (`< wide_floor`) exist,
     splits at gaps `>= max(wide_floor, 2.2 * median(intra_gaps))`; otherwise
     splits at gaps `>= wide_floor`.
   - `--groups N`: explicitly split at the `N - 1` largest gaps (e.g. `3` for a
     three-word code like `SKU 420 AB`).
   - Empty foreground on either side fails fast with `"no text groups found"`
     ahead of the group-count comparison.
4. **Coarse affine initialization**: derive scale `(sx, sy)` and translation
   `(tx, ty)` from the matched group's bounding box; construct the inverse
   sampling matrix `M0inv` for `WARP_INVERSE_MAP`.
5. **ECC refinement**: run `cv2.findTransformECC` (`MOTION_AFFINE`, 300 iters,
   eps `1e-7`, `gaussianSigma=5`) starting from identity on the coarse-warped
   image, then compose `T = M0inv @ M_corr`. ECC non-convergence is non-fatal
   and falls back to the coarse transform with a warning.
6. **Verification**:
   - Group-bbox NCC (with ±5px pad) ≥ 0.99. Below 0.99 indicates wrong group
     selection or mismatched layout — do not merely increase ECC iterations.
   - Corner-bounds check: maps the four warped destination corners through the
     final inverse transform and prints a warning if any corner samples outside
     source bounds (indicating `BORDER_REPLICATE` edge padding).
   - Optional red/cyan overlay (`R = ref`, `G = B = out`): coincident edges read
     neutral gray/black; colored fringes reveal residual shift.

---

## Region tone matching: generations 1–3

Measure dual anchors on both base and reference (`_imgio.anchors`): mean BGR of
the lowest-10%-gray pixels (dark anchor `D`) and highest-10%-gray pixels (bright
anchor `B`).

| Gen | Model | Failure mode / lesson |
|---|---|---|
| 1 | Full-region per-channel linear gain + bias | Remaps background grain/texture along with foreground; only usable when replacing the whole region |
| 2 | Hard dilated Otsu mask + linear map inside mask | **Halo ring**: interior shifts while exterior stays identity, leaving a visible contour outlining every character |
| 3 | **Continuous foreground-subtraction (default, `region_edit.py`)**: `out = p + k * max(0, d - tau)` inside dilated foreground region | Background pixels (`d <= tau`) are strictly untouched (`changed = 0`); shift decays continuously to `0` at the mask boundary → zero halo |

In `region_edit.py`:
- **Dark polarity** (dark ink on light paper): `d = B_src - p`, `target = D_ref + lift`,
  `k_c = (target_c - D_src_c) / max((B_src_c - D_src_c) - tau, 1)`.
- **Light polarity** (bright text on dark UI): `d = p - D_src`, `target = B_ref - lift`,
  `k_c = (target_c - B_src_c) / max((B_src_c - D_src_c) - tau, 1)`.
- `--polarity auto` inspects the median gray value of the 1px outer border to
  select `light` (< 128) or `dark` (≥ 128).
- Default `tau = 12` sits well above typical background noise (`std ~ 1.3`);
  default `--dilate-radius 5` (11×11 kernel) safely covers anti-aliased glyph
  edges without creating a hard contour.

---

## Smear cleaning: generation 4

When tone matching removes the hard halo but glyphs still carry compression
smears or mottled fog around strokes, `scripts/region_clean.py` cleans the smear
band while keeping both the stroke core and far background locked:

```text
toned = gen-3 continuous ink-subtraction output
B     = quadratic background field fit per channel over clean far pixels
        (dist > 20 from Otsu ink core AND gray >= percentile(gray, --bg-percentile))
        with 3 rounds of 3-sigma outlier rejection
dist  = L2 distanceTransform from Otsu ink core
S     = toned*(1 - f) + bilateral(toned)*f,   f = smoothstep((dist - 1.5) / 2)
a     = smoothstep ink retention: 1 at core -> s (--retain, default 0.45) in
        smear band (dist 2..16) -> 1 (dist 24..40), smoothed by Gaussian(sigma=2)
out   = B - (B - S)*a, smoothstep-blended back to base over dist 36..far_lock;
        dist > --far-lock is strictly base (byte-exact hard assert)
```

Key empirical lessons:
- **Adaptive background threshold**: using `--bg-percentile 75` (instead of a
  hardcoded gray cutoff like 175) lets the quadratic paper-field fit work on
  dim, warm-tinted, or shadowed scans.
- **Highpass texture gate**: morphological closing can improve mean gray while
  *raising* highpass texture energy (creating artificial contour rings). Always
  verify both `region_diag.py --band-stats` and highpass energy before accepting.
- **Honest limit**: halo fog and anti-aliased stroke edges share a single
  continuous intensity field. Setting `--retain 0` strips the fog at the cost of
  a bright white halo outline; a subtle uniform residual fog at `retain ~ 0.45`
  is the physical equilibrium.

---

## Compositing modes and border verification

`scripts/paste_back.py` offers three modes via `--blend`:

- **`exact`** (default): byte-exact rectangular replacement at `WxH+X+Y`. Best
  for UI screenshots, diagrams, and scans matched with `region_edit.py`.
- **`feather`** (`--feather-px 6`): linearly ramps alpha from `0` on the outer
  patch boundary to `1` inside `--feather-px`, softening minor luminance steps
  while preserving strict exterior byte-identity (`changed outside = 0`).
- **`poisson`**: calls `cv2.seamlessClone(..., cv2.NORMAL_CLONE)` to solve the
  gradient-domain Poisson equation, seamlessly matching lighting gradients on
  natural photos (requires at least a 1px margin inside the base image).

Verification outputs:
- Exterior byte-identity (`n_ext == 0`, enforced for `exact` and `feather`).
- Border-ring continuity: compares mean `|out - base|` in a 3px exterior collar
  against the patch interior; `ratio < 3` confirms no perimeter spike.
- Visual review artifacts: `--sidebyside` (original crop stacked over pasted
  result) and `--seam-strip` (40px context strip around the pasted box).

---

## Text projection and diagnostic views

- `scripts/text_region.py`: extracts foreground mask, column-projection segments,
  adaptive or fixed-count groups, and per-group bounding boxes (`--json-out`).
- `scripts/region_diag.py`: prints near-ring (2–4px) and outer-halo (4–11px)
  statistics around the foreground core (`--band-stats`, supporting `--polarity
  dark|light`) and writes a 2× highpass emboss map (`--highpass`).
- `scripts/check_views.py`: writes the human-review trio in one invocation:
  - `--overlay`: `R = ref`, `G = B = out` (alignment/fringe check).
  - `--diff`: `R = base`, `G = B = out` (cyan = brightened, red = darkened).
  - `--diffheat`: `|out - base| * gain` in Turbo colormap (dark = zero change).

Ring-band means are necessary but not sufficient: two images can share the
same mean halo gray while differing in texture morphology (clumps, drags,
mottle versus uniform fog). When a reviewer reports "smear" despite matching
band means, inspect the 2x highpass emboss map before declaring equivalence —
mean statistics hide exactly the clumping that reads as smear.

Always read the final single image at full size before delivery, not only a
stacked or downscaled comparison sheet. Hard-mask and blend-boundary artifacts
(halo rings, feather steps) that vanish in a reduced side-by-side are visible
at 100%.

---

## Single-variable character transplant

Use when a controlled comparison needs two images that differ in exactly one
character (for example a synthetic "...15" built from an aligned "...14" base,
with every other pixel byte-identical). This reuses `paste_back.py --blend
feather`; it adds no new interface.

1. Align base and donor onto the same canvas first (`align_crop.py`), so the
   donor character region matches the target coordinates.
2. Locate the target character box: reuse `text_region.py` groups, split the
   trailing group at its largest intra-group column gap, and take the last
   segment. Expand the union of the base/donor boxes by ~12 px, but clamp the
   left edge at the midpoint of the gap before the previous character so no
   neighboring ink enters the patch.
3. Tone-shift the donor patch by the per-channel paper difference, measured on
   the bright 70th-percentile pixels of a 20 px collar around the target box in
   each image, so the patch paper matches the base locally.
4. Paste with `paste_back.py --geometry WxH+X+Y --blend feather --feather-px 10`.
   The exterior assert proves every pixel outside the box is byte-identical.
5. Accept with the pairwise trio (`check_views.py`): overlay(donor ref vs
   synthetic) for glyph/geometry fidelity and diff/heat(base vs synthetic) for
   single-region change. The diff must show color only inside the box.

---

## Human sign-off review page

For multi-candidate sign-off, hand the human a single self-contained HTML
review page rather than a list of file paths:

- Embed every PNG as base64 so the file works offline and survives being moved.
- One section for candidates (each with a one-line verification summary) and
  one for the pairwise overlays/heatmaps; open full-size images on click.
- Put the pending decision in a top banner; after the human picks a version,
  update the banner and the index/SSOT in the same pass.

A static page needs no local server. Open it with the platform's ordinary file
opener and confirm acceptance through the reader's own verdict (e.g. they quote
the chosen card's title), not through a screenshot alone. For full report
layouts use `report-with-html`; keep this page a minimal image-verification
view.
