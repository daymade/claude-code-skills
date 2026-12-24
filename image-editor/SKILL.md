---
name: image-editor
description: >
  Deterministic, pixel-verified image editing: format conversion
  (PNG/JPG/WEBP/HEIC), EXIF/GPS stripping, resize, rotate, trim, irreversible
  redaction, annotations, comparison sheets, and seamless region crop-align-
  tone-clean-paste-back (WxH+X+Y, no halo/seam). Not for AI generation, memes,
  printable ID copies, or web visual QA.
---

# Image Editor

Programmatic, pixel-verified image editing split into two complementary tiers:

1. **Everyday verified operations** (`scripts/img_ops.py`): `info`, `convert`
   (with `--auto-orient` and verified `--strip-exif`), `resize`, `rotate`,
   `trim` / `--pad`, irreversible `redact` (`solid` / `blur` / `pixelate`),
   `annotate` (labeled boxes, arrows, highlights), and `compare` (horizontal,
   vertical, or grid contact sheets).
2. **Precision region workflow** (`region_crop.py`, `align_crop.py`,
   `region_edit.py`, `region_clean.py`, `paste_back.py`, `region_diag.py`,
   `check_views.py`): cut a region at recorded `WxH+X+Y` geometry, align/tone-
   match/clean smear without halo rings, composite back (`exact`, `feather`, or
   `poisson`), and verify exterior byte-identity + border continuity.

## Non-negotiable invariants

- **Never overwrite an input file in place.** Every mutating script writes to a
  distinct output path (`--out` / `--crop`) and rejects overwriting any input
  (`--src`, `--base`, `--ref`, `--patch`, `--images`).
- **Record geometry, never eyeball it.** Region workflows anchor on exact
  `WxH+X+Y` coordinates (top-left origin, e.g. `160x40+200+300`) stored in JSON
  and verified by re-cropping (`max diff = 0`).
- **Verify the output, not the command exit code.** Redaction asserts exterior
  `changed = 0` and interior structure destruction; EXIF stripping reads back
  `exif_tags = 0`; paste-back asserts exterior `changed = 0` (exact/feather)
  and measures the border-ring continuity ratio.
- **Keep intermediates lossless PNG.** Re-encode to JPEG/WEBP only at final
  delivery (`imwrite_unicode` respects output extension and flattens alpha on
  white for JPEG).

## Toolchain environment

Run all scripts through `uv`'s isolated ephemeral environment so system Python
missing Pillow/NumPy/OpenCV never breaks execution:

```bash
uv run --no-project --with pillow --with numpy --with opencv-python-headless \
  python3 -I scripts/img_ops.py info --src input.png
```

- Pass `-I` and explicit file paths; never `cd` into untrusted download folders.
- All scripts use `_imgio.imread_unicode` / `imwrite_unicode` so CJK/non-ASCII
  paths work cleanly across platforms and extensions (`.png`, `.jpg`, `.webp`,
  `.bmp`, `.tif`).
- HEIC/HEIF inputs automatically fall back to macOS `sips` when `pillow-heif`
  is absent.

## Tier 1 — Everyday operations (`scripts/img_ops.py`)

| Task | Command | Built-in verification |
|---|---|---|
| Inspect dims, format, EXIF/GPS | `img_ops.py info --src in.jpg --json` | Reports exact dimensions, byte size, orientation, GPS presence |
| Convert + auto-orient + strip EXIF/GPS | `img_ops.py convert --src in.heic --out out.jpg --auto-orient --strip-exif --quality 92` | Re-opens output and asserts `exif_tags == 0` |
| Resize (`--width`, `--height`, `--scale`, `--fit WxH`, `--max-dim N`) | `img_ops.py resize --src in.png --out out.png --max-dim 1600` | Picks `INTER_AREA` for downscale, `INTER_CUBIC` for upscale |
| Rotate / flip | `img_ops.py rotate --src in.png --out out.png --angle 90 --flip h` | Exact lossless 90/180/270 or expanded-canvas arbitrary rotation |
| Auto-trim whitespace or add padding | `img_ops.py trim --src in.png --out out.png --tolerance 12 --margin 8` (or `--pad 16`) | Refuses empty trim on uniform images |
| Irreversible privacy redaction | `img_ops.py redact --src shot.png --out safe.png --geometry 220x32+80+140 --mode solid` | Asserts exterior `changed = 0` + interior destruction (rejects weak blur/pixelate) |
| Callout annotations | `img_ops.py annotate --src shot.png --out marked.png --box 220x32+80+140:Header --arrow 40,80,80,140` | Draws crisp anti-aliased labels, arrows, and translucent highlights |
| Before/after or multi-candidate sheet | `img_ops.py compare --images a.png b.png --labels Before After --layout h --out cmp.png` | Normalizes tile sizes and adds labeled headers (`h`, `v`, or `grid`) |

## Tier 2 — Precision region workflow

### 1. Crop & verify reproducibility
```bash
python3 -I scripts/region_crop.py --src scan.png --geometry 160x40+200+300 \
  --crop label.png --record label.json
python3 -I scripts/verify_repro.py --src scan.png --geometry 160x40+200+300 \
  --crop label.png
```
Watch inclusive vs exclusive bottom-right coordinates: right-bottom exclusive
`(360, 340)` from `(200, 300)` is `160x40+200+300` (inclusive end `359, 339`).

### 2. Align across scale or capture session (optional)
When source and reference show matching layout at different scale or framing:
```bash
python3 -I scripts/align_crop.py --src alt.png --ref ref.png --out aligned.png \
  --width 800 --height 200 --group 0 --groups auto --polarity dark --overlay ov.png
```
Uses Otsu foreground segmentation + adaptive column-gap grouping (`--groups auto`
or fixed integer) + coarse bbox affine + `cv2.findTransformECC` (`MOTION_AFFINE`).
Requires group NCC ≥ 0.99 and emits a warning if warped destination corners
sample outside source bounds.

### 3. Tone-match without halo rings (`region_edit.py` — Gen 3)
Hard ink masks cause a visible outline ("halo ring" / 一圈水印) because the
interior shifts while the exterior stays fixed. `region_edit.py` uses continuous
foreground-subtraction (`out = p + k * max(0, d - tau)`) so background noise
(`d <= tau`) stays strictly untouched and lift decays smoothly to zero at the
region boundary. Supports both dark-on-light scans (`--polarity dark`) and
light-on-dark UI screenshots (`--polarity light` or `auto`):
```bash
python3 -I scripts/region_edit.py --base aligned.png --ref ref.png \
  --out toned.png --lift 15 --tau 12 --polarity auto --changed-highlight hl.png
```

### 4. Clean residual smear (`region_clean.py` — Gen 4, optional)
When a patch still has compression halo or smear clumps around dark strokes,
`region_clean.py` fits a robust quadratic background field over clean far pixels
(adaptive `--bg-percentile 75`, working on dim or tinted paper), applies edge-
preserving bilateral smoothing, and blends with smoothstep distance-feathered
ink retention (`--retain 0.45`) with a byte-exact far lock (`--far-lock 42`).

Always check both ring-band stats and highpass texture (`region_diag.py`): a
pass that improves mean gray while raising highpass energy added contour texture
and should be rejected.

### 5. Paste back & verify (`paste_back.py` + `check_views.py`)
```bash
python3 -I scripts/paste_back.py --base original.png --patch edited.png \
  --geometry 160x40+200+300 --out restored.png --blend exact --verify \
  --sidebyside sbs.png --seam-strip seam.png
```
- `--blend exact` (default): byte-exact rectangular paste; best for UI captures,
  diagrams, and already tone-matched scans.
- `--blend feather --feather-px 6`: inner-edge alpha ramp; smooths subtle tonal
  steps while keeping exterior pixels byte-identical.
- `--blend poisson`: OpenCV `NORMAL_CLONE` seamless cloning for natural photos
  with illumination gradients across the patch boundary.

For human sign-off on subtle edits, generate the diagnostic trio:
```bash
python3 -I scripts/check_views.py --out edited.png --base base.png --ref ref.png \
  --overlay ov.png --diff diff.png --diffheat heat.png --gain 8
```

### Integrating AI-generated patches
When an external image-edit model produces a localized patch (e.g. cleaning an
object or fixing typography in a mockup), constrain the prompt to keep exact
dimensions, zero drift outside the edited detail, and request multiple
candidates. Pick the best candidate with `img_ops.py compare`, then feed it into
`paste_back.py --verify`. Never trust unverified model output pasted whole-image.

## Routing quick map

| User request | Entry |
|---|---|
| Inspect resolution, format, EXIF/GPS metadata | `img_ops.py info` |
| Convert HEIC/PNG/JPG/WEBP, fix orientation, strip EXIF/GPS | `img_ops.py convert --auto-orient --strip-exif` |
| Resize, rotate, flip, trim borders, add padding | `img_ops.py resize` / `rotate` / `trim` |
| Blur, pixelate, or black-box sensitive regions in a screenshot | `img_ops.py redact` |
| Highlight bugs or steps with boxes, arrows, labels | `img_ops.py annotate` |
| Build before/after or multi-option contact sheet | `img_ops.py compare` |
| Cut a region at exact `WxH+X+Y` and verify reproducibility | `region_crop.py` + `verify_repro.py` |
| Register two crops from different scales/captures | `align_crop.py` |
| Fix halo ring / ink or UI tone mismatch in a region | `region_edit.py` (`--polarity auto`) |
| Clean residual smear/compression fog around text | `region_clean.py` + `region_diag.py` |
| Composite an edited patch seamlessly & verify border | `paste_back.py` (`exact` / `feather` / `poisson`) |
| Create a single-variable synthetic character swap | `paste_back.py --blend feather` + methods.md "Single-variable character transplant" |
| Inspect subtle pixel diffs / registration fringes | `check_views.py` |

## Boundaries & stop conditions

- **Not for**: generating images from scratch (`image-generator`), memes,
  printable ID-card layouts (`photo-to-scanned-pdf`), or browser visual QA
  (`frontend-visual-qa`).
- **Stop once gates pass**: if `verify_repro` (`max diff = 0`), exterior
  byte-identity, border continuity, and visual comparison pass, deliver the
  output without stacking extra transforms.
- **Stop on low NCC (< 0.99)** or rejected redaction strength: report the
  measured metric and inspect inputs rather than silently looping.
- **Read the final image at full size before delivery**: reduced comparison
  sheets can hide halo rings and feather steps that are obvious at 100%.
- For multi-candidate sign-off, deliver a self-contained HTML review page
  (methods.md "Human sign-off review page") instead of bare file paths.

## Progressive disclosure

- [references/methods.md](references/methods.md) — full mathematical details for
  ECC registration, Gen-1/2/3/4 tone & smear models, blend modes, redaction
  irreversibility checks, and toolchain pitfalls.
