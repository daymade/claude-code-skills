#!/usr/bin/env python3
"""Deterministic test suite for image-editor scripts.

Builds clean synthetic fixtures in a temporary directory (zero external images):
- synthetic paper/scan fixture (dark ink on light textured background)
- synthetic dark-mode UI fixture (bright text on dark background)
- synthetic JPEG with EXIF/GPS tags for metadata strip verification
- synthetic multi-word banner for adaptive & fixed group splitting

Covers both healthy paths (must pass) and adversarial inputs (must fail):
  img_ops       : info, convert (PNG/JPG/WEBP magic bytes + EXIF strip verify),
                  resize, rotate/flip, trim/pad, redact (solid/blur/pixelate +
                  exterior=0 + weak-redaction rejection), annotate, compare,
                  and in-place overwrite guard
  region_crop   : crop + record; verify_repro max diff 0; wrong/OOB geometry fails
  text_region   : auto & fixed group counts (1, 2, 3, 4 groups); dark & light
                  polarity; uniform crop no crash
  align_crop    : scaled source aligns (NCC >= 0.99); mismatch & empty guards
  region_edit   : dark & light/auto polarity; quiet/exterior asserts; dim mismatch
  region_clean  : dim/tinted paper adaptive bg-percentile; auto highpass bbox;
                  far-lock independent verification; too-few-clean-pixels guard
  region_diag   : dark & light polarity band-stats; highpass & OOB clamp
  check_views   : overlay/diff/diffheat trio; missing --ref guard
  paste_back    : exact, feather, poisson modes; rescale; exterior=0; OOB &
                  in-place overwrite guards

Run:
  uv run --no-project --with pillow --with numpy --with opencv-python-headless \
    python3 -I tests/run_tests.py
"""
import json
import os
import subprocess
import sys
import tempfile

import cv2
import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
sys.path.insert(0, SCRIPTS)

from _imgio import anchors  # noqa: E402

PY = sys.executable

PASS, FAIL = [], []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append(name)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))


def run(script, *args):
    r = subprocess.run([PY, "-I", os.path.join(SCRIPTS, script), *args],
                       capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def imread(p):
    return cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)


def imwrite(p, img):
    cv2.imencode(".png", img)[1].tofile(p)


def make_fixtures(d):
    rng = np.random.default_rng(42)
    H, W = 300, 400
    paper = np.full((H, W, 3), 205.0, np.float64)
    paper += rng.normal(0, 1.3, (H, W, 3))
    paper = np.clip(paper, 0, 255)
    # Dark ink block (e.g. a scanned form label): rows 120..180, cols 60..340
    paper[120:180, 60:340] = [36.0, 58.0, 70.0]
    src_path = os.path.join(d, "src.png")
    imwrite(src_path, np.rint(paper).astype(np.uint8))

    # Reference look: same geometry, darker ink core
    ref = paper.copy()
    ref[120:180, 60:340] = [30.0, 46.0, 58.0]
    ref_path = os.path.join(d, "ref.png")
    imwrite(ref_path, np.rint(ref).astype(np.uint8))

    # Dark-mode UI fixture: dark canvas (30,32,36) + bright text block
    dark_bg = np.full((H, W, 3), 32.0, np.float64)
    dark_bg += rng.normal(0, 1.2, (H, W, 3))
    dark_bg = np.clip(dark_bg, 0, 255)
    dark_ui = dark_bg.copy()
    dark_ui[110:170, 80:320] = [210.0, 215.0, 220.0]
    dark_ref = dark_bg.copy()
    dark_ref[110:170, 80:320] = [235.0, 240.0, 245.0]
    dark_src_path = os.path.join(d, "dark_src.png")
    dark_ref_path = os.path.join(d, "dark_ref.png")
    imwrite(dark_src_path, np.rint(dark_ui).astype(np.uint8))
    imwrite(dark_ref_path, np.rint(dark_ref).astype(np.uint8))

    # JPEG with EXIF + GPS tag for info/strip tests
    exif_jpg = os.path.join(d, "photo_exif.jpg")
    pil_im = Image.fromarray(cv2.cvtColor(np.rint(paper).astype(np.uint8), cv2.COLOR_BGR2RGB))
    exif = Image.Exif()
    exif[271] = "TestCamera"      # Make
    exif[274] = 1                 # Orientation
    exif[34853] = {1: "N", 3: "E"}  # GPSInfo tag presence
    pil_im.save(exif_jpg, quality=90, exif=exif)

    return src_path, ref_path, dark_src_path, dark_ref_path, exif_jpg


def test_img_ops(tmp, src_path, exif_jpg):
    print("img_ops")
    # info JSON
    rc, out = run("img_ops.py", "info", "--src", exif_jpg, "--json")
    check("info exit 0", rc == 0)
    meta = json.loads(out)
    check("info detects EXIF & dims", meta["width"] == 400 and meta["height"] == 300 and meta["exif_tags"] >= 2)

    # convert + strip EXIF + verify magic bytes for JPG and WEBP
    clean_jpg = os.path.join(tmp, "clean.jpg")
    rc, out = run("img_ops.py", "convert", "--src", exif_jpg, "--out", clean_jpg, "--strip-exif", "--quality", "88")
    check("convert strip-exif exit 0", rc == 0 and "exif_tags=0 verified" in out)
    with open(clean_jpg, "rb") as f:
        hdr = f.read(3)
    check("clean.jpg has real JPEG magic bytes", hdr == b"\xff\xd8\xff", f"hdr={hdr!r}")
    rc_i, out_i = run("img_ops.py", "info", "--src", clean_jpg, "--json")
    check("independent readback exif_tags == 0", rc_i == 0 and json.loads(out_i)["exif_tags"] == 0)

    webp_out = os.path.join(tmp, "out.webp")
    rc, _ = run("img_ops.py", "convert", "--src", src_path, "--out", webp_out, "--quality", "85")
    with open(webp_out, "rb") as f:
        whdr = f.read(12)
    check("convert to WEBP writes RIFF/WEBP bytes", rc == 0 and whdr[:4] == b"RIFF" and whdr[8:12] == b"WEBP")

    # in-place overwrite guard
    rc_ip, out_ip = run("img_ops.py", "resize", "--src", src_path, "--out", src_path, "--scale", "0.5")
    check("in-place overwrite rejected", rc_ip != 0 and "must differ" in out_ip)

    # resize (max-dim & exact width) + extension-aware JPEG write via _imgio
    res_jpg = os.path.join(tmp, "resized.jpg")
    rc, out = run("img_ops.py", "resize", "--src", src_path, "--out", res_jpg, "--max-dim", "200")
    check("resize --max-dim exit 0", rc == 0 and "200x150" in out)
    with open(res_jpg, "rb") as f:
        rhdr = f.read(3)
    check("_imgio.imwrite_unicode writes real JPEG for .jpg", rhdr == b"\xff\xd8\xff")
    check("resized dims verified", imread(res_jpg).shape[:2] == (150, 200))

    # rotate 90 + flip
    rot_out = os.path.join(tmp, "rot90.png")
    rc, _ = run("img_ops.py", "rotate", "--src", src_path, "--out", rot_out, "--angle", "90", "--flip", "h")
    check("rotate 90 swaps W/H", rc == 0 and imread(rot_out).shape[:2] == (400, 300))

    # pad then auto-trim round-trip
    padded = os.path.join(tmp, "padded.png")
    rc_p, _ = run("img_ops.py", "trim", "--src", src_path, "--out", padded, "--pad", "25", "--color", "255,255,255")
    check("trim --pad expands canvas", rc_p == 0 and imread(padded).shape[:2] == (350, 450))
    trimmed = os.path.join(tmp, "trimmed.png")
    rc_t, _ = run("img_ops.py", "trim", "--src", padded, "--out", trimmed, "--tolerance", "10")
    check("auto-trim removes added white border", rc_t == 0 and imread(trimmed).shape[:2] == (300, 400))

    # adversarial trim on uniform image
    uni = os.path.join(tmp, "uni.png")
    imwrite(uni, np.full((80, 80, 3), 240, np.uint8))
    rc_u, out_u = run("img_ops.py", "trim", "--src", uni, "--out", os.path.join(tmp, "uni_t.png"))
    check("uniform image trim refused", rc_u != 0 and "refusing empty trim" in out_u)

    # redact: build high-frequency checkerboard text fixture so blur/pixelate test is sharp
    hf = np.full((200, 300, 3), 240, np.uint8)
    for r in range(60, 120, 4):
        for c in range(50, 250, 4):
            if ((r + c) // 4) % 2 == 0:
                hf[r:r + 2, c:c + 2] = [20, 20, 20]
    hf_path = os.path.join(tmp, "hf.png")
    imwrite(hf_path, hf)

    # solid redaction
    red_solid = os.path.join(tmp, "red_solid.png")
    rc, out = run("img_ops.py", "redact", "--src", hf_path, "--out", red_solid,
                  "--geometry", "200x60+50+60", "--mode", "solid", "--color", "#111111")
    check("redact solid exit 0", rc == 0 and "exterior changed=0 OK" in out)
    r_im = imread(red_solid)
    check("redact solid exterior byte-identical",
          np.array_equal(r_im[:60], hf[:60]) and np.array_equal(r_im[120:], hf[120:]))
    check("redact solid interior uniform", float(r_im[60:120, 50:250].std()) == 0.0)

    # pixelate redaction
    red_pix = os.path.join(tmp, "red_pix.png")
    rc, _ = run("img_ops.py", "redact", "--src", hf_path, "--out", red_pix,
                "--geometry", "200x60+50+60", "--mode", "pixelate", "--strength", "16")
    check("redact pixelate strong exit 0", rc == 0)

    # blur redaction
    red_blur = os.path.join(tmp, "red_blur.png")
    rc, _ = run("img_ops.py", "redact", "--src", hf_path, "--out", red_blur,
                "--geometry", "200x60+50+60", "--mode", "blur", "--strength", "25")
    check("redact blur strong exit 0", rc == 0)

    # adversarial weak pixelate on large coarse stripes must be rejected
    coarse = np.full((200, 300, 3), 240, np.uint8)
    for c in range(50, 250, 20):
        coarse[60:120, c:c + 10] = [15, 15, 15]
    coarse_path = os.path.join(tmp, "coarse.png")
    imwrite(coarse_path, coarse)
    rc_w, out_w = run("img_ops.py", "redact", "--src", coarse_path, "--out", os.path.join(tmp, "weak.png"),
                      "--geometry", "200x60+50+60", "--mode", "pixelate", "--strength", "4")
    check("weak pixelate rejected by irreversibility gate", rc_w != 0 and "too weak" in out_w)

    # annotate
    ann_out = os.path.join(tmp, "annotated.png")
    rc, _ = run("img_ops.py", "annotate", "--src", src_path, "--out", ann_out,
                "--box", "280x60+60+120:Label", "--highlight", "100x40+20+20",
                "--arrow", "10,10,60,120", "--color", "#E53935")
    check("annotate exit 0 & mutates image", rc == 0 and not np.array_equal(imread(ann_out), imread(src_path)))

    # compare (h, v, grid) + in-place overwrite guard
    cmp_h = os.path.join(tmp, "cmp_h.png")
    rc, _ = run("img_ops.py", "compare", "--images", src_path, ann_out, "--labels", "Before", "After",
                "--layout", "h", "--out", cmp_h)
    check("compare horizontal sheet created", rc == 0 and imread(cmp_h).shape[1] == 808)
    rc_cmp_ip, out_cmp_ip = run("img_ops.py", "compare", "--images", src_path, ann_out, "--out", src_path)
    check("compare in-place overwrite rejected", rc_cmp_ip != 0 and "must differ" in out_cmp_ip)
    cmp_g = os.path.join(tmp, "cmp_grid.png")
    rc, _ = run("img_ops.py", "compare", "--images", src_path, ann_out, red_solid, "--layout", "grid",
                "--cols", "2", "--out", cmp_g)
    check("compare grid sheet created", rc == 0 and os.path.exists(cmp_g))


def test_crop(tmp, src_path):
    print("region_crop / verify_repro")
    crop = os.path.join(tmp, "crop.png")
    rec = os.path.join(tmp, "record.json")
    rc, out = run("region_crop.py", "--src", src_path, "--geometry", "280x60+60+120",
                  "--crop", crop, "--record", rec)
    check("crop+record exit 0", rc == 0, out.strip().splitlines()[-1] if out else "")
    crop2 = os.path.join(tmp, "crop2.png")
    rc_v, out_v = run("region_crop.py", "--src", src_path, "--geometry", "280x60+60+120",
                      "--crop", crop2, "--verify", crop)
    check("crop+verify distinct files exit 0", rc_v == 0 and "max diff = 0" in out_v)
    rc_ip, out_ip = run("region_crop.py", "--src", src_path, "--geometry", "280x60+60+120",
                        "--crop", src_path)
    check("region_crop in-place overwrite rejected", rc_ip != 0 and "must differ" in out_ip)
    rc2, out2 = run("verify_repro.py", "--src", src_path, "--geometry", "280x60+60+120",
                    "--crop", crop)
    check("verify_repro max diff 0", rc2 == 0 and "max diff = 0" in out2)
    rc3, out3 = run("verify_repro.py", "--src", src_path, "--geometry", "280x60+61+121",
                    "--crop", crop)
    check("wrong geometry rejected", rc3 != 0, out3.strip().splitlines()[-1])
    rc4, out4 = run("region_crop.py", "--src", src_path, "--geometry", "280x60+130+250",
                    "--crop", os.path.join(tmp, "oob.png"))
    check("out-of-bounds rejected", rc4 != 0 and "out of bounds" in out4)
    with open(rec) as f:
        r = json.load(f)
    check("record fields", r["w"] == 280 and r["x"] == 60 and r["src_w"] == 400)
    return crop


def test_text_region(tmp, src_path, dark_src_path):
    print("text_region")
    out_json = os.path.join(tmp, "text.json")
    rc, _ = run("text_region.py", "--crop", src_path, "--json-out", out_json)
    check("text_region exit 0", rc == 0)
    with open(out_json) as f:
        r = json.load(f)
    check("ink found", r["ink_pixels"] > 10000, f"ink={r['ink_pixels']}")

    # 4-word banner: verify auto-grouping finds 4 groups (previously hardcoded to max 3!)
    banner = np.full((120, 520, 3), 240, np.uint8)
    for x0 in (20, 150, 280, 410):
        # two close strokes per word (gap=4px), wide gap between words (~70px)
        banner[35:85, x0:x0 + 25] = [30, 30, 30]
        banner[35:85, x0 + 29:x0 + 55] = [30, 30, 30]
    b_path = os.path.join(tmp, "banner4.png")
    imwrite(b_path, banner)
    b_json = os.path.join(tmp, "banner4.json")
    rc4, _ = run("text_region.py", "--crop", b_path, "--groups", "auto", "--json-out", b_json)
    with open(b_json) as f:
        r4 = json.load(f)
    check("auto groups finds all 4 words (not capped at 3)", rc4 == 0 and len(r4["groups"]) == 4,
          f"groups={len(r4['groups'])}")

    # explicit --groups 2
    b2_json = os.path.join(tmp, "banner2.json")
    rc2, _ = run("text_region.py", "--crop", b_path, "--groups", "2", "--json-out", b2_json)
    with open(b2_json) as f:
        r2 = json.load(f)
    check("explicit --groups 2 works", rc2 == 0 and len(r2["groups"]) == 2)

    # light-on-dark polarity
    dj = os.path.join(tmp, "dark_text.json")
    rc_d, _ = run("text_region.py", "--crop", dark_src_path, "--polarity", "light", "--json-out", dj)
    with open(dj) as f:
        rd = json.load(f)
    check("light polarity detects bright UI text", rc_d == 0 and rd["ink_pixels"] > 10000)

    # uniform crop -> no crash
    uni = os.path.join(tmp, "uniform.png")
    imwrite(uni, np.full((100, 100, 3), 200, np.uint8))
    rc_u, out_u = run("text_region.py", "--crop", uni)
    check("uniform crop no crash", rc_u == 0, out_u.strip().splitlines()[-1] if out_u else "")


def test_align(tmp, src_path):
    print("align_crop")
    W, H = 800, 600
    src_img = imread(src_path)
    scaled = cv2.resize(src_img, (W, H), interpolation=cv2.INTER_CUBIC)
    scaled_path = os.path.join(tmp, "scaled.png")
    imwrite(scaled_path, scaled)
    out = os.path.join(tmp, "aligned.png")
    overlay = os.path.join(tmp, "overlay.png")
    rc, out_txt = run("align_crop.py", "--src", scaled_path, "--ref", src_path,
                      "--out", out, "--width", str(W), "--height", str(H),
                      "--group", "0", "--overlay", overlay)
    ncc_line = [l for l in out_txt.splitlines() if "final group NCC" in l]
    check("align exit 0", rc == 0, ncc_line[0] if ncc_line else out_txt.strip()[-200:])

    # mismatched group counts
    other = np.full((300, 400, 3), 205.0, np.float64)
    other += np.random.default_rng(1).normal(0, 1.3, (300, 400, 3))
    other[100:160, 50:150] = [36.0, 58.0, 70.0]
    other[100:160, 200:300] = [36.0, 58.0, 70.0]
    other_path = os.path.join(tmp, "other.png")
    imwrite(other_path, np.clip(other, 0, 255).astype(np.uint8))
    rc2, out2 = run("align_crop.py", "--src", other_path, "--ref", src_path,
                    "--out", os.path.join(tmp, "bad.png"), "--width", str(W),
                    "--height", str(H), "--group", "0")
    check("group-count mismatch rejected", rc2 != 0 and "group count mismatch" in out2)

    # empty-on-both-sides guard
    flat = np.full((300, 400, 3), 205.0, np.float64)
    flat_path = os.path.join(tmp, "flat.png")
    imwrite(flat_path, np.rint(flat).astype(np.uint8))
    rc3, out3 = run("align_crop.py", "--src", flat_path, "--ref", flat_path,
                    "--out", os.path.join(tmp, "flat-out.png"), "--width", str(W),
                    "--height", str(H), "--group", "0")
    check("no-text-groups rejected with emptiness message",
          rc3 != 0 and "no text groups found" in out3)

    # mixed empty-vs-noisy guard
    noisy = np.full((300, 400, 3), 205.0, np.float64)
    noisy += np.random.default_rng(2).normal(0, 1.3, (300, 400, 3))
    noisy_path = os.path.join(tmp, "noisyflat.png")
    imwrite(noisy_path, np.clip(noisy, 0, 255).astype(np.uint8))
    rc4, out4 = run("align_crop.py", "--src", flat_path, "--ref", noisy_path,
                    "--out", os.path.join(tmp, "mixed-out.png"), "--width", str(W),
                    "--height", str(H), "--group", "0")
    check("mixed empty-vs-noisy rejected with emptiness message",
          rc4 != 0 and "no text groups found" in out4)
    rc_ip, out_ip = run("align_crop.py", "--src", scaled_path, "--ref", src_path,
                        "--out", scaled_path, "--width", str(W), "--height", str(H), "--group", "0")
    check("align_crop in-place overwrite rejected", rc_ip != 0 and "must differ" in out_ip)


def test_region_edit(tmp, src_path, ref_path, dark_src_path, dark_ref_path):
    print("region_edit")
    edited = os.path.join(tmp, "edited.png")
    hl = os.path.join(tmp, "hl.png")
    rc, out = run("region_edit.py", "--base", src_path, "--ref", ref_path, "--out", edited,
                  "--lift", "15", "--tau", "12", "--changed-highlight", hl)
    check("region_edit dark polarity exit 0", rc == 0)
    b, e = imread(src_path).astype(np.int32), imread(edited).astype(np.int32)
    diff = np.any(b != e, axis=2)
    check("edited differs somewhere", diff.sum() > 0, f"changed={diff.sum()}")
    _, bright = anchors(imread(src_path).astype(np.float64))
    quiet = ((bright - imread(src_path).astype(np.float64)).max(axis=2) <= 12.0)
    check("quiet pixels untouched", int((diff & quiet).sum()) == 0)

    # dark-mode UI auto-polarity
    dark_out = os.path.join(tmp, "dark_edited.png")
    rc_d, out_d = run("region_edit.py", "--base", dark_src_path, "--ref", dark_ref_path,
                      "--out", dark_out, "--lift", "5", "--tau", "12", "--polarity", "auto")
    check("region_edit dark-mode UI auto-detects light polarity",
          rc_d == 0 and "polarity=light" in out_d)
    db, de = imread(dark_src_path).astype(np.int32), imread(dark_out).astype(np.int32)
    dark_diff = np.any(db != de, axis=2)
    check("dark-mode UI text adjusted & bg untouched",
          dark_diff.sum() > 0 and np.array_equal(db[:80], de[:80]))

    # dim mismatch rejected
    ref_small = os.path.join(tmp, "ref_small.png")
    imwrite(ref_small, cv2.resize(imread(ref_path), (200, 150)))
    rc2, out2 = run("region_edit.py", "--base", src_path, "--ref", ref_small,
                    "--out", os.path.join(tmp, "x.png"))
    check("dim mismatch rejected", rc2 != 0 and "same dimensions" in out2)
    rc_ip, out_ip = run("region_edit.py", "--base", src_path, "--ref", ref_path, "--out", src_path)
    check("region_edit in-place overwrite rejected", rc_ip != 0 and "must differ" in out_ip)


def test_paste_back(tmp, src_path):
    print("paste_back")
    geom = "280x60+60+120"
    crop = os.path.join(tmp, "crop.png")
    run("region_crop.py", "--src", src_path, "--geometry", geom, "--crop", crop)
    patch = imread(crop).astype(np.float64)
    patch[patch.mean(axis=2) < 128] = [30.0, 46.0, 58.0]
    patch_path = os.path.join(tmp, "patch.png")
    imwrite(patch_path, np.rint(patch).astype(np.uint8))

    out = os.path.join(tmp, "restored.png")
    sbs = os.path.join(tmp, "sbs.png")
    seam = os.path.join(tmp, "seam.png")
    rc, out_txt = run("paste_back.py", "--base", src_path, "--patch", patch_path,
                      "--geometry", geom, "--out", out, "--blend", "exact", "--verify",
                      "--sidebyside", sbs, "--seam-strip", seam)
    check("paste_back exact exit 0 (verified)", rc == 0)
    base8, out8 = imread(src_path).astype(np.int32), imread(out).astype(np.int32)
    check("exact exterior byte-identical",
          np.array_equal(out8[:120], base8[:120]) and np.array_equal(out8[180:], base8[180:])
          and np.array_equal(out8[120:180, :60], base8[120:180, :60])
          and np.array_equal(out8[120:180, 340:], base8[120:180, 340:]))
    check("region actually replaced", not np.array_equal(out8[120:180, 60:340], base8[120:180, 60:340]))
    check("base file untouched", np.array_equal(imread(src_path).astype(np.int32), base8))
    check("sidebyside+seam written", os.path.exists(sbs) and os.path.exists(seam))

    # feather mode
    out_f = os.path.join(tmp, "restored_feather.png")
    rc_f, out_ft = run("paste_back.py", "--base", src_path, "--patch", patch_path,
                       "--geometry", geom, "--out", out_f, "--blend", "feather",
                       "--feather-px", "8", "--verify")
    check("paste_back feather exit 0 & exterior=0", rc_f == 0 and "changed outside region = 0 OK" in out_ft)

    # poisson mode
    out_p = os.path.join(tmp, "restored_poisson.png")
    rc_p, _ = run("paste_back.py", "--base", src_path, "--patch", patch_path,
                  "--geometry", geom, "--out", out_p, "--blend", "poisson", "--verify")
    check("paste_back poisson exit 0", rc_p == 0 and os.path.exists(out_p))

    # wrong-size patch rescaled
    patch_big = cv2.resize(imread(patch_path), (560, 120))
    pb = os.path.join(tmp, "patch_big.png")
    imwrite(pb, patch_big)
    out2 = os.path.join(tmp, "restored2.png")
    rc2, out2t = run("paste_back.py", "--base", src_path, "--patch", pb,
                     "--geometry", geom, "--out", out2, "--verify")
    check("wrong-size patch rescaled+verified", rc2 == 0 and "rescaled" in out2t)

    # OOB geometry rejected
    rc3, out3 = run("paste_back.py", "--base", src_path, "--patch", patch_path,
                    "--geometry", "280x60+130+250", "--out", os.path.join(tmp, "r3.png"))
    check("paste out-of-bounds rejected", rc3 != 0 and "out of bounds" in out3)

    # in-place overwrite rejected
    rc4, out4 = run("paste_back.py", "--base", src_path, "--patch", patch_path,
                    "--geometry", geom, "--out", src_path)
    check("paste in-place overwrite rejected", rc4 != 0 and "must differ" in out4)


def test_region_clean(tmp, src_path, ref_path):
    print("region_clean")
    cleaned = os.path.join(tmp, "cleaned.png")
    rc, out = run("region_clean.py", "--base", src_path, "--ref", ref_path, "--out", cleaned,
                  "--lift", "15", "--tau", "12", "--retain", "0.45", "--far-lock", "42")
    check("region_clean exit 0", rc == 0)
    b, e = imread(src_path).astype(np.int32), imread(cleaned).astype(np.int32)
    diff = np.any(b != e, axis=2)
    check("cleaned differs somewhere", diff.sum() > 0)
    gray = imread(src_path).astype(np.float64).mean(axis=2)
    blur8 = cv2.GaussianBlur(np.rint(gray).astype(np.uint8), (5, 5), 0)
    _, ink = cv2.threshold(blur8, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    dist = cv2.distanceTransform(1 - (ink > 0).astype(np.uint8), cv2.DIST_L2, 5)
    far = dist > 42
    check("far-locked pixels untouched", int((diff & far).sum()) == 0)

    # dim/tinted paper (bg ~ 145 < old hardcoded 175!) must succeed with adaptive bg-percentile
    rng = np.random.default_rng(7)
    dim = np.full((300, 400, 3), 145.0, np.float64) + rng.normal(0, 1.2, (300, 400, 3))
    dim[120:180, 80:320] = [25.0, 35.0, 40.0]
    dim_path = os.path.join(tmp, "dim_paper.png")
    imwrite(dim_path, np.clip(dim, 0, 255).astype(np.uint8))
    dim_out = os.path.join(tmp, "dim_clean.png")
    dim_hp = os.path.join(tmp, "dim_hp.png")
    rc_dim, _ = run("region_clean.py", "--base", dim_path, "--ref", dim_path,
                    "--out", dim_out, "--highpass", dim_hp)
    check("dim tinted paper (gray~145) succeeds with adaptive bg-percentile & auto highpass",
          rc_dim == 0 and os.path.exists(dim_hp))

    # adversarial: all-ink image -> too few clean pixels
    big = np.full((300, 400, 3), 70.0, np.float64)
    big_path = os.path.join(tmp, "big.png")
    imwrite(big_path, np.rint(big).astype(np.uint8))
    rc2, out2 = run("region_clean.py", "--base", big_path, "--ref", big_path,
                    "--out", os.path.join(tmp, "x.png"))
    check("too-few-clean-pixels rejected", rc2 != 0 and "too few clean pixels" in out2)

    # tiny image highpass auto-bbox clamp
    tiny = np.full((100, 100, 3), 200.0, np.float64)
    tiny[40:60, 20:80] = [36.0, 58.0, 70.0]
    tiny_path = os.path.join(tmp, "tiny.png")
    imwrite(tiny_path, np.rint(tiny).astype(np.uint8))
    rc3, _ = run("region_clean.py", "--base", tiny_path, "--ref", tiny_path,
                 "--out", os.path.join(tmp, "tiny-clean.png"),
                 "--highpass", os.path.join(tmp, "tiny-hp.png"))
    check("tiny-image highpass clamps, exit 0", rc3 == 0)
    rc_ip, out_ip = run("region_clean.py", "--base", src_path, "--ref", ref_path, "--out", src_path)
    check("region_clean in-place overwrite rejected", rc_ip != 0 and "must differ" in out_ip)


def test_region_diag(tmp, src_path, dark_src_path):
    print("region_diag")
    rc, out = run("region_diag.py", "--image", src_path, "--band-stats")
    check("region_diag band-stats exit 0", rc == 0)
    check("near-ring & outer-halo stats printed", "near-ring" in out and "outer-halo" in out)
    hp = os.path.join(tmp, "hp.png")
    rc2, _ = run("region_diag.py", "--image", src_path, "--highpass", hp)
    check("region_diag highpass exit 0", rc2 == 0 and os.path.exists(hp))
    rc_l, out_l = run("region_diag.py", "--image", dark_src_path, "--polarity", "light", "--band-stats")
    check("region_diag light polarity works", rc_l == 0 and "near-ring" in out_l)
    rc3, out3 = run("region_diag.py", "--image", src_path, "--highpass",
                    os.path.join(tmp, "hp2.png"), "--region", "500,500,900,900")
    check("region_diag OOB region clamps", rc3 == 0 and "399,299" in out3)


def test_check_views(tmp, src_path):
    print("check_views")
    p = imread(src_path).astype(np.float64)
    p[120:180, 60:340] = [50.0, 66.0, 80.0]
    patched = os.path.join(tmp, "patched.png")
    imwrite(patched, np.rint(p).astype(np.uint8))
    ov = os.path.join(tmp, "ov.png")
    df = os.path.join(tmp, "df.png")
    hm = os.path.join(tmp, "hm.png")
    rc, _ = run("check_views.py", "--out", patched, "--base", src_path, "--ref", src_path,
                "--overlay", ov, "--diff", df, "--diffheat", hm, "--gain", "8")
    check("check_views exit 0 & three views written",
          rc == 0 and os.path.exists(ov) and os.path.exists(df) and os.path.exists(hm))
    rc2, out2 = run("check_views.py", "--out", patched, "--overlay", os.path.join(tmp, "x.png"))
    check("overlay without ref rejected", rc2 != 0 and "needs --ref" in out2)


def main():
    with tempfile.TemporaryDirectory(prefix="image-editor-tests-") as tmp:
        src_path, ref_path, dark_src, dark_ref, exif_jpg = make_fixtures(tmp)
        test_img_ops(tmp, src_path, exif_jpg)
        test_crop(tmp, src_path)
        test_text_region(tmp, src_path, dark_src)
        test_align(tmp, src_path)
        test_region_edit(tmp, src_path, ref_path, dark_src, dark_ref)
        test_paste_back(tmp, src_path)
        test_region_clean(tmp, src_path, ref_path)
        test_region_diag(tmp, src_path, dark_src)
        test_check_views(tmp, src_path)
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        print("failed:", ", ".join(FAIL))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
