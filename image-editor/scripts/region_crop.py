#!/usr/bin/env python3
"""Crop a region at recorded geometry, optionally write a geometry record and
verify reproducibility against an existing crop.

Equivalent to: magick src -crop WxH+X+Y +repage out.png  (no rotation/scaling).

Run:
  uv run --no-project --with pillow --with numpy --with opencv-python-headless \
    python3 -I region_crop.py --src SRC --geometry 160x40+200+300 \
    --crop out.png --record record.json --verify existing-crop.png
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _imgio import (  # noqa: E402
    check_in_bounds,
    format_geometry,
    guard_distinct_out,
    imread_unicode,
    imwrite_unicode,
    max_diff,
    parse_geometry,
)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", required=True, help="source image path")
    ap.add_argument("--geometry", required=True, help="WxH+X+Y, e.g. 160x40+200+300")
    ap.add_argument("--crop", help="write the cropped region image here")
    ap.add_argument("--record", help="write the geometry record JSON here")
    ap.add_argument("--verify", help="existing crop image to reproduce-verify against")
    args = ap.parse_args()

    guard_distinct_out(args.crop, args.src, args.verify)
    w, h, x, y = parse_geometry(args.geometry)
    src = imread_unicode(args.src)
    sh, sw = src.shape[:2]
    check_in_bounds(src, w, h, x, y)
    region = src[y:y + h, x:x + w]
    geom = format_geometry(w, h, x, y)
    print(f"source: {args.src} ({sw}x{sh})")
    print(f"geometry: {geom}  top-left=({x},{y})  bottom-right-inclusive=({x+w-1},{y+h-1})")

    if args.crop:
        imwrite_unicode(args.crop, region)
        print(f"crop written: {args.crop} ({w}x{h})")

    if args.record:
        record = {
            "src": os.path.abspath(args.src),
            "src_w": sw,
            "src_h": sh,
            "geometry": geom,
            "x": x, "y": y, "w": w, "h": h,
        }
        with open(args.record, "w", encoding="utf-8") as f:
            json.dump(record, f, indent=2, ensure_ascii=False)
        print(f"record written: {args.record}")

    if args.verify:
        ref = imread_unicode(args.verify)
        md = max_diff(ref, region)
        if md is None:
            print(f"VERIFY: shape mismatch (existing {ref.shape[1]}x{ref.shape[0]} "
                  f"vs geometry {w}x{h})")
            raise SystemExit(1)
        print(f"VERIFY vs {args.verify}: max diff = {md}"
              f" {'OK (reproducible)' if md == 0 else 'MISMATCH'}")
        if md != 0:
            raise SystemExit(1)

    if not (args.crop or args.record or args.verify):
        print("note: nothing written; pass --crop/--record/--verify")


if __name__ == "__main__":
    main()
