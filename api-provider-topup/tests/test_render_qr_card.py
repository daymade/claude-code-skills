#!/usr/bin/env python3
"""Bidirectional adversarial tests for render_qr_card.py (Python 3.9+ stdlib)."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zlib
from pathlib import Path
from typing import Dict, List, Optional

SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPT = SKILL_DIR / "scripts" / "render_qr_card.py"


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def make_synthetic_png(
    width: int,
    height: int,
    seed: int = 0,
    filter_type: int = 0,
    extra_text_chunk: Optional[bytes] = None,
) -> bytes:
    """Create a deterministic 8-bit RGB PNG with optional tEXt chunk."""
    rows: List[bytes] = []
    for y in range(height):
        row = bytearray()
        for x in range(width):
            row.extend(((x * 7 + seed) & 0xFF, (y * 11 + seed) & 0xFF, ((x + y + seed) * 5) & 0xFF))
        rows.append(bytes(row))

    raw = bytearray()
    prev = bytes(width * 3)
    for row in rows:
        raw.append(filter_type)
        if filter_type == 0:
            raw.extend(row)
        elif filter_type == 1:
            out = bytearray(len(row))
            for i in range(len(row)):
                left = row[i - 3] if i >= 3 else 0
                out[i] = (row[i] - left) & 0xFF
            raw.extend(out)
        elif filter_type == 2:
            raw.extend(((row[i] - prev[i]) & 0xFF) for i in range(len(row)))
        elif filter_type == 3:
            out = bytearray(len(row))
            for i in range(len(row)):
                left = row[i - 3] if i >= 3 else 0
                up = prev[i]
                out[i] = (row[i] - ((left + up) >> 1)) & 0xFF
            raw.extend(out)
        elif filter_type == 4:
            out = bytearray(len(row))
            for i in range(len(row)):
                a = row[i - 3] if i >= 3 else 0
                b = prev[i]
                c = prev[i - 3] if i >= 3 else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                out[i] = (row[i] - pred) & 0xFF
            raw.extend(out)
        else:
            raw.extend(row)
        prev = row

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    chunks = [_png_chunk(b"IHDR", ihdr)]
    if extra_text_chunk is not None:
        chunks.append(_png_chunk(b"tEXt", extra_text_chunk))
    chunks.append(_png_chunk(b"IDAT", zlib.compress(bytes(raw))))
    chunks.append(_png_chunk(b"IEND", b""))
    return b"\x89PNG\r\n\x1a\n" + b"".join(chunks)


def make_indexed_png(width: int, height: int, bit_depth: int = 8) -> bytes:
    """Create a valid indexed-color (color_type=3) PNG with PLTE + tRNS."""
    plte = bytes([0, 0, 0, 255, 255, 255])  # 2 colors: black, white
    trns = bytes([255, 255])
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        if bit_depth == 8:
            for x in range(width):
                raw.append((x + y) & 1)
        elif bit_depth == 1:
            stride = (width + 7) // 8
            row = bytearray(stride)
            for x in range(width):
                if (x + y) & 1:
                    row[x >> 3] |= 1 << (7 - (x & 7))
            raw.extend(row)
    ihdr = struct.pack(">IIBBBBB", width, height, bit_depth, 3, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"PLTE", plte)
        + _png_chunk(b"tRNS", trns)
        + _png_chunk(b"IDAT", zlib.compress(bytes(raw)))
        + _png_chunk(b"IEND", b"")
    )


def make_oversized_png_over_8mb() -> bytes:
    """Construct a valid >8 MB PNG using incompressible bytes so re-encoding stays >8 MB."""
    width, height = 1800, 1600  # 1800*1600*3 = 8,640,000 bytes RGB
    buf = os.urandom(height * width * 3)
    raw_lines = bytearray()
    stride = width * 3
    for y in range(height):
        raw_lines.append(0)
        raw_lines.extend(buf[y * stride : (y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_lines), level=1)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def read_png_dims(path: Path) -> tuple:
    data = path.read_bytes()
    return struct.unpack(">II", data[16:24])


def run_render(
    args: List[str],
    extra_env: Optional[Dict[str, str]] = None,
    script_path: Path = SCRIPT,
) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(script_path), *args],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )


class TestRenderQrCard(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="topup-qr-test-")
        self.root = Path(self._tmp.name)
        self.out_dir = self.root / "out"
        self.out_dir.mkdir()
        self.shot_a = self.root / "shot_a.png"
        self.shot_b = self.root / "shot_b.png"
        self.shot_a.write_bytes(make_synthetic_png(60, 50, seed=1))
        self.shot_b.write_bytes(make_synthetic_png(60, 50, seed=99))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ── P1.7 & P1.3: Pixel-Normalized Duplicate Guard & Ancillary Chunk Strip ─

    def test_pixel_normalized_duplicate_rejects_comment_modified_qr_and_strips_text(self) -> None:
        shot_with_comment = self.root / "shot_a_commented.png"
        shot_with_comment.write_bytes(
            make_synthetic_png(60, 50, seed=1, extra_text_chunk=b"Comment\x00harmless-metadata-marker")
        )

        # First render strips ancillary tEXt chunk cleanly
        r1 = run_render(
            [
                "--screenshot",
                str(shot_with_comment),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "example-qr-01",
            ]
        )
        self.assertEqual(r1.returncode, 0, r1.stderr)
        d1 = json.loads(r1.stdout)
        out_png_1 = Path(d1["qr_png_path"])
        out_bytes = out_png_1.read_bytes()
        self.assertNotIn(b"tEXt", out_bytes)
        self.assertNotIn(b"harmless-metadata-marker", out_bytes)
        self.assertEqual(len(d1["pixel_sha256"]), 64)

        # P1.7 counterexample: same pixels with different PNG tEXt comment MUST be rejected!
        shot_other_comment = self.root / "shot_a_commented_2.png"
        shot_other_comment.write_bytes(
            make_synthetic_png(60, 50, seed=1, extra_text_chunk=b"Comment\x00different-comment")
        )
        r_dup = run_render(
            [
                "--screenshot",
                str(shot_other_comment),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "example-qr-dup",
                "--previous-qr",
                str(out_png_1),
            ]
        )
        self.assertEqual(r_dup.returncode, 2)
        self.assertEqual(json.loads(r_dup.stderr)["error"], "duplicate_qr_pixels")
        self.assertFalse((self.out_dir / "example-qr-dup.png").exists())

        # Distinct pixels MUST pass
        r_new = run_render(
            [
                "--screenshot",
                str(self.shot_b),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "example-qr-02",
                "--previous-qr",
                str(out_png_1),
            ]
        )
        self.assertEqual(r_new.returncode, 0, r_new.stderr)
        self.assertTrue(json.loads(r_new.stdout)["previous_qr_distinct"])

    # ── P1.8: Truncated PNG, >8 MB Orca Budget, Atomic Commit-Last (No Orphan PNG)

    def test_truncated_png_oversized_orca_image_and_no_orphan_on_html_too_large(self) -> None:
        # P1.8 counterexample 1: 33-byte header-only PNG (signature + IHDR, no IDAT/IEND)
        truncated = self.root / "header_only.png"
        ihdr = struct.pack(">IIBBBBB", 174, 174, 8, 2, 0, 0, 0)
        truncated.write_bytes(b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr))
        r_trunc = run_render(
            [
                "--screenshot",
                str(truncated),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "trunc-out",
                "--emit-orca-html",
            ]
        )
        self.assertEqual(r_trunc.returncode, 2)
        self.assertEqual(json.loads(r_trunc.stderr)["error"], "invalid_png")
        self.assertFalse((self.out_dir / "trunc-out.png").exists())
        self.assertFalse((self.out_dir / "trunc-out.html").exists())

        # P1.8 counterexample 2: HTML > 512 KB must leave ZERO orphan PNG!
        # Keep each individual argv string <= 90 KB so Linux MAX_ARG_STRLEN (128 KiB) is respected
        # while the combined rendered HTML exceeds 630 KB (> 512 KB Orca budget).
        chunk_90k = "A" * 90000
        r_html_big = run_render(
            [
                "--screenshot",
                str(self.shot_a),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "no-orphan-html",
                "--provider-name",
                chunk_90k,
                "--payment-method",
                chunk_90k,
                "--fee-note",
                chunk_90k,
                "--emit-orca-html",
            ]
        )
        self.assertEqual(r_html_big.returncode, 2)
        self.assertEqual(json.loads(r_html_big.stderr)["error"], "html_too_large")
        self.assertFalse((self.out_dir / "no-orphan-html.png").exists())
        self.assertFalse((self.out_dir / "no-orphan-html.html").exists())

        # P1.8 counterexample 3: > 8 MB PNG with --emit-orca-html rejected with zero files written
        big_png = self.root / "over_8mb.png"
        big_png.write_bytes(make_oversized_png_over_8mb())
        self.assertGreater(big_png.stat().st_size, 8 * 1024 * 1024)
        r_img_big = run_render(
            [
                "--screenshot",
                str(big_png),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "over-8mb-out",
                "--emit-orca-html",
            ]
        )
        self.assertEqual(r_img_big.returncode, 2)
        self.assertEqual(json.loads(r_img_big.stderr)["error"], "image_too_large")
        self.assertFalse((self.out_dir / "over-8mb-out.png").exists())
        self.assertFalse((self.out_dir / "over-8mb-out.html").exists())

    # ── P2.3 & P2.5: Exact 344x344 Crop, Indexed PNG (1-bit/8-bit), Chained Fallback

    def test_exact_crop_geometry_indexed_png_and_chained_ffmpeg_fallback(self) -> None:
        # P2.3 counterexample: 174x174 indexed PNG (both 8-bit and 1-bit like qrencode)
        # cropped with 1,1,172,172 --scale 2 MUST return exact 344x344 under PATH="" and default PATH
        for depth in (1, 8):
            idx_png = self.root / f"indexed_{depth}bit.png"
            idx_png.write_bytes(make_indexed_png(174, 174, bit_depth=depth))
            r_std = run_render(
                [
                    "--screenshot",
                    str(idx_png),
                    "--output-dir",
                    str(self.out_dir),
                    "--name",
                    f"idx-{depth}-std",
                    "--crop",
                    "1,1,172,172",
                    "--scale",
                    "2",
                ],
                extra_env={"PATH": ""},
            )
            self.assertEqual(r_std.returncode, 0, r_std.stderr)
            d_std = json.loads(r_std.stdout)
            self.assertEqual(d_std["crop_backend"], "stdlib-png")
            self.assertEqual(read_png_dims(Path(d_std["qr_png_path"])), (344, 344))

        # P2.5: Failing ffmpeg stub on PATH falls through cleanly to pure-stdlib PNG!
        fake_bin = self.root / "fake_bin"
        fake_bin.mkdir()
        fake_ffmpeg = fake_bin / "ffmpeg"
        fake_ffmpeg.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        os.chmod(fake_ffmpeg, 0o755)
        r_chain = run_render(
            [
                "--screenshot",
                str(self.shot_a),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "chained-fallback",
                "--crop",
                "5,5,20,16",
                "--scale",
                "2",
            ],
            extra_env={"PATH": str(fake_bin)},
        )
        self.assertEqual(r_chain.returncode, 0, r_chain.stderr)
        d_chain = json.loads(r_chain.stdout)
        self.assertEqual(d_chain["crop_backend"], "stdlib-png")
        self.assertEqual(read_png_dims(Path(d_chain["qr_png_path"])), (40, 32))

        # All 5 PNG scanline filters (0..4) decode cleanly under stdlib backend
        for ftype in (0, 1, 2, 3, 4):
            f_png = self.root / f"filt_{ftype}.png"
            f_png.write_bytes(make_synthetic_png(40, 30, seed=5 + ftype, filter_type=ftype))
            r_f = run_render(
                [
                    "--screenshot",
                    str(f_png),
                    "--output-dir",
                    str(self.out_dir),
                    "--name",
                    f"filt-out-{ftype}",
                    "--crop",
                    "4,4,16,12",
                    "--scale",
                    "2",
                ],
                extra_env={"PATH": ""},
            )
            self.assertEqual(r_f.returncode, 0, r_f.stderr)
            self.assertEqual(read_png_dims(Path(json.loads(r_f.stdout)["qr_png_path"])), (32, 24))

        # P2.3: macOS sips-only route (no ffmpeg on PATH) handles JPEG with --scale 2 and no crop
        if sys.platform == "darwin" and Path("/usr/bin/sips").is_file():
            jpg_src = self.root / "sample.jpg"
            conv = subprocess.run(
                ["/usr/bin/sips", "-s", "format", "jpeg", str(self.shot_a), "--out", str(jpg_src)],
                capture_output=True,
                text=True,
                check=False,
            )
            if conv.returncode == 0 and jpg_src.is_file():
                r_jpg = run_render(
                    [
                        "--screenshot",
                        str(jpg_src),
                        "--output-dir",
                        str(self.out_dir),
                        "--name",
                        "sips-jpg-scale2",
                        "--scale",
                        "2",
                    ],
                    extra_env={"PATH": "/usr/bin"},
                )
                self.assertEqual(r_jpg.returncode, 0, r_jpg.stderr)
                d_jpg = json.loads(r_jpg.stdout)
                self.assertEqual(d_jpg["crop_backend"], "sips+stdlib-png")
                self.assertEqual(read_png_dims(Path(d_jpg["qr_png_path"])), (120, 100))

    # ── XSS Escaping, --mask-account, 70-char Name, Secret Metadata & Symlinks

    def test_orca_html_xss_escaping_mask_account_and_long_name(self) -> None:
        xss_payload = '<script>alert("xss")</script>'
        attr_break = '"><img src=x onerror=alert(1)>'
        long_name = ("a" * 64) + "-qr-01"  # 70 chars: fits 64-char provider slug + suffix!
        r = run_render(
            [
                "--screenshot",
                str(self.shot_a),
                "--name",
                long_name,
                "--provider-name",
                f"Provider {xss_payload}",
                "--account",
                "user@example.com",
                "--mask-account",
                "--current-balance",
                "$4.00",
                "--credit-amount",
                "$10.00",
                "--fee-note",
                f"0% fee {attr_break}",
                "--payment-method",
                "WeChat Pay QR",
                "--emit-orca-html",
            ],
            extra_env={"ORCA_CHAT_SCRATCH_DIR": str(self.out_dir)},
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        html_text = Path(data["html_path"]).read_text(encoding="utf-8")
        self.assertNotIn("<script>", html_text)
        self.assertNotIn("<img src=x", html_text)
        self.assertNotIn("data:image/", html_text)
        self.assertNotIn("user@example.com", html_text)
        self.assertIn("u***r@example.com", html_text)
        self.assertIn("&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;", html_text)
        self.assertTrue(data["orca_visual_directive"].startswith(f'::orca-visual{{file="{long_name}.html"'))

    def test_secret_metadata_userinfo_symlinks_traversal_and_distribution_spaces(self) -> None:
        syn_stripe = "cs_" + "live_" + "a1b2c3d4e5f6g7h8"
        syn_sk = "sk" + "-" + "live" + "A1b2C3d4E5f6G7h8I9j0"
        syn_bearer = "Bearer " + "tok_secret_987654321"

        # P1.3: embedded URL userinfo in metadata also rejected
        for flag, secret in (
            ("--fee-note", f"session {syn_stripe}"),
            ("--account", syn_sk),
            ("--provider-name", syn_bearer),
            ("--fee-note", "https://pay.example.invalid/checkout?token=abc123456"),
            ("--fee-note", "https://alice:pw@pay.example.invalid/checkout"),
        ):
            r = run_render(
                [
                    "--screenshot",
                    str(self.shot_a),
                    "--output-dir",
                    str(self.out_dir),
                    "--name",
                    "should-not-exist",
                    flag,
                    secret,
                ]
            )
            self.assertEqual(r.returncode, 2, f"secret should fail for {flag}")
            self.assertEqual(json.loads(r.stderr)["error"], "secret_in_metadata")
            self.assertFalse((self.out_dir / "should-not-exist.png").exists())

        # Path traversal & bad names
        for bad_name in ("../escape", "sub/name", "UPPER", "-bad", "a" * 81):
            r = run_render(
                [
                    "--screenshot",
                    str(self.shot_a),
                    "--output-dir",
                    str(self.out_dir),
                    f"--name={bad_name}",
                ]
            )
            self.assertEqual(r.returncode, 2)
            self.assertEqual(json.loads(r.stderr)["error"], "invalid_name")

        # Symlinked input / output dir / output file
        sym_shot = self.root / "sym_shot.png"
        sym_shot.symlink_to(self.shot_a)
        self.assertEqual(
            run_render(["--screenshot", str(sym_shot), "--output-dir", str(self.out_dir), "--name", "s1"]).returncode,
            2,
        )
        sym_out = self.root / "sym_out"
        sym_out.symlink_to(self.out_dir)
        self.assertEqual(
            run_render(["--screenshot", str(self.shot_a), "--output-dir", str(sym_out), "--name", "s2"]).returncode,
            2,
        )
        decoy = self.root / "decoy.png"
        decoy.write_bytes(b"decoy")
        (self.out_dir / "s3.png").symlink_to(decoy)
        self.assertEqual(
            run_render(["--screenshot", str(self.shot_a), "--output-dir", str(self.out_dir), "--name", "s3"]).returncode,
            2,
        )
        self.assertEqual(decoy.read_bytes(), b"decoy")

        # Distribution-form symlinked path with spaces
        space_parent = self.root / "tmp space dir"
        space_parent.mkdir(parents=True)
        sym_skill = space_parent / "api-provider-topup"
        sym_skill.symlink_to(SKILL_DIR)
        sym_script = sym_skill / "scripts" / "render_qr_card.py"
        r_help = run_render(["--help"], script_path=sym_script)
        self.assertEqual(r_help.returncode, 0, r_help.stderr)
        self.assertIn("--mask-account", r_help.stdout)

    # ── R2 P1.5: Single-Pipeline Cross-PATH Indexed PNG Pixel Parity ─────────

    def test_r2_cross_path_indexed_png_pixel_parity_and_duplicate_guard(self) -> None:
        for depth in (1, 8):
            idx_png = self.root / f"parity_{depth}bit.png"
            idx_png.write_bytes(make_indexed_png(174, 174, bit_depth=depth))

            r_default = run_render(
                [
                    "--screenshot",
                    str(idx_png),
                    "--output-dir",
                    str(self.out_dir),
                    "--name",
                    f"parity-{depth}-default",
                    "--crop",
                    "1,1,172,172",
                    "--scale",
                    "2",
                ]
            )
            self.assertEqual(r_default.returncode, 0, r_default.stderr)
            d_def = json.loads(r_default.stdout)

            r_empty = run_render(
                [
                    "--screenshot",
                    str(idx_png),
                    "--output-dir",
                    str(self.out_dir),
                    "--name",
                    f"parity-{depth}-empty",
                    "--crop",
                    "1,1,172,172",
                    "--scale",
                    "2",
                ],
                extra_env={"PATH": ""},
            )
            self.assertEqual(r_empty.returncode, 0, r_empty.stderr)
            d_emp = json.loads(r_empty.stdout)

            self.assertEqual(d_def["crop_backend"], "stdlib-png")
            self.assertEqual(d_emp["crop_backend"], "stdlib-png")
            self.assertEqual(d_def["dimensions"], [344, 344])
            self.assertEqual(d_def["pixel_sha256"], d_emp["pixel_sha256"])
            self.assertEqual(d_def["file_sha256"], d_emp["file_sha256"])

            # Cross-PATH --previous-qr MUST reject duplicate with exit 2
            r_dup = run_render(
                [
                    "--screenshot",
                    str(idx_png),
                    "--output-dir",
                    str(self.out_dir),
                    "--name",
                    f"parity-{depth}-dup",
                    "--crop",
                    "1,1,172,172",
                    "--scale",
                    "2",
                    "--previous-qr",
                    d_emp["qr_png_path"],
                ]
            )
            self.assertEqual(r_dup.returncode, 2)
            self.assertEqual(json.loads(r_dup.stderr)["error"], "duplicate_qr_pixels")

    # ── R2 P1.6: Preflight Target Types & Transactional Rollback (Zero Orphan)

    def test_r2_preflight_dir_target_preserves_prior_png_and_commit_rollback(self) -> None:
        # 1. Existing directory at intended HTML target -> exit 2 invalid_output_target, ZERO orphan PNG
        (self.out_dir / "dir-collision.html").mkdir()
        r_dir = run_render(
            [
                "--screenshot",
                str(self.shot_a),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "dir-collision",
                "--emit-orca-html",
            ]
        )
        self.assertEqual(r_dir.returncode, 2)
        self.assertEqual(json.loads(r_dir.stderr)["error"], "invalid_output_target")
        self.assertFalse((self.out_dir / "dir-collision.png").exists())

        # 2. Existing prior PNG is preserved untouched when HTML target is a directory
        prior_png = self.out_dir / "keep-prior.png"
        prior_png.write_bytes(b"PRIOR_PNG_BYTES_V1")
        (self.out_dir / "keep-prior.html").mkdir()
        r_keep = run_render(
            [
                "--screenshot",
                str(self.shot_a),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "keep-prior",
                "--emit-orca-html",
            ]
        )
        self.assertEqual(r_keep.returncode, 2)
        self.assertEqual(json.loads(r_keep.stderr)["error"], "invalid_output_target")
        self.assertEqual(prior_png.read_bytes(), b"PRIOR_PNG_BYTES_V1")

        # 3. Direct rollback test: simulated os.replace failure on 2nd target rolls back 1st target cleanly
        spec = importlib.util.spec_from_file_location("render_qr_card_mod", str(SCRIPT))
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        real_replace = os.replace

        # Case A: fresh targets (no prior files) -> zero orphan PNG and zero tmp/bak files left
        fresh_dir = self.root / "rollback_fresh"
        fresh_dir.mkdir()
        call_count = [0]

        def fail_second_replace(src: str, dst: str) -> None:
            call_count[0] += 1
            if call_count[0] == 2:
                raise OSError("simulated mid-commit failure")
            real_replace(src, dst)

        with mock.patch.object(os, "replace", side_effect=fail_second_replace):
            with self.assertRaises(mod.RenderError) as ctx:
                mod._stage_and_commit_files(
                    fresh_dir,
                    [(fresh_dir / "card.png", b"NEW_PNG"), (fresh_dir / "card.html", b"NEW_HTML")],
                )
        self.assertEqual(ctx.exception.code, "publish_failed")
        self.assertEqual(list(fresh_dir.iterdir()), [])

        # Case B: pre-existing complete card -> prior PNG and HTML BOTH restored byte-identically
        prior_dir = self.root / "rollback_prior"
        prior_dir.mkdir()
        (prior_dir / "card.png").write_bytes(b"OLD_PNG_BYTES")
        (prior_dir / "card.html").write_bytes(b"OLD_HTML_BYTES")
        call_count[0] = 0

        with mock.patch.object(os, "replace", side_effect=fail_second_replace):
            with self.assertRaises(mod.RenderError) as ctx2:
                mod._stage_and_commit_files(
                    prior_dir,
                    [(prior_dir / "card.png", b"NEW_PNG"), (prior_dir / "card.html", b"NEW_HTML")],
                )
        self.assertEqual(ctx2.exception.code, "publish_failed")
        self.assertTrue(ctx2.exception.details.get("rollback_succeeded"))
        self.assertEqual((prior_dir / "card.png").read_bytes(), b"OLD_PNG_BYTES")
        self.assertEqual((prior_dir / "card.html").read_bytes(), b"OLD_HTML_BYTES")
        self.assertEqual(sorted(p.name for p in prior_dir.iterdir()), ["card.html", "card.png"])

        # Case C (R3 P1.3): HTML replace fails AND subsequent PNG restore rename ALSO fails ->
        # MUST exit 2 publish_rollback_incomplete, rollback_succeeded=False, preserve backup on disk
        # with exact prior PNG bytes, and NEVER claim "rolled back all targets"!
        fail_restore_dir = self.root / "rollback_restore_fails"
        fail_restore_dir.mkdir()
        (fail_restore_dir / "card.png").write_bytes(b"PRIOR_QR_BYTES_KEEP")
        (fail_restore_dir / "card.html").write_bytes(b"PRIOR_HTML_BYTES")
        replace_seq = [0]

        def fail_html_and_restore(src: str, dst: str) -> None:
            replace_seq[0] += 1
            if replace_seq[0] == 2:
                raise OSError("simulated HTML commit failure")
            if replace_seq[0] == 3:
                raise OSError("simulated PNG restore rename failure")
            real_replace(src, dst)

        buf_err = io.StringIO()
        with mock.patch.object(os, "replace", side_effect=fail_html_and_restore):
            with mock.patch.object(sys, "stderr", buf_err):
                rc = mod.main(
                    [
                        "--screenshot",
                        str(self.shot_a),
                        "--output-dir",
                        str(fail_restore_dir),
                        "--name",
                        "card",
                        "--emit-orca-html",
                    ]
                )
        self.assertEqual(rc, 2)
        err_json = json.loads(buf_err.getvalue())
        self.assertEqual(err_json["error"], "publish_rollback_incomplete")
        self.assertFalse(err_json["rollback_succeeded"])
        self.assertNotIn("rolled back all targets", err_json["message"].lower())
        backup_path = Path(err_json["preserved_backup_path"])
        self.assertTrue(backup_path.is_file(), "prior PNG backup MUST be preserved on disk!")
        self.assertEqual(backup_path.read_bytes(), b"PRIOR_QR_BYTES_KEEP")
        # Staged temp files must still be cleaned up
        self.assertEqual([p.name for p in fail_restore_dir.glob(".tmp-*")], [])

    # ── R2 P2.3: Pre-Decode IHDR Pixel Cap & Bounded Zlib Bomb Guard ─────────

    def test_r2_pre_decode_ihdr_pixel_cap_and_bounded_zlib_bomb_guard(self) -> None:
        # 1. IHDR claiming 50000x50000 (2.5B pixels > 64M cap) rejected BEFORE IDAT inflation
        huge_ihdr = struct.pack(">IIBBBBB", 50000, 50000, 8, 2, 0, 0, 0)
        huge_dims_png = self.root / "huge_dims.png"
        huge_dims_png.write_bytes(
            b"\x89PNG\r\n\x1a\n"
            + _png_chunk(b"IHDR", huge_ihdr)
            + _png_chunk(b"IDAT", zlib.compress(b"\x00" * 16))
            + _png_chunk(b"IEND", b"")
        )
        r_huge = run_render(
            [
                "--screenshot",
                str(huge_dims_png),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "huge-dims-out",
            ]
        )
        self.assertEqual(r_huge.returncode, 2)
        self.assertEqual(json.loads(r_huge.stderr)["error"], "image_dimensions_too_large")
        self.assertFalse((self.out_dir / "huge-dims-out.png").exists())

        # 2. Small IHDR (16x16, expected 784 bytes) with overlong compressed IDAT (20000 zero bytes)
        bomb_ihdr = struct.pack(">IIBBBBB", 16, 16, 8, 2, 0, 0, 0)
        bomb_png = self.root / "zlib_bomb.png"
        bomb_png.write_bytes(
            b"\x89PNG\r\n\x1a\n"
            + _png_chunk(b"IHDR", bomb_ihdr)
            + _png_chunk(b"IDAT", zlib.compress(b"\x00" * 20000))
            + _png_chunk(b"IEND", b"")
        )
        r_bomb = run_render(
            [
                "--screenshot",
                str(bomb_png),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "bomb-out",
            ]
        )
        self.assertEqual(r_bomb.returncode, 2)
        self.assertEqual(json.loads(r_bomb.stderr)["error"], "invalid_png")
        self.assertFalse((self.out_dir / "bomb-out.png").exists())


if __name__ == "__main__":
    unittest.main()
