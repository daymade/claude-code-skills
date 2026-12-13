"""Hermetic tests for macos-watchdog LaunchAgent template and installer defaults."""

import os
from pathlib import Path
import plistlib
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest


SKILL_DIR = Path(__file__).resolve().parents[1]
TEMPLATE_PLIST = SKILL_DIR / "assets" / "launchagent.template.plist"
INSTALLER_SCRIPT = SKILL_DIR / "scripts" / "new-launchagent.sh"


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class TemplateDefaultsTests(unittest.TestCase):
    def test_template_parses_and_uses_quiet_boot_hygiene_defaults(self):
        data = plistlib.loads(TEMPLATE_PLIST.read_bytes())
        self.assertEqual(data["Label"], "com.example.my-watch")
        self.assertIs(data["RunAtLoad"], False)
        self.assertEqual(data["ProcessType"], "Background")
        self.assertEqual(data["Nice"], 10)
        self.assertIs(data["LowPriorityIO"], True)
        self.assertEqual(data["ThrottleInterval"], 10)
        self.assertGreaterEqual(data["StartInterval"], 60)
        self.assertIn("StandardOutPath", data)
        self.assertIn("StandardErrorPath", data)
        self.assertNotIn("KeepAlive", data)

    def test_template_passes_plutil_lint_when_available(self):
        plutil = shutil.which("plutil")
        if not plutil:
            self.skipTest("plutil is macOS-only")
        res = subprocess.run(
            [plutil, "-lint", str(TEMPLATE_PLIST)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr or res.stdout)


class InstallerDefaultsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.tmp_dir = self.root / "tmp"
        self.tmp_dir.mkdir()
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.state_dir = self.root / "state"
        self.state_dir.mkdir()

        self.program = self.root / "dummy-watch.sh"
        _write_executable(self.program, "#!/bin/sh\nexit 0\n")

        # Validate generated plist XML with stdlib plistlib on both Linux and macOS.
        _write_executable(
            self.bin_dir / "plutil",
            f"""#!/bin/sh
if [ "$1" = "-lint" ] && [ -f "$2" ]; then
  exec "{sys.executable}" -c 'import plistlib, sys; plistlib.loads(open(sys.argv[1], "rb").read())' "$2"
fi
exit 1
""",
        )

        # Stateful stub launchctl tracking loaded labels and call order.
        _write_executable(
            self.bin_dir / "launchctl",
            f"""#!/bin/sh
STATE_DIR="{self.state_dir}"
echo "$*" >> "$STATE_DIR/calls.log"
cmd="$1"
case "$cmd" in
  print)
    target="$2"
    label="${{target##*/}}"
    [ -f "$STATE_DIR/$label.loaded" ] && exit 0
    exit 113
    ;;
  bootstrap)
    plist="$3"
    base="$(basename "$plist" .plist)"
    touch "$STATE_DIR/$base.loaded"
    exit 0
    ;;
  bootout)
    target="$2"
    label="${{target##*/}}"
    rm -f "$STATE_DIR/$label.loaded"
    exit 0
    ;;
  *)
    exit 1
    ;;
esac
""",
        )

        self.env = os.environ.copy()
        self.env["HOME"] = str(self.home)
        # Include trailing slash like macOS $TMPDIR to verify path normalization.
        self.env["TMPDIR"] = str(self.tmp_dir) + "/"
        self.env["PATH"] = f"{self.bin_dir}:{self.env.get('PATH', '/usr/bin:/bin')}"

    def _run_installer(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["/bin/bash", str(INSTALLER_SCRIPT), *args],
            env=self.env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    def test_default_install_emits_boot_hygiene_defaults(self):
        label = "com.example.boot-hygiene"
        res = self._run_installer(label, str(self.program), "300", "--", "heal", "--quiet")
        self.assertEqual(res.returncode, 0, res.stderr or res.stdout)

        plist_path = self.home / "Library" / "LaunchAgents" / f"{label}.plist"
        self.assertTrue(plist_path.is_file())
        data = plistlib.loads(plist_path.read_bytes())

        self.assertEqual(data["Label"], label)
        self.assertEqual(data["ProgramArguments"], [str(self.program), "heal", "--quiet"])
        self.assertEqual(data["StartInterval"], 300)
        self.assertIs(data["RunAtLoad"], False)
        self.assertEqual(data["ThrottleInterval"], 10)
        self.assertEqual(data["ProcessType"], "Background")
        self.assertEqual(data["Nice"], 10)
        self.assertIs(data["LowPriorityIO"], True)
        self.assertEqual(data["StandardOutPath"], str(self.home / "Library" / "Logs" / f"{label}.out.log"))
        self.assertEqual(data["StandardErrorPath"], str(self.home / "Library" / "Logs" / f"{label}.err.log"))
        self.assertNotIn("KeepAlive", data)

        plutil = shutil.which("plutil")
        if plutil:
            lint = subprocess.run([plutil, "-lint", str(plist_path)], capture_output=True, text=True, check=False)
            self.assertEqual(lint.returncode, 0, lint.stderr or lint.stdout)

    def test_run_at_load_flag_opts_in_and_reinstall_boots_out_first(self):
        label = "com.example.boot-optin"
        first = self._run_installer(label, str(self.program), "300")
        self.assertEqual(first.returncode, 0, first.stderr or first.stdout)

        second = self._run_installer(label, str(self.program), "300", "--run-at-load")
        self.assertEqual(second.returncode, 0, second.stderr or second.stdout)

        plist_path = self.home / "Library" / "LaunchAgents" / f"{label}.plist"
        data = plistlib.loads(plist_path.read_bytes())
        self.assertIs(data["RunAtLoad"], True)
        self.assertEqual(data["ProcessType"], "Background")
        self.assertEqual(data["Nice"], 10)
        self.assertIs(data["LowPriorityIO"], True)

        calls = (self.state_dir / "calls.log").read_text(encoding="utf-8").splitlines()
        self.assertTrue(any(line.startswith("bootout ") for line in calls), calls)

    def test_rejects_invalid_interval_and_relative_program_without_writing_plist(self):
        for args in (
            ("com.example.bad-interval", str(self.program), "10"),
            ("com.example.bad-path", "relative/watch.sh", "300"),
        ):
            res = self._run_installer(*args)
            self.assertEqual(res.returncode, 2, args)
            plist_path = self.home / "Library" / "LaunchAgents" / f"{args[0]}.plist"
            self.assertFalse(plist_path.exists())


if __name__ == "__main__":
    unittest.main()
