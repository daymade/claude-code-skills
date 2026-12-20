#!/usr/bin/env python3
"""Halo / smear diagnosis for a text region: ring-band statistics + highpass.

Answers two questions from halo-diagnosis testing:
  1. Where is the residue? Quantitative ring-band statistics (near-ring and
     outer-halo layers around the Otsu ink core) with brighter/darker-than-bg
     percentages, per image.
  2. Is the texture right? Highpass emboss visualization (gray - blur(sigma),
     gain 6, neutral 128) exposing clumps, streaks and block artifacts that
     gray-level metrics hide — a recurring scan-cleaning lesson: gray improved but
     highpass energy rose, meaning the cleaning had *added* contour texture.

Run:
  uv run --no-project --with pillow --with numpy --with opencv-python-headless \
    python3 -I region_diag.py --image base.png --band-stats --highpass out.png
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from _imgio import imread_unicode, imwrite_unicode  # noqa: E402


def ring_stats(gray, label, bg_mean):
    """Two-layer ring-band statistics around the Otsu ink core."""
    blur8 = cv2.GaussianBlur(np.rint(gray).astype(np.uint8), (5, 5), 0)
    _, ink = cv2.threshold(blur8, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    ink = (ink > 0).astype(np.uint8)
    k = np.ones((3, 3), np.uint8)
    d1 = cv2.dilate(ink, k, iterations=1) > 0
    d3 = cv2.dilate(ink, k, iterations=3) > 0
    d8 = cv2.dilate(ink, k, iterations=8) > 0
    for name, m in [("near-ring(2-4px outside ink)", d3 & ~d1),
                    ("outer-halo(4-11px)", d8 & ~d3)]:
        v = gray[m]
        if v.size == 0:
            print(f"{label} {name}: n=0")
            continue
        print(f"{label} {name}: n={int(m.sum())} mean={v.mean():.1f} (bg={bg_mean:.1f}) "
              f"brighter-than-bg(>3)={100 * (v > bg_mean + 3).mean():.1f}% "
              f"darker-than-bg(>12)={100 * (v < bg_mean - 12).mean():.1f}%")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--image", required=True, help="image to diagnose")
    ap.add_argument("--band-stats", action="store_true",
                    help="print two-layer ring-band statistics")
    ap.add_argument("--highpass", help="optional diagnostic image (2x text region)")
    ap.add_argument("--region", default=None,
                    help="text region x0,y0,x1,y1 for the highpass view (default: "
                         "ink bounding box + 30px margin)")
    ap.add_argument("--bg", type=float, default=None,
                    help="background gray level for band stats (default: 90th pct)")
    args = ap.parse_args()

    img = imread_unicode(args.image)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float64)

    if args.band_stats:
        bg = args.bg if args.bg is not None else np.percentile(gray, 90)
        ring_stats(gray, "base", bg)

    if args.highpass:
        H, W = gray.shape
        if args.region:
            x0, y0, x1, y1 = (int(v) for v in args.region.split(","))
            x0, x1 = max(0, min(x0, W - 1)), min(x1, W)
            y0, y1 = max(0, min(y0, H - 1)), min(y1, H)
            if x1 <= x0 or y1 <= y0:
                raise SystemExit("error: --region is empty after clamping to the image")
        else:
            blur8 = cv2.GaussianBlur(np.rint(gray).astype(np.uint8), (5, 5), 0)
            _, ink = cv2.threshold(blur8, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
            ys, xs = np.nonzero(ink)
            if len(xs) == 0:
                raise SystemExit("error: no ink detected (all-ink image, degenerate Otsu)")
            m = 30
            x0, x1 = max(0, int(xs.min()) - m), min(gray.shape[1], int(xs.max()) + m)
            y0, y1 = max(0, int(ys.min()) - m), min(gray.shape[0], int(ys.max()) + m)
        hp = gray - cv2.GaussianBlur(gray, (0, 0), 6)
        v = np.clip(128 + hp * 6, 0, 255).astype(np.uint8)
        tile = cv2.cvtColor(v, cv2.COLOR_GRAY2BGR)
        w2, h2 = (x1 - x0) * 2, (y1 - y0) * 2
        out = cv2.resize(tile[y0:y1, x0:x1], (w2, h2), interpolation=cv2.INTER_NEAREST)
        imwrite_unicode(args.highpass, out)
        print(f"highpass written: {args.highpass} (region {x0},{y0},{x1},{y1} @2x)")


if __name__ == "__main__":
    main()