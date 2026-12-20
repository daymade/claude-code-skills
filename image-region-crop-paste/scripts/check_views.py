#!/usr/bin/env python3
"""Human-review acceptance views for a cleaned/restored region.

Three deterministic views, the trio that closed the reference scan validation case
(the three diagnostic views reviewers routinely request):

  --overlay out.png        red/cyan: R = reference, G = B = output. Coincident
                           edges read black; residual offset reads as colored
                           fringes; background match reads gray.
  --diff out.png           red/cyan: R = base (pre-clean), G = B = output.
                           Cyan = brightened pixels — shows exactly what the
                           edit changed; untouched background stays gray.
  --diffheat out.png       |out - base| * gain, Turbo colormap. Where the
                           change lives and how hard: hot = lifted core,
                           cool = smoothed fog, dark = zero change.

All three take the same inputs and are cheap; generate all three when a
region edit is about to be accepted.

Run:
  uv run --no-project --with pillow --with numpy --with opencv-python-headless \
    python3 -I check_views.py --out cleaned.png --base base.png \
    --overlay overlay.png --diff diff.png --diffheat diffheat.png --gain 8
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from _imgio import imread_unicode, imwrite_unicode  # noqa: E402


def redcyan(ref_gray, out_gray):
    ov = np.zeros((ref_gray.shape[0], ref_gray.shape[1], 3), np.uint8)
    ov[..., 2] = ref_gray   # R
    ov[..., 1] = out_gray   # G
    ov[..., 0] = out_gray   # B
    return ov


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True, help="edited/cleaned output image")
    ap.add_argument("--base", help="pre-clean base (default: --out, for --diffheat only)")
    ap.add_argument("--ref", help="target-look reference (default: --out, for --overlay only)")
    ap.add_argument("--overlay", help="write red/cyan overlay: R=ref, G=B=out")
    ap.add_argument("--diff", help="write red/cyan diff: R=base, G=B=out")
    ap.add_argument("--diffheat", help="write |out-base|*gain Turbo heat map")
    ap.add_argument("--gain", type=float, default=8.0, help="heat-map gain (default 8)")
    args = ap.parse_args()

    out = imread_unicode(args.out)
    out_g = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY)

    if args.overlay:
        if not args.ref:
            raise SystemExit("error: --overlay needs --ref")
        ref_g = cv2.cvtColor(imread_unicode(args.ref), cv2.COLOR_BGR2GRAY)
        imwrite_unicode(args.overlay, redcyan(ref_g, out_g))
        print(f"overlay written: {args.overlay}")

    if args.diff:
        if not args.base:
            raise SystemExit("error: --diff needs --base")
        base_g = cv2.cvtColor(imread_unicode(args.base), cv2.COLOR_BGR2GRAY)
        imwrite_unicode(args.diff, redcyan(base_g, out_g))
        print(f"diff written: {args.diff}")

    if args.diffheat:
        base_path = args.base or args.out
        base8 = imread_unicode(base_path)
        d = np.abs(out.astype(np.int16) - base8.astype(np.int16)).astype(np.uint8)
        d = np.clip(d.astype(np.float64) * args.gain, 0, 255).astype(np.uint8)
        hm = cv2.applyColorMap(cv2.resize(d, (d.shape[1], d.shape[0]),
                                          interpolation=cv2.INTER_NEAREST),
                               cv2.COLORMAP_TURBO)
        imwrite_unicode(args.diffheat, hm)
        print(f"diffheat written: {args.diffheat} (gain {args.gain})")


if __name__ == "__main__":
    main()