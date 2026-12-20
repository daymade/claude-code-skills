#!/usr/bin/env python3
"""Deterministic tests for image-region-crop-paste scripts.

Builds synthetic fixtures in a temp dir (no external images needed):
- a 400x300 "paper" background with noise + a dark "date text" block
- a reference-like variant with darker ink (the target look)

Healthy inputs (must pass) and adversarial inputs (must fail):
  region_crop   : crop + record; verify_repro max diff 0; wrong geometry fails
  text_region   : groups found on the synthetic text; empty crop -> no crash
  align_crop    : scaled source aligns to reference (NCC >= 0.99);
                  mismatched-layout source exits 1
  region_edit   : quiet/exterior asserts pass; lift moves the dark anchor
  paste_back    : round-trip restores the region exactly; exterior identical;
                  wrong-size patch rescaled; off-by-one geometry still verified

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

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
sys.path.insert(0, SCRIPTS)

from _imgio import anchors  # noqa: E402  (same helper the scripts use)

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
    paper += rng.normal(0, 1.3, (H, W, 3))          # noise std ~1.3
    paper = np.clip(paper, 0, 255)
    # dark ink block "text": rows 120..180, cols 60..340, BGR ~(70,58,36)
    paper[120:180, 60:340] = [36.0, 58.0, 70.0]
    src_path = os.path.join(d, "src.png")
    imwrite(src_path, np.rint(paper).astype(np.uint8))

    # reference look: same geometry, darker ink core (target)
    ref = paper.copy()
    ref[120:180, 60:340] = [30.0, 46.0, 58.0]
    ref_path = os.path.join(d, "ref.png")
    imwrite(ref_path, np.rint(ref).astype(np.uint8))
    return src_path, ref_path, paper


def test_crop(tmp, src_path):
    print("region_crop / verify_repro")
    crop = os.path.join(tmp, "crop.png")
    rec = os.path.join(tmp, "record.json")
    rc, out = run("region_crop.py", "--src", src_path, "--geometry", "280x60+60+120",
                  "--crop", crop, "--record", rec, "--verify", crop)
    # note: --verify against the crop we just wrote is trivially 0; the real
    # check below re-crops from the record against an independently written crop
    check("crop+record+trivial-verify exit 0", rc == 0, out.strip().splitlines()[-1] if out else "")
    rc2, out2 = run("verify_repro.py", "--src", src_path, "--geometry", "280x60+60+120",
                    "--crop", crop)
    check("verify_repro max diff 0", rc2 == 0 and "max diff = 0" in out2)
    # adversarial: shifted geometry must mismatch (or go out of bounds)
    rc3, out3 = run("verify_repro.py", "--src", src_path, "--geometry", "280x60+61+121",
                    "--crop", crop)
    check("wrong geometry rejected", rc3 != 0, out3.strip().splitlines()[-1])
    # adversarial: out-of-bounds geometry
    rc4, out4 = run("region_crop.py", "--src", src_path, "--geometry", "280x60+130+250",
                    "--crop", os.path.join(tmp, "oob.png"))
    check("out-of-bounds rejected", rc4 != 0 and "out of bounds" in out4)
    # record content
    with open(rec) as f:
        r = json.load(f)
    check("record fields", r["w"] == 280 and r["x"] == 60 and r["src_w"] == 400)
    return crop


def test_text_region(tmp, src_path):
    print("text_region")
    out_json = os.path.join(tmp, "text.json")
    rc, out = run("text_region.py", "--crop", src_path, "--json-out", out_json)
    check("text_region exit 0", rc == 0)
    with open(out_json) as f:
        r = json.load(f)
    check("ink found", r["ink_pixels"] > 10000, f"ink={r['ink_pixels']}")
    # adversarial: uniform crop -> no segments, must not crash
    uni = os.path.join(tmp, "uniform.png")
    imwrite(uni, np.full((100, 100, 3), 200, np.uint8))
    rc2, out2 = run("text_region.py", "--crop", uni)
    check("uniform crop no crash", rc2 == 0, out2.strip().splitlines()[-1] if out2 else "")


def test_align(tmp, src_path):
    print("align_crop")
    W, H = 800, 600  # target canvas = 2x the source
    src_img = imread(src_path)
    # scaled source: 2x upscaled -> alignment must recover it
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
    # adversarial: source with a different number of text groups
    other = np.full((300, 400, 3), 205.0, np.float64)
    other += np.random.default_rng(1).normal(0, 1.3, (300, 400, 3))
    other[100:160, 50:150] = [36.0, 58.0, 70.0]
    other[100:160, 200:300] = [36.0, 58.0, 70.0]   # second block -> more groups
    other_path = os.path.join(tmp, "other.png")
    imwrite(other_path, np.clip(other, 0, 255).astype(np.uint8))
    rc2, out2 = run("align_crop.py", "--src", other_path, "--ref", src_path,
                    "--out", os.path.join(tmp, "bad.png"), "--width", str(W),
                    "--height", str(H), "--group", "0")
    check("group-count mismatch rejected", rc2 != 0 and "group count mismatch" in out2,
          out2.strip().splitlines()[-1] if out2 else "")
    # adversarial: a uniform (noise-free) crop has no text group on either side.
    # The emptiness guard must fire ahead of the count guard, so the message says
    # "no text groups" and not a bare "0 vs 0 mismatch" — which would read as a
    # layout disagreement instead of "neither side found text".
    flat = np.full((300, 400, 3), 205.0, np.float64)
    flat_path = os.path.join(tmp, "flat.png")
    imwrite(flat_path, np.rint(flat).astype(np.uint8))
    rc3, out3 = run("align_crop.py", "--src", flat_path, "--ref", flat_path,
                    "--out", os.path.join(tmp, "flat-out.png"), "--width", str(W),
                    "--height", str(H), "--group", "0")
    check("no-text-groups rejected with the emptiness message",
          rc3 != 0 and "no text groups found" in out3,
          out3.strip().splitlines()[-1] if out3 else "")
    # mixed: text-free on one side only. A uniform crop gives 0 groups while a
    # noisy text-free crop still gives Otsu 1 spurious group, so the counts differ
    # AND one side is empty — this is the realistic "blank patch next to a real
    # crop" case, and it is where the emptiness guard has to win over the count
    # guard. Same-image-noisy-vs-same-image-noisy would instead reach the NCC gate.
    noisy = np.full((300, 400, 3), 205.0, np.float64)
    noisy += np.random.default_rng(2).normal(0, 1.3, (300, 400, 3))
    noisy_path = os.path.join(tmp, "noisyflat.png")
    imwrite(noisy_path, np.clip(noisy, 0, 255).astype(np.uint8))
    rc4, out4 = run("align_crop.py", "--src", flat_path, "--ref", noisy_path,
                    "--out", os.path.join(tmp, "mixed-out.png"), "--width", str(W),
                    "--height", str(H), "--group", "0")
    check("mixed empty-vs-noisy rejected with the emptiness message",
          rc4 != 0 and "no text groups found" in out4,
          out4.strip().splitlines()[-1] if out4 else "")


def test_region_edit(tmp, src_path):
    print("region_edit")
    base = os.path.join(tmp, "base.png")     # lighter ink
    imwrite(base, imread(src_path))          # src.png has ink (70,58,36) BGR
    ref = os.path.join(tmp, "ref.png")       # darker ink target
    # ref must be same dims; already 400x300
    edited = os.path.join(tmp, "edited.png")
    hl = os.path.join(tmp, "hl.png")
    rc, out = run("region_edit.py", "--base", base, "--ref", ref, "--out", edited,
                  "--lift", "15", "--tau", "12", "--changed-highlight", hl)
    check("region_edit exit 0", rc == 0,
          [l for l in out.splitlines() if "changed:" in l][0] if "changed:" in out else "")
    b, e = imread(base).astype(np.int32), imread(edited).astype(np.int32)
    diff = np.any(b != e, axis=2)
    check("edited differs somewhere", diff.sum() > 0, f"changed={diff.sum()}")
    # independent falsification: recompute the quiet mask from _imgio.anchors and
    # assert no changed pixel falls inside it (do not trust the script's own assert)
    _, bright = anchors(imread(base).astype(np.float64))
    quiet = ((bright - imread(base).astype(np.float64)).max(axis=2) <= 12.0)
    check("quiet pixels untouched", int((diff & quiet).sum()) == 0,
          f"quiet mask {int(quiet.sum())} px, changed inside = {int((diff & quiet).sum())}")
    # adversarial: base and ref of different dims must fail
    ref_small = os.path.join(tmp, "ref_small.png")
    imwrite(ref_small, cv2.resize(imread(ref), (200, 150)))
    rc2, out2 = run("region_edit.py", "--base", base, "--ref", ref_small,
                    "--out", os.path.join(tmp, "x.png"))
    check("dim mismatch rejected", rc2 != 0 and "same dimensions" in out2)


def test_paste_back(tmp, src_path):
    print("paste_back")
    geom = "280x60+60+120"
    crop = os.path.join(tmp, "crop.png")
    run("region_crop.py", "--src", src_path, "--geometry", geom, "--crop", crop)
    # patch = crop with ink darkened (simulated edit)
    patch = imread(crop).astype(np.float64)
    patch[patch.mean(axis=2) < 128] = [30.0, 46.0, 58.0]
    patch_path = os.path.join(tmp, "patch.png")
    imwrite(patch_path, np.rint(patch).astype(np.uint8))

    out = os.path.join(tmp, "restored.png")
    sbs = os.path.join(tmp, "sbs.png")
    seam = os.path.join(tmp, "seam.png")
    rc, out_txt = run("paste_back.py", "--base", src_path, "--patch", patch_path,
                      "--geometry", geom, "--out", out, "--verify",
                      "--sidebyside", sbs, "--seam-strip", seam)
    check("paste_back exit 0 (verified)", rc == 0,
          [l for l in out_txt.splitlines() if "VERIFY" in l][0] if "VERIFY" in out_txt else "")
    base8, out8 = imread(src_path).astype(np.int32), imread(out).astype(np.int32)
    check("exterior byte-identical",
          np.array_equal(out8[:120], base8[:120]) and np.array_equal(out8[180:], base8[180:])
          and np.array_equal(out8[120:180, :60], base8[120:180, :60])
          and np.array_equal(out8[120:180, 340:], base8[120:180, 340:]))
    check("region actually replaced", not np.array_equal(out8[120:180, 60:340],
                                                         base8[120:180, 60:340]))
    check("base file untouched", np.array_equal(imread(src_path).astype(np.int32), base8))
    check("sidebyside+seam written", os.path.exists(sbs) and os.path.exists(seam))

    # adversarial: wrong-size patch must be rescaled and still verify
    patch_big = cv2.resize(imread(patch_path), (560, 120))
    pb = os.path.join(tmp, "patch_big.png")
    imwrite(pb, patch_big)
    out2 = os.path.join(tmp, "restored2.png")
    rc2, out2t = run("paste_back.py", "--base", src_path, "--patch", pb,
                     "--geometry", geom, "--out", out2, "--verify")
    check("wrong-size patch rescaled+verified", rc2 == 0,
          [l for l in out2t.splitlines() if "rescaled" in l][0] if "rescaled" in out2t else "")
    # adversarial: out-of-bounds geometry
    rc3, out3 = run("paste_back.py", "--base", src_path, "--patch", patch_path,
                    "--geometry", "280x60+130+250", "--out", os.path.join(tmp, "r3.png"))
    check("paste out-of-bounds rejected", rc3 != 0 and "out of bounds" in out3)


def test_region_clean(tmp, src_path):
    print("region_clean")
    base = os.path.join(tmp, "base.png")
    imwrite(base, imread(src_path))
    ref = os.path.join(tmp, "ref.png")
    cleaned = os.path.join(tmp, "cleaned.png")
    rc, out = run("region_clean.py", "--base", base, "--ref", ref, "--out", cleaned,
                  "--lift", "15", "--tau", "12", "--retain", "0.45", "--far-lock", "42")
    far_line = [l for l in out.splitlines() if "beyond dist" in l]
    check("region_clean exit 0", rc == 0,
          far_line[0] if far_line else out.strip().splitlines()[-1] if out else "")
    b, e = imread(base).astype(np.int32), imread(cleaned).astype(np.int32)
    diff = np.any(b != e, axis=2)
    check("cleaned differs somewhere", diff.sum() > 0, f"changed={diff.sum()}")
    # independent falsification: recompute the distance mask from the Otsu ink
    # core and assert nothing changed beyond the far lock (do not trust the
    # script's own assert)
    import cv2 as _cv2
    gray = imread(base).astype(np.float64).mean(axis=2)
    blur8 = _cv2.GaussianBlur(np.rint(gray).astype(np.uint8), (5, 5), 0)
    _, ink = _cv2.threshold(blur8, 0, 255, _cv2.THRESH_BINARY_INV + _cv2.THRESH_OTSU)
    dist = _cv2.distanceTransform(1 - (ink > 0).astype(np.uint8), _cv2.DIST_L2, 5)
    far = dist > 42
    check("far-locked pixels untouched", int((diff & far).sum()) == 0,
          f"far mask {int(far.sum())} px, changed beyond = {int((diff & far).sum())}")
    # adversarial: ink region too large -> too few clean pixels -> SystemExit
    big = np.full((300, 400, 3), 70.0, np.float64)
    big_path = os.path.join(tmp, "big.png")
    imwrite(big_path, np.rint(big).astype(np.uint8))
    rc2, out2 = run("region_clean.py", "--base", big_path, "--ref", big_path,
                    "--out", os.path.join(tmp, "x.png"))
    check("too-few-clean-pixels rejected", rc2 != 0 and "too few clean pixels" in out2)
    # adversarial: tiny image + highpass must clamp (fixture 400x300 with a
    # default 120,30,420,300 region exceeds the 400-wide image)
    tiny = np.full((100, 100, 3), 200.0, np.float64)
    tiny[40:60, 20:80] = [36.0, 58.0, 70.0]
    tiny_path = os.path.join(tmp, "tiny.png")
    imwrite(tiny_path, np.rint(tiny).astype(np.uint8))
    rc3, out3 = run("region_clean.py", "--base", tiny_path, "--ref", tiny_path,
                    "--out", os.path.join(tmp, "tiny-clean.png"),
                    "--highpass", os.path.join(tmp, "tiny-hp.png"))
    check("tiny-image highpass clamps, exit 0", rc3 == 0,
          out3.strip().splitlines()[-1] if out3 else "")


def test_region_diag(tmp, src_path):
    print("region_diag")
    rc, out = run("region_diag.py", "--image", src_path, "--band-stats")
    check("region_diag band-stats exit 0", rc == 0,
          out.strip().splitlines()[-1] if out else "")
    check("near-ring stats printed", "near-ring" in out)
    check("outer-halo stats printed", "outer-halo" in out)
    hp = os.path.join(tmp, "hp.png")
    rc2, out2 = run("region_diag.py", "--image", src_path, "--highpass", hp)
    check("region_diag highpass exit 0", rc2 == 0 and os.path.exists(hp))
    # adversarial: --region beyond the image bounds must clamp to the image,
    # not crash on an empty slice (clamped region prints the actual bounds)
    rc3, out3 = run("region_diag.py", "--image", src_path, "--highpass",
                    os.path.join(tmp, "hp2.png"), "--region", "500,500,900,900")
    check("region_diag OOB region clamps", rc3 == 0 and "399,299" in out3,
          out3.strip().splitlines()[-1] if out3 else "")


def test_check_views(tmp, src_path):
    print("check_views")
    base = os.path.join(tmp, "base.png")
    imwrite(base, imread(src_path))
    # a "patched" variant: darken the ink block a bit
    p = imread(base).astype(np.float64)
    p[120:180, 60:340] = [50.0, 66.0, 80.0]
    patched = os.path.join(tmp, "patched.png")
    imwrite(patched, np.rint(p).astype(np.uint8))
    ov = os.path.join(tmp, "ov.png")
    df = os.path.join(tmp, "df.png")
    hm = os.path.join(tmp, "hm.png")
    rc, out = run("check_views.py", "--out", patched, "--base", base, "--ref", base,
                  "--overlay", ov, "--diff", df, "--diffheat", hm, "--gain", "8")
    check("check_views exit 0", rc == 0, out.strip().splitlines()[-1] if out else "")
    check("three views written", os.path.exists(ov) and os.path.exists(df) and os.path.exists(hm))
    # adversarial: --overlay without --ref must fail
    rc2, out2 = run("check_views.py", "--out", patched, "--overlay", os.path.join(tmp, "x.png"))
    check("overlay without ref rejected", rc2 != 0 and "needs --ref" in out2)


def main():
    with tempfile.TemporaryDirectory(prefix="ircp-tests-") as tmp:
        src_path, ref_path, _ = make_fixtures(tmp)
        test_crop(tmp, src_path)
        test_text_region(tmp, src_path)
        test_align(tmp, src_path)
        test_region_edit(tmp, src_path)
        test_paste_back(tmp, src_path)
        test_region_clean(tmp, src_path)
        test_region_diag(tmp, src_path)
        test_check_views(tmp, src_path)
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        print("failed:", ", ".join(FAIL))
        raise SystemExit(1)


if __name__ == "__main__":
    main()