#!/usr/bin/env python3
"""Standalone reproducibility check: re-crop from a recorded geometry and
compare pixel-by-pixel against the existing crop. max diff = 0 proves the
record and the crop describe the same region.

Exit 0 = reproducible, 1 = mismatch or shape error.

Run:
  uv run --no-project --with pillow --with numpy --with opencv-python-headless \
    python3 -I verify_repro.py --src SRC --geometry 158x32+632+890 --crop 01-date-only.png
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np  # noqa: E402

from _imgio import (  # noqa: E402
    check_in_bounds,
    imread_unicode,
    max_diff,
    parse_geometry,
)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", required=True)
    ap.add_argument("--geometry", required=True, help="WxH+X+Y")
    ap.add_argument("--crop", required=True, help="existing crop PNG")
    args = ap.parse_args()

    w, h, x, y = parse_geometry(args.geometry)
    src = imread_unicode(args.src)
    check_in_bounds(src, w, h, x, y)
    ref = imread_unicode(args.crop)
    region = src[y:y + h, x:x + w]

    md = max_diff(ref, region)
    if md is None:
        print(f"MISMATCH: shape {ref.shape[1]}x{ref.shape[0]} vs geometry {w}x{h}")
        raise SystemExit(1)
    print(f"re-crop {args.geometry} from {args.src}")
    print(f"vs {args.crop}: shape {ref.shape[1]}x{ref.shape[0]}, max diff = {md}")
    if md == 0:
        print("REPRODUCIBLE: record and crop agree exactly")
    else:
        print("MISMATCH: geometry record and crop file disagree")
        raise SystemExit(1)


if __name__ == "__main__":
    main()