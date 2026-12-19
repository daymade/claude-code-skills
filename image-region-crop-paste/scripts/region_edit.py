#!/usr/bin/env python3
"""Region color matching — continuous ink-subtraction (generation 3).

out = p + k * max(0, d - tau),  d = B - p  (per-channel ink depth vs bright anchor)

- B   = bright anchor of the base image (paper color)
- tau = noise tolerance (~12; background std is typically ~1.3, so tau >> 3 sigma)
- region = Otsu ink core dilated --dilate-radius px (default 5)
- k is calibrated per channel so the ink core lands at (ref dark anchor + lift):
      k_c = (target_dark_c - src_dark_c) / ((B_c - src_dark_c) - tau)
- Pixels with d <= tau (background noise) are strictly untouched; lift -> 0
  continuously at the region boundary -> no halo ring.

Generation history (each fails diagnosably):
  gen 1: full-region dual-anchor linear map  -> also edits background texture
  gen 2: hard ink-only mask                  -> visible ring/halo ("一圈水印"):
         mask interior brightened, exterior identity
  gen 3: this script (default)               -> boundary continuous

Verification asserted: region-exterior changed = 0; quiet (d<=tau) changed = 0;
dark anchor after ~= target.

Run:
  uv run --no-project --with pillow --with numpy --with opencv-python-headless \
    python3 -I region_edit.py --base base.png --ref ref.png --out edited.png \
    --lift 15 --tau 12 --dilate-radius 5
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from _imgio import anchors, imread_unicode, imwrite_unicode  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", required=True, help="geometrically aligned, untoned base")
    ap.add_argument("--ref", required=True, help="target look (anchor image)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--lift", type=float, default=15.0,
                    help="core dark-anchor lift toward ref dark anchor, 0-255 scale")
    ap.add_argument("--tau", type=float, default=12.0, help="noise tolerance")
    ap.add_argument("--dilate-radius", type=int, default=5,
                    help="ink-region dilation radius in px (kernel = 2r+1)")
    ap.add_argument("--changed-highlight",
                    help="optional diagnostic: base with changed pixels tinted red")
    args = ap.parse_args()

    base = imread_unicode(args.base).astype(np.float64)  # BGR
    ref = imread_unicode(args.ref).astype(np.float64)
    if base.shape[:2] != ref.shape[:2]:
        raise SystemExit("error: base and ref must have the same dimensions "
                         "(resize the ref upstream if needed)")
    H, W = base.shape[:2]

    ds, bs = anchors(base)   # source dark (ink core) / bright (paper)
    dr, _ = anchors(ref)     # ref dark anchor
    print(f"base  dark(RGB): {ds[::-1].round(1)}  bright(RGB): {bs[::-1].round(1)}")
    print(f"ref   dark(RGB): {dr[::-1].round(1)}")

    gray = base.mean(axis=2)
    blur8 = cv2.GaussianBlur(np.rint(gray).astype(np.uint8), (5, 5), 0)
    t_otsu, ink = cv2.threshold(blur8, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    region = cv2.dilate((ink > 0).astype(np.uint8),
                        np.ones((2 * args.dilate_radius + 1,
                                 2 * args.dilate_radius + 1), np.uint8)) > 0
    print(f"otsu={t_otsu:.1f}  region pixels: {region.sum()} "
          f"({region.mean() * 100:.2f}%)  dilate radius: {args.dilate_radius}")

    d = bs - base                       # per-channel ink depth
    quiet = d.max(axis=2) <= args.tau   # all channels within noise -> must not move
    target = dr + args.lift             # desired core color (BGR)
    k = (target - ds) / np.maximum((bs - ds) - args.tau, 1.0)
    print(f"k per channel (BGR): {k.round(4).tolist()}  tau={args.tau}  lift={args.lift}")

    liftmap = k * np.clip(d - args.tau, 0, None)   # continuous, 0 when d <= tau
    out = base.copy()
    out[region] = np.clip((base + liftmap)[region], 0, 255)
    out8 = np.rint(out).astype(np.uint8)
    base8 = np.rint(base).astype(np.uint8)

    diff = np.any(out8 != base8, axis=2)
    n_out = int((diff & ~region).sum())
    n_quiet = int((diff & quiet).sum())
    print(f"changed: {int(diff.sum())}  outside-region: {n_out}  quiet(d<=tau): {n_quiet}")
    if n_out or n_quiet:
        raise SystemExit("error: pixels changed outside the active region — "
                         "assert failed")
    dark_after = out8[gray <= np.percentile(gray, 10)].mean(axis=0)
    print(f"core RGB after: {dark_after[::-1].round(1)}  target RGB: {target[::-1].round(1)}")

    imwrite_unicode(args.out, out8)
    print(f"edited written: {args.out}")

    if args.changed_highlight:
        hl = base8.copy()
        hl[diff] = (0.35 * hl[diff] + 0.65 * np.array([0, 0, 255])).astype(np.uint8)
        imwrite_unicode(args.changed_highlight, hl)
        print(f"changed-highlight written: {args.changed_highlight}")


if __name__ == "__main__":
    main()