#!/usr/bin/env python3
"""Decode, crop, pixel-hash, and render a mobile payment QR card (Python 3.9+ stdlib).

Features:
- Pre-decode resource caps (32 MiB max input file, 64M max pixels from IHDR,
  bounded zlib IDAT decompression) prevent decompression bombs before allocation.
- Single canonical pure-stdlib PNG pipeline for all PNG inputs: supports
  1/2/4/8-bit Grayscale, RGB, Indexed (PLTE + tRNS), Grayscale+Alpha, and RGBA
  non-interlaced PNGs with exact integer crop, nearest-neighbor integer scaling,
  and ancillary-chunk-free output (strips tEXt/zTXt/iTXt chunks). Guarantees
  100% bit-exact pixel parity across environments regardless of PATH binaries.
- External binaries (ffmpeg -> macOS sips) are used ONLY to convert non-PNG
  inputs (JPEG/WebP, or interlaced/16-bit PNGs) into a temporary canonical PNG
  before entering the exact same pure-stdlib crop/scale/pixel-hash pipeline.
- Computes file_sha256 (artifact identity) and pixel_sha256 (normalized raw
  RGBA pixels + dimensions) so --previous-qr rejects identical pixels even when
  PNG metadata/comments or encoding differ (exit 2: duplicate_qr_pixels).
- Preflights target paths (rejects directories and symlinks), enforces Orca's
  8 MB image and 512 KB HTML budgets, runs secondary free-text metadata secret
  scanning (no network calls), supports --mask-account, and publishes PNG + HTML
  with transactional rollback (zero orphan PNG and prior card preserved on error).
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import html
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.parse
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
PNG_SIG = b"\x89PNG\r\n\x1a\n"
MAX_ORCA_HTML_BYTES = 512 * 1024
MAX_ORCA_IMAGE_BYTES = 8 * 1024 * 1024
MAX_INPUT_FILE_BYTES = 32 * 1024 * 1024
MAX_IMAGE_PIXELS = 64_000_000
MAX_DECOMPRESSED_IDAT_BYTES = 256 * 1024 * 1024
EMBEDDED_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)

SECRET_QUERY_PARAMS = frozenset({
    "token",
    "key",
    "secret",
    "password",
    "passwd",
    "apikey",
    "api_key",
    "access_token",
    "refresh_token",
    "session",
    "session_id",
    "auth",
    "sig",
    "signature",
    "client_secret",
})

SAFE_AUTH_PROSE_WORDS = frozenset({
    "authentication",
    "authorization",
    "credentials",
    "header",
    "scheme",
    "token",
    "tokens",
    "flow",
    "mode",
    "auth",
})

BEARER_BASIC_RE = re.compile(r"(?i)(?:^|\s)(?:Bearer|Basic)\s+(\S+)")

SECRET_VALUE_PATTERNS: Tuple[Tuple[str, re.Pattern], ...] = (
    (
        "sk_api_key",
        re.compile(
            r"(?<![A-Za-z0-9_-])sk-(?:ant-|proj-|svcacct-|admin-|or-v1-|live-|test-)?[A-Za-z0-9_-]{16,}"
        ),
    ),
    (
        "github_token",
        re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    ),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    (
        "stripe_secret_or_session",
        re.compile(r"\b(?:cs|pk|sk|rk|whsec)_(?:live|test)_[A-Za-z0-9]{12,}\b"),
    ),
    ("jwt_token", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{6,}\b")),
    ("pem_private_key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    (
        "cookie_value",
        re.compile(r"(?i)\b(?:sessionid|sid|__Secure-[A-Za-z0-9_-]+|connect\.sid)=[A-Za-z0-9._%-]{12,}"),
    ),
)


class RenderError(Exception):
    """Structured fail-closed error emitted on stderr (exit 2)."""

    def __init__(self, code: str, message: str, details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def validate_name(name: str) -> str:
    if not isinstance(name, str) or not NAME_RE.fullmatch(name) or ".." in name:
        raise RenderError(
            "invalid_name",
            "Output --name must match ^[a-z0-9][a-z0-9._-]{0,79}$ without '..'.",
            {"name": name},
        )
    return name


def mask_account_identifier(account: str) -> str:
    """Mask an email or username for shareable QR cards without exposing full identity."""
    text = account.strip()
    if "@" in text:
        local, domain = text.split("@", 1)
        if len(local) <= 2:
            masked_local = local[:1] + "***"
        else:
            masked_local = f"{local[0]}***{local[-1]}"
        return f"{masked_local}@{domain}"
    if len(text) <= 2:
        return text[:1] + "***"
    return f"{text[0]}***{text[-1]}"


def _looks_like_auth_secret(value: str) -> bool:
    stripped = value.strip()
    for match in BEARER_BASIC_RE.finditer(value):
        candidate = match.group(1).rstrip(",.;:)")
        if len(candidate) < 8:
            continue
        if candidate.lower() in SAFE_AUTH_PROSE_WORDS:
            continue
        has_token_chars = bool(re.search(r"[0-9._+/=-]", candidate))
        has_mixed_case = any(c.islower() for c in candidate) and any(c.isupper() for c in candidate)
        is_exact_header = match.group(0).strip() == stripped
        if has_token_chars or has_mixed_case or is_exact_header:
            return True
    return False


def check_metadata_for_secrets(metadata: Dict[str, Optional[str]]) -> None:
    """Secondary defense-in-depth scan on free-text card metadata (no network requests made)."""
    for field, value in metadata.items():
        if not value:
            continue
        if _looks_like_auth_secret(value):
            raise RenderError(
                "secret_in_metadata",
                f"Secret-like token (auth_header_value) rejected in metadata field '{field}'.",
                {"field": field, "rule": "auth_header_value"},
            )
        for rule_name, pattern in SECRET_VALUE_PATTERNS:
            if pattern.search(value):
                raise RenderError(
                    "secret_in_metadata",
                    f"Secret-like token ({rule_name}) rejected in metadata field '{field}'.",
                    {"field": field, "rule": rule_name},
                )
        for url_match in EMBEDDED_URL_RE.finditer(value):
            raw_url = url_match.group(0).rstrip(".,;)")
            parsed_url = urllib.parse.urlsplit(raw_url)
            if parsed_url.username is not None or parsed_url.password is not None:
                raise RenderError(
                    "secret_in_metadata",
                    f"Embedded URL userinfo rejected in metadata field '{field}'.",
                    {"field": field, "rule": "url_userinfo"},
                )
        if "?" in value or ("#" in value and "=" in value):
            parsed = urllib.parse.urlsplit(value)
            param_sources = []
            if parsed.query:
                param_sources.append(("secret_query_param", parsed.query))
            elif "?" in value:
                param_sources.append(("secret_query_param", value.split("?", 1)[1].split("#", 1)[0]))
            if parsed.fragment and "=" in parsed.fragment:
                param_sources.append(("secret_fragment_param", parsed.fragment))
            for rule_name, qs in param_sources:
                for param_name, param_val in urllib.parse.parse_qsl(qs, keep_blank_values=True):
                    norm = param_name.strip().lower().replace("-", "_")
                    if norm in SECRET_QUERY_PARAMS and param_val.strip():
                        raise RenderError(
                            "secret_in_metadata",
                            f"Secret URL parameter '{param_name}' rejected in metadata field '{field}'.",
                            {"field": field, "rule": rule_name, "param": param_name},
                        )


def detect_image_format(header: bytes) -> Optional[str]:
    if header.startswith(PNG_SIG):
        return "png"
    if header.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "webp"
    return None


def parse_crop(raw: str) -> Tuple[int, int, int, int]:
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) != 4:
        raise RenderError("invalid_crop", "--crop must be 'x,y,w,h' with 4 integers.", {"crop": raw})
    try:
        x, y, w, h = (int(p) for p in parts)
    except ValueError as exc:
        raise RenderError("invalid_crop", "--crop values must be integers.", {"crop": raw}) from exc
    if x < 0 or y < 0 or w <= 0 or h <= 0:
        raise RenderError(
            "invalid_crop",
            "--crop requires x >= 0, y >= 0, w > 0, h > 0.",
            {"crop": raw},
        )
    return x, y, w, h


def _ensure_regular_input_bounded(path: Path, label: str) -> int:
    if path.is_symlink():
        raise RenderError("symlink_violation", f"Refusing symlinked {label}: {path}", {"path": str(path)})
    if not path.exists() or not path.is_file():
        raise RenderError("missing_input", f"{label} not found or not a regular file: {path}", {"path": str(path)})
    if not os.access(str(path), os.R_OK):
        raise RenderError("unreadable_input", f"{label} is not readable: {path}", {"path": str(path)})
    size = path.stat().st_size
    if size > MAX_INPUT_FILE_BYTES:
        raise RenderError(
            "input_too_large",
            f"{label} ({size} bytes) exceeds pre-decode input limit ({MAX_INPUT_FILE_BYTES} bytes).",
            {"bytes": size, "max_bytes": MAX_INPUT_FILE_BYTES},
        )
    return size


def _paeth_predictor(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _stdlib_decode_png_rgba(src_bytes: bytes) -> Tuple[int, int, bytes]:
    """Strictly decode a non-interlaced PNG (color types 0/2/3/4/6, bit depth 1/2/4/8) with pre-decode bounds."""
    if not src_bytes.startswith(PNG_SIG):
        raise RenderError("invalid_png", "Data does not start with a PNG signature.")

    pos = 8
    ihdr_data: Optional[bytes] = None
    plte_data: Optional[bytes] = None
    trns_data: Optional[bytes] = None
    idat_parts: List[bytes] = []
    saw_iend = False

    while pos + 8 <= len(src_bytes):
        length, ctype = struct.unpack(">I4s", src_bytes[pos : pos + 8])
        pos += 8
        if pos + length + 4 > len(src_bytes):
            raise RenderError("invalid_png", "PNG chunk is truncated.")
        chunk_data = src_bytes[pos : pos + length]
        crc_expected = struct.unpack(">I", src_bytes[pos + length : pos + length + 4])[0]
        crc_actual = zlib.crc32(ctype + chunk_data) & 0xFFFFFFFF
        if crc_actual != crc_expected:
            raise RenderError("invalid_png", f"PNG chunk {ctype.decode('ascii', errors='replace')} CRC mismatch.")
        pos += length + 4
        if ctype == b"IHDR":
            ihdr_data = chunk_data
            # Pre-decode dimension cap immediately after IHDR before reading/inflating IDAT
            if len(ihdr_data) == 13:
                w0, h0 = struct.unpack(">II", ihdr_data[:8])
                if w0 <= 0 or h0 <= 0:
                    raise RenderError("invalid_png", "PNG has invalid zero dimensions.")
                if w0 * h0 > MAX_IMAGE_PIXELS:
                    raise RenderError(
                        "image_dimensions_too_large",
                        f"PNG dimensions {w0}x{h0} exceed pre-decode pixel cap ({MAX_IMAGE_PIXELS}).",
                        {"width": w0, "height": h0, "max_pixels": MAX_IMAGE_PIXELS},
                    )
        elif ctype == b"PLTE":
            plte_data = chunk_data
        elif ctype == b"tRNS":
            trns_data = chunk_data
        elif ctype == b"IDAT":
            idat_parts.append(chunk_data)
        elif ctype == b"IEND":
            saw_iend = True
            break

    if ihdr_data is None or len(ihdr_data) != 13 or not idat_parts or not saw_iend:
        raise RenderError("invalid_png", "PNG is incomplete (missing valid IHDR, IDAT, or IEND).")

    width, height, bit_depth, color_type, compression, filter_method, interlace = struct.unpack(
        ">IIBBBBB", ihdr_data
    )
    if compression != 0 or filter_method != 0 or interlace != 0:
        raise RenderError("unsupported_png_mode", "Interlaced or non-standard PNG compression is unsupported.")

    allowed_depths = {
        0: (1, 2, 4, 8),
        2: (8,),
        3: (1, 2, 4, 8),
        4: (8,),
        6: (8,),
    }
    if color_type not in allowed_depths or bit_depth not in allowed_depths[color_type]:
        raise RenderError(
            "unsupported_png_mode",
            f"Unsupported PNG color_type={color_type}, bit_depth={bit_depth}.",
        )

    samples_per_pixel = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color_type]
    bits_per_row = width * samples_per_pixel * bit_depth
    stride = (bits_per_row + 7) // 8
    filter_bpp = max(1, (samples_per_pixel * bit_depth + 7) // 8)
    expected_len = height * (stride + 1)

    if expected_len > MAX_DECOMPRESSED_IDAT_BYTES:
        raise RenderError(
            "image_dimensions_too_large",
            f"Decompressed PNG scanline buffer ({expected_len} bytes) exceeds cap ({MAX_DECOMPRESSED_IDAT_BYTES}).",
        )

    # Bounded zlib inflation prevents decompression bombs
    try:
        decomp = zlib.decompressobj()
        raw = decomp.decompress(b"".join(idat_parts), expected_len + 1)
        if decomp.unconsumed_tail or len(raw) > expected_len:
            raise RenderError(
                "invalid_png",
                "Decompressed PNG IDAT exceeds expected IHDR scanline buffer.",
            )
        if not decomp.eof:
            raw += decomp.flush()
    except RenderError:
        raise
    except zlib.error as exc:
        raise RenderError("invalid_png", f"Failed to decompress PNG IDAT: {exc}") from exc

    if len(raw) != expected_len:
        raise RenderError("invalid_png", "Decompressed PNG scanline length does not match IHDR.")

    # Unfilter scanlines
    rows: List[bytearray] = []
    prev = bytearray(stride)
    offset = 0
    for _ in range(height):
        ftype = raw[offset]
        offset += 1
        scan = bytearray(raw[offset : offset + stride])
        offset += stride
        if ftype == 0:
            pass
        elif ftype == 1:
            for i in range(filter_bpp, stride):
                scan[i] = (scan[i] + scan[i - filter_bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                scan[i] = (scan[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = scan[i - filter_bpp] if i >= filter_bpp else 0
                up = prev[i]
                scan[i] = (scan[i] + ((left + up) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = scan[i - filter_bpp] if i >= filter_bpp else 0
                up = prev[i]
                up_left = prev[i - filter_bpp] if i >= filter_bpp else 0
                scan[i] = (scan[i] + _paeth_predictor(left, up, up_left)) & 0xFF
        else:
            raise RenderError("invalid_png", f"Unknown PNG scanline filter type: {ftype}")
        rows.append(scan)
        prev = scan

    rgba = bytearray(width * height * 4)
    out_pos = 0

    if color_type == 6:
        rgba = bytearray(b"".join(rows))
    elif color_type == 2:
        if trns_data is not None and len(trns_data) == 6:
            r_t, g_t, b_t = struct.unpack(">HHH", trns_data)
            trns_rgb = (r_t & 0xFF, g_t & 0xFF, b_t & 0xFF)
            for scan in rows:
                for i in range(0, stride, 3):
                    r, g, b = scan[i], scan[i + 1], scan[i + 2]
                    a = 0 if (r, g, b) == trns_rgb else 255
                    rgba[out_pos] = r
                    rgba[out_pos + 1] = g
                    rgba[out_pos + 2] = b
                    rgba[out_pos + 3] = a
                    out_pos += 4
        else:
            rgb_all = b"".join(rows)
            rgba[0::4] = rgb_all[0::3]
            rgba[1::4] = rgb_all[1::3]
            rgba[2::4] = rgb_all[2::3]
            rgba[3::4] = b"\xff" * (width * height)
    elif color_type == 4:
        ga_all = b"".join(rows)
        g_chan = ga_all[0::2]
        rgba[0::4] = g_chan
        rgba[1::4] = g_chan
        rgba[2::4] = g_chan
        rgba[3::4] = ga_all[1::2]
    elif color_type == 0:
        max_val = (1 << bit_depth) - 1
        trns_gray: Optional[int] = None
        if trns_data is not None and len(trns_data) == 2:
            trns_gray = struct.unpack(">H", trns_data)[0] & max_val
        if bit_depth == 8 and trns_gray is None:
            g_all = b"".join(rows)
            rgba[0::4] = g_all
            rgba[1::4] = g_all
            rgba[2::4] = g_all
            rgba[3::4] = b"\xff" * (width * height)
        else:
            mask = max_val
            for scan in rows:
                for x in range(width):
                    if bit_depth == 8:
                        sample = scan[x]
                    else:
                        bit_pos = x * bit_depth
                        byte_val = scan[bit_pos >> 3]
                        shift = 8 - bit_depth - (bit_pos & 7)
                        sample = (byte_val >> shift) & mask
                    g = (sample * 255) // max_val
                    a = 0 if (trns_gray is not None and sample == trns_gray) else 255
                    rgba[out_pos] = g
                    rgba[out_pos + 1] = g
                    rgba[out_pos + 2] = g
                    rgba[out_pos + 3] = a
                    out_pos += 4
    elif color_type == 3:
        if plte_data is None or len(plte_data) < 3 or len(plte_data) % 3 != 0:
            raise RenderError("invalid_png", "Indexed PNG is missing a valid PLTE chunk.")
        palette_len = len(plte_data) // 3
        palette: List[Tuple[int, int, int, int]] = []
        for idx in range(palette_len):
            r = plte_data[idx * 3]
            g = plte_data[idx * 3 + 1]
            b = plte_data[idx * 3 + 2]
            a = trns_data[idx] if (trns_data is not None and idx < len(trns_data)) else 255
            palette.append((r, g, b, a))
        mask = (1 << bit_depth) - 1
        for scan in rows:
            for x in range(width):
                if bit_depth == 8:
                    p_idx = scan[x]
                else:
                    bit_pos = x * bit_depth
                    byte_val = scan[bit_pos >> 3]
                    shift = 8 - bit_depth - (bit_pos & 7)
                    p_idx = (byte_val >> shift) & mask
                if p_idx >= palette_len:
                    raise RenderError("invalid_png", "Indexed PNG pixel references out-of-range PLTE entry.")
                r, g, b, a = palette[p_idx]
                rgba[out_pos] = r
                rgba[out_pos + 1] = g
                rgba[out_pos + 2] = b
                rgba[out_pos + 3] = a
                out_pos += 4

    return width, height, bytes(rgba)


def _crop_and_scale_rgba(
    width: int,
    height: int,
    rgba: bytes,
    crop: Optional[Tuple[int, int, int, int]],
    scale: int,
) -> Tuple[int, int, bytes]:
    if crop is not None:
        x, y, w, h = crop
        if x + w > width or y + h > height:
            raise RenderError(
                "crop_out_of_bounds",
                f"Crop ({x},{y},{w},{h}) exceeds image bounds ({width}x{height}).",
                {"width": width, "height": height, "crop": [x, y, w, h]},
            )
    else:
        x, y, w, h = 0, 0, width, height

    out_w = w * scale
    out_h = h * scale
    if out_w * out_h > MAX_IMAGE_PIXELS:
        raise RenderError(
            "image_dimensions_too_large",
            f"Scaled dimensions {out_w}x{out_h} exceed pixel cap ({MAX_IMAGE_PIXELS}).",
            {"width": out_w, "height": out_h, "max_pixels": MAX_IMAGE_PIXELS},
        )

    if x == 0 and y == 0 and w == width and h == height and scale == 1:
        return width, height, rgba

    out = bytearray(out_w * out_h * 4)
    src_stride = width * 4
    dst_pos = 0
    for row_idx in range(y, y + h):
        row_start = row_idx * src_stride + x * 4
        row_slice = rgba[row_start : row_start + w * 4]
        if scale == 1:
            out[dst_pos : dst_pos + w * 4] = row_slice
            dst_pos += w * 4
        else:
            scaled_row = bytearray(out_w * 4)
            s_pos = 0
            for col in range(w):
                pix = row_slice[col * 4 : col * 4 + 4]
                for _ in range(scale):
                    scaled_row[s_pos : s_pos + 4] = pix
                    s_pos += 4
            for _ in range(scale):
                out[dst_pos : dst_pos + out_w * 4] = scaled_row
                dst_pos += out_w * 4
    return out_w, out_h, bytes(out)


def _encode_clean_png_from_rgba(width: int, height: int, rgba: bytes) -> bytes:
    """Encode clean ancillary-chunk-free PNG (IHDR + IDAT + IEND only)."""
    all_opaque = rgba[3::4] == (b"\xff" * (width * height))

    raw = bytearray()
    if all_opaque:
        color_type = 2
        rgb = bytearray(width * height * 3)
        rgb[0::3] = rgba[0::4]
        rgb[1::3] = rgba[1::4]
        rgb[2::3] = rgba[2::4]
        row_bytes = width * 3
        for y in range(height):
            raw.append(0)
            row_start = y * row_bytes
            raw.extend(rgb[row_start : row_start + row_bytes])
    else:
        color_type = 6
        row_bytes = width * 4
        for y in range(height):
            raw.append(0)
            row_start = y * row_bytes
            raw.extend(rgba[row_start : row_start + row_bytes])

    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    compressed = zlib.compress(bytes(raw), level=6)
    return PNG_SIG + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", compressed) + _png_chunk(b"IEND", b"")


def _pixel_sha256(width: int, height: int, rgba: bytes) -> str:
    hasher = hashlib.sha256()
    hasher.update(struct.pack(">II", width, height))
    hasher.update(rgba)
    return hasher.hexdigest()


def _convert_to_png_via_ffmpeg(ffmpeg_bin: str, src_path: Path) -> Optional[bytes]:
    with tempfile.TemporaryDirectory(prefix="qr-ff-") as tmp_dir:
        out_path = Path(tmp_dir) / "decoded.png"
        cmd = [
            ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-xerror",
            "-i",
            str(src_path),
            "-map_metadata",
            "-1",
            "-pix_fmt",
            "rgba",
            "-frames:v",
            "1",
            str(out_path),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return None
        if proc.returncode != 0 or not out_path.is_file():
            return None
        if out_path.stat().st_size > MAX_INPUT_FILE_BYTES:
            return None
        return out_path.read_bytes()


def _convert_to_png_via_sips(sips_bin: str, src_path: Path) -> Optional[bytes]:
    with tempfile.TemporaryDirectory(prefix="qr-sips-") as tmp_dir:
        out_path = Path(tmp_dir) / "decoded.png"
        cmd = [sips_bin, "-s", "format", "png", str(src_path), "--out", str(out_path)]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return None
        if proc.returncode != 0 or not out_path.is_file():
            return None
        if out_path.stat().st_size > MAX_INPUT_FILE_BYTES:
            return None
        return out_path.read_bytes()


def _decode_image_to_rgba(
    src_path: Path, src_bytes: bytes, img_fmt: str
) -> Tuple[int, int, bytes, str]:
    """Decode any supported image to canonical RGBA; standard PNGs ALWAYS use deterministic stdlib decode."""
    if img_fmt == "png":
        try:
            w, h, rgba = _stdlib_decode_png_rgba(src_bytes)
            return w, h, rgba, "stdlib-png"
        except RenderError as stdlib_err:
            if stdlib_err.code != "unsupported_png_mode":
                raise
            ffmpeg_bin = shutil.which("ffmpeg")
            if ffmpeg_bin:
                converted = _convert_to_png_via_ffmpeg(ffmpeg_bin, src_path)
                if converted:
                    w, h, rgba = _stdlib_decode_png_rgba(converted)
                    return w, h, rgba, "ffmpeg+stdlib-png"
            sips_bin = shutil.which("sips") if sys.platform == "darwin" else None
            if sips_bin:
                converted = _convert_to_png_via_sips(sips_bin, src_path)
                if converted:
                    w, h, rgba = _stdlib_decode_png_rgba(converted)
                    return w, h, rgba, "sips+stdlib-png"
            raise stdlib_err

    # Non-PNG (JPEG/WebP): chained ffmpeg -> macOS sips conversion into pure-stdlib PNG pipeline
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        converted = _convert_to_png_via_ffmpeg(ffmpeg_bin, src_path)
        if converted:
            w, h, rgba = _stdlib_decode_png_rgba(converted)
            return w, h, rgba, "ffmpeg+stdlib-png"
    sips_bin = shutil.which("sips") if sys.platform == "darwin" else None
    if sips_bin:
        converted = _convert_to_png_via_sips(sips_bin, src_path)
        if converted:
            w, h, rgba = _stdlib_decode_png_rgba(converted)
            return w, h, rgba, "sips+stdlib-png"
    raise RenderError(
        "missing_image_tool",
        f"Decoding {img_fmt.upper()} inputs requires ffmpeg (or sips on macOS).",
    )


def _preflight_output_targets(output_dir: Path, targets: Sequence[Path]) -> None:
    """Reject symlinks, existing directories, or path escapes before writing anything."""
    resolved_root = output_dir.resolve()
    for target in targets:
        if target.is_symlink():
            raise RenderError("symlink_violation", f"Refusing to overwrite symlinked output: {target}")
        if target.exists():
            if target.is_dir():
                raise RenderError(
                    "invalid_output_target",
                    f"Output target path is an existing directory: {target}",
                    {"path": str(target)},
                )
            if not target.is_file():
                raise RenderError(
                    "invalid_output_target",
                    f"Output target path is not a regular file: {target}",
                    {"path": str(target)},
                )
        resolved_target = target.resolve()
        if not resolved_target.is_relative_to(resolved_root):
            raise RenderError("path_traversal", "Resolved output path escapes output directory.")


def _stage_and_commit_files(output_dir: Path, items: List[Tuple[Path, bytes]]) -> None:
    """Preflight, stage temps + prior backups, commit atomically, and roll back cleanly on failure."""
    _preflight_output_targets(output_dir, [target for target, _ in items])

    staged: List[Tuple[Path, Path]] = []
    backups: Dict[Path, Path] = {}
    committed: List[Path] = []
    try:
        # 1. Stage all new files
        for target, payload in items:
            fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", suffix=target.suffix, dir=str(output_dir))
            tmp_path = Path(tmp_name)
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            staged.append((tmp_path, target))

        # 2. Snapshot backups of any pre-existing regular target files
        for target, _ in items:
            if target.exists() and target.is_file() and not target.is_symlink():
                prior_bytes = target.read_bytes()
                b_fd, b_name = tempfile.mkstemp(
                    prefix=f".backup-{target.stem}-", suffix=target.suffix, dir=str(output_dir)
                )
                b_path = Path(b_name)
                os.fchmod(b_fd, 0o600)
                with os.fdopen(b_fd, "wb") as handle:
                    handle.write(prior_bytes)
                    handle.flush()
                    os.fsync(handle.fileno())
                backups[target] = b_path

        # 3. Re-verify targets immediately before commit
        _preflight_output_targets(output_dir, [target for _, target in staged])

        # 4. Commit all targets with rollback on any error
        for tmp_path, target in staged:
            os.replace(str(tmp_path), str(target))
            committed.append(target)

        # 5. Clean up backups on complete success
        for b_path in backups.values():
            try:
                if b_path.exists():
                    b_path.unlink()
            except OSError:
                pass
    except Exception as exc:
        # Transactional rollback: restore prior files or delete newly published orphans.
        # NEVER unlink a backup copy whose restore rename failed!
        preserved_backups: List[str] = []
        failed_restores: List[Dict[str, str]] = []
        failed_cleanups: List[str] = []

        for target in reversed(committed):
            if target in backups and backups[target].exists():
                b_path = backups[target]
                try:
                    os.replace(str(b_path), str(target))
                except OSError as restore_exc:
                    preserved_backups.append(str(b_path))
                    failed_restores.append(
                        {
                            "target": str(target),
                            "backup_path": str(b_path),
                            "error": type(restore_exc).__name__,
                        }
                    )
            else:
                try:
                    if target.exists() and not target.is_dir():
                        target.unlink()
                except OSError:
                    failed_cleanups.append(str(target))

        for tmp_path, _ in staged:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass

        preserved_set = set(preserved_backups)
        for b_path in backups.values():
            if str(b_path) in preserved_set:
                continue
            try:
                if b_path.exists():
                    b_path.unlink()
            except OSError:
                pass

        if isinstance(exc, RenderError):
            raise
        if failed_restores or failed_cleanups:
            details: Dict[str, Any] = {
                "rollback_succeeded": False,
                "preserved_backups": preserved_backups,
                "failed_restores": failed_restores,
            }
            if preserved_backups:
                details["preserved_backup_path"] = preserved_backups[0]
            if failed_cleanups:
                details["failed_cleanups"] = failed_cleanups
            raise RenderError(
                "publish_rollback_incomplete",
                (
                    f"Failed to publish QR card ({type(exc).__name__}) AND rollback restore failed; "
                    f"preserved prior backup(s) at {', '.join(preserved_backups) or 'none'} for manual recovery."
                ),
                details,
            ) from exc
        raise RenderError(
            "publish_failed",
            f"Failed to atomically publish QR card ({type(exc).__name__}); restored all prior targets cleanly.",
            {"rollback_succeeded": True},
        ) from exc


def _sanitize_directive_title(title: str) -> str:
    cleaned = re.sub(r'["{}\r\n]+', " ", title).strip()
    return cleaned or "Payment QR Code"


def build_orca_html(png_filename: str, metadata: Dict[str, Optional[str]]) -> bytes:
    """Render an Orca-compliant standalone HTML card (no scripts, no CDN, no base64)."""
    provider_name = html.escape(metadata.get("provider_name") or "API Provider Top-Up", quote=True)
    payment_method = html.escape(metadata.get("payment_method") or "Mobile QR Payment", quote=True)
    safe_img = html.escape(png_filename, quote=True)

    rows_spec = [
        ("Account", metadata.get("account")),
        ("Current Balance", metadata.get("current_balance")),
        ("Credit Amount", metadata.get("credit_amount")),
        ("Payable Amount", metadata.get("payable_amount")),
        ("Payment Method", metadata.get("payment_method")),
        ("Fee Note", metadata.get("fee_note")),
        ("Generated At", metadata.get("generated_at")),
    ]
    rows_html_parts: List[str] = []
    for label, value in rows_spec:
        if value:
            rows_html_parts.append(
                f'<tr><th>{html.escape(label, quote=True)}</th>'
                f'<td>{html.escape(value, quote=True)}</td></tr>'
            )
    rows_html = "\n          ".join(rows_html_parts)

    doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{provider_name} — {payment_method}</title>
  <style>
    * {{ box-sizing: border-box; }}
    html, body {{
      margin: 0;
      padding: 0;
      background: var(--background, #ffffff);
      color: var(--foreground, #171717);
      font-family: var(--font-sans, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif);
      line-height: 1.5;
    }}
    .topup-layout {{
      display: grid;
      grid-template-columns: minmax(200px, 260px) minmax(240px, 1fr);
      gap: 20px;
      align-items: start;
    }}
    @media (max-width: 600px) {{
      .topup-layout {{ grid-template-columns: 1fr; }}
    }}
    .qr-panel {{
      background: var(--card, #f8fafc);
      color: var(--card-foreground, #171717);
      border: 1px solid var(--border, #e4e4e7);
      border-radius: var(--radius, 10px);
      padding: 16px;
      text-align: center;
    }}
    .qr-frame {{
      background: #ffffff;
      border-radius: 8px;
      padding: 12px;
      display: inline-block;
      border: 1px solid #e4e4e7;
    }}
    .qr-frame img {{
      display: block;
      width: 200px;
      height: auto;
      image-rendering: pixelated;
    }}
    .qr-caption {{
      margin: 10px 0 0;
      font-size: 12px;
      color: var(--muted-foreground, #52525b);
    }}
    .meta-panel {{
      background: var(--card, #f8fafc);
      color: var(--card-foreground, #171717);
      border: 1px solid var(--border, #e4e4e7);
      border-radius: var(--radius, 10px);
      padding: 16px;
    }}
    .header-row {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-bottom: 12px;
    }}
    h1 {{
      margin: 0;
      font-size: 16px;
      font-weight: 600;
    }}
    .badge {{
      display: inline-block;
      padding: 2px 8px;
      font-size: 12px;
      font-weight: 500;
      border-radius: 999px;
      background: var(--secondary, #f4f4f5);
      color: var(--secondary-foreground, #18181b);
      border: 1px solid var(--border, #e4e4e7);
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 13px;
    }}
    th, td {{
      padding: 7px 6px;
      text-align: left;
      border-top: 1px solid var(--border, #e4e4e7);
      vertical-align: top;
      word-break: break-word;
    }}
    th {{
      width: 38%;
      color: var(--muted-foreground, #52525b);
      font-weight: 500;
    }}
    td {{
      font-family: var(--font-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
      font-size: 12.5px;
    }}
    .notice {{
      margin: 12px 0 0;
      font-size: 12px;
      color: var(--muted-foreground, #52525b);
    }}
  </style>
</head>
<body>
  <div class="topup-layout">
    <div class="qr-panel">
      <div class="qr-frame">
        <img src="{safe_img}" alt="Payment QR code for {provider_name}">
      </div>
      <p class="qr-caption">Scan with your mobile payment app to complete top-up.</p>
    </div>
    <div class="meta-panel">
      <div class="header-row">
        <h1>{provider_name}</h1>
        <span class="badge">{payment_method}</span>
      </div>
      <table>
        <tbody>
          {rows_html}
        </tbody>
      </table>
      <p class="notice">Reply after payment completes so balance arrival and post-top-up recovery can be verified.</p>
    </div>
  </div>
</body>
</html>
"""
    encoded = doc.encode("utf-8")
    if len(encoded) > MAX_ORCA_HTML_BYTES:
        raise RenderError(
            "html_too_large",
            f"Rendered HTML exceeds {MAX_ORCA_HTML_BYTES} bytes ({len(encoded)}).",
        )
    return encoded


class _JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        raise RenderError("invalid_argument", message)


def build_parser() -> argparse.ArgumentParser:
    parser = _JsonArgumentParser(
        prog="render_qr_card.py",
        description="Decode, crop, pixel-hash, and render a mobile payment QR card.",
    )
    parser.add_argument("--screenshot", required=True, help="Input PNG/JPEG/WebP screenshot path.")
    parser.add_argument(
        "--output-dir",
        help="Output directory (defaults to ORCA_CHAT_SCRATCH_DIR when set).",
    )
    parser.add_argument("--name", required=True, help="Safe output basename slug (a-z0-9._-, max 80 chars).")
    parser.add_argument("--crop", help="Optional crop region 'x,y,w,h'.")
    parser.add_argument("--scale", type=int, default=1, help="Integer upscale factor 1..4 (default 1).")
    parser.add_argument(
        "--previous-qr",
        help="Optional prior QR image path; exits 2 if normalized pixel_sha256 matches.",
    )
    parser.add_argument("--provider-name", help="Provider display name.")
    parser.add_argument(
        "--account",
        help="Non-secret account identifier (omit or pass --mask-account for shareable cards).",
    )
    parser.add_argument(
        "--mask-account",
        action="store_true",
        help="Mask --account (e.g. u***r@example.com) before embedding in HTML.",
    )
    parser.add_argument("--current-balance", help="Observed balance before top-up.")
    parser.add_argument("--credit-amount", help="Target credit amount to add.")
    parser.add_argument("--payable-amount", help="Checkout payable amount including fees.")
    parser.add_argument("--fee-note", help="Channel fee comparison note.")
    parser.add_argument("--payment-method", help="Selected payment channel label (e.g. WeChat Pay QR).")
    parser.add_argument("--generated-at", help="Generation timestamp (defaults to UTC ISO-8601).")
    parser.add_argument(
        "--emit-orca-html",
        action="store_true",
        help="Also emit <name>.html (<= 512 KB, PNG <= 8 MB) and an ::orca-visual directive.",
    )
    return parser


def run(args: argparse.Namespace) -> int:
    name = validate_name(args.name)
    if args.scale < 1 or args.scale > 4:
        raise RenderError("invalid_scale", "--scale must be an integer between 1 and 4.", {"scale": args.scale})

    crop: Optional[Tuple[int, int, int, int]] = parse_crop(args.crop) if args.crop else None

    out_dir_raw = args.output_dir or os.environ.get("ORCA_CHAT_SCRATCH_DIR")
    if not out_dir_raw or not out_dir_raw.strip():
        raise RenderError(
            "missing_output_dir",
            "Specify --output-dir or set ORCA_CHAT_SCRATCH_DIR.",
        )
    output_dir = Path(os.path.expanduser(out_dir_raw.strip()))
    if output_dir.is_symlink():
        raise RenderError("symlink_violation", f"Refusing symlinked --output-dir: {output_dir}")
    if output_dir.exists() and not output_dir.is_dir():
        raise RenderError("invalid_output_dir", f"--output-dir is not a directory: {output_dir}")

    # Preflight existing target paths early (before heavy decoding)
    png_filename = f"{name}.png"
    out_png = output_dir / png_filename
    html_filename: Optional[str] = f"{name}.html" if args.emit_orca_html else None
    html_path: Optional[Path] = (output_dir / html_filename) if html_filename else None
    if output_dir.exists():
        preflight_targets = [out_png] + ([html_path] if html_path else [])
        _preflight_output_targets(output_dir, preflight_targets)

    src_path = Path(os.path.expanduser(args.screenshot))
    _ensure_regular_input_bounded(src_path, "--screenshot")
    src_bytes = src_path.read_bytes()
    img_fmt = detect_image_format(src_bytes[:16])
    if img_fmt is None:
        raise RenderError(
            "invalid_image_format",
            "Input --screenshot must have valid PNG, JPEG, or WebP magic bytes.",
        )

    # Check raw metadata for secrets BEFORE masking or rendering
    generated_at = args.generated_at or datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    raw_metadata: Dict[str, Optional[str]] = {
        "provider_name": args.provider_name,
        "account": args.account,
        "current_balance": args.current_balance,
        "credit_amount": args.credit_amount,
        "payable_amount": args.payable_amount,
        "fee_note": args.fee_note,
        "payment_method": args.payment_method,
        "generated_at": generated_at,
    }
    check_metadata_for_secrets(raw_metadata)

    display_metadata = dict(raw_metadata)
    if args.mask_account and display_metadata.get("account"):
        display_metadata["account"] = mask_account_identifier(display_metadata["account"] or "")

    # Decode previous QR pixels first (if provided)
    prev_file_hash: Optional[str] = None
    prev_pixel_hash: Optional[str] = None
    if args.previous_qr:
        prev_path = Path(os.path.expanduser(args.previous_qr))
        _ensure_regular_input_bounded(prev_path, "--previous-qr")
        prev_bytes = prev_path.read_bytes()
        prev_fmt = detect_image_format(prev_bytes[:16])
        if prev_fmt is None:
            raise RenderError("invalid_image_format", "--previous-qr must be a valid PNG, JPEG, or WebP image.")
        prev_file_hash = hashlib.sha256(prev_bytes).hexdigest()
        pw, ph, p_rgba, _ = _decode_image_to_rgba(prev_path, prev_bytes, prev_fmt)
        prev_pixel_hash = _pixel_sha256(pw, ph, p_rgba)

    # Single canonical pure-stdlib PNG crop/scale/encode pipeline (zero cross-backend pixel drift!)
    src_w, src_h, src_rgba, decode_backend = _decode_image_to_rgba(src_path, src_bytes, img_fmt)
    out_w, out_h, out_rgba = _crop_and_scale_rgba(src_w, src_h, src_rgba, crop, args.scale)
    out_png_bytes = _encode_clean_png_from_rgba(out_w, out_h, out_rgba)
    crop_backend = "stdlib-png-clean" if (crop is None and args.scale == 1 and decode_backend == "stdlib-png") else decode_backend

    file_sha256 = hashlib.sha256(out_png_bytes).hexdigest()
    px_sha256 = _pixel_sha256(out_w, out_h, out_rgba)

    if prev_pixel_hash is not None and px_sha256 == prev_pixel_hash:
        raise RenderError(
            "duplicate_qr_pixels",
            "Rendered QR has identical pixel content to --previous-qr; create a fresh payment order instead of reusing a stale QR.",
            {"pixel_sha256": px_sha256, "file_sha256": file_sha256},
        )

    items_to_commit: List[Tuple[Path, bytes]] = [(out_png, out_png_bytes)]
    html_bytes_len: Optional[int] = None
    directive: Optional[str] = None

    if args.emit_orca_html and html_path is not None and html_filename is not None:
        if len(out_png_bytes) > MAX_ORCA_IMAGE_BYTES:
            raise RenderError(
                "image_too_large",
                f"Rendered PNG ({len(out_png_bytes)} bytes) exceeds Orca's 8 MB ({MAX_ORCA_IMAGE_BYTES} bytes) local-image limit.",
                {"png_bytes": len(out_png_bytes), "max_bytes": MAX_ORCA_IMAGE_BYTES},
            )
        html_bytes = build_orca_html(png_filename, display_metadata)
        html_bytes_len = len(html_bytes)
        items_to_commit.append((html_path, html_bytes))
        title_text = _sanitize_directive_title(
            f"{display_metadata.get('provider_name') or 'API Top-Up'} — {display_metadata.get('payment_method') or 'Payment QR'}"
        )
        directive = f'::orca-visual{{file="{html_filename}" title="{title_text}"}}'

    output_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
    _stage_and_commit_files(output_dir, items_to_commit)

    print(
        json.dumps(
            {
                "status": "ok",
                "qr_png_path": str(out_png),
                "qr_png_filename": png_filename,
                "png_bytes": len(out_png_bytes),
                "qr_sha256": file_sha256,
                "file_sha256": file_sha256,
                "pixel_sha256": px_sha256,
                "dimensions": [out_w, out_h],
                "crop_backend": crop_backend,
                "previous_qr_checked": prev_pixel_hash is not None,
                "previous_qr_file_distinct": (prev_file_hash != file_sha256) if prev_file_hash is not None else None,
                "previous_qr_distinct": (prev_pixel_hash != px_sha256) if prev_pixel_hash is not None else None,
                "html_path": str(html_path) if html_path else None,
                "html_filename": html_filename,
                "html_bytes": html_bytes_len,
                "orca_visual_directive": directive,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        return run(args)
    except RenderError as exc:
        err: Dict[str, Any] = {
            "status": "error",
            "error": exc.code,
            "message": exc.message,
        }
        if "rollback_succeeded" in exc.details:
            err["rollback_succeeded"] = exc.details["rollback_succeeded"]
        if "preserved_backup_path" in exc.details:
            err["preserved_backup_path"] = exc.details["preserved_backup_path"]
        if exc.details:
            err["details"] = exc.details
        print(json.dumps(err, indent=2, ensure_ascii=False), file=sys.stderr)
        return 2
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    except Exception as exc:
        print(
            json.dumps(
                {
                    "status": "error",
                    "error": "unexpected_error",
                    "message": f"Unexpected internal error ({type(exc).__name__}).",
                },
                indent=2,
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
