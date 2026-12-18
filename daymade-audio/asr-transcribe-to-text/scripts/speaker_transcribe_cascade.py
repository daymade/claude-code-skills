#!/usr/bin/env python3
"""LEGACY cascade multi-speaker transcription: WAV -> speaker-labeled transcript + CSV.

⚠️  LEGACY — superseded by speaker_transcribe.py (decoupled align architecture).
This cascade variant cuts the audio into per-turn slices and transcribes each
slice independently, which breaks ASR context at every cut and measurably
lowers transcription quality (homophone disambiguation, sentence boundary
detection). The decoupled pipeline transcribes the full audio once and
attaches speaker labels afterward, keeping ASR context intact.

Kept for one narrow case: extremely noisy / heavy-overlap audio where
per-slice transcription isolates a dominant near-field speaker better than
session-level ASR. Everything else should use speaker_transcribe.py.

Chains the full pipeline so you don't reassemble it each time:
  diarize (pyannote @ MPS) -> merge same-speaker turns -> transcribe each turn
  (Qwen3-ASR MLX, bundled transcribe_local_mlx.py) -> stitch labels + text.

Full explanation and pitfalls: references/speaker_diarization.md.

Speaker labels are anonymous (SPEAKER_00, SPEAKER_01, ...). To map them to real
names, or unify a speaker across files, run voiceprint identification afterward
on the CSV -> references/voiceprint_speaker_id.md.

Prerequisite: HuggingFace token for pyannote (see diarize_speakers.py header).

Usage:
  uv run speaker_transcribe.py INPUT.wav OUTPUT_DIR [--device mps] [--max-gap 2.0]

Outputs (under OUTPUT_DIR):
  <stem>.diarization.json   raw pyannote segments
  <stem>.txt                [MM:SS - MM:SS] SPEAKER_xx\n text
  <stem>.csv                file,start,end,duration,speaker,text  (for review UIs)
"""
# /// script
# dependencies = ["pyannote.audio", "torch", "torchaudio"]
# ///
import argparse
import csv
import json
import os
import re
import subprocess
import sys
from pathlib import Path

os.environ["PYANNOTE_METRICS_ENABLED"] = "false"
os.environ["PYTORCH_ENABLE_MPS_FALLBACK"] = "0"

HERE = Path(__file__).resolve().parent
MLX_SCRIPT = HERE / "transcribe_local_mlx.py"
GPU_DEVICE_RE = re.compile(r"^(?:cuda|mps)(?::\d+)?$")
CPU_DEVICE_RE = re.compile(r"^cpu(?::\d+)?$")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def _torch_module():
    import torch

    return torch


def validate_gpu_device_arg(device):
    """Validate an explicit --device argument; refuse CPU and non-GPU values."""
    if device is None:
        return None
    normalized = str(device).strip().lower()
    if CPU_DEVICE_RE.fullmatch(normalized):
        raise ValueError(
            f"CPU inference is refused (--device {device!r}); "
            "use a GPU accelerator (cuda or mps)"
        )
    if not GPU_DEVICE_RE.fullmatch(normalized):
        raise ValueError(
            f"Unsupported device {device!r}; only GPU accelerators (cuda or mps) "
            "are supported and CPU inference is refused"
        )
    return normalized


def pick_device(device=None, torch_module=None):
    """Select an available GPU accelerator (cuda > mps); never fall back to CPU."""
    torch = torch_module or _torch_module()
    mps_backend = getattr(getattr(torch, "backends", None), "mps", None)
    mps_available = bool(mps_backend is not None and mps_backend.is_available())
    cuda_available = bool(torch.cuda.is_available())
    if device is not None:
        try:
            normalized = validate_gpu_device_arg(device)
        except ValueError as exc:
            raise RuntimeError(str(exc)) from exc
        if normalized.startswith("cuda") and not cuda_available:
            raise RuntimeError(
                f"Requested device {normalized!r} is unavailable (CUDA not available); "
                "CPU fallback is refused"
            )
        if normalized.startswith("mps") and not mps_available:
            raise RuntimeError(
                f"Requested device {normalized!r} is unavailable (MPS not available); "
                "CPU fallback is refused"
            )
        return normalized
    if cuda_available:
        return "cuda"
    if mps_available:
        return "mps"
    raise RuntimeError(
        "No GPU accelerator available (CUDA and MPS are unavailable); "
        "CPU inference is refused"
    )


def diarize(wav, device, *, torch_module=None, pipeline_cls=None):
    """Run pyannote 3.1 on GPU only; never fall back to CPU."""
    torch = torch_module or _torch_module()
    resolved_device = pick_device(device, torch_module=torch)
    if pipeline_cls is None:
        from pyannote.audio import Pipeline as pipeline_cls
    pipeline = pipeline_cls.from_pretrained("pyannote/speaker-diarization-3.1")
    pipeline.to(torch.device(resolved_device))
    result = pipeline(str(wav))
    diar = result.exclusive_speaker_diarization
    segs = [{"start": round(s.start, 3), "end": round(s.end, 3), "speaker": lbl}
            for s, _, lbl in diar.itertracks(yield_label=True)]
    segs.sort(key=lambda x: x["start"])
    return segs


def merge_turns(segments, max_gap=2.0):
    """Merge adjacent same-speaker segments with a gap <= max_gap seconds.

    Diarization emits many short fragments; without this you get hundreds of
    sub-second lines, each a separate transcription call. Merging makes readable
    turns and cuts model calls.
    """
    if not segments:
        return []
    turns = []
    cur = dict(segments[0])
    for s in segments[1:]:
        if s["speaker"] == cur["speaker"] and s["start"] - cur["end"] <= max_gap:
            cur["end"] = s["end"]
        else:
            turns.append(cur)
            cur = dict(s)
    turns.append(cur)
    for t in turns:
        t["duration"] = round(t["end"] - t["start"], 3)
    return turns


def slice_and_transcribe(wav, turns, seg_dir, language="Chinese", timeout=600, ffmpeg_timeout=120):
    """Cut each turn's audio and transcribe the slices in one batched MLX call."""
    seg_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, t in enumerate(turns):
        p = seg_dir / f"{i:04d}_{int(t['start']*1000)}_{int(t['end']*1000)}_{t['speaker']}.wav"
        if not p.exists():
            subprocess.run(
                ["ffmpeg", "-y", "-i", str(wav), "-vn", "-acodec", "pcm_s16le",
                 "-ar", "16000", "-ac", "1", "-ss", f"{t['start']:.3f}",
                 "-to", f"{t['end']:.3f}", str(p)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                timeout=ffmpeg_timeout)
        paths.append(p)
    if paths:
        log(f"Transcribing {len(paths)} turns (Qwen3-ASR MLX)...")
        # Model loads once for the whole batch — cheap per turn.
        subprocess.run(["uv", "run", str(MLX_SCRIPT), "--output-dir", str(seg_dir),
                        "--language", language] + [str(p) for p in paths],
                       check=True, timeout=timeout)
    texts = []
    for t, p in zip(turns, paths):
        tp = p.with_suffix(".txt")
        texts.append((t, tp.read_text(encoding="utf-8").strip() if tp.exists() else ""))
    return texts


def fmt(sec):
    m, s = int(sec // 60), int(sec % 60)
    return f"{m:02d}:{s:02d}.{int((sec % 1) * 1000):03d}"


def write_outputs(turn_texts, stem, wav_name, out_dir):
    txt = out_dir / f"{stem}.txt"
    csv_path = out_dir / f"{stem}.csv"
    lines = [f"# File: {wav_name}", f"# Turns: {len(turn_texts)}", ""]
    for t, text in turn_texts:
        lines += [f"[{fmt(t['start'])} - {fmt(t['end'])}] {t['speaker']}", text, ""]
    txt.write_text("\n".join(lines), encoding="utf-8")
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", "start", "end", "duration", "speaker", "text"])
        for t, text in turn_texts:
            w.writerow([wav_name, t["start"], t["end"], t["duration"], t["speaker"], text])
    log(f"Wrote {txt} and {csv_path}")


def main():
    ap = argparse.ArgumentParser(description="Multi-speaker transcription pipeline")
    ap.add_argument("wav", type=Path, help="16kHz mono WAV")
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--device", default=None, help="mps / cuda (default: auto GPU; cpu is refused)")
    ap.add_argument("--max-gap", type=float, default=2.0, help="merge same-speaker gap (s)")
    ap.add_argument("--language", default="Chinese")
    args = ap.parse_args()

    try:
        validated_device = validate_gpu_device_arg(args.device)
    except ValueError as exc:
        ap.error(str(exc))

    try:
        device = pick_device(validated_device)
    except RuntimeError as exc:
        ap.exit(1, f"ERROR: {exc}\n")
    log(f"Device: {device}")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    stem = args.wav.stem

    segments = diarize(args.wav, device)
    (args.out_dir / f"{stem}.diarization.json").write_text(
        json.dumps({"num_speakers": len({s['speaker'] for s in segments}),
                    "segments": segments}, ensure_ascii=False, indent=2), encoding="utf-8")
    turns = merge_turns(segments, args.max_gap)
    log(f"{len(segments)} segments -> {len(turns)} turns, "
        f"{len({s['speaker'] for s in segments})} speakers")

    turn_texts = slice_and_transcribe(
        args.wav, turns, args.out_dir / f"{stem}.turns", language=args.language)
    write_outputs(turn_texts, stem, args.wav.name, args.out_dir)


if __name__ == "__main__":
    main()
