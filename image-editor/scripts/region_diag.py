#!/usr/bin/env python3
"""Halo / smear diagnosis for a text or foreground region: ring-band stats + highpass.

Answers two questions when inspecting an edited region:
  1. Where is the residue? Quantitative ring-band statistics (near-ring and
     outer-halo layers around the Otsu foreground core) with brighter/darker-
     than-bg percentages.
  2. Is the texture right? Highpass emboss visualization (gray - blur(sigma),
     gain 6, neutral 128) exposing clumps, streaks and block artifacts that
     gray-level metrics hide — a cleaning pass can improve mean gray while
     raising highpass energy by adding contour texture.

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

from _imgio import guard_distinct_out, imread_unicode, imwrite_unicode  # noqa: E402


def _foreground_mask(gray, polarity="dark"):
    blur8 = cv2.GaussianBlur(np.rint(gray).astype(np.uint8), (5, 5), 0)
    flag = cv2.THRESH_BINARY_INV if polarity == "dark" else cv2.THRESH_BINARY
    _, fg = cv2.threshold(blur8, 0, 255, flag + cv2.THRESH_OTSU)
    return (fg > 0).astype(np.uint8)


def ring_stats(gray, label, bg_mean, polarity="dark"):
    """Two-layer ring-band statistics around the Otsu foreground core."""
    ink = _foreground_mask(gray, polarity=polarity)
    k = np.ones((3, 3), np.uint8)
    d1 = cv2.dilate(ink, k, iterations=1) > 0
    d3 = cv2.dilate(ink, k, iterations=3) > 0
    d8 = cv2.dilate(ink, k, iterations=8) > 0
    for name, m in [("near-ring(2-4px outside fg)", d3 & ~d1),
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
                         "foreground bounding box + 30px margin)")
    ap.add_argument("--polarity", choices=["dark", "light"], default="dark",
                    help="dark = dark ink on light bg (default); light = light text on dark bg")
    ap.add_argument("--bg", type=float, default=None,
                    help="background gray level for band stats (default: 90th pct for dark, 10th for light)")
    args = ap.parse_args()

    guard_distinct_out(args.highpass, args.image)
    img = imread_unicode(args.image)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float64)

    if args.band_stats:
        default_pct = 90 if args.polarity == "dark" else 10
        bg = args.bg if args.bg is not None else float(np.percentile(gray, default_pct))
        ring_stats(gray, "base", bg, polarity=args.polarity)

    if args.highpass:
        H, W = gray.shape
        if args.region:
            x0, y0, x1, y1 = (int(v) for v in args.region.split(","))
            x0, x1 = max(0, min(x0, W - 1)), min(x1, W)
            y0, y1 = max(0, min(y0, H - 1)), min(y1, H)
            if x1 <= x0 or y1 <= y0:
                raise SystemExit("error: --region is empty after clamping to the image")
        else:
            ink = _foreground_mask(gray, polarity=args.polarity)
            ys, xs = np.nonzero(ink)
            if len(xs) == 0:
                raise SystemExit("error: no foreground detected (uniform image, degenerate Otsu)")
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
