from __future__ import annotations

import fcntl
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "claude-profiles.sh"
IMPORT = "@~/.claude/CLAUDE.md"


class ProfileInstructionTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="profile-instructions-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.home = self.root / "home with spaces"
        self.base = self.home / ".claude"
        self.profiles = self.home / ".claude-profiles"
        self.settings = self.base / "settings"
        self.settings.mkdir(parents=True)
        (self.base / "rules").mkdir()
        self.main_instructions = self.base / "CLAUDE.md"
        self.main_instructions.write_text("# global sentinel\n", encoding="utf-8")
        helpers = self.root / "profile helpers"
        helpers.mkdir()
        for name in (SCRIPT.name, "claude-plugins-sync.py"):
            shutil.copy2(SCRIPT.with_name(name), helpers / name)
        self.env = {
            "HOME": str(self.home),
            "PATH": os.environ["PATH"],
            "ZDOTDIR": str(self.home),
            "CLAUDE_BASE_DIR": str(self.base),
            "CLAUDE_PROFILES_DIR": str(self.profiles),
            "CLAUDE_PROFILES_CONFIG_DIR": str(helpers),
        }

    def add_profile(self, name: str, content: str | None = None) -> Path:
        (self.settings / f"{name}.json").write_text("{}\n", encoding="utf-8")
        directory = self.profiles / name
        directory.mkdir(parents=True)
        if content is not None:
            (directory / "CLAUDE.md").write_text(content, encoding="utf-8")
        return directory

    def run_profile(self, command: str, *, shell: str = "/bin/bash", stdin: str = "") -> subprocess.CompletedProcess[str]:
        code = f"source {shlex.quote(str(SCRIPT))}\n{command}"
        return subprocess.run(
            [shell, "-c", code],
            env=self.env,
            input=stdin,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )

    def test_init_refuses_missing_helper_before_creating_profile_state(self) -> None:
        profile = self.add_profile("missing")
        self.env["CLAUDE_PROFILES_CONFIG_DIR"] = str(self.root / "no-helpers")
        result = self.run_profile("claude-profiles-init --repair")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(list(profile.iterdir()), [])

    def test_direct_init_refuses_unavailable_callback_before_sync(self) -> None:
        profile = self.add_profile("unavailable")
        plugins = self.base / "plugins"
        plugins.mkdir()
        marketplace = plugins / "known_marketplaces.json"
        marketplace.write_text("{}")
        (self.base / "settings.json").write_text("{}")
        before = marketplace.lstat().st_ino
        helpers = Path(self.env["CLAUDE_PROFILES_CONFIG_DIR"])
        launcher = helpers / SCRIPT.name
        launcher.unlink()
        guard = self.base / ".daymade-skill-sync.lock.guard"
        for script, diagnostic in (
            (None, "cannot load profile initialization callback"),
            ("return 1\n", "cannot load profile initialization callback"),
            ("exit 10\n", "cannot load profile initialization callback"),
            (":\n", "profile initialization entry missing"),
            ("_initialize_profile_state() { return 1; }\n", "callback did not report completion"),
        ):
            with self.subTest(script=script):
                if script is not None:
                    launcher.write_text(script)
                result = subprocess.run(
                    [sys.executable, str(helpers / "claude-plugins-sync.py"), "--init-profiles", "repair"],
                    env=self.env, text=True, capture_output=True, timeout=10,
                )
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(diagnostic, result.stderr)
                self.assertEqual(list(profile.iterdir()), [])
                self.assertEqual(marketplace.lstat().st_ino, before)
                self.assertFalse((self.base / ".daymade-skill-sync.lock").exists())
                with guard.open("rb") as released:
                    fcntl.flock(released, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_direct_init_with_instruction_warning_completes_sync(self) -> None:
        profile = self.add_profile("warning")
        instruction_dir = profile / "CLAUDE.md"
        instruction_dir.mkdir()
        (instruction_dir / "keep").write_text("local")
        (self.base / "settings.json").write_text("{}")
        plugins = self.base / "plugins"
        plugins.mkdir()
        (plugins / "known_marketplaces.json").write_text("{}")
        backup = plugins / "installed_plugins.json.source-sync-backup-old"
        backup.write_text("history")
        helper = Path(self.env["CLAUDE_PROFILES_CONFIG_DIR"]) / "claude-plugins-sync.py"
        result = subprocess.run(
            [sys.executable, str(helper), "--init-profiles", "repair"],
            env=self.env, text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("CLAUDE.md import issue", result.stderr)
        self.assertEqual((instruction_dir / "keep").read_text(), "local")
        self.assertEqual((profile / "plugins" / backup.name).resolve(strict=True), backup)
        self.assertTrue((profile / ".claude.json").is_file())
        self.assertFalse((self.base / ".daymade-skill-sync.lock").exists())

    def test_init_preflights_all_profiles_before_creating_state(self) -> None:
        healthy = self.add_profile("a-ready")
        blocked = self.add_profile("z-blocked")
        collision = blocked / ".claude.json"
        collision.mkdir()
        sentry = collision / "sentry"
        sentry.write_bytes(b"preserve me")
        before = collision.lstat().st_ino
        result = self.run_profile("claude-profiles-init --repair")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn(str(collision), result.stderr)
        self.assertEqual(list(healthy.iterdir()), [])
        self.assertEqual(list(blocked.iterdir()), [collision])
        self.assertEqual(collision.lstat().st_ino, before)
        self.assertEqual(sentry.read_bytes(), b"preserve me")
        self.assertFalse((self.base / ".daymade-skill-sync.lock").exists())

    def test_init_repair_waits_before_writes_and_refuses_late_history(self) -> None:
        profile = self.add_profile("race")
        (self.base / "commands").mkdir()
        local = profile / "commands"
        local.mkdir()
        command = local / "local.txt"
        command.write_bytes(b"local command")
        before = command.lstat().st_ino
        plugins = profile / "plugins"
        plugins.mkdir()
        market = plugins / "known_marketplaces.json"
        market.write_text("{}")
        signal = self.root / "contended"
        (self.root / "sitecustomize.py").write_text(
            "import fcntl, os\n"
            "from pathlib import Path\n"
            "original = fcntl.flock\n"
            "def observed(fd, op):\n"
            "    try: return original(fd, op)\n"
            "    except BlockingIOError:\n"
            "        Path(os.environ['INIT_TEST_SIGNAL']).touch()\n"
            "        raise\n"
            "fcntl.flock = observed\n"
        )
        env = {**self.env, "INIT_TEST_SIGNAL": str(signal), "PYTHONPATH": str(self.root)}
        guard = self.base / ".daymade-skill-sync.lock.guard"
        marker = self.base / ".daymade-skill-sync.lock"
        guard.touch(mode=0o600)
        with guard.open("rb") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            marker.mkdir(mode=0o700)
            (marker / "pid").write_text(str(os.getpid()))
            argv = ["/bin/bash", "-c", 'source "$1"; claude-profiles-init --repair', "probe", str(SCRIPT)]
            child = subprocess.Popen(argv, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                deadline = time.monotonic() + 5
                while not signal.exists() and child.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(signal.exists(), "init never waited on the existing guard")
                self.assertEqual(set(profile.iterdir()), {local, plugins})
                self.assertEqual(command.read_bytes(), b"local command")
                market.unlink()
                history = plugins / "installed_plugins.json.source-sync-backup-test"
                history.write_text("history")
            finally:
                (marker / "pid").unlink()
                marker.rmdir()
                fcntl.flock(held, fcntl.LOCK_UN)
                _, error = child.communicate(timeout=10)
        self.assertEqual(child.returncode, 2, error)
        self.assertIn("contains ledger backup history", error)
        self.assertEqual(set(profile.iterdir()), {local, plugins})
        self.assertFalse(local.is_symlink())
        self.assertEqual(command.lstat().st_ino, before)
        self.assertEqual(command.read_bytes(), b"local command")
        self.assertEqual(list(plugins.iterdir()), [history])
        self.assertFalse(marker.exists())

    def test_init_creates_and_preserves_imports_idempotently(self) -> None:
        for shell in ("/bin/bash", "/bin/zsh"):
            with self.subTest(shell=shell):
                if not Path(shell).exists():
                    continue
                self.setUp()
                missing = self.add_profile("missing")
                custom_text = "# local constraints\n- preserve this line\n"
                custom = self.add_profile("custom", custom_text)
                already = self.add_profile("already", IMPORT + "\n")

                first = self.run_profile("claude-profiles-init", shell=shell)
                self.assertEqual(first.returncode, 0, first.stderr + first.stdout)
                self.assertEqual((missing / "CLAUDE.md").read_text(), IMPORT + "\n")
                self.assertEqual(
                    (custom / "CLAUDE.md").read_text(),
                    IMPORT + "\n\n" + custom_text,
                )
                already_before = (already / "CLAUDE.md").read_bytes()
                self.assertTrue((missing / "rules").is_symlink())
                self.assertEqual((missing / "rules").resolve(), (self.base / "rules").resolve())

                second = self.run_profile("claude-profiles-init", shell=shell)
                self.assertEqual(second.returncode, 0, second.stderr + second.stdout)
                self.assertEqual((already / "CLAUDE.md").read_bytes(), already_before)
                self.assertEqual((custom / "CLAUDE.md").read_text().count(IMPORT), 1)
                self.assertEqual(self.main_instructions.read_text(), "# global sentinel\n")

                doctor = self.run_profile("claude-profiles-doctor", shell=shell)
                self.assertEqual(doctor.returncode, 0, doctor.stderr + doctor.stdout)
                self.assertNotIn("Unexpected real file: CLAUDE.md", doctor.stdout)

    def test_init_leaves_main_symlink_and_missing_main_untouched(self) -> None:
        linked = self.add_profile("linked")
        (linked / "CLAUDE.md").symlink_to(self.main_instructions)
        result = self.run_profile("claude-profiles-init")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertTrue((linked / "CLAUDE.md").is_symlink())
        self.assertEqual(self.main_instructions.read_text(), "# global sentinel\n")

        self.add_profile("no-global")
        self.main_instructions.unlink()
        result = self.run_profile("claude-profiles-init")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertFalse((self.profiles / "no-global" / "CLAUDE.md").exists())

    def test_init_rejects_unsafe_instruction_targets_without_overwriting(self) -> None:
        external = self.root / "external.md"
        external.write_text("# external local file\n", encoding="utf-8")
        linked = self.add_profile("foreign-link")
        (linked / "CLAUDE.md").symlink_to(external)
        directory = self.add_profile("directory-target")
        (directory / "CLAUDE.md").mkdir()
        healthy = self.add_profile("healthy")

        result = self.run_profile("claude-profiles-init")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(external.read_text(), "# external local file\n")
        self.assertTrue((directory / "CLAUDE.md").is_dir())
        self.assertEqual((healthy / "CLAUDE.md").read_text(), IMPORT + "\n")
        self.assertIn("foreign-link", result.stderr)
        self.assertIn("directory-target", result.stderr)

    def test_doctor_reports_missing_import_until_init_repairs_it(self) -> None:
        directory = self.add_profile("drifted", "# local only\n")
        (directory / ".claude.json").write_text("{}\n", encoding="utf-8")

        doctor = self.run_profile("claude-profiles-doctor")
        self.assertNotEqual(doctor.returncode, 0, doctor.stdout)
        self.assertIn("CLAUDE.md", doctor.stdout + doctor.stderr)
        self.assertNotIn("Run: claude-profiles-init --repair", doctor.stdout + doctor.stderr)
        self.assertIn("routine state/import drift and base-owned stale shared links", doctor.stdout + doctor.stderr)
        self.assertIn("shared real-directory drift", doctor.stdout + doctor.stderr)

        repaired = self.run_profile("claude-profiles-init")
        self.assertEqual(repaired.returncode, 0, repaired.stderr + repaired.stdout)
        doctor = self.run_profile("claude-profiles-doctor")
        self.assertEqual(doctor.returncode, 0, doctor.stderr + doctor.stdout)

    def test_doctor_separates_instruction_directory_from_shared_directory_repair(self) -> None:
        directory = self.add_profile("directory-target")
        (directory / ".claude.json").write_text("{}\n", encoding="utf-8")
        instruction_directory = directory / "CLAUDE.md"
        instruction_directory.mkdir()
        (instruction_directory / "keep.txt").write_text("preserve directory payload\n", encoding="utf-8")

        shared = self.add_profile("shared-drift", IMPORT + "\n")
        (shared / ".claude.json").write_text("{}\n", encoding="utf-8")
        (shared / "rules").mkdir()
        (shared / "rules" / "keep.txt").write_text("preserve shared payload\n", encoding="utf-8")

        doctor = self.run_profile("claude-profiles-doctor")
        self.assertNotEqual(doctor.returncode, 0, doctor.stdout)
        output = doctor.stdout + doctor.stderr
        instruction_lines = [
            line for line in output.splitlines()
            if "directory-target" in line and "CLAUDE.md" in line
        ]
        self.assertTrue(instruction_lines, output)
        self.assertFalse(any("--repair" in line for line in instruction_lines), output)
        self.assertTrue(
            any("not a regular file; inspect and move it aside explicitly" in line for line in instruction_lines),
            output,
        )
        self.assertIn("[shared-drift] WARN: rules is a real directory", output)
        self.assertIn("run: claude-profiles-init --repair", output)

        repaired = self.run_profile("claude-profiles-init --repair")
        self.assertNotEqual(repaired.returncode, 0, repaired.stdout)
        self.assertEqual(
            (instruction_directory / "keep.txt").read_text(encoding="utf-8"),
            "preserve directory payload\n",
        )
        self.assertEqual(list(directory.glob("CLAUDE.md.pre-symlink-bak-*")), [])
        self.assertTrue((shared / "rules").is_symlink())
        backups = list(shared.glob("rules.pre-symlink-bak-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / "keep.txt").read_text(encoding="utf-8"), "preserve shared payload\n")

        after = self.run_profile("claude-profiles-doctor")
        after_output = after.stdout + after.stderr
        after_instruction_lines = [
            line for line in after_output.splitlines()
            if "directory-target" in line and "CLAUDE.md" in line
        ]
        self.assertTrue(after_instruction_lines, after_output)
        self.assertFalse(any("--repair" in line for line in after_instruction_lines), after_output)

        moved_aside = directory / "CLAUDE.md.manual-backup"
        instruction_directory.rename(moved_aside)
        recovered = self.run_profile("claude-profiles-init")
        self.assertEqual(recovered.returncode, 0, recovered.stderr + recovered.stdout)
        self.assertEqual((directory / "CLAUDE.md").read_text(encoding="utf-8"), IMPORT + "\n")
        self.assertEqual(
            (moved_aside / "keep.txt").read_text(encoding="utf-8"),
            "preserve directory payload\n",
        )
        healthy = self.run_profile("claude-profiles-doctor")
        self.assertEqual(healthy.returncode, 0, healthy.stderr + healthy.stdout)

    def test_doctor_distinguishes_base_owned_and_external_broken_links(self) -> None:
        directory = self.add_profile("broken-links", IMPORT + "\n")
        (directory / ".claude.json").write_text("{}\n", encoding="utf-8")
        base_link = directory / "base-stale"
        base_link.symlink_to(self.base / "removed-runtime")
        external_target = self.root / "outside-missing"
        external_link = directory / "image-cache"
        external_link.symlink_to(external_target)

        doctor = self.run_profile("claude-profiles-doctor")
        self.assertNotEqual(doctor.returncode, 0, doctor.stdout)
        output = doctor.stdout + doctor.stderr
        self.assertIn("Broken base-owned shared symlink", output)
        self.assertIn("run: claude-profiles-init to prune the stale link", output)
        self.assertIn("Broken external symlink", output)
        self.assertIn("claude-profiles-init preserves it", output)
        self.assertIn("restore the target or remove the link explicitly after inspection", output)
        self.assertIn("routine state/import drift and base-owned stale shared links", output)
        self.assertNotIn("routine state/shared-link/import drift", output)

        initialized = self.run_profile("claude-profiles-init")
        self.assertEqual(initialized.returncode, 0, initialized.stderr + initialized.stdout)
        self.assertFalse(os.path.lexists(base_link))
        self.assertTrue(external_link.is_symlink())
        self.assertEqual(os.readlink(external_link), str(external_target))

        after = self.run_profile("claude-profiles-doctor")
        self.assertNotEqual(after.returncode, 0, after.stdout)
        self.assertNotIn("base-stale", after.stdout + after.stderr)
        self.assertIn("Broken external symlink", after.stdout + after.stderr)

        external_link.unlink()
        healthy = self.run_profile("claude-profiles-doctor")
        self.assertEqual(healthy.returncode, 0, healthy.stderr + healthy.stdout)

        external_link.symlink_to(external_target)
        external_target.mkdir()
        restored = self.run_profile("claude-profiles-doctor")
        self.assertEqual(restored.returncode, 0, restored.stderr + restored.stdout)

    def test_custom_base_with_spaces_uses_escaped_import(self) -> None:
        custom_base = self.root / "custom base with spaces"
        custom_settings = custom_base / "settings"
        custom_settings.mkdir(parents=True)
        main = custom_base / "CLAUDE.md"
        main.write_text("# custom global\n", encoding="utf-8")
        (custom_settings / "custom.json").write_text("{}\n", encoding="utf-8")
        (custom_settings / "raw.json").write_text("{}\n", encoding="utf-8")
        directory = self.profiles / "custom"
        raw_directory = self.profiles / "raw"
        raw_directory.mkdir(parents=True)
        raw_import = "@" + str(main)
        (raw_directory / "CLAUDE.md").write_text(raw_import + "\n", encoding="utf-8")
        (raw_directory / ".claude.json").write_text("{}\n", encoding="utf-8")
        self.env["CLAUDE_BASE_DIR"] = str(custom_base)
        expected_import = "@" + str(main).replace(" ", "\\ ")

        doctor = self.run_profile("claude-profiles-doctor")
        self.assertNotEqual(doctor.returncode, 0, doctor.stdout)
        self.assertIn("[raw] ERROR: CLAUDE.md must import", doctor.stdout + doctor.stderr)

        initialized = self.run_profile("claude-profiles-init")
        self.assertEqual(initialized.returncode, 0, initialized.stderr + initialized.stdout)
        self.assertEqual((directory / "CLAUDE.md").read_text(), expected_import + "\n")
        self.assertEqual((raw_directory / "CLAUDE.md").read_text(), expected_import + "\n\n" + raw_import + "\n")
        doctor = self.run_profile("claude-profiles-doctor")
        self.assertEqual(doctor.returncode, 0, doctor.stderr + doctor.stdout)

        before = (directory / "CLAUDE.md").read_bytes()
        raw_before = (raw_directory / "CLAUDE.md").read_bytes()
        repeated = self.run_profile("claude-profiles-init")
        self.assertEqual(repeated.returncode, 0, repeated.stderr + repeated.stdout)
        self.assertEqual((directory / "CLAUDE.md").read_bytes(), before)
        self.assertEqual((raw_directory / "CLAUDE.md").read_bytes(), raw_before)

    def test_code_examples_do_not_count_as_imports(self) -> None:
        examples = {
            "fenced": f"```markdown\n{IMPORT}\n```\n",
            "tilde-fenced": f"~~~text\n{IMPORT}\n~~~\n",
            "inline": f"`{IMPORT}`\n",
            "multiline-inline": f"`opening\n{IMPORT}\nclosing`\n",
        }
        originals = {}
        for name, content in examples.items():
            directory = self.add_profile(name, content)
            (directory / ".claude.json").write_text("{}\n", encoding="utf-8")
            originals[name] = content
        healthy = self.add_profile("healthy", f"`unterminated\n{IMPORT}\n")
        (healthy / ".claude.json").write_text("{}\n", encoding="utf-8")
        healthy_before = (healthy / "CLAUDE.md").read_bytes()

        doctor = self.run_profile("claude-profiles-doctor")
        self.assertNotEqual(doctor.returncode, 0, doctor.stdout)
        for name in examples:
            self.assertIn(f"[{name}] ERROR: CLAUDE.md must import", doctor.stdout + doctor.stderr)
        self.assertNotIn("[healthy] ERROR: CLAUDE.md must import", doctor.stdout + doctor.stderr)

        initialized = self.run_profile("claude-profiles-init")
        self.assertEqual(initialized.returncode, 0, initialized.stderr + initialized.stdout)
        for name, original in originals.items():
            target = self.profiles / name / "CLAUDE.md"
            self.assertEqual(target.read_text(), IMPORT + "\n\n" + original)
        self.assertEqual((healthy / "CLAUDE.md").read_bytes(), healthy_before)
        doctor = self.run_profile("claude-profiles-doctor")
        self.assertEqual(doctor.returncode, 0, doctor.stderr + doctor.stdout)

        before = {name: (self.profiles / name / "CLAUDE.md").read_bytes() for name in examples}
        repeated = self.run_profile("claude-profiles-init")
        self.assertEqual(repeated.returncode, 0, repeated.stderr + repeated.stdout)
        for name in examples:
            self.assertEqual((self.profiles / name / "CLAUDE.md").read_bytes(), before[name])

    def test_remove_reaches_confirmation_with_profile_instructions_present(self) -> None:
        directory = self.add_profile("custom", IMPORT + "\n\n# local only\n")
        (directory / ".claude.json").write_text("{}\n", encoding="utf-8")

        result = self.run_profile("claude-profile-rm custom", stdin="n\n")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Profile directory contents", result.stdout)
        self.assertIn("Cancelled.", result.stdout + result.stderr)
        self.assertNotIn("Unexpected real file found: CLAUDE.md", result.stdout)
        self.assertTrue((directory / "CLAUDE.md").exists())


if __name__ == "__main__":
    unittest.main()
