#!/usr/bin/env python3
"""Region smear cleaning — generation 4 (continuous, distance-feathered).

Removes residual smearing or halo fog around glyphs after gen-3 tone matching,
without introducing a new hard boundary:

    toned = gen-3 continuous foreground-subtraction (region_edit.py)
    B     = reconstructed clean background field: robust quadratic fit
            (per channel, 3 rounds of 3-sigma rejection) over pixels far
            from the strokes (dist > 20) and in the bright background
            percentile (default >= 75th percentile, adaptive to tinted paper)
    S     = toned*(1-f) + bilateral(toned)*f      f = smoothstep over dist
    a     = ink retention: core = 1, dist 2-16 decays to s (default 0.45),
            dist 24-40 climbs back, then Gaussian-smoothed
    out   = B - (B - S) * a, then a final smoothstep band blends back to
            the base image; beyond --far-lock the base is byte-exact.

Run:
  uv run --no-project --with pillow --with numpy --with opencv-python-headless \
    python3 -I region_clean.py --base base.png --ref ref.png --out cleaned.png \
    --lift 15 --tau 12 --retain 0.45 --far-lock 42
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from _imgio import anchors, guard_distinct_out, imread_unicode, imwrite_unicode  # noqa: E402


def smoothstep(t: np.ndarray) -> np.ndarray:
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", required=True, help="gen-3 toned output (region_edit.py)")
    ap.add_argument("--ref", required=True, help="target-look anchor (same dims as base)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--lift", type=float, default=15.0,
                    help="gen-3 core lift toward ref dark anchor (same as region_edit)")
    ap.add_argument("--tau", type=float, default=12.0, help="gen-3 noise tolerance")
    ap.add_argument("--retain", type=float, default=0.45,
                    help="ink retention s in the smear band (0 = full clean, 1 = no clean)")
    ap.add_argument("--far-lock", type=float, default=42.0,
                    help="dist beyond this is strictly base (hard assert)")
    ap.add_argument("--bg-percentile", type=float, default=75.0,
                    help="adaptive gray percentile for clean background pixels (default 75)")
    ap.add_argument("--highpass",
                    help="optional diagnostic: base vs cleaned highpass stack (2x, text region)")
    ap.add_argument("--region", default=None,
                    help="optional x0,y0,x1,y1 for the highpass view (default: auto ink bbox + 30px margin)")
    args = ap.parse_args()

    guard_distinct_out(args.out, args.base, args.ref)
    guard_distinct_out(args.highpass, args.base, args.ref)
    base = imread_unicode(args.base).astype(np.float64)  # BGR
    ref = imread_unicode(args.ref).astype(np.float64)
    if base.shape[:2] != ref.shape[:2]:
        raise SystemExit("error: base and ref must have the same dimensions")
    H, W = base.shape[:2]

    ds, bs = anchors(base)
    dr, _ = anchors(ref)
    gray = base.mean(axis=2)

    # --- gen-3 toned (continuous ink-subtraction, region_edit.py model) ---
    if float(gray.max() - gray.min()) < 10.0:
        raise SystemExit("error: too few clean pixels / degenerate contrast "
                         "(uniform or all-ink image)")
    blur8 = cv2.GaussianBlur(np.rint(gray).astype(np.uint8), (5, 5), 0)
    _, ink = cv2.threshold(blur8, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    ink = (ink > 0).astype(np.uint8)
    if int(ink.sum()) == 0:
        raise SystemExit("error: too few clean pixels / no foreground ink detected")
    region = cv2.dilate(ink, np.ones((11, 11), np.uint8)) > 0
    target = dr + args.lift
    k = (target - ds) / np.maximum((bs - ds) - args.tau, 1.0)
    liftmap = k * np.clip(bs - base - args.tau, 0, None)
    toned = base.copy()
    toned[region] = np.clip((base + liftmap)[region], 0, 255)

    # --- robust background field: quadratic fit over clean far-from-stroke pixels ---
    dist = cv2.distanceTransform(1 - ink, cv2.DIST_L2, 5)
    bg_thresh = float(np.percentile(gray, args.bg_percentile))
    clean = (dist > 20) & (gray >= bg_thresh)
    ys, xs = np.nonzero(clean)
    if len(xs) < 10:
        raise SystemExit("error: too few clean pixels for the paper field "
                         f"({len(xs)}) — is the ink region too large?")
    xn = (xs - W / 2) / (W / 2)
    yn = (ys - H / 2) / (H / 2)
    A = np.stack([np.ones_like(xn), xn, yn, xn * xn, xn * yn, yn * yn], axis=1)
    vals = base[clean]
    m = np.ones(len(xs), bool)
    for _ in range(3):
        coef, *_ = np.linalg.lstsq(A[m], vals[m], rcond=None)
        resid = np.abs(vals - A @ coef).max(axis=1)
        m = resid < 3 * (resid[m].std() + 1e-6)
        if m.sum() < 10:
            break
    yy, xx = np.mgrid[0:H, 0:W]
    Xn = (xx - W / 2) / (W / 2)
    Yn = (yy - H / 2) / (H / 2)
    Af = np.stack([np.ones_like(Xn), Xn, Yn, Xn * Xn, Xn * Yn, Yn * Yn], axis=-1)
    B = Af @ coef
    print(f"paper fit: {int(m.sum())}/{len(xs)} clean pixels (bg_thresh={bg_thresh:.1f}), "
          f"resid std={resid[m].std():.2f}")

    # --- edge-preserving smooth + feathered ink retention ---
    smoothed = cv2.bilateralFilter(np.rint(toned).astype(np.uint8), 17, 35, 8).astype(np.float64)
    s = args.retain
    down = smoothstep((dist - 2) / 14.0)
    up = smoothstep((dist - 24) / 16.0)
    a = 1 - (1 - s) * down + (1 - s) * up * down
    a = cv2.GaussianBlur(a, (0, 0), 2.0)
    f = smoothstep((dist - 1.5) / 2.0)
    S = toned * (1 - f[..., None]) + smoothed * f[..., None]
    cleaned = B - (B - S) * a[..., None]

    # --- final band: smooth blend back to base; beyond far-lock base is exact ---
    b = 1 - smoothstep((dist - (args.far_lock - 6)) / 6.0)
    out = np.clip(cleaned * b[..., None] + base * (1 - b[..., None]), 0, 255)

    out8 = np.rint(out).astype(np.uint8)
    base8 = np.rint(base).astype(np.uint8)

    # --- verification ---
    diff = np.any(out8 != base8, axis=2)
    far = dist > args.far_lock
    n_far = int((diff & far).sum())
    print(f"changed: {int(diff.sum())}  beyond dist>{args.far_lock:.0f}: {n_far}")
    if n_far:
        raise SystemExit("error: pixels changed beyond the far lock — assert failed")
    core = gray <= np.percentile(gray, 10)
    dark_after = out8[core].mean(axis=0)
    print(f"core RGB after: {dark_after[::-1].round(1)}  target RGB: {target[::-1].round(1)}")
    band = (dist >= 4) & (dist <= 10)
    hp = lambda g: g - cv2.GaussianBlur(g, (0, 0), 6)
    e_base = float(np.abs(hp(gray)[band]).mean()) if band.any() else 0.0
    e_out = float(np.abs(hp(out8.mean(axis=2))[band]).mean()) if band.any() else 0.0
    print(f"smear band highpass |energy|: base={e_base:.2f} -> out={e_out:.2f}")

    imwrite_unicode(args.out, out8)
    print(f"cleaned written: {args.out}")

    if args.highpass:
        if args.region:
            x0, y0, x1, y1 = (int(v) for v in args.region.split(","))
            x0, x1 = max(0, min(x0, W - 1)), min(x1, W)
            y0, y1 = max(0, min(y0, H - 1)), min(y1, H)
        else:
            iys, ixs = np.nonzero(ink)
            if len(ixs) == 0:
                x0, y0, x1, y1 = 0, 0, W, H
            else:
                margin = 30
                x0, x1 = max(0, int(ixs.min()) - margin), min(W, int(ixs.max()) + margin)
                y0, y1 = max(0, int(iys.min()) - margin), min(H, int(iys.max()) + margin)
        if x1 <= x0 or y1 <= y0:
            raise SystemExit("error: highpass region is empty after clamping to the image")
        g0 = cv2.cvtColor(base8, cv2.COLOR_BGR2GRAY).astype(np.float64)
        g1 = cv2.cvtColor(out8, cv2.COLOR_BGR2GRAY).astype(np.float64)

        def hpvis(g: np.ndarray) -> np.ndarray:
            v = np.clip(128 + hp(g) * 6, 0, 255).astype(np.uint8)
            return cv2.cvtColor(v, cv2.COLOR_GRAY2BGR)

        w2, h2 = (x1 - x0) * 2, (y1 - y0) * 2
        t0 = cv2.resize(hpvis(g0)[y0:y1, x0:x1], (w2, h2), interpolation=cv2.INTER_NEAREST)
        t1 = cv2.resize(hpvis(g1)[y0:y1, x0:x1], (w2, h2), interpolation=cv2.INTER_NEAREST)
        sep = np.full((6, w2, 3), 255, np.uint8)
        imwrite_unicode(args.highpass, np.vstack([t0, sep, t1]))
        print(f"highpass written: {args.highpass} (region {x0},{y0},{x1},{y1} @2x)")


if __name__ == "__main__":
    main()
