#!/usr/bin/env python3
"""Region tone matching — continuous foreground-subtraction (generation 3).

Supports both dark-on-light scans (--polarity dark, default) and light-on-dark
UI screenshots (--polarity light, or --polarity auto):

  dark polarity (ink on bright background B):
      d = B - p,  out = p + k * max(0, d - tau)
  light polarity (bright text on dark background B):
      d = p - B,  out = p + k * max(0, d - tau)

- B   = background anchor of the base image
- tau = noise tolerance (~12; background std is typically ~1.3, so tau >> 3 sigma)
- region = Otsu foreground core dilated --dilate-radius px (default 5)
- Pixels with d <= tau (background noise) are strictly untouched; adjustment -> 0
  continuously at the region boundary -> no halo ring.

Verification asserted: region-exterior changed = 0; quiet (d<=tau) changed = 0;
foreground anchor after ~= target.

Run:
  uv run --no-project --with pillow --with numpy --with opencv-python-headless \
    python3 -I region_edit.py --base base.png --ref ref.png --out edited.png \
    --lift 15 --tau 12 --dilate-radius 5 --polarity auto
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from _imgio import anchors, guard_distinct_out, imread_unicode, imwrite_unicode  # noqa: E402


def detect_polarity(gray: np.ndarray) -> str:
    """Infer whether foreground is darker ('dark') or lighter ('light') than border bg."""
    border = np.concatenate([gray[0, :], gray[-1, :], gray[:, 0], gray[:, -1]])
    return "light" if float(np.median(border)) < 128.0 else "dark"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", required=True, help="geometrically aligned, untoned base")
    ap.add_argument("--ref", required=True, help="target look (anchor image)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--lift", type=float, default=15.0,
                    help="core foreground shift toward ref anchor, 0-255 scale")
    ap.add_argument("--tau", type=float, default=12.0, help="noise tolerance")
    ap.add_argument("--dilate-radius", type=int, default=5,
                    help="foreground-region dilation radius in px (kernel = 2r+1)")
    ap.add_argument("--polarity", choices=["dark", "light", "auto"], default="dark",
                    help="dark = dark ink on light paper; light = bright text on dark UI; auto = infer from border")
    ap.add_argument("--changed-highlight",
                    help="optional diagnostic: base with changed pixels tinted red")
    args = ap.parse_args()

    guard_distinct_out(args.out, args.base, args.ref)
    guard_distinct_out(args.changed_highlight, args.base, args.ref)
    base = imread_unicode(args.base).astype(np.float64)  # BGR
    ref = imread_unicode(args.ref).astype(np.float64)
    if base.shape[:2] != ref.shape[:2]:
        raise SystemExit("error: base and ref must have the same dimensions "
                         "(resize the ref upstream if needed)")

    gray = base.mean(axis=2)
    polarity = detect_polarity(gray) if args.polarity == "auto" else args.polarity

    ds, bs = anchors(base)   # lowest-10% (dark) / highest-10% (bright)
    dr, br = anchors(ref)
    print(f"polarity={polarity}")
    print(f"base  dark(RGB): {ds[::-1].round(1)}  bright(RGB): {bs[::-1].round(1)}")
    print(f"ref   dark(RGB): {dr[::-1].round(1)}  bright(RGB): {br[::-1].round(1)}")

    blur8 = cv2.GaussianBlur(np.rint(gray).astype(np.uint8), (5, 5), 0)
    thresh_flag = cv2.THRESH_BINARY if polarity == "light" else cv2.THRESH_BINARY_INV
    t_otsu, fg = cv2.threshold(blur8, 0, 255, thresh_flag + cv2.THRESH_OTSU)
    region = cv2.dilate((fg > 0).astype(np.uint8),
                        np.ones((2 * args.dilate_radius + 1,
                                 2 * args.dilate_radius + 1), np.uint8)) > 0
    print(f"otsu={t_otsu:.1f}  region pixels: {region.sum()} "
          f"({region.mean() * 100:.2f}%)  dilate radius: {args.dilate_radius}")

    if polarity == "dark":
        d = bs - base
        target = dr + args.lift
        k = (target - ds) / np.maximum((bs - ds) - args.tau, 1.0)
        core_mask = gray <= np.percentile(gray, 10)
    else:
        d = base - ds
        target = br - args.lift
        k = (target - bs) / np.maximum((bs - ds) - args.tau, 1.0)
        core_mask = gray >= np.percentile(gray, 90)

    quiet = d.max(axis=2) <= args.tau   # all channels within noise -> must not move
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
    fg_after = out8[core_mask].mean(axis=0)
    print(f"core RGB after: {fg_after[::-1].round(1)}  target RGB: {target[::-1].round(1)}")

    imwrite_unicode(args.out, out8)
    print(f"edited written: {args.out}")

    if args.changed_highlight:
        hl = base8.copy()
        hl[diff] = (0.35 * hl[diff] + 0.65 * np.array([0, 0, 255])).astype(np.uint8)
        imwrite_unicode(args.changed_highlight, hl)
        print(f"changed-highlight written: {args.changed_highlight}")


if __name__ == "__main__":
    main()
