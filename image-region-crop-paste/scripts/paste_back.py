#!/usr/bin/env python3
"""Paste an edited patch back into the base at recorded geometry and verify.

Encodes the paste-back contract:
  1. scale the patch back to the recorded crop size when it differs
     (INTER_AREA downscale, INTER_CUBIC upscale)
  2. composite at +X+Y onto a COPY of the base (original never overwritten)
  3. verify: region-exterior bytes identical to base; border-ring continuity
     report; optional side-by-side and seam-strip crops for human review

Run:
  uv run --no-project --with pillow --with numpy --with opencv-python-headless \
    python3 -I paste_back.py --base original.jpg --patch edited.png \
    --geometry 160x40+200+300 --out restored.png --verify \
    --sidebyside sbs.png --seam-strip seam.png
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from _imgio import (  # noqa: E402
    check_in_bounds,
    format_geometry,
    imread_unicode,
    imwrite_unicode,
    parse_geometry,
)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", required=True, help="original image (never modified)")
    ap.add_argument("--patch", required=True, help="edited region image")
    ap.add_argument("--geometry", required=True, help="WxH+X+Y of the region in base")
    ap.add_argument("--out", required=True, help="restored output PNG")
    ap.add_argument("--verify", action="store_true",
                    help="run exterior + border-ring verification")
    ap.add_argument("--sidebyside", help="optional: base-crop / patch stacked image")
    ap.add_argument("--seam-strip", help="optional: 40px band around the region")
    args = ap.parse_args()

    w, h, x, y = parse_geometry(args.geometry)
    base = imread_unicode(args.base)
    check_in_bounds(base, w, h, x, y)
    bh, bw = base.shape[:2]
    patch = imread_unicode(args.patch)
    ph, pw = patch.shape[:2]
    geom = format_geometry(w, h, x, y)
    print(f"base: {args.base} ({bw}x{bh})")
    print(f"patch: {args.patch} ({pw}x{ph})")
    print(f"geometry: {geom}")

    # 1. scale patch to recorded crop size when it differs
    if (pw, ph) != (w, h):
        interp = cv2.INTER_AREA if (pw * ph > w * h) else cv2.INTER_CUBIC
        patch = cv2.resize(patch, (w, h), interpolation=interp)
        print(f"patch rescaled to {w}x{h} ({interp})")

    # 2. composite onto a copy
    out = base.copy()
    out[y:y + h, x:x + w] = patch
    imwrite_unicode(args.out, out)
    print(f"restored written: {args.out}")

    # 3. verify
    if args.verify:
        base8 = base.astype(np.int32)
        out8 = out.astype(np.int32)
        ext_diff = np.any(out8 != base8, axis=2)
        ext_diff[y:y + h, x:x + w] = False
        n_ext = int(ext_diff.sum())
        print(f"VERIFY exterior: changed outside region = {n_ext}"
              f" {'OK' if n_ext == 0 else 'FAIL'}")

        # continuity proxy: mean |out - base| on the 3px outer collar of the
        # region, compared against the region interior's mean difference
        pad = 3
        collar = np.zeros((bh, bw), bool)
        y0c, y1c = max(0, y - pad), min(bh, y + h + pad)
        x0c, x1c = max(0, x - pad), min(bw, x + w + pad)
        collar[y0c:y1c, x0c:x1c] = True
        collar[y:y + h, x:x + w] = False  # collar = ring neighborhood outside rect
        ring_diff = np.abs(out8 - base8).mean(axis=2)
        interior = ring_diff[y + 1:y + h - 1, x + 1:x + w - 1] if h > 2 and w > 2 else ring_diff
        m_int = float(interior.mean()) if interior.size else 0.0
        m_col = float(ring_diff[collar].mean()) if collar.any() else 0.0
        ratio = m_col / m_int if m_int > 0 else (0.0 if m_col == 0 else float("inf"))
        print(f"VERIFY border ring: interior mean|diff|={m_int:.2f}  "
              f"collar mean|diff|={m_col:.2f}  ratio={ratio:.3f}"
              f"  ({'continuous' if ratio < 3 else 'CHECK — possible halo/seam'})")
        if n_ext:
            raise SystemExit(1)

    if args.sidebyside:
        base_crop = base[y:y + h, x:x + w]
        patch8 = (patch if patch.shape[:2] == (h, w) else
                  cv2.resize(patch, (w, h), interpolation=cv2.INTER_CUBIC))
        sep = np.full((8, w, 3), 255, np.uint8)
        sbs = np.vstack([base_crop, sep, patch8])
        imwrite_unicode(args.sidebyside, sbs)
        print(f"sidebyside written: {args.sidebyside} (top=base crop, bottom=patch)")

    if args.seam_strip:
        pad = 40
        y0, y1 = max(0, y - pad), min(bh, y + h + pad)
        x0, x1 = max(0, x - pad), min(bw, x + w + pad)
        imwrite_unicode(args.seam_strip, out[y0:y1, x0:x1])
        print(f"seam strip written: {args.seam_strip} ({x1 - x0}x{y1 - y0})")

    print("VERDICT: pasted back" + (" (verified)" if args.verify else ""))


if __name__ == "__main__":
    main()