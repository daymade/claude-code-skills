"""Shared image IO helpers for image-editor scripts.

CJK/non-ASCII safe read/write via cv2.imdecode/imencode (cv2.imread silently
returns None on non-ASCII paths). Honors the output file extension (.png, .jpg,
.jpeg, .webp, .bmp, .tif, .tiff) instead of always encoding PNG bytes.
Channel order is BGR throughout OpenCV helpers.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import cv2
import numpy as np

GEOM_RE = re.compile(r"^(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$")

_EXT_MAP = {
    ".png": ".png",
    ".jpg": ".jpg",
    ".jpeg": ".jpg",
    ".webp": ".webp",
    ".bmp": ".bmp",
    ".tif": ".tif",
    ".tiff": ".tif",
}


def imread_unicode(path: str | os.PathLike, flags: int = cv2.IMREAD_COLOR) -> np.ndarray:
    data = np.fromfile(str(path), dtype=np.uint8)
    if data.size == 0:
        raise SystemExit(f"error: cannot read image (empty or missing): {path}")
    img = cv2.imdecode(data, flags)
    if img is None:
        raise SystemExit(f"error: cannot decode image: {path}")
    return img


def imwrite_unicode(path: str | os.PathLike, img: np.ndarray, *, quality: int = 92) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    ext = _EXT_MAP.get(p.suffix.lower())
    if ext is None:
        raise SystemExit(
            f"error: unsupported output extension {p.suffix!r} for {path} "
            f"(supported: {', '.join(sorted(_EXT_MAP))})"
        )
    params: list[int] = []
    if ext == ".jpg":
        if img.ndim == 3 and img.shape[2] == 4:
            # Flatten alpha onto white before JPEG encoding.
            alpha = img[..., 3:4].astype(np.float32) / 255.0
            img = np.rint(img[..., :3].astype(np.float32) * alpha + 255.0 * (1.0 - alpha)).astype(np.uint8)
        params = [int(cv2.IMWRITE_JPEG_QUALITY), int(max(1, min(100, quality)))]
    elif ext == ".webp":
        params = [int(cv2.IMWRITE_WEBP_QUALITY), int(max(1, min(100, quality)))]
    ok, buf = cv2.imencode(ext, img, params)
    if not ok:
        raise SystemExit(f"error: cannot encode {ext}: {path}")
    buf.tofile(str(p))


def parse_geometry(s: str) -> tuple[int, int, int, int]:
    """Parse 'WxH+X+Y' -> (w, h, x, y). Raises SystemExit on bad form."""
    m = GEOM_RE.match(s.strip())
    if not m:
        raise SystemExit(f"error: bad geometry {s!r}, expected WxH+X+Y e.g. 160x40+200+300")
    w, h, x, y = (int(g) for g in m.groups())
    if w <= 0 or h <= 0:
        raise SystemExit(f"error: non-positive region size in {s!r}")
    return w, h, x, y


def format_geometry(w: int, h: int, x: int, y: int) -> str:
    return f"{w}x{h}+{x}+{y}"


def check_in_bounds(img: np.ndarray, w: int, h: int, x: int, y: int) -> None:
    ih, iw = img.shape[:2]
    if x < 0 or y < 0 or x + w > iw or y + h > ih:
        raise SystemExit(
            f"error: region {format_geometry(w, h, x, y)} out of bounds "
            f"(source {iw}x{ih})"
        )


def anchors(img: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Dual anchors of a float64 BGR image: (dark, bright) per-channel means.

    dark   = mean of pixels in the lowest-10% gray
    bright = mean of pixels in the highest-10% gray
    """
    g = img.mean(axis=2)
    lo, hi = np.percentile(g, 10), np.percentile(g, 90)
    return img[g <= lo].mean(axis=0), img[g >= hi].mean(axis=0)


def ncc(a: np.ndarray, b: np.ndarray) -> float:
    a = a.astype(np.float64).ravel() - a.mean()
    b = b.astype(np.float64).ravel() - b.mean()
    denom = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / denom) if denom > 0 else 0.0


def max_diff(a: np.ndarray, b: np.ndarray) -> int | None:
    if a.shape != b.shape:
        return None
    return int(np.abs(a.astype(np.int32) - b.astype(np.int32)).max())


def guard_distinct_out(out: str | os.PathLike | None, *inputs: str | os.PathLike | None) -> None:
    """Reject writing to any input path (resolving symlinks and relative paths)."""
    if out is None:
        return
    out_real = os.path.realpath(os.fspath(out))
    for inp in inputs:
        if inp is None:
            continue
        if out_real == os.path.realpath(os.fspath(inp)):
            raise SystemExit(
                f"error: output path {out} must differ from input path {inp} "
                "(never overwrite original in place)"
            )
