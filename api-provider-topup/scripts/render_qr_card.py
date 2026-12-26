#!/usr/bin/env python3
"""Crop, verify, and render a mobile payment QR code card (Python 3.9+ stdlib).

Features:
- Validates input screenshot magic bytes (PNG/JPEG/WebP) and rejects symlinks.
- Enforces strict output slug validation and output-directory containment.
- Crops and nearest-neighbor scales QR regions via ffmpeg -> macOS sips ->
  pure-stdlib 8-bit PNG fallback (zero third-party pip dependencies).
- Computes SHA-256 and fails closed (exit 2) when --previous-qr matches the
  newly rendered QR hash (prevents re-sending stale/expired QR images).
- Scans metadata fields with the Anti-Secret Gate before writing any output.
- Optionally emits an Orca-compliant inline HTML card (< 512 KB, no CDN, no
  <script>, no base64, relative <img src>, theme variables with fallbacks, all
  fields HTML-escaped) plus the exact `::orca-visual{...}` directive.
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

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
PNG_SIG = b"\x89PNG\r\n\x1a\n"
MAX_ORCA_HTML_BYTES = 512 * 1024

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
            "Output --name must match ^[a-z0-9][a-z0-9._-]{0,63}$ without '..'.",
            {"name": name},
        )
    return name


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


def _ensure_regular_input(path: Path, label: str) -> None:
    if path.is_symlink():
        raise RenderError("symlink_violation", f"Refusing symlinked {label}: {path}", {"path": str(path)})
    if not path.exists() or not path.is_file():
        raise RenderError("missing_input", f"{label} not found or not a regular file: {path}", {"path": str(path)})
    if not os.access(str(path), os.R_OK):
        raise RenderError("unreadable_input", f"{label} is not readable: {path}", {"path": str(path)})


def _png_dimensions(data: bytes) -> Optional[Tuple[int, int]]:
    if len(data) < 24 or not data.startswith(PNG_SIG) or data[12:16] != b"IHDR":
        return None
    w, h = struct.unpack(">II", data[16:24])
    return w, h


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


def _stdlib_crop_and_scale_png(
    src_bytes: bytes, crop: Optional[Tuple[int, int, int, int]], scale: int
) -> bytes:
    """Pure-stdlib 8-bit non-interlaced PNG crop + nearest-neighbor scale."""
    if not src_bytes.startswith(PNG_SIG):
        raise RenderError("unsupported_format", "Pure-stdlib crop supports PNG inputs only.")

    pos = 8
    ihdr_data: Optional[bytes] = None
    idat_parts: List[bytes] = []
    while pos + 8 <= len(src_bytes):
        length, ctype = struct.unpack(">I4s", src_bytes[pos : pos + 8])
        pos += 8
        chunk_data = src_bytes[pos : pos + length]
        pos += length + 4  # skip CRC
        if ctype == b"IHDR":
            ihdr_data = chunk_data
        elif ctype == b"IDAT":
            idat_parts.append(chunk_data)
        elif ctype == b"IEND":
            break

    if ihdr_data is None or len(ihdr_data) != 13 or not idat_parts:
        raise RenderError("invalid_png", "PNG is missing valid IHDR or IDAT chunks.")

    width, height, bit_depth, color_type, compression, filter_method, interlace = struct.unpack(
        ">IIBBBBB", ihdr_data
    )
    channels_map = {0: 1, 2: 3, 4: 2, 6: 4}
    if bit_depth != 8 or color_type not in channels_map or compression != 0 or filter_method != 0 or interlace != 0:
        raise RenderError(
            "unsupported_png_mode",
            "Pure-stdlib crop supports 8-bit non-interlaced Gray/RGB/GrayA/RGBA PNGs; install ffmpeg for other modes.",
        )

    bpp = channels_map[color_type]
    stride = width * bpp
    try:
        raw = zlib.decompress(b"".join(idat_parts))
    except zlib.error as exc:
        raise RenderError("invalid_png", f"Failed to decompress PNG IDAT: {exc}") from exc

    expected_len = height * (stride + 1)
    if len(raw) < expected_len:
        raise RenderError("invalid_png", "PNG image data is truncated.")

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
            for i in range(bpp, stride):
                scan[i] = (scan[i] + scan[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                scan[i] = (scan[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = scan[i - bpp] if i >= bpp else 0
                up = prev[i]
                scan[i] = (scan[i] + ((left + up) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = scan[i - bpp] if i >= bpp else 0
                up = prev[i]
                up_left = prev[i - bpp] if i >= bpp else 0
                scan[i] = (scan[i] + _paeth_predictor(left, up, up_left)) & 0xFF
        else:
            raise RenderError("invalid_png", f"Unknown PNG scanline filter type: {ftype}")
        rows.append(scan)
        prev = scan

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
    out_raw = bytearray()
    for row_idx in range(y, y + h):
        src_row = rows[row_idx]
        if scale == 1:
            sliced = bytes(src_row[x * bpp : (x + w) * bpp])
            out_raw.append(0)
            out_raw.extend(sliced)
        else:
            scaled_row = bytearray()
            for col in range(x, x + w):
                pixel = src_row[col * bpp : (col + 1) * bpp]
                scaled_row.extend(pixel * scale)
            for _ in range(scale):
                out_raw.append(0)
                out_raw.extend(scaled_row)

    new_ihdr = struct.pack(">IIBBBBB", out_w, out_h, 8, color_type, 0, 0, 0)
    compressed = zlib.compress(bytes(out_raw), level=6)
    return PNG_SIG + _png_chunk(b"IHDR", new_ihdr) + _png_chunk(b"IDAT", compressed) + _png_chunk(b"IEND", b"")


def _crop_via_ffmpeg(
    ffmpeg_bin: str,
    src_path: Path,
    dst_path: Path,
    crop: Optional[Tuple[int, int, int, int]],
    scale: int,
) -> None:
    filters: List[str] = []
    if crop is not None:
        x, y, w, h = crop
        filters.append(f"crop={w}:{h}:{x}:{y}")
    if scale > 1:
        filters.append(f"scale=iw*{scale}:ih*{scale}:flags=neighbor")
    cmd = [ffmpeg_bin, "-y", "-v", "error", "-i", str(src_path)]
    if filters:
        cmd.extend(["-vf", ",".join(filters)])
    cmd.extend(["-frames:v", "1", str(dst_path)])
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=60)
    if proc.returncode != 0 or not dst_path.is_file():
        raise RenderError(
            "crop_failed",
            f"ffmpeg image processing failed: {proc.stderr.strip() or 'unknown error'}",
        )


def _crop_via_sips(
    sips_bin: str,
    src_path: Path,
    dst_path: Path,
    crop: Optional[Tuple[int, int, int, int]],
    scale: int,
) -> None:
    cmd = [sips_bin]
    if crop is not None:
        x, y, w, h = crop
        cmd.extend(["--cropOffset", str(y), str(x), "-c", str(h), str(w)])
        if scale > 1:
            cmd.extend(["-z", str(h * scale), str(w * scale)])
    elif scale > 1:
        dims = _png_dimensions(src_path.read_bytes())
        if dims is None:
            raise RenderError("crop_failed", "sips scaling without --crop requires PNG dimensions or ffmpeg.")
        cmd.extend(["-z", str(dims[1] * scale), str(dims[0] * scale)])
    cmd.extend(["-s", "format", "png", str(src_path), "--out", str(dst_path)])
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=60)
    if proc.returncode != 0 or not dst_path.is_file():
        raise RenderError(
            "crop_failed",
            f"sips image processing failed: {proc.stderr.strip() or 'unknown error'}",
        )


def _atomic_write_bytes(target: Path, output_dir: Path, payload: bytes) -> None:
    if target.is_symlink():
        raise RenderError("symlink_violation", f"Refusing to overwrite symlinked output: {target}")
    resolved_root = output_dir.resolve()
    resolved_target = target.resolve()
    if not resolved_target.is_relative_to(resolved_root):
        raise RenderError("path_traversal", "Resolved output path escapes output directory.")
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", suffix=target.suffix, dir=str(output_dir))
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        if target.is_symlink():
            raise RenderError("symlink_violation", f"Refusing to overwrite symlinked output: {target}")
        os.replace(str(tmp_path), str(target))
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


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
        description="Crop, hash-check, and render a mobile payment QR card.",
    )
    parser.add_argument("--screenshot", required=True, help="Input PNG/JPEG/WebP screenshot path.")
    parser.add_argument(
        "--output-dir",
        help="Output directory (defaults to ORCA_CHAT_SCRATCH_DIR when set).",
    )
    parser.add_argument("--name", required=True, help="Safe output basename slug (a-z0-9._-).")
    parser.add_argument("--crop", help="Optional crop region 'x,y,w,h'.")
    parser.add_argument("--scale", type=int, default=1, help="Integer upscale factor 1..4 (default 1).")
    parser.add_argument(
        "--previous-qr",
        help="Optional prior QR PNG path; exits 2 if the new QR SHA-256 matches it.",
    )
    parser.add_argument("--provider-name", help="Provider display name.")
    parser.add_argument("--account", help="Non-secret account identifier.")
    parser.add_argument("--current-balance", help="Observed balance before top-up.")
    parser.add_argument("--credit-amount", help="Target credit amount to add.")
    parser.add_argument("--payable-amount", help="Checkout payable amount including fees.")
    parser.add_argument("--fee-note", help="Channel fee comparison note.")
    parser.add_argument("--payment-method", help="Selected payment channel label (e.g. WeChat Pay QR).")
    parser.add_argument("--generated-at", help="Generation timestamp (defaults to UTC ISO-8601).")
    parser.add_argument(
        "--emit-orca-html",
        action="store_true",
        help="Also emit <name>.html and an ::orca-visual directive.",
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

    src_path = Path(os.path.expanduser(args.screenshot))
    _ensure_regular_input(src_path, "--screenshot")
    src_bytes = src_path.read_bytes()
    img_fmt = detect_image_format(src_bytes[:16])
    if img_fmt is None:
        raise RenderError(
            "invalid_image_format",
            "Input --screenshot must have valid PNG, JPEG, or WebP magic bytes.",
        )

    prev_hash: Optional[str] = None
    if args.previous_qr:
        prev_path = Path(os.path.expanduser(args.previous_qr))
        _ensure_regular_input(prev_path, "--previous-qr")
        prev_hash = hashlib.sha256(prev_path.read_bytes()).hexdigest()

    generated_at = args.generated_at or datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    metadata: Dict[str, Optional[str]] = {
        "provider_name": args.provider_name,
        "account": args.account,
        "current_balance": args.current_balance,
        "credit_amount": args.credit_amount,
        "payable_amount": args.payable_amount,
        "fee_note": args.fee_note,
        "payment_method": args.payment_method,
        "generated_at": generated_at,
    }
    check_metadata_for_secrets(metadata)

    # Pre-validate crop bounds when PNG header is readable
    if crop is not None and img_fmt == "png":
        dims = _png_dimensions(src_bytes)
        if dims is not None:
            img_w, img_h = dims
            cx, cy, cw, ch = crop
            if cx + cw > img_w or cy + ch > img_h:
                raise RenderError(
                    "crop_out_of_bounds",
                    f"Crop ({cx},{cy},{cw},{ch}) exceeds screenshot dimensions ({img_w}x{img_h}).",
                    {"width": img_w, "height": img_h, "crop": [cx, cy, cw, ch]},
                )

    output_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
    png_filename = f"{name}.png"
    out_png = output_dir / png_filename
    if out_png.is_symlink():
        raise RenderError("symlink_violation", f"Refusing symlinked target PNG: {out_png}")

    # Produce output PNG bytes in an isolated temp stage before hashing & committing
    crop_backend = "copy"
    if crop is None and args.scale == 1 and img_fmt == "png":
        out_png_bytes = src_bytes
        crop_backend = "copy"
    else:
        ffmpeg_bin = shutil.which("ffmpeg")
        sips_bin = shutil.which("sips") if sys.platform == "darwin" else None
        if ffmpeg_bin:
            with tempfile.TemporaryDirectory(prefix="qr-crop-") as tmp_dir:
                staged_out = Path(tmp_dir) / "out.png"
                _crop_via_ffmpeg(ffmpeg_bin, src_path, staged_out, crop, args.scale)
                out_png_bytes = staged_out.read_bytes()
            crop_backend = "ffmpeg"
        elif sips_bin:
            with tempfile.TemporaryDirectory(prefix="qr-crop-") as tmp_dir:
                staged_out = Path(tmp_dir) / "out.png"
                _crop_via_sips(sips_bin, src_path, staged_out, crop, args.scale)
                out_png_bytes = staged_out.read_bytes()
            crop_backend = "sips"
        elif img_fmt == "png":
            out_png_bytes = _stdlib_crop_and_scale_png(src_bytes, crop, args.scale)
            crop_backend = "stdlib-png"
        else:
            raise RenderError(
                "missing_image_tool",
                f"Processing {img_fmt.upper()} inputs requires ffmpeg (or sips on macOS).",
            )

    qr_sha256 = hashlib.sha256(out_png_bytes).hexdigest()
    if prev_hash is not None and qr_sha256 == prev_hash:
        raise RenderError(
            "duplicate_qr_hash",
            "Rendered QR matches --previous-qr SHA-256; create a fresh payment order instead of reusing a stale QR.",
            {"qr_sha256": qr_sha256},
        )

    _atomic_write_bytes(out_png, output_dir, out_png_bytes)

    html_path: Optional[Path] = None
    html_filename: Optional[str] = None
    html_bytes_len: Optional[int] = None
    directive: Optional[str] = None

    if args.emit_orca_html:
        html_filename = f"{name}.html"
        html_path = output_dir / html_filename
        if html_path.is_symlink():
            raise RenderError("symlink_violation", f"Refusing symlinked target HTML: {html_path}")
        html_bytes = build_orca_html(png_filename, metadata)
        _atomic_write_bytes(html_path, output_dir, html_bytes)
        html_bytes_len = len(html_bytes)
        title_text = _sanitize_directive_title(
            f"{metadata.get('provider_name') or 'API Top-Up'} — {metadata.get('payment_method') or 'Payment QR'}"
        )
        directive = f'::orca-visual{{file="{html_filename}" title="{title_text}"}}'

    out_dims = _png_dimensions(out_png_bytes)
    print(
        json.dumps(
            {
                "status": "ok",
                "qr_png_path": str(out_png),
                "qr_png_filename": png_filename,
                "qr_sha256": qr_sha256,
                "dimensions": list(out_dims) if out_dims else None,
                "crop_backend": crop_backend,
                "previous_qr_checked": prev_hash is not None,
                "previous_qr_distinct": (prev_hash != qr_sha256) if prev_hash is not None else None,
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
                    "message": str(exc),
                },
                indent=2,
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
