#!/usr/bin/env python3
"""Human-review acceptance views for an edited/cleaned image region.

Three deterministic diagnostic views:
  --overlay out.png   red/cyan: R = reference, G = B = output (coincident -> black).
  --diff out.png      red/cyan: R = base (pre-edit), G = B = output (cyan = brightened).
  --diffheat out.png  |out - base| * gain, Turbo colormap (dark = zero change).

Run:
  uv run --no-project --with pillow --with numpy --with opencv-python-headless \
    python3 -I check_views.py --out edited.png --base base.png --ref ref.png \
    --overlay overlay.png --diff diff.png --diffheat diffheat.png --gain 8
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from _imgio import guard_distinct_out, imread_unicode, imwrite_unicode  # noqa: E402


def redcyan(ref_gray: np.ndarray, out_gray: np.ndarray) -> np.ndarray:
    ov = np.zeros((ref_gray.shape[0], ref_gray.shape[1], 3), np.uint8)
    ov[..., 2] = ref_gray
    ov[..., 1] = out_gray
    ov[..., 0] = out_gray
    return ov


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True, help="edited/cleaned output image")
    ap.add_argument("--base", help="pre-edit base (default: --out, for --diffheat only)")
    ap.add_argument("--ref", help="target-look reference (for --overlay)")
    ap.add_argument("--overlay", help="write red/cyan overlay: R=ref, G=B=out")
    ap.add_argument("--diff", help="write red/cyan diff: R=base, G=B=out")
    ap.add_argument("--diffheat", help="write |out-base|*gain Turbo heat map")
    ap.add_argument("--gain", type=float, default=8.0, help="heat-map gain (default 8)")
    args = ap.parse_args()

    guard_distinct_out(args.overlay, args.out, args.base, args.ref)
    guard_distinct_out(args.diff, args.out, args.base, args.ref)
    guard_distinct_out(args.diffheat, args.out, args.base, args.ref)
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
        hm = cv2.applyColorMap(d, cv2.COLORMAP_TURBO)
        imwrite_unicode(args.diffheat, hm)
        print(f"diffheat written: {args.diffheat} (gain {args.gain})")


if __name__ == "__main__":
    main()
