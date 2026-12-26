#!/usr/bin/env python3
"""Bidirectional adversarial tests for render_qr_card.py (Python 3.9+ stdlib)."""

from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from typing import Dict, List, Optional

SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPT = SKILL_DIR / "scripts" / "render_qr_card.py"


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def make_synthetic_png(width: int, height: int, seed: int = 0, filter_type: int = 0) -> bytes:
    """Create a deterministic 8-bit RGB PNG with the requested scanline filter."""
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
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", zlib.compress(bytes(raw)))
        + _png_chunk(b"IEND", b"")
    )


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
        timeout=30,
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

    def test_valid_png_copy_and_distinct_previous_qr(self) -> None:
        r1 = run_render(
            [
                "--screenshot",
                str(self.shot_a),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "example-qr-01",
                "--provider-name",
                "Example API",
                "--payment-method",
                "WeChat Pay QR",
            ]
        )
        self.assertEqual(r1.returncode, 0, r1.stderr)
        d1 = json.loads(r1.stdout)
        self.assertEqual(d1["crop_backend"], "copy")
        out_png_1 = Path(d1["qr_png_path"])
        self.assertTrue(out_png_1.is_file())
        self.assertEqual(d1["qr_sha256"], hashlib.sha256(self.shot_a.read_bytes()).hexdigest())

        # Identical screenshot against --previous-qr MUST fail closed (exit 2)
        r_dup = run_render(
            [
                "--screenshot",
                str(self.shot_a),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "example-qr-dup",
                "--previous-qr",
                str(out_png_1),
            ]
        )
        self.assertEqual(r_dup.returncode, 2)
        self.assertEqual(json.loads(r_dup.stderr)["error"], "duplicate_qr_hash")
        self.assertFalse((self.out_dir / "example-qr-dup.png").exists())

        # Distinct screenshot against --previous-qr MUST succeed (exit 0)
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
        d_new = json.loads(r_new.stdout)
        self.assertTrue(d_new["previous_qr_checked"])
        self.assertTrue(d_new["previous_qr_distinct"])

    def test_crop_and_scale_default_and_stdlib_fallback(self) -> None:
        # Default backend (ffmpeg / sips / stdlib-png depending on host)
        r = run_render(
            [
                "--screenshot",
                str(self.shot_a),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "cropped-default",
                "--crop",
                "10,10,20,15",
                "--scale",
                "2",
            ]
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(read_png_dims(Path(d["qr_png_path"])), (40, 30))

        # Force pure-stdlib PNG backend by hiding external binaries on PATH
        for ftype in (0, 1, 2, 3, 4):
            filtered_src = self.root / f"filtered_{ftype}.png"
            filtered_src.write_bytes(make_synthetic_png(48, 36, seed=7 + ftype, filter_type=ftype))
            r_std = run_render(
                [
                    "--screenshot",
                    str(filtered_src),
                    "--output-dir",
                    str(self.out_dir),
                    "--name",
                    f"cropped-stdlib-{ftype}",
                    "--crop",
                    "8,6,16,12",
                    "--scale",
                    "2",
                ],
                extra_env={"PATH": ""},
            )
            self.assertEqual(r_std.returncode, 0, r_std.stderr)
            d_std = json.loads(r_std.stdout)
            self.assertEqual(d_std["crop_backend"], "stdlib-png")
            self.assertEqual(read_png_dims(Path(d_std["qr_png_path"])), (32, 24))

    def test_emit_orca_html_escapes_xss_and_follows_orca_visual_rules(self) -> None:
        xss_payload = '<script>alert("xss")</script>'
        attr_break = '"><img src=x onerror=alert(1)>'
        r = run_render(
            [
                "--screenshot",
                str(self.shot_a),
                "--name",
                "orca-card-01",
                "--provider-name",
                f"Provider {xss_payload}",
                "--account",
                "user@example.com",
                "--current-balance",
                "$1.25",
                "--credit-amount",
                "$10.00",
                "--payable-amount",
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
        html_path = Path(data["html_path"])
        self.assertTrue(html_path.is_file())
        self.assertLessEqual(data["html_bytes"], 512 * 1024)
        self.assertTrue(data["orca_visual_directive"].startswith('::orca-visual{file="orca-card-01.html"'))

        html_text = html_path.read_text(encoding="utf-8")
        # Must NOT contain raw unescaped script/img XSS tags, external CDNs, or base64 data URIs
        self.assertNotIn("<script>", html_text)
        self.assertNotIn("<img src=x", html_text)
        self.assertNotIn("data:image/", html_text)
        self.assertNotIn("cdn.jsdelivr.net", html_text)
        self.assertNotIn("fonts.googleapis.com", html_text)
        self.assertIn("&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;", html_text)
        self.assertIn("&quot;&gt;&lt;img src=x onerror=alert(1)&gt;", html_text)
        self.assertIn('<img src="orca-card-01.png"', html_text)
        self.assertIn("var(--background, #ffffff)", html_text)
        self.assertNotIn("100vh", html_text)

    def test_secret_metadata_symlinks_traversal_and_bad_inputs_rejected(self) -> None:
        syn_stripe = "cs_" + "live_" + "a1b2c3d4e5f6g7h8"
        syn_sk = "sk" + "-" + "live" + "A1b2C3d4E5f6G7h8I9j0"
        syn_bearer = "Bearer " + "tok_secret_987654321"

        for flag, secret in (
            ("--fee-note", f"session {syn_stripe}"),
            ("--account", syn_sk),
            ("--provider-name", syn_bearer),
            ("--fee-note", "https://pay.example.invalid/checkout?token=abc123456"),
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

        # Path traversal in --name (use --name=<val> so leading '-' reaches validate_name)
        for bad_name in ("../escape", "sub/name", "UPPER", "-bad"):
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

        # Symlinked target output PNG and HTML refused
        decoy_png = self.root / "decoy.png"
        decoy_png.write_bytes(b"decoy")
        (self.out_dir / "sym-target.png").symlink_to(decoy_png)
        r_sym_png = run_render(
            [
                "--screenshot",
                str(self.shot_a),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "sym-target",
            ]
        )
        self.assertEqual(r_sym_png.returncode, 2)
        self.assertEqual(json.loads(r_sym_png.stderr)["error"], "symlink_violation")
        self.assertEqual(decoy_png.read_bytes(), b"decoy")

        # Symlinked screenshot
        sym_shot = self.root / "sym_shot.png"
        sym_shot.symlink_to(self.shot_a)
        r = run_render(
            [
                "--screenshot",
                str(sym_shot),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "sym-in",
            ]
        )
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stderr)["error"], "symlink_violation")

        # Symlinked output directory
        sym_out = self.root / "sym_out"
        sym_out.symlink_to(self.out_dir)
        r = run_render(
            [
                "--screenshot",
                str(self.shot_a),
                "--output-dir",
                str(sym_out),
                "--name",
                "sym-out",
            ]
        )
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stderr)["error"], "symlink_violation")

        # Non-image magic bytes
        fake_img = self.root / "not_an_image.png"
        fake_img.write_text("plain text disguised as png", encoding="utf-8")
        r = run_render(
            [
                "--screenshot",
                str(fake_img),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "bad-magic",
            ]
        )
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stderr)["error"], "invalid_image_format")

        # Out-of-bounds crop
        r = run_render(
            [
                "--screenshot",
                str(self.shot_a),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "oob-crop",
                "--crop",
                "50,40,30,30",
            ]
        )
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stderr)["error"], "crop_out_of_bounds")

    def test_distribution_symlinked_path_with_spaces(self) -> None:
        space_parent = self.root / "tmp space dir"
        space_parent.mkdir(parents=True)
        sym_skill = space_parent / "api-provider-topup"
        sym_skill.symlink_to(SKILL_DIR)
        sym_script = sym_skill / "scripts" / "render_qr_card.py"

        r_help = run_render(["--help"], script_path=sym_script)
        self.assertEqual(r_help.returncode, 0, r_help.stderr)
        self.assertIn("--emit-orca-html", r_help.stdout)

        r_run = run_render(
            [
                "--screenshot",
                str(self.shot_a),
                "--output-dir",
                str(self.out_dir),
                "--name",
                "space-dist-01",
                "--emit-orca-html",
            ],
            script_path=sym_script,
        )
        self.assertEqual(r_run.returncode, 0, r_run.stderr)
        self.assertEqual(json.loads(r_run.stdout)["status"], "ok")


if __name__ == "__main__":
    unittest.main()
