#!/usr/bin/env python3
"""Paste an edited patch back into the base at recorded geometry and verify.

Supports three blending modes (--blend):
  - exact   (default): byte-exact rectangular copy onto a copy of the base;
            strict exterior byte-identity assert + border-ring continuity check.
  - feather : distance-feathered alpha blend along the inner --feather-px edge
            of the patch; exterior outside the box stays strictly byte-identical.
  - poisson : OpenCV seamlessClone (NORMAL_CLONE) for natural photos where the
            patch and target scene differ in local illumination.

Run:
  uv run --no-project --with pillow --with numpy --with opencv-python-headless \
    python3 -I paste_back.py --base original.jpg --patch edited.png \
    --geometry 160x40+200+300 --out restored.png --blend exact --verify \
    --sidebyside sbs.png --seam-strip seam.png
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from _imgio import (  # noqa: E402
    check_in_bounds,
    format_geometry,
    guard_distinct_out,
    imread_unicode,
    imwrite_unicode,
    parse_geometry,
)


def _feather_alpha(h: int, w: int, feather_px: int) -> np.ndarray:
    """Linearly ramp alpha from 0 at the outer patch border to 1 inside feather_px."""
    f = max(1, min(feather_px, h // 2, w // 2))
    yy = np.minimum(np.arange(h), np.arange(h)[::-1]).astype(np.float64)
    xx = np.minimum(np.arange(w), np.arange(w)[::-1]).astype(np.float64)
    dist = np.minimum(yy[:, None], xx[None, :])
    return np.clip((dist + 1.0) / float(f), 0.0, 1.0)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", required=True, help="original image (never modified)")
    ap.add_argument("--patch", required=True, help="edited region image")
    ap.add_argument("--geometry", required=True, help="WxH+X+Y of the region in base")
    ap.add_argument("--out", required=True, help="restored output image (.png/.jpg/.webp)")
    ap.add_argument("--blend", choices=["exact", "feather", "poisson"], default="exact",
                    help="compositing mode (default: exact)")
    ap.add_argument("--feather-px", type=int, default=6,
                    help="inner edge feather width in px for --blend feather (default: 6)")
    ap.add_argument("--quality", type=int, default=92, help="JPEG/WEBP output quality")
    ap.add_argument("--verify", action="store_true",
                    help="run exterior + border-ring verification")
    ap.add_argument("--sidebyside", help="optional: base-crop / patch stacked image")
    ap.add_argument("--seam-strip", help="optional: 40px band around the region")
    args = ap.parse_args()

    guard_distinct_out(args.out, args.base, args.patch)
    guard_distinct_out(args.sidebyside, args.base, args.patch)
    guard_distinct_out(args.seam_strip, args.base, args.patch)

    w, h, x, y = parse_geometry(args.geometry)
    base = imread_unicode(args.base)
    check_in_bounds(base, w, h, x, y)
    bh, bw = base.shape[:2]
    patch = imread_unicode(args.patch)
    ph, pw = patch.shape[:2]
    geom = format_geometry(w, h, x, y)
    print(f"base: {args.base} ({bw}x{bh})")
    print(f"patch: {args.patch} ({pw}x{ph})")
    print(f"geometry: {geom}  blend: {args.blend}")

    # 1. scale patch to recorded crop size when it differs
    if (pw, ph) != (w, h):
        interp = cv2.INTER_AREA if (pw * ph > w * h) else cv2.INTER_CUBIC
        patch = cv2.resize(patch, (w, h), interpolation=interp)
        print(f"patch rescaled to {w}x{h} ({interp})")

    # 2. composite onto a copy
    out = base.copy()
    if args.blend == "exact":
        out[y:y + h, x:x + w] = patch
    elif args.blend == "feather":
        alpha = _feather_alpha(h, w, args.feather_px)[..., None]
        roi = base[y:y + h, x:x + w].astype(np.float64)
        blended = patch.astype(np.float64) * alpha + roi * (1.0 - alpha)
        out[y:y + h, x:x + w] = np.rint(np.clip(blended, 0, 255)).astype(np.uint8)
    elif args.blend == "poisson":
        if x == 0 or y == 0 or x + w >= bw or y + h >= bh:
            raise SystemExit("error: --blend poisson requires at least 1px border around region")
        mask = np.full((h, w), 255, dtype=np.uint8)
        center = (x + w // 2, y + h // 2)
        out = cv2.seamlessClone(patch, base, mask, center, cv2.NORMAL_CLONE)

    imwrite_unicode(args.out, out, quality=args.quality)
    print(f"restored written: {args.out}")

    # 3. verify
    if args.verify:
        base8 = base.astype(np.int32)
        out8 = out.astype(np.int32)
        ext_diff = np.any(out8 != base8, axis=2)
        ext_diff[y:y + h, x:x + w] = False
        n_ext = int(ext_diff.sum())
        if args.blend in ("exact", "feather"):
            print(f"VERIFY exterior: changed outside region = {n_ext}"
                  f" {'OK' if n_ext == 0 else 'FAIL'}")
        else:
            print(f"VERIFY exterior (poisson): changed outside region = {n_ext}")

        pad = 3
        collar = np.zeros((bh, bw), bool)
        y0c, y1c = max(0, y - pad), min(bh, y + h + pad)
        x0c, x1c = max(0, x - pad), min(bw, x + w + pad)
        collar[y0c:y1c, x0c:x1c] = True
        collar[y:y + h, x:x + w] = False
        ring_diff = np.abs(out8 - base8).mean(axis=2)
        interior = ring_diff[y + 1:y + h - 1, x + 1:x + w - 1] if h > 2 and w > 2 else ring_diff
        m_int = float(interior.mean()) if interior.size else 0.0
        m_col = float(ring_diff[collar].mean()) if collar.any() else 0.0
        ratio = m_col / m_int if m_int > 0 else (0.0 if m_col == 0 else float("inf"))
        print(f"VERIFY border ring: interior mean|diff|={m_int:.2f}  "
              f"collar mean|diff|={m_col:.2f}  ratio={ratio:.3f}"
              f"  ({'continuous' if ratio < 3 else 'CHECK — possible halo/seam'})")
        if args.blend in ("exact", "feather") and n_ext:
            raise SystemExit(1)

    if args.sidebyside:
        base_crop = base[y:y + h, x:x + w]
        patch8 = out[y:y + h, x:x + w]
        sep = np.full((8, w, 3), 255, np.uint8)
        sbs = np.vstack([base_crop, sep, patch8])
        imwrite_unicode(args.sidebyside, sbs)
        print(f"sidebyside written: {args.sidebyside} (top=base crop, bottom=pasted)")

    if args.seam_strip:
        pad = 40
        y0, y1 = max(0, y - pad), min(bh, y + h + pad)
        x0, x1 = max(0, x - pad), min(bw, x + w + pad)
        imwrite_unicode(args.seam_strip, out[y0:y1, x0:x1])
        print(f"seam strip written: {args.seam_strip} ({x1 - x0}x{y1 - y0})")

    print("VERDICT: pasted back" + (" (verified)" if args.verify else ""))


if __name__ == "__main__":
    main()
