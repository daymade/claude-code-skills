#!/usr/bin/env python3
"""ECC affine registration: align SRC to REF at a common output size.

Use when the same content exists at two different scales/sessions/resolutions
and an edited crop must match a reference crop geometrically.

Recipe (validated on scanned text crops, NCC >= 0.99):
  1. text-mask both images (GaussianBlur 5x5 + Otsu)
  2. split column projection into groups (--groups auto or integer N)
  3. --group N picks the group; its bbox gives the initial similarity estimate
  4. coarse warpAffine from bbox ratios
  5. findTransformECC(MOTION_AFFINE) from unit matrix on the coarse image
  6. final warpAffine(INTER_CUBIC | WARP_INVERSE_MAP, BORDER_REPLICATE)
  7. verify: NCC of the group region, red/cyan overlay, corner-bounds warning check

Run:
  uv run --no-project --with pillow --with numpy --with opencv-python-headless \
    python3 -I align_crop.py --src src.png --ref ref.png --out aligned.png \
    --width 1600 --height 400 --group 0
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from _imgio import guard_distinct_out, imwrite_unicode, imread_unicode, ncc  # noqa: E402
from text_region import bbox_of, groups_from_projection, text_mask  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", required=True, help="image to be aligned")
    ap.add_argument("--ref", required=True, help="reference image (same content)")
    ap.add_argument("--out", required=True, help="aligned output PNG")
    ap.add_argument("--width", type=int, required=True, help="output canvas width")
    ap.add_argument("--height", type=int, required=True, help="output canvas height")
    ap.add_argument("--group", type=int, default=0, help="text group index to match")
    ap.add_argument("--groups", default="auto", help="group split mode: 'auto' or integer N")
    ap.add_argument("--polarity", choices=["dark", "light"], default="dark")
    ap.add_argument("--ncc-threshold", type=float, default=0.99)
    ap.add_argument("--overlay", help="optional red/cyan overlay check image path")
    ap.add_argument("--no-ecc", action="store_true", help="coarse alignment only")
    args = ap.parse_args()

    guard_distinct_out(args.out, args.src, args.ref)
    guard_distinct_out(args.overlay, args.src, args.ref)
    max_groups = None if args.groups == "auto" else int(args.groups)
    W, H = args.width, args.height
    src = imread_unicode(args.src)
    ref_small = imread_unicode(args.ref)
    ref = cv2.resize(ref_small, (W, H), interpolation=cv2.INTER_CUBIC)
    if ref.shape[:2] != (H, W):
        raise SystemExit("error: ref resize failed")

    sg = cv2.cvtColor(src, cv2.COLOR_BGR2GRAY)
    rg = cv2.cvtColor(ref, cv2.COLOR_BGR2GRAY)
    sm = text_mask(sg, polarity=args.polarity)
    rm = text_mask(rg, polarity=args.polarity)
    sgroups = groups_from_projection(sm, max_groups=max_groups)
    rgroups = groups_from_projection(rm, max_groups=max_groups)
    print(f"src groups: {sgroups}")
    print(f"ref groups: {rgroups}")
    # Emptiness first: uniform/solid crop or faint text yields no group on at
    # least one side; report that directly rather than as a layout count mismatch.
    if not sgroups or not rgroups:
        raise SystemExit(
            "error: no text groups found in both images (uniform/solid crop, or "
            "text too faint for Otsu); check --width/--height and the crop content"
        )
    if len(sgroups) != len(rgroups):
        raise SystemExit(
            f"error: group count mismatch ({len(sgroups)} vs {len(rgroups)}); "
            "check that both images show the same text layout"
        )
    if not 0 <= args.group < min(len(sgroups), len(rgroups)):
        raise SystemExit(
            f"error: --group {args.group} out of range "
            f"(src {len(sgroups)} groups, ref {len(rgroups)} groups)"
        )
    sb = bbox_of(sm, sgroups[args.group][0], sgroups[args.group][1])
    rb = bbox_of(rm, rgroups[args.group][0], rgroups[args.group][1])
    print(f"src group {args.group} bbox: {sb}")
    print(f"ref group {args.group} bbox: {rb}")

    sx = (rb["x1"] - rb["x0"]) / (sb["x1"] - sb["x0"])
    sy = (rb["y1"] - rb["y0"]) / (sb["y1"] - sb["y0"])
    tx, ty = rb["x0"] - sx * sb["x0"], rb["y0"] - sy * sb["y0"]
    print(f"initial sx={sx:.6f} sy={sy:.6f} ratio={sx / sy:.4f}")
    m0inv = np.array([[1 / sx, 0, -tx / sx], [0, 1 / sy, -ty / sy]], dtype=np.float64)
    coarse = cv2.warpAffine(src, m0inv, (W, H),
                            flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
                            borderMode=cv2.BORDER_REPLICATE)
    cg = cv2.cvtColor(coarse, cv2.COLOR_BGR2GRAY)
    pad = 5
    sl = (slice(max(0, rb["y0"] - pad), min(H, rb["y1"] + pad)),
          slice(max(0, rb["x0"] - pad), min(W, rb["x1"] + pad)))
    print(f"coarse group NCC = {ncc(rg[sl], cg[sl]):.6f}")

    minv = m0inv
    if not args.no_ecc:
        m_corr = np.hstack([np.eye(2), np.zeros((2, 1))]).astype(np.float32)
        criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 300, 1e-7)
        try:
            cc, m_corr = cv2.findTransformECC(rg, cg, m_corr, cv2.MOTION_AFFINE,
                                              criteria, None, 5)
            print(f"ECC converged: cc={cc:.6f}")
            T = np.vstack([m0inv, [0, 0, 1]]) @ np.vstack([m_corr.astype(np.float64),
                                                           [0, 0, 1]])
            minv = T[:2]
        except cv2.error as e:
            print("ECC failed, keeping coarse transform:", str(e).splitlines()[-1])

    out = cv2.warpAffine(src, minv, (W, H),
                         flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
                         borderMode=cv2.BORDER_REPLICATE)
    og = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY)
    final_ncc = ncc(rg[sl], og[sl])
    print(f"final group NCC = {final_ncc:.6f} (threshold {args.ncc_threshold})")

    corners = np.array([[0, 0, 1], [W - 1, 0, 1], [0, H - 1, 1], [W - 1, H - 1, 1]],
                       dtype=np.float64).T
    mapped = (np.vstack([minv, [0, 0, 1]]) @ corners)[:2].T
    print("dst corners sample src coords:", mapped.tolist(),
          "src size:", (sg.shape[1], sg.shape[0]))
    if not ((mapped[:, 0] >= 0).all() and (mapped[:, 0] < sg.shape[1]).all()
            and (mapped[:, 1] >= 0).all() and (mapped[:, 1] < sg.shape[0]).all()):
        print("WARNING: corner samples leave source bounds (edge replication in play)")

    imwrite_unicode(args.out, out)
    print(f"aligned written: {args.out} ({W}x{H})")

    if args.overlay:
        overlay = np.zeros((H, W, 3), dtype=np.uint8)
        overlay[..., 2] = rg
        overlay[..., 1] = og
        overlay[..., 0] = og
        imwrite_unicode(args.overlay, overlay)
        print(f"overlay written: {args.overlay} (R=ref, G/B=out)")

    if final_ncc < args.ncc_threshold:
        print(f"VERDICT: NCC {final_ncc:.4f} < {args.ncc_threshold} — coarse init or "
              "group matching is wrong, not the ECC iteration count; report the "
              "overlay instead of iterating silently")
        raise SystemExit(1)
    print("VERDICT: aligned")


if __name__ == "__main__":
    main()
