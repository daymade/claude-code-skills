"""Shared image IO helpers for image-region-crop-paste scripts.

CJK/non-ASCII safe read/write via cv2.imdecode/imencode (cv2.imread returns
None on paths with non-ASCII characters). Channel order is BGR throughout.
"""
import re

import cv2
import numpy as np

GEOM_RE = re.compile(r"^(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$")


def imread_unicode(path, flags=cv2.IMREAD_COLOR):
    img = cv2.imdecode(np.fromfile(path, dtype=np.uint8), flags)
    if img is None:
        raise SystemExit(f"error: cannot read image: {path}")
    return img


def imwrite_unicode(path, img):
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise SystemExit(f"error: cannot encode PNG: {path}")
    buf.tofile(path)


def parse_geometry(s):
    """Parse 'WxH+X+Y' -> (w, h, x, y). Raises SystemExit on bad form."""
    m = GEOM_RE.match(s.strip())
    if not m:
        raise SystemExit(f"error: bad geometry {s!r}, expected WxH+X+Y e.g. 160x40+200+300")
    w, h, x, y = (int(g) for g in m.groups())
    if w <= 0 or h <= 0:
        raise SystemExit(f"error: non-positive region size in {s!r}")
    return w, h, x, y


def format_geometry(w, h, x, y):
    return f"{w}x{h}+{x}+{y}"


def check_in_bounds(img, w, h, x, y):
    ih, iw = img.shape[:2]
    if x < 0 or y < 0 or x + w > iw or y + h > ih:
        raise SystemExit(
            f"error: region {format_geometry(w, h, x, y)} out of bounds "
            f"(source {iw}x{ih})"
        )


def anchors(img):
    """Dual anchors of a float64 BGR image: (dark, bright) per-channel means.

    dark  = mean of pixels in the lowest-10% gray  (ink core)
    bright = mean of pixels in the highest-10% gray (paper/background)
    """
    g = img.mean(axis=2)
    lo, hi = np.percentile(g, 10), np.percentile(g, 90)
    return img[g <= lo].mean(axis=0), img[g >= hi].mean(axis=0)


def ncc(a, b):
    a = a.astype(np.float64).ravel() - a.mean()
    b = b.astype(np.float64).ravel() - b.mean()
    denom = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / denom) if denom > 0 else 0.0


def max_diff(a, b):
    if a.shape != b.shape:
        return None
    return int(np.abs(a.astype(np.int32) - b.astype(np.int32)).max())