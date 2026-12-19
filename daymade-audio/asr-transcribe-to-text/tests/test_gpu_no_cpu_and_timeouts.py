"""Bidirectional regression tests for GPU-only neural inference and subprocess timeouts."""
import argparse
import ast
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch


SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL_ROOT / "scripts"


def load_script(name, *, stub_numpy=False):
    spec = importlib.util.spec_from_file_location(f"{name}_under_test", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    if stub_numpy:
        with patch.dict(sys.modules, {"numpy": ModuleType("numpy")}):
            spec.loader.exec_module(module)
    else:
        spec.loader.exec_module(module)
    return module


def make_fake_torch(*, cuda=False, mps=False, has_mps_backend=True):
    backends = SimpleNamespace(mps=SimpleNamespace(is_available=lambda: mps)) if has_mps_backend else SimpleNamespace()
    return SimpleNamespace(
        cuda=SimpleNamespace(is_available=lambda: cuda),
        backends=backends,
        device=lambda name: f"torch.device({name})",
    )


class GpuNoCpuFallbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.cascade = load_script("speaker_transcribe_cascade")
        self.diarize = load_script("diarize_speakers")
        self.speaker = load_script("speaker_transcribe")
        self.voiceprint = load_script("voiceprint_id", stub_numpy=True)

    def test_pick_device_prefers_cuda_then_mps_and_refuses_no_gpu_across_all_modules(self):
        for name, mod in (
            ("speaker_transcribe_cascade", self.cascade),
            ("diarize_speakers", self.diarize),
            ("voiceprint_id", self.voiceprint),
        ):
            with self.subTest(module=name):
                self.assertEqual(mod.pick_device(None, torch_module=make_fake_torch(cuda=True, mps=True)), "cuda")
                self.assertEqual(mod.pick_device(None, torch_module=make_fake_torch(cuda=False, mps=True)), "mps")
                self.assertEqual(mod.pick_device("cuda:0", torch_module=make_fake_torch(cuda=True, mps=False)), "cuda:0")
                self.assertEqual(mod.pick_device("MPS", torch_module=make_fake_torch(cuda=False, mps=True)), "mps")
                with self.assertRaisesRegex(RuntimeError, "CPU inference is refused"):
                    mod.pick_device(None, torch_module=make_fake_torch(cuda=False, mps=False))
                with self.assertRaisesRegex(RuntimeError, "CPU inference is refused"):
                    mod.pick_device(None, torch_module=make_fake_torch(cuda=False, has_mps_backend=False))

    def test_pick_device_rejects_cpu_non_gpu_and_unavailable_accelerators(self):
        gpu_torch = make_fake_torch(cuda=True, mps=True)
        for name, mod in (
            ("speaker_transcribe_cascade", self.cascade),
            ("diarize_speakers", self.diarize),
            ("voiceprint_id", self.voiceprint),
        ):
            for bad in ("cpu", "CPU", "cpu:0", " cpu ", "xpu", "meta", ""):
                with self.subTest(module=name, device=bad):
                    with self.assertRaisesRegex(RuntimeError, "CPU inference is refused"):
                        mod.pick_device(bad, torch_module=gpu_torch)
            with self.subTest(module=name, case="cuda_unavailable"):
                with self.assertRaisesRegex(RuntimeError, "CUDA not available"):
                    mod.pick_device("cuda", torch_module=make_fake_torch(cuda=False, mps=True))
            with self.subTest(module=name, case="mps_unavailable"):
                with self.assertRaisesRegex(RuntimeError, "MPS not available"):
                    mod.pick_device("mps", torch_module=make_fake_torch(cuda=True, mps=False))

    def test_cascade_diarize_never_retries_on_cpu_after_gpu_runtime_error(self):
        fake_torch = make_fake_torch(cuda=False, mps=True)
        moved_devices = []
        call_count = 0

        class FakePipeline:
            @classmethod
            def from_pretrained(cls, _model_id):
                return cls()

            def to(self, device):
                moved_devices.append(device)
                return self

            def __call__(self, _wav):
                nonlocal call_count
                call_count += 1
                raise RuntimeError("MPS kernel failure")

        with self.assertRaisesRegex(RuntimeError, "MPS kernel failure"):
            self.cascade.diarize(
                self.root / "sample.wav",
                "mps",
                torch_module=fake_torch,
                pipeline_cls=FakePipeline,
            )
        self.assertEqual(moved_devices, ["torch.device(mps)"])
        self.assertEqual(call_count, 1)

    def test_cascade_diarize_succeeds_on_available_gpu_without_cpu(self):
        fake_torch = make_fake_torch(cuda=True, mps=False)
        moved_devices = []

        class FakeDiarization:
            def itertracks(self, yield_label=False):
                assert yield_label
                yield SimpleNamespace(start=1.5, end=3.0), None, "SPEAKER_01"
                yield SimpleNamespace(start=0.0, end=1.2), None, "SPEAKER_00"

        class FakePipeline:
            @classmethod
            def from_pretrained(cls, _model_id):
                return cls()

            def to(self, device):
                moved_devices.append(device)
                return self

            def __call__(self, _wav):
                return SimpleNamespace(exclusive_speaker_diarization=FakeDiarization())

        segs = self.cascade.diarize(
            self.root / "sample.wav",
            None,
            torch_module=fake_torch,
            pipeline_cls=FakePipeline,
        )
        self.assertEqual(moved_devices, ["torch.device(cuda)"])
        self.assertEqual(
            segs,
            [
                {"start": 0.0, "end": 1.2, "speaker": "SPEAKER_00"},
                {"start": 1.5, "end": 3.0, "speaker": "SPEAKER_01"},
            ],
        )

    def test_cli_rejects_device_cpu_before_model_import_across_all_four_scripts(self):
        stubs = self.root / "stubs"
        stubs.mkdir()
        (stubs / "numpy.py").write_text("", encoding="utf-8")
        for forbidden in ("torch", "pyannote", "funasr"):
            (stubs / f"{forbidden}.py").write_text(
                f"raise AssertionError('{forbidden} must not import on --device cpu')\n",
                encoding="utf-8",
            )
        profile = self.root / "empty-profile.json"
        profile.write_text("{}", encoding="utf-8")
        env = {
            **os.environ,
            "PYTHONPATH": str(stubs),
            "HOME": str(self.root),
            "XDG_CONFIG_HOME": str(self.root / "xdg"),
            "DAYMADE_AUDIO_CONFIG": str(profile),
        }
        cases = [
            ("speaker_transcribe_cascade.py", ["in.wav", str(self.root / "out"), "--device", "cpu"]),
            ("diarize_speakers.py", ["in.wav", str(self.root / "out.json"), "--device", "cpu"]),
            ("diarize_speakers.py", ["in.wav", str(self.root / "out.json"), "--device", "CPU:0"]),
            ("speaker_transcribe.py", ["in.wav", str(self.root / "out"), "--device", "cpu"]),
            ("voiceprint_id.py", ["--device", "cpu", "match", "--refs", "r.json", "--audio", "a.wav", "--diar", "d.json"]),
            ("voiceprint_id.py", ["--device", "CPU:0", "enroll", "--refs", "r.json", "--name", "A", "--audio", "a.wav", "--spans", "0-1"]),
        ]
        for script_name, argv in cases:
            with self.subTest(script=script_name, argv=argv):
                res = subprocess.run(
                    [sys.executable, str(SCRIPTS / script_name), *argv],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                self.assertEqual(res.returncode, 2, res.stderr)
                self.assertIn("CPU inference is refused", res.stderr)
                self.assertNotIn("must not import", res.stderr)

    def test_cascade_and_voiceprint_cli_fail_explicitly_when_no_gpu_available(self):
        stubs = self.root / "no_gpu_stubs"
        stubs.mkdir()
        (stubs / "numpy.py").write_text("", encoding="utf-8")
        (stubs / "torch.py").write_text(
            "class _C:\n"
            "    @staticmethod\n"
            "    def is_available(): return False\n"
            "class _M:\n"
            "    @staticmethod\n"
            "    def is_available(): return False\n"
            "class _B:\n"
            "    mps = _M\n"
            "cuda = _C\n"
            "backends = _B\n"
            "def device(name): return name\n",
            encoding="utf-8",
        )
        (stubs / "funasr.py").write_text(
            "raise AssertionError('funasr must not load when no GPU is available')\n",
            encoding="utf-8",
        )
        (stubs / "pyannote.py").write_text(
            "raise AssertionError('pyannote must not load when no GPU is available')\n",
            encoding="utf-8",
        )
        profile = self.root / "empty-profile.json"
        profile.write_text("{}", encoding="utf-8")
        env = {
            **os.environ,
            "PYTHONPATH": str(stubs),
            "HOME": str(self.root),
            "XDG_CONFIG_HOME": str(self.root / "xdg"),
            "DAYMADE_AUDIO_CONFIG": str(profile),
        }

        cascade_res = subprocess.run(
            [sys.executable, str(SCRIPTS / "speaker_transcribe_cascade.py"), "in.wav", str(self.root / "out")],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(cascade_res.returncode, 1, cascade_res.stderr)
        self.assertIn("No GPU accelerator available", cascade_res.stderr)
        self.assertNotIn("must not load", cascade_res.stderr)

        vp_res = subprocess.run(
            [sys.executable, str(SCRIPTS / "voiceprint_id.py"), "match",
             "--refs", "r.json", "--audio", "a.wav", "--diar", "d.json"],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(vp_res.returncode, 1, vp_res.stderr)
        self.assertIn("No GPU accelerator available", vp_res.stderr)
        self.assertNotIn("must not load", vp_res.stderr)

    def test_voiceprint_cli_uses_detected_gpu_device(self):
        stubs = self.root / "mps_gpu_stubs"
        stubs.mkdir()
        captured = self.root / "automodel-device.json"
        (stubs / "numpy.py").write_text("", encoding="utf-8")
        (stubs / "torch.py").write_text(
            "class _C:\n"
            "    @staticmethod\n"
            "    def is_available(): return False\n"
            "class _M:\n"
            "    @staticmethod\n"
            "    def is_available(): return True\n"
            "class _B:\n"
            "    mps = _M\n"
            "cuda = _C\n"
            "backends = _B\n",
            encoding="utf-8",
        )
        (stubs / "funasr.py").write_text(
            "import json, sys\nfrom pathlib import Path\n"
            "class AutoModel:\n"
            "    def __init__(self, **kwargs):\n"
            f"        Path({str(captured)!r}).write_text(json.dumps(kwargs))\n"
            "        sys.exit(42)\n",
            encoding="utf-8",
        )
        profile = self.root / "empty-profile.json"
        profile.write_text("{}", encoding="utf-8")
        env = {
            **os.environ,
            "PYTHONPATH": str(stubs),
            "HOME": str(self.root),
            "XDG_CONFIG_HOME": str(self.root / "xdg"),
            "DAYMADE_AUDIO_CONFIG": str(profile),
        }
        res = subprocess.run(
            [sys.executable, str(SCRIPTS / "voiceprint_id.py"), "match",
             "--refs", "r.json", "--audio", "a.wav", "--diar", "d.json"],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(res.returncode, 42, res.stderr)
        self.assertEqual(json.loads(captured.read_text(encoding="utf-8"))["device"], "mps")

    def test_speaker_diarize_all_rejects_cpu_device_and_cpu_cached_bundles(self):
        wav = self.root / "sample.wav"
        wav.write_bytes(b"synthetic")
        with self.assertRaisesRegex(RuntimeError, "CPU inference is refused"):
            self.speaker.diarize_all([wav], self.root, "cpu", False)

        out = self.root / "bundle"
        out.mkdir()
        decoder = self.root / "fake-ffmpeg"
        decoder.write_text("#!/bin/sh\nprintf 'ffmpeg fixture\\n'\n", encoding="utf-8")
        decoder.chmod(0o700)
        contract = self.diarize.ffmpeg_contract(decoder)
        (out / "sample.txt").write_text("[00:00.000 - 00:01.000] SPEAKER_00\nhi\n", encoding="utf-8")
        (out / "sample.csv").write_text("file,start,end,duration,speaker,text\nsample.wav,0,1,1,SPEAKER_00,hi\n", encoding="utf-8")
        (out / "sample.diarization.json").write_text(
            json.dumps({"device": "cpu", "segments": [{"start": 0.0, "end": 1.0, "speaker": "SPEAKER_00"}]}),
            encoding="utf-8",
        )
        (out / "sample.alignment.json").write_text(json.dumps({"report": {"trustworthy": True}}), encoding="utf-8")
        params = {"language": "Chinese", "initial_prompt": None, "device": None,
                  "decoder": contract, "max_gap": 2.0, "text_file": None}
        self.speaker._write_final_receipt(wav, out, "sample", params)
        args = argparse.Namespace(
            inputs=[wav], out_dir=out, ffmpeg_path=decoder, language="Chinese",
            initial_prompt=None, device=None, max_gap=2.0, text_file=None,
        )
        self.assertEqual(self.speaker._reuse_completed_bundles(args), [wav])


class SubprocessTimeoutContractTests(unittest.TestCase):
    def test_all_production_scripts_set_explicit_timeout_on_blocking_subprocess_calls(self):
        missing = []
        blocking_calls = {"run", "check_output", "check_call", "call"}
        for path in sorted(SCRIPTS.rglob("*.py")):
            if "tests" in path.parts or "__pycache__" in path.parts:
                continue
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                fn = node.func
                call_name = None
                if (
                    isinstance(fn, ast.Attribute)
                    and isinstance(fn.value, ast.Name)
                    and fn.value.id == "subprocess"
                    and fn.attr in blocking_calls
                ):
                    call_name = f"subprocess.{fn.attr}"
                elif isinstance(fn, ast.Name) and fn.id in {"run_command", "command_runner"}:
                    call_name = fn.id
                if call_name is None:
                    continue
                if not any(kw.arg == "timeout" for kw in node.keywords):
                    missing.append(f"{path.relative_to(SCRIPTS)}:{node.lineno} ({call_name})")
        self.assertEqual(missing, [], f"Production subprocess calls missing timeout=: {missing}")

    def test_diarize_load_audio_forwards_timeout_and_wraps_expiry(self):
        diarize = load_script("diarize_speakers")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_ffmpeg = root / "ffmpeg"
            fake_ffmpeg.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            fake_ffmpeg.chmod(0o700)
            audio = root / "in.wav"
            audio.write_bytes(b"wav")
            seen = {}

            def runner(cmd, **kwargs):
                seen.update(kwargs)
                raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

            with self.assertRaisesRegex(RuntimeError, "ffmpeg decode timed out after 7s"):
                diarize.load_audio_from_ffmpeg(
                    audio,
                    ffmpeg_path=fake_ffmpeg,
                    run_command=runner,
                    decode_timeout=7,
                )
            self.assertEqual(seen["timeout"], 7)

    def test_cascade_slice_and_voiceprint_ffmpeg_pass_explicit_timeout(self):
        cascade = load_script("speaker_transcribe_cascade")
        voiceprint = load_script("voiceprint_id", stub_numpy=True)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav = root / "in.wav"
            wav.write_bytes(b"wav")
            calls = []

            def fake_run(cmd, **kwargs):
                calls.append((cmd, kwargs))
                return subprocess.CompletedProcess(cmd, 0)

            with patch.object(cascade.subprocess, "run", side_effect=fake_run):
                cascade.slice_and_transcribe(
                    wav,
                    [{"start": 0.0, "end": 1.0, "speaker": "SPEAKER_00"}],
                    root / "turns",
                    timeout=90,
                    ffmpeg_timeout=45,
                )
            self.assertEqual(calls[0][1]["timeout"], 45)
            self.assertEqual(calls[1][1]["timeout"], 90)

            fake_sf = ModuleType("soundfile")
            fake_sf.read = lambda _path: (SimpleNamespace(ndim=1), 16000)
            voiceprint.np = SimpleNamespace(asarray=lambda v, dtype=None: v, float32=float)
            vp_calls = []

            def fake_vp_run(cmd, **kwargs):
                vp_calls.append((cmd, kwargs))
                return subprocess.CompletedProcess(cmd, 0)

            with (
                patch.dict(sys.modules, {"soundfile": fake_sf}),
                patch.object(voiceprint.subprocess, "run", side_effect=fake_vp_run),
            ):
                voiceprint.load_audio_16k(wav, timeout=123)
            self.assertEqual(vp_calls[0][1]["timeout"], 123)

    def test_artifact_cache_and_diarize_all_reject_cpu_diarization_even_with_previous_sha(self):
        speaker = load_script("speaker_transcribe")
        transitions = json.loads((SCRIPTS / "dispatch_compatibility.json").read_text(encoding="utf-8"))["transitions"]
        prev_diar_sha = transitions["diarize_speakers.py"]["previous_sha256"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav = root / "sample.wav"
            wav.write_bytes(b"RIFFdemo")
            diar = root / "sample.diarization.json"
            diar.write_text(json.dumps({"device": "cpu", "segments": []}), encoding="utf-8")
            decoder = {"path": "/usr/bin/ffmpeg", "sha256": "abc"}
            params = {"device": "auto", "decoder": decoder}
            prov = speaker._cache_contract(wav, "diarize_speakers.py", params)
            prov["producer"]["sha256"] = prev_diar_sha
            prov["artifact_sha256"] = speaker._sha256_file(diar)
            speaker._artifact_provenance_path(diar).write_text(json.dumps(prov), encoding="utf-8")

            # Must reject CPU-diarized artifact even though provenance matches previous_sha256.
            self.assertFalse(
                speaker._artifact_cache_valid(wav, diar, "diarize_speakers.py", params)
            )
            # And a GPU-diarized artifact with the same provenance contract is accepted.
            diar.write_text(json.dumps({"device": "mps", "segments": []}), encoding="utf-8")
            prov["artifact_sha256"] = speaker._sha256_file(diar)
            speaker._artifact_provenance_path(diar).write_text(json.dumps(prov), encoding="utf-8")
            self.assertTrue(
                speaker._artifact_cache_valid(wav, diar, "diarize_speakers.py", params)
            )

    def test_waveform_kills_child_process_group_on_timeout_and_rejects_bad_timeout(self):
        import time
        spec = importlib.util.spec_from_file_location(
            "prepare_project_mod", SCRIPTS / "review-workbench" / "prepare_project.py"
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            audio = root / "in.wav"
            audio.write_bytes(b"wav")
            for bad in (0, -1, float("nan"), float("inf"), True):
                with self.assertRaisesRegex(mod.PrepareError, "positive"):
                    mod._waveform(audio, 1.0, "/bin/sh", timeout=bad)
            wrapper = root / "hang_ffmpeg.sh"
            wrapper.write_text("#!/bin/sh\nsleep 30\n", encoding="utf-8")
            wrapper.chmod(0o700)
            t0 = time.monotonic()
            with self.assertRaisesRegex(mod.PrepareError, "timed out"):
                mod._waveform(audio, 1.0, str(wrapper), timeout=0.3)
            elapsed = time.monotonic() - t0
            self.assertLess(elapsed, 3.0, f"Child process held stdout open for {elapsed:.2f}s")

    def test_prepare_asr_input_rejects_nonpositive_timeout(self):
        r = subprocess.run(
            [sys.executable, str(SCRIPTS / "prepare_asr_input.py"), "in.wav", "-o", "out.wav", "--timeout", "0"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--timeout must be > 0", r.stderr)

    def test_word_timestamps_whisper_require_metal_refuses_unavailable_gpu(self):
        wtw = load_script("word_timestamps_whisper")
        fake_mx_off = SimpleNamespace(
            metal=SimpleNamespace(is_available=lambda: False),
            gpu="gpu",
            set_default_device=lambda d: None,
            default_device=lambda: "Device(cpu, 0)",
        )
        with self.assertRaisesRegex(RuntimeError, "Metal GPU is unavailable"):
            wtw.require_metal(fake_mx_off)
        fake_mx_ok = SimpleNamespace(
            metal=SimpleNamespace(is_available=lambda: True),
            gpu="gpu",
            set_default_device=lambda d: None,
            default_device=lambda: "Device(gpu, 0)",
        )
        self.assertEqual(wtw.require_metal(fake_mx_ok), "Device(gpu, 0)")


if __name__ == "__main__":
    unittest.main()
