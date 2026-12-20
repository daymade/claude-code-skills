#!/usr/bin/env python3
"""Unified programmatic image editing CLI for everyday verified operations.

Subcommands:
  info      Inspect dimensions, format, mode, file size, EXIF/GPS presence.
  convert   Convert format (PNG/JPG/WEBP/TIFF/HEIC), auto-orient, strip EXIF/GPS.
  resize    Resize by width/height/scale/fit/max-dim (INTER_AREA down, INTER_CUBIC up).
  rotate    Rotate by degrees (exact 90/180/270 or arbitrary angle) and/or flip.
  trim      Auto-trim uniform borders (with optional margin) or add solid padding.
  redact    Irreversibly mask/blur/pixelate one or more WxH+X+Y regions and verify
            both exterior byte-identity and interior structure destruction.
  annotate  Draw crisp callout boxes (with labels), arrows, and translucent highlights.
  compare   Build side-by-side (h/v) or grid comparison contact sheets with labels.

Every mutating subcommand writes to a new --out file and refuses to overwrite
any input file in place.

Run:
  uv run --no-project --with pillow --with numpy --with opencv-python-headless \
    python3 -I img_ops.py info --src input.png
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402

from _imgio import (  # noqa: E402
    check_in_bounds,
    guard_distinct_out,
    imread_unicode,
    imwrite_unicode,
    ncc,
    parse_geometry,
)


def _guard_distinct_out(src: str, out: str) -> None:
    guard_distinct_out(out, src)


def _parse_rgb_color(spec: str) -> tuple[int, int, int]:
    """Parse 'R,G,B' or '#RRGGBB' -> BGR tuple for OpenCV."""
    s = spec.strip()
    if s.startswith("#") and len(s) == 7:
        r, g, b = int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16)
    else:
        parts = [int(p.strip()) for p in s.split(",")]
        if len(parts) != 3 or any(not (0 <= c <= 255) for c in parts):
            raise SystemExit(f"error: invalid color {spec!r} (use R,G,B or #RRGGBB)")
        r, g, b = parts
    return (b, g, r)


def _load_pil(src: str, auto_orient: bool = False) -> Image.Image:
    p = Path(src)
    suffix = p.suffix.lower()
    if suffix in (".heic", ".heif"):
        try:
            import pillow_heif  # type: ignore
            pillow_heif.register_heif_opener()
        except Exception:
            pass
        try:
            img = Image.open(p)
            img.load()
        except Exception:
            if not shutil.which("sips"):
                raise SystemExit("error: HEIC decoding requires pillow-heif or macOS sips")
            with tempfile.TemporaryDirectory(prefix="img-ops-heic-") as td:
                tmp_png = Path(td) / "converted.png"
                r = subprocess.run(
                    ["sips", "-s", "format", "png", str(p), "--out", str(tmp_png)],
                    capture_output=True, text=True, check=False,
                )
                if r.returncode != 0 or not tmp_png.is_file():
                    raise SystemExit(f"error: sips HEIC conversion failed: {r.stderr.strip()}")
                img = Image.open(tmp_png)
                img.load()
                img.format = "HEIF" if suffix == ".heif" else "HEIC"
    else:
        img = Image.open(p)
        img.load()
    if auto_orient:
        orig_fmt = img.format
        img = ImageOps.exif_transpose(img)
        if not img.format and orig_fmt:
            img.format = orig_fmt
    return img


def cmd_info(args: argparse.Namespace) -> None:
    p = Path(args.src)
    if not p.is_file():
        raise SystemExit(f"error: file not found: {args.src}")
    img = _load_pil(args.src, auto_orient=False)
    exif = img.getexif()
    exif_count = len(exif) if exif else 0
    orientation = exif.get(274) if exif else None
    has_gps = bool(exif and (34853 in exif))
    has_icc = "icc_profile" in img.info
    info = {
        "path": str(p.resolve()),
        "format": img.format,
        "mode": img.mode,
        "width": img.width,
        "height": img.height,
        "bytes": p.stat().st_size,
        "exif_tags": exif_count,
        "orientation": orientation,
        "has_gps": has_gps,
        "has_icc_profile": has_icc,
    }
    if args.json:
        print(json.dumps(info, indent=2, ensure_ascii=False))
    else:
        print(
            f"{p.name}: {info['width']}x{info['height']} {info['format']}/{info['mode']} "
            f"({info['bytes']:,} B) exif={exif_count} orientation={orientation} gps={has_gps}"
        )


def cmd_convert(args: argparse.Namespace) -> None:
    _guard_distinct_out(args.src, args.out)
    img = _load_pil(args.src, auto_orient=args.auto_orient)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    ext = out.suffix.lower()

    save_img = img
    if ext in (".jpg", ".jpeg") and save_img.mode in ("RGBA", "LA", "P"):
        bg = Image.new("RGB", save_img.size, (255, 255, 255))
        if save_img.mode == "P":
            save_img = save_img.convert("RGBA")
        bg.paste(save_img, mask=save_img.split()[-1] if "A" in save_img.mode else None)
        save_img = bg

    save_kw: dict = {}
    if ext in (".jpg", ".jpeg"):
        save_kw["quality"] = args.quality
        save_kw["optimize"] = True
    elif ext == ".webp":
        save_kw["quality"] = args.quality
    elif ext == ".png":
        save_kw["optimize"] = True

    if not args.strip_exif:
        exif = img.info.get("exif")
        if exif:
            save_kw["exif"] = exif
        icc = img.info.get("icc_profile")
        if icc:
            save_kw["icc_profile"] = icc

    save_img.save(out, **save_kw)

    if args.strip_exif:
        verify_img = Image.open(out)
        rem_exif = len(verify_img.getexif())
        if rem_exif != 0:
            raise SystemExit(f"error: EXIF strip verification failed ({rem_exif} tags remain)")
        print(f"converted: {out} ({save_img.width}x{save_img.height}, exif_tags=0 verified)")
    else:
        print(f"converted: {out} ({save_img.width}x{save_img.height})")


def cmd_resize(args: argparse.Namespace) -> None:
    _guard_distinct_out(args.src, args.out)
    img = imread_unicode(args.src, cv2.IMREAD_UNCHANGED)
    h, w = img.shape[:2]

    if args.scale:
        tw, th = max(1, round(w * args.scale)), max(1, round(h * args.scale))
    elif args.max_dim:
        s = min(1.0, args.max_dim / max(w, h))
        tw, th = max(1, round(w * s)), max(1, round(h * s))
    elif args.fit:
        fw, fh = (int(v) for v in args.fit.lower().split("x"))
        s = min(fw / w, fh / h)
        tw, th = max(1, round(w * s)), max(1, round(h * s))
    elif args.width and args.height:
        tw, th = args.width, args.height
    elif args.width:
        tw = args.width
        th = max(1, round(h * (tw / w)))
    elif args.height:
        th = args.height
        tw = max(1, round(w * (th / h)))
    else:
        raise SystemExit("error: specify --width, --height, --scale, --fit, or --max-dim")

    interp = cv2.INTER_AREA if (tw * th < w * h) else cv2.INTER_CUBIC
    resized = cv2.resize(img, (tw, th), interpolation=interp)
    imwrite_unicode(args.out, resized, quality=args.quality)
    print(f"resized: {w}x{h} -> {tw}x{th} ({'INTER_AREA' if interp == cv2.INTER_AREA else 'INTER_CUBIC'}) -> {args.out}")


def cmd_rotate(args: argparse.Namespace) -> None:
    _guard_distinct_out(args.src, args.out)
    pil = _load_pil(args.src, auto_orient=args.auto_orient)
    img = cv2.cvtColor(np.array(pil.convert("RGBA" if "A" in pil.mode else "RGB")),
                       cv2.COLOR_RGBA2BGRA if "A" in pil.mode else cv2.COLOR_RGB2BGR)

    ang = args.angle % 360 if args.angle is not None else 0
    if ang == 90:
        img = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    elif ang == 180:
        img = cv2.rotate(img, cv2.ROTATE_180)
    elif ang == 270:
        img = cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    elif ang != 0:
        h, w = img.shape[:2]
        cx, cy = w / 2.0, h / 2.0
        M = cv2.getRotationMatrix2D((cx, cy), -ang, 1.0)
        cos_v, sin_v = abs(M[0, 0]), abs(M[0, 1])
        nw, nh = int(round(h * sin_v + w * cos_v)), int(round(h * cos_v + w * sin_v))
        M[0, 2] += (nw / 2.0) - cx
        M[1, 2] += (nh / 2.0) - cy
        bg = _parse_rgb_color(args.bg)
        border = (*bg, 255) if img.shape[2] == 4 else bg
        img = cv2.warpAffine(img, M, (nw, nh), flags=cv2.INTER_CUBIC, borderValue=border)

    if args.flip == "h":
        img = cv2.flip(img, 1)
    elif args.flip == "v":
        img = cv2.flip(img, 0)

    imwrite_unicode(args.out, img, quality=args.quality)
    print(f"transformed: {img.shape[1]}x{img.shape[0]} angle={ang} flip={args.flip} -> {args.out}")


def cmd_trim(args: argparse.Namespace) -> None:
    _guard_distinct_out(args.src, args.out)
    img = imread_unicode(args.src, cv2.IMREAD_COLOR)
    h, w = img.shape[:2]

    if args.pad:
        parts = [int(v.strip()) for v in args.pad.split(",")]
        if len(parts) == 1:
            t = r = b = l = parts[0]
        elif len(parts) == 4:
            t, r, b, l = parts
        else:
            raise SystemExit("error: --pad expects N or T,R,B,L")
        bg = _parse_rgb_color(args.color)
        out = cv2.copyMakeBorder(img, t, b, l, r, cv2.BORDER_CONSTANT, value=bg)
        imwrite_unicode(args.out, out, quality=args.quality)
        print(f"padded: {w}x{h} -> {out.shape[1]}x{out.shape[0]} (T={t},R={r},B={b},L={l}) -> {args.out}")
        return

    # Auto-trim border matching corner median color within tolerance.
    corners = np.array([img[0, 0], img[0, -1], img[-1, 0], img[-1, -1]], dtype=np.int32)
    bg_ref = np.median(corners, axis=0)
    diff = np.abs(img.astype(np.int32) - bg_ref).max(axis=2)
    ys, xs = np.nonzero(diff > args.tolerance)
    if len(xs) == 0:
        raise SystemExit("error: image is uniform within --tolerance; refusing empty trim")
    m = args.margin
    x0, x1 = max(0, int(xs.min()) - m), min(w, int(xs.max()) + 1 + m)
    y0, y1 = max(0, int(ys.min()) - m), min(h, int(ys.max()) + 1 + m)
    trimmed = img[y0:y1, x0:x1]
    imwrite_unicode(args.out, trimmed, quality=args.quality)
    print(f"trimmed: {w}x{h} -> {x1 - x0}x{y1 - y0} (geometry {x1 - x0}x{y1 - y0}+{x0}+{y0}) -> {args.out}")


def cmd_redact(args: argparse.Namespace) -> None:
    _guard_distinct_out(args.src, args.out)
    img = imread_unicode(args.src, cv2.IMREAD_COLOR)
    out = img.copy()
    mask = np.zeros(img.shape[:2], dtype=bool)
    fill_bgr = _parse_rgb_color(args.color)

    for gspec in args.geometry:
        w, h, x, y = parse_geometry(gspec)
        check_in_bounds(img, w, h, x, y)
        mask[y:y + h, x:x + w] = True
        roi = out[y:y + h, x:x + w]
        if args.mode == "solid":
            roi[:] = fill_bgr
        elif args.mode == "pixelate":
            block = max(4, int(args.strength))
            sw, sh = max(1, w // block), max(1, h // block)
            small = cv2.resize(roi, (sw, sh), interpolation=cv2.INTER_AREA)
            roi[:] = cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)
        elif args.mode == "blur":
            k = max(15, int(args.strength) | 1)
            sigma = max(8.0, k / 3.0)
            roi[:] = cv2.GaussianBlur(roi, (k, k), sigma)

    # Verification: exterior strictly byte-identical, interior irreversibly destroyed.
    ext_changed = int((np.any(out != img, axis=2) & ~mask).sum())
    if ext_changed != 0:
        raise SystemExit(f"error: exterior changed pixels = {ext_changed} (expected 0)")

    for gspec in args.geometry:
        w, h, x, y = parse_geometry(gspec)
        orig_g = cv2.cvtColor(img[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY).astype(np.float64)
        new_g = cv2.cvtColor(out[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY).astype(np.float64)
        if args.mode == "solid":
            if float(new_g.std()) != 0.0:
                raise SystemExit("error: solid redaction interior is not uniform")
        else:
            # Verify both structural and high-frequency edge correlation dropped sharply.
            if float(orig_g.std()) > 5.0:
                raw_corr = abs(ncc(orig_g, new_g))
                if raw_corr > 0.75:
                    raise SystemExit(
                        f"error: redaction on {gspec} too weak (structural corr={raw_corr:.3f} > 0.75); "
                        "increase --strength or use --mode solid"
                    )
            hp_orig = orig_g - cv2.GaussianBlur(orig_g, (0, 0), 3)
            hp_new = new_g - cv2.GaussianBlur(new_g, (0, 0), 3)
            orig_energy = float(np.abs(hp_orig).mean())
            if orig_energy > 2.0:
                corr = abs(ncc(hp_orig, hp_new))
                if corr > 0.65:
                    raise SystemExit(
                        f"error: redaction on {gspec} too weak (highpass corr={corr:.3f} > 0.65); "
                        "increase --strength or use --mode solid"
                    )

    imwrite_unicode(args.out, out, quality=args.quality)
    print(
        f"redacted {len(args.geometry)} region(s) [mode={args.mode}] -> {args.out} "
        f"(VERIFY exterior changed=0 OK)"
    )


def cmd_annotate(args: argparse.Namespace) -> None:
    _guard_distinct_out(args.src, args.out)
    img = imread_unicode(args.src, cv2.IMREAD_COLOR)
    out = img.copy()
    bgr = _parse_rgb_color(args.color)
    thick = max(1, args.thickness)

    for hspec in (args.highlight or []):
        w, h, x, y = parse_geometry(hspec)
        check_in_bounds(out, w, h, x, y)
        overlay = out[y:y + h, x:x + w].copy()
        overlay[:] = bgr
        out[y:y + h, x:x + w] = cv2.addWeighted(overlay, 0.25, out[y:y + h, x:x + w], 0.75, 0)

    for bspec in (args.box or []):
        if ":" in bspec:
            geom_part, label = bspec.split(":", 1)
        else:
            geom_part, label = bspec, ""
        w, h, x, y = parse_geometry(geom_part)
        check_in_bounds(out, w, h, x, y)
        cv2.rectangle(out, (x, y), (x + w - 1, y + h - 1), bgr, thick)
        if label:
            (tw, th), bl = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1)
            ly = max(th + 6, y - 4)
            cv2.rectangle(out, (x, ly - th - 6), (min(out.shape[1] - 1, x + tw + 8), ly + 2), bgr, -1)
            cv2.putText(out, label, (x + 4, ly - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)

    for aspec in (args.arrow or []):
        coords = [int(v.strip()) for v in aspec.split(",")]
        if len(coords) != 4:
            raise SystemExit(f"error: --arrow expects x0,y0,x1,y1, got {aspec!r}")
        cv2.arrowedLine(out, (coords[0], coords[1]), (coords[2], coords[3]), bgr, thick, tipLength=0.15)

    imwrite_unicode(args.out, out, quality=args.quality)
    print(f"annotated -> {args.out}")


def cmd_compare(args: argparse.Namespace) -> None:
    if len(args.images) < 2:
        raise SystemExit("error: compare requires at least 2 images")
    guard_distinct_out(args.out, *args.images)
    imgs = [imread_unicode(p, cv2.IMREAD_COLOR) for p in args.images]
    labels = args.labels if args.labels and len(args.labels) == len(imgs) else [Path(p).stem for p in args.images]

    # Normalize to common dimensions (max width/height or first image dims).
    th = max(im.shape[0] for im in imgs)
    tw = max(im.shape[1] for im in imgs)
    if args.zoom and args.zoom != 1.0:
        tw, th = max(1, round(tw * args.zoom)), max(1, round(th * args.zoom))
    header = 28 if not args.no_labels else 0
    tiles = []
    for im, lab in zip(imgs, labels):
        if (im.shape[1], im.shape[0]) != (tw, th):
            interp = cv2.INTER_NEAREST if (args.zoom and args.zoom > 1.0) else cv2.INTER_AREA
            im = cv2.resize(im, (tw, th), interpolation=interp)
        if header:
            bar = np.full((header, tw, 3), 245, dtype=np.uint8)
            cv2.putText(bar, lab[:40], (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (30, 30, 30), 1, cv2.LINE_AA)
            im = np.vstack([bar, im])
        tiles.append(im)

    gap = 8
    tile_h, tile_w = tiles[0].shape[:2]
    if args.layout == "h":
        sep = np.full((tile_h, gap, 3), 220, dtype=np.uint8)
        row = []
        for i, t in enumerate(tiles):
            if i:
                row.append(sep)
            row.append(t)
        canvas = np.hstack(row)
    elif args.layout == "v":
        sep = np.full((gap, tile_w, 3), 220, dtype=np.uint8)
        col = []
        for i, t in enumerate(tiles):
            if i:
                col.append(sep)
            col.append(t)
        canvas = np.vstack(col)
    else:
        cols = max(1, args.cols)
        rows_n = (len(tiles) + cols - 1) // cols
        blank = np.full((tile_h, tile_w, 3), 240, dtype=np.uint8)
        while len(tiles) < rows_n * cols:
            tiles.append(blank)
        grid_rows = []
        for r in range(rows_n):
            row_tiles = tiles[r * cols:(r + 1) * cols]
            sep_h = np.full((tile_h, gap, 3), 220, dtype=np.uint8)
            row_seq = []
            for i, t in enumerate(row_tiles):
                if i:
                    row_seq.append(sep_h)
                row_seq.append(t)
            grid_rows.append(np.hstack(row_seq))
        sep_v = np.full((gap, grid_rows[0].shape[1], 3), 220, dtype=np.uint8)
        col_seq = []
        for i, gr in enumerate(grid_rows):
            if i:
                col_seq.append(sep_v)
            col_seq.append(gr)
        canvas = np.vstack(col_seq)

    imwrite_unicode(args.out, canvas, quality=args.quality)
    print(f"comparison ({args.layout}, {len(imgs)} images, {canvas.shape[1]}x{canvas.shape[0]}) -> {args.out}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_info = sub.add_parser("info", help="inspect image metadata, EXIF, GPS")
    p_info.add_argument("--src", required=True)
    p_info.add_argument("--json", action="store_true")
    p_info.set_defaults(fn=cmd_info)

    p_conv = sub.add_parser("convert", help="convert format, auto-orient, strip EXIF")
    p_conv.add_argument("--src", required=True)
    p_conv.add_argument("--out", required=True)
    p_conv.add_argument("--quality", type=int, default=92)
    p_conv.add_argument("--auto-orient", action="store_true")
    p_conv.add_argument("--strip-exif", action="store_true")
    p_conv.set_defaults(fn=cmd_convert)

    p_res = sub.add_parser("resize", help="resize image")
    p_res.add_argument("--src", required=True)
    p_res.add_argument("--out", required=True)
    p_res.add_argument("--width", type=int)
    p_res.add_argument("--height", type=int)
    p_res.add_argument("--scale", type=float)
    p_res.add_argument("--fit", help="fit inside WxH preserving aspect ratio")
    p_res.add_argument("--max-dim", type=int, help="downscale only if max(W,H) > N")
    p_res.add_argument("--quality", type=int, default=92)
    p_res.set_defaults(fn=cmd_resize)

    p_rot = sub.add_parser("rotate", help="rotate/flip image")
    p_rot.add_argument("--src", required=True)
    p_rot.add_argument("--out", required=True)
    p_rot.add_argument("--angle", type=float, default=0.0, help="clockwise degrees")
    p_rot.add_argument("--flip", choices=["h", "v"])
    p_rot.add_argument("--auto-orient", action="store_true")
    p_rot.add_argument("--bg", default="255,255,255")
    p_rot.add_argument("--quality", type=int, default=92)
    p_rot.set_defaults(fn=cmd_rotate)

    p_trim = sub.add_parser("trim", help="auto-trim uniform border or add padding")
    p_trim.add_argument("--src", required=True)
    p_trim.add_argument("--out", required=True)
    p_trim.add_argument("--tolerance", type=int, default=12)
    p_trim.add_argument("--margin", type=int, default=0)
    p_trim.add_argument("--pad", help="add padding N or T,R,B,L instead of trimming")
    p_trim.add_argument("--color", default="255,255,255")
    p_trim.add_argument("--quality", type=int, default=92)
    p_trim.set_defaults(fn=cmd_trim)

    p_red = sub.add_parser("redact", help="irreversibly redact regions with verification")
    p_red.add_argument("--src", required=True)
    p_red.add_argument("--out", required=True)
    p_red.add_argument("--geometry", action="append", required=True, help="WxH+X+Y (repeatable)")
    p_red.add_argument("--mode", choices=["solid", "blur", "pixelate"], default="solid")
    p_red.add_argument("--strength", type=int, default=16, help="block size (pixelate) or kernel (blur)")
    p_red.add_argument("--color", default="20,20,20", help="RGB or #RRGGBB fill for solid mode")
    p_red.add_argument("--quality", type=int, default=92)
    p_red.set_defaults(fn=cmd_redact)

    p_ann = sub.add_parser("annotate", help="draw callout boxes, arrows, highlights")
    p_ann.add_argument("--src", required=True)
    p_ann.add_argument("--out", required=True)
    p_ann.add_argument("--box", action="append", help="WxH+X+Y[:label] (repeatable)")
    p_ann.add_argument("--highlight", action="append", help="WxH+X+Y (repeatable)")
    p_ann.add_argument("--arrow", action="append", help="x0,y0,x1,y1 (repeatable)")
    p_ann.add_argument("--color", default="#E53935")
    p_ann.add_argument("--thickness", type=int, default=2)
    p_ann.add_argument("--quality", type=int, default=92)
    p_ann.set_defaults(fn=cmd_annotate)

    p_cmp = sub.add_parser("compare", help="side-by-side or grid comparison sheet")
    p_cmp.add_argument("--images", nargs="+", required=True)
    p_cmp.add_argument("--labels", nargs="*")
    p_cmp.add_argument("--layout", choices=["h", "v", "grid"], default="h")
    p_cmp.add_argument("--cols", type=int, default=2)
    p_cmp.add_argument("--zoom", type=float, default=1.0)
    p_cmp.add_argument("--no-labels", action="store_true")
    p_cmp.add_argument("--out", required=True)
    p_cmp.add_argument("--quality", type=int, default=92)
    p_cmp.set_defaults(fn=cmd_compare)

    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
