#!/usr/bin/env python3
"""Extract text bounding boxes from a crop: GaussianBlur(5x5) + Otsu inverse
threshold -> column projection -> adaptive or fixed-count group splitting ->
per-group bbox. Prints groups and optionally writes JSON.

Supports --groups auto (default: splits at inter-word gaps wider than character
spacing, handling 1, 2, 3, or N groups) or an explicit integer N (--groups 3).

Run:
  uv run --no-project --with pillow --with numpy --with opencv-python-headless \
    python3 -I text_region.py --crop 01-region.png --groups auto --json-out text.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from _imgio import imread_unicode  # noqa: E402


def text_mask(gray: np.ndarray, *, polarity: str = "dark") -> np.ndarray:
    """Binarize foreground strokes. polarity='dark' (ink on paper) or 'light' (bright on dark)."""
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    flag = cv2.THRESH_BINARY if polarity == "light" else cv2.THRESH_BINARY_INV
    _, mask = cv2.threshold(blur, 0, 255, flag + cv2.THRESH_OTSU)
    return mask


def groups_from_projection(mask: np.ndarray, *, max_groups: int | None = None) -> list[tuple[int, int]]:
    """Split column-projection segments into text groups.

    When max_groups is None ('auto'): computes wide_floor = max(4.0, 0.35 *
    median_segment_width). If intra-character gaps (< wide_floor) exist, splits
    at gaps >= max(wide_floor, 2.2 * median(intra_gaps)); otherwise splits at
    gaps >= wide_floor. Handles 1, 2, 3, or N groups without hardcoding 3.
    When max_groups is an explicit integer >= 1: splits at the (max_groups - 1)
    largest gaps.
    """
    col = (mask > 0).sum(axis=0)
    if col.max() == 0:
        return []
    active = col > max(2, col.max() * 0.02)
    segs: list[tuple[int, int]] = []
    x, n = 0, len(active)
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

    gaps = [(segs[i + 1][0] - segs[i][1], i) for i in range(len(segs) - 1)]
    if max_groups is not None:
        if max_groups <= 1:
            return [(segs[0][0], segs[-1][1])]
        cuts = sorted(i for _, i in sorted(gaps, reverse=True)[:max_groups - 1])
    else:
        gap_vals = np.array([g for g, _ in gaps], dtype=np.float64)
        seg_widths = np.array([b - a + 1 for a, b in segs], dtype=np.float64)
        med_w = float(np.median(seg_widths))
        wide_floor = max(4.0, med_w * 0.35)
        intra_gaps = gap_vals[gap_vals < wide_floor]
        if len(intra_gaps) > 0:
            thresh = max(wide_floor, float(np.median(intra_gaps)) * 2.2)
        else:
            thresh = wide_floor
        cuts = sorted(i for g, i in gaps if g >= thresh)

    groups: list[tuple[int, int]] = []
    start = 0
    for ci in cuts:
        groups.append((segs[start][0], segs[ci][1]))
        start = ci + 1
    groups.append((segs[start][0], segs[-1][1]))
    return groups


def bbox_of(mask: np.ndarray, x0: int, x1: int) -> dict[str, int] | None:
    sub = mask[:, x0:x1 + 1]
    ys = np.where((sub > 0).sum(axis=1) > 0)[0]
    if len(ys) == 0:
        return None
    return {"x0": int(x0), "y0": int(ys[0]), "x1": int(x1), "y1": int(ys[-1])}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--crop", required=True)
    ap.add_argument("--groups", default="auto",
                    help="target group count: 'auto' (adaptive) or positive integer N")
    ap.add_argument("--polarity", choices=["dark", "light"], default="dark")
    ap.add_argument("--json-out")
    args = ap.parse_args()

    max_groups = None if args.groups == "auto" else int(args.groups)
    img = imread_unicode(args.crop)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    mask = text_mask(gray, polarity=args.polarity)
    groups = groups_from_projection(mask, max_groups=max_groups)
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
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        print(f"json written: {args.json_out}")


if __name__ == "__main__":
    main()
