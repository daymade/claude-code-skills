#!/usr/bin/env python3
"""Extract text bounding boxes from a crop: GaussianBlur(5x5) + Otsu inverse
threshold -> column projection -> split at the two largest gaps -> per-group
bbox. Prints groups and optionally writes JSON.

Run:
  uv run --no-project --with pillow --with numpy --with opencv-python-headless \
    python3 -I text_region.py --crop 01-date-only.png --json-out text.json
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from _imgio import imread_unicode  # noqa: E402


def text_mask(gray):
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    _, mask = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return mask


def groups_from_projection(mask):
    col = (mask > 0).sum(axis=0)
    active = col > max(2, col.max() * 0.02)
    segs, x, n = [], 0, len(active)
    while x < n:
        if active[x]:
            x0 = x
            while x < n and active[x]:
                x += 1
            segs.append((x0, x - 1))
        else:
            x += 1
    if not segs:
        return []
    wmax = max(b - a for a, b in segs)
    segs = [s for s in segs if s[1] - s[0] >= max(2, 0.02 * wmax)]
    if len(segs) < 2:
        return [(segs[0][0], segs[0][1])] if segs else []
    gaps = sorted(((segs[i + 1][0] - segs[i][1], i) for i in range(len(segs) - 1)),
                  reverse=True)
    cut_idx = sorted(i for _, i in gaps[:2])
    groups, start = [], 0
    for ci in cut_idx:
        groups.append((segs[start][0], segs[ci][1]))
        start = ci + 1
    groups.append((segs[start][0], segs[-1][1]))
    return groups


def bbox_of(mask, x0, x1):
    sub = mask[:, x0:x1 + 1]
    ys = np.where((sub > 0).sum(axis=1) > 0)[0]
    if len(ys) == 0:
        return None
    return {"x0": int(x0), "y0": int(ys[0]), "x1": int(x1), "y1": int(ys[-1])}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--crop", required=True)
    ap.add_argument("--json-out")
    args = ap.parse_args()

    img = imread_unicode(args.crop)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    mask = text_mask(gray)
    groups = groups_from_projection(mask)
    result = {
        "crop": os.path.abspath(args.crop),
        "size": [img.shape[1], img.shape[0]],
        "ink_pixels": int((mask > 0).sum()),
        "groups": [],
    }
    print(f"size: {img.shape[1]}x{img.shape[0]}, ink pixels: {result['ink_pixels']}")
    for i, (x0, x1) in enumerate(groups):
        bb = bbox_of(mask, x0, x1)
        result["groups"].append({"index": i, "columns": [int(x0), int(x1)], "bbox": bb})
        print(f"group {i}: columns [{x0}, {x1}]  bbox: {bb}")

    if args.json_out:
        with open(args.json_out, "w") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        print(f"json written: {args.json_out}")


if __name__ == "__main__":
    main()