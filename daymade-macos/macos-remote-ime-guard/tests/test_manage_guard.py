import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import manage_guard as mg  # noqa: E402


class TestInitLuaMarkers(unittest.TestCase):
    def test_append_and_idempotent_update(self) -> None:
        base = 'require("hs.ipc")\nhs.alert.show("ready")\n'
        once, act1 = mg.upsert_init_lua_block(base)
        self.assertEqual(act1, "appended_fenced_block")
        self.assertIn(mg.START_MARKER, once)
        self.assertIn(mg.END_MARKER, once)
        self.assertIn('hs.alert.show("ready")', once)

        twice, act2 = mg.upsert_init_lua_block(once)
        self.assertEqual(act2, "updated_fenced_block")
        self.assertEqual(once, twice)
        self.assertEqual(twice.count(mg.START_MARKER), 1)

    def test_migrates_legacy_unfenced_block(self) -> None:
        legacy = (
            'require("hs.ipc")\n\n'
            "--------------------------------------------------------------------------------\n"
            "-- 远程输入法守护：UU 远程 / ToDesk 语音文本免吞字 + 自动切换 ABC / 物理键盘还原豆包\n"
            "--------------------------------------------------------------------------------\n"
            'remoteImeGuard = dofile(hs.configdir .. "/remote-ime-guard.lua")\n'
            "remoteImeGuard.start()\n"
        )
        migrated, act = mg.upsert_init_lua_block(legacy)
        self.assertEqual(act, "migrated_legacy_block")
        self.assertEqual(migrated.count(mg.START_MARKER), 1)
        self.assertEqual(migrated.count("remoteImeGuard.start()"), 1)
        self.assertIn('require("hs.ipc")', migrated)

    def test_remove_preserves_surrounding_config_middle_and_legacy(self) -> None:
        # Middle-of-file fenced block
        middle = f'require("hs.ipc")\n-- user top\n\n{mg.LOADER_BLOCK}\n-- user bottom\n'
        removed, act = mg.remove_init_lua_block(middle)
        self.assertEqual(act, "removed_fenced_block")
        self.assertNotIn(mg.START_MARKER, removed)
        self.assertIn("-- user top", removed)
        self.assertIn("-- user bottom", removed)

        # Legacy unfenced block removal
        legacy = (
            'require("hs.ipc")\n'
            'remoteImeGuard = dofile(hs.configdir .. "/remote-ime-guard.lua")\n'
            "remoteImeGuard.start()\n"
        )
        rem_leg, act_leg = mg.remove_init_lua_block(legacy)
        self.assertEqual(act_leg, "removed_legacy_block")
        self.assertEqual(rem_leg, 'require("hs.ipc")\n')

    def test_malformed_markers_fail_closed(self) -> None:
        cases = [
            f'require("hs.ipc")\n{mg.START_MARKER}\n',
            f'{mg.END_MARKER}\n{mg.START_MARKER}\n',
            f'{mg.START_MARKER}\n{mg.END_MARKER}\n{mg.START_MARKER}\n{mg.END_MARKER}\n',
        ]
        for broken in cases:
            with self.assertRaises(ValueError):
                mg.upsert_init_lua_block(broken)
            with self.assertRaises(ValueError):
                mg.remove_init_lua_block(broken)


class TestProcessFilteringAndHealth(unittest.TestCase):
    def test_exact_basename_ignores_shell_and_manager_args(self) -> None:
        sample_ps = "\n".join(
            [
                "78497 501 /opt/mock-home/.hammerspoon/remote-ime-guard/remote-ime-guard",
                "91831 501 /bin/zsh",
                "92630 501 /usr/bin/python3",
                " 2064 501 /Applications/UURemote.app/Contents/Helpers/UURemoteServer",
                " 2413 501 /Applications/ToDesk.app/Contents/MacOS/ToDesk",
                "  903 501 /Library/Input Methods/DoubaoIme.app/Contents/MacOS/DoubaoIme",
            ]
        )
        guards = mg.parse_ps_processes(sample_ps, exact_basenames=("remote-ime-guard",))
        self.assertEqual([p["pid"] for p in guards], [78497])

        remotes = mg.parse_ps_processes(sample_ps, exec_path_tokens=("UURemote", "ToDesk"))
        self.assertEqual([p["pid"] for p in remotes], [2064, 2413])

        doubao = mg.parse_ps_processes(sample_ps, exact_basenames=("DoubaoIme",))
        self.assertEqual([p["pid"] for p in doubao], [903])

    def test_evaluate_guard_health_enforces_pid_taps_and_freshness(self) -> None:
        now = dt.datetime(2026, 1, 1, 3, 0, 10)
        procs = [{"pid": 1002, "uid": 501, "comm": "/opt/mock-home/.hammerspoon/remote-ime-guard/remote-ime-guard"}]
        hs_ok = {"ipc_ok": True, "guard_running": True, "guard_pid": 1002}
        st_ok = {
            "updated": "2026-01-01 03:00:08.500",
            "pid": "1002",
            "keydown_hid_tap_enabled": "true",
            "mouse_listen_tap_enabled": "true",
        }
        ok, reasons = mg.evaluate_guard_health(procs, hs_ok, st_ok, now=now, previous_pid=1001)
        self.assertTrue(ok, reasons)

        # Unchanged PID after upgrade reload must fail
        ok_same, r_same = mg.evaluate_guard_health(procs, hs_ok, st_ok, now=now, previous_pid=1002)
        self.assertFalse(ok_same)
        self.assertTrue(any("pid_unchanged_after_reload" in r for r in r_same))

        # Stale status file with mismatched PID must fail
        st_stale_pid = dict(st_ok, pid="999")
        ok_pid, r_pid = mg.evaluate_guard_health(procs, hs_ok, st_stale_pid, now=now)
        self.assertFalse(ok_pid)
        self.assertTrue(any("status_pid_mismatch" in r for r in r_pid))

        # Missing mouse_listen_tap_enabled must fail
        st_no_mouse = dict(st_ok, mouse_listen_tap_enabled="false")
        ok_mouse, r_mouse = mg.evaluate_guard_health(procs, hs_ok, st_no_mouse, now=now)
        self.assertFalse(ok_mouse)
        self.assertTrue(any("mouse_listen_tap_disabled" in r for r in r_mouse))

        # Old timestamp must fail
        st_old = dict(st_ok, updated="2026-01-01 02:55:00.000")
        ok_old, r_old = mg.evaluate_guard_health(procs, hs_ok, st_old, now=now)
        self.assertFalse(ok_old)
        self.assertTrue(any("status_file_stale" in r for r in r_old))

    def test_stop_fails_closed_when_hammerspoon_running_but_ipc_unreachable(self) -> None:
        with mock.patch.object(mg, "list_matching_processes", return_value=[{"pid": 1459, "uid": 501, "comm": "/Applications/Hammerspoon.app/Contents/MacOS/Hammerspoon"}]), \
             mock.patch.object(mg, "probe_hs_state", return_value={"cli": "/opt/homebrew/bin/hs", "running": False, "ipc_ok": False}):
            ok, detail = mg._stop_via_supervisor("/opt/homebrew/bin/hs")
            self.assertFalse(ok)
            self.assertIn("unreachable", detail)

    def test_config_dir_mismatch_requires_no_reload(self) -> None:
        msg = mg.check_config_dir_reload_safety("/tmp/other-hs", {"configdir": "/opt/mock-home/.hammerspoon"}, no_reload=False)
        self.assertIsNotNone(msg)
        self.assertIsNone(mg.check_config_dir_reload_safety("/tmp/other-hs", {"configdir": "/opt/mock-home/.hammerspoon"}, no_reload=True))


    def test_summarize_process_taps_and_non_darwin_fallbacks(self) -> None:
        healthy_taps = [
            {"tap_id": 1, "tapping_pid": 95282, "tap_point": "HID", "options": "listenOnly", "enabled": True, "events_mask": "0x6001c4a", "events_mask_int": 0x6001C4A},
            {"tap_id": 2, "tapping_pid": 95282, "tap_point": "HID", "options": "active", "enabled": True, "events_mask": "0x6001c00", "events_mask_int": 0x6001C00},
            {"tap_id": 3, "tapping_pid": 95282, "tap_point": "HID", "options": "active", "enabled": True, "events_mask": "0x6001c00", "events_mask_int": 0x6001C00},
        ]
        summary = mg.summarize_process_taps(healthy_taps)
        self.assertEqual(summary["total"], 3)
        self.assertEqual(summary["hid_active"], 2)
        self.assertEqual(summary["hid_listen"], 1)
        self.assertEqual(summary["session_active"], 0)
        self.assertEqual(summary["flags_changed_hid_active"], 2)

        degraded_taps = [
            {"tap_id": 4, "tapping_pid": 903, "tap_point": "Session", "options": "active", "enabled": True, "events_mask": "0x1c00", "events_mask_int": 0x1C00},
            {"tap_id": 5, "tapping_pid": 903, "tap_point": "HID", "options": "active", "enabled": False, "events_mask": "0x6001c00", "events_mask_int": 0x6001C00},
        ]
        deg = mg.summarize_process_taps(degraded_taps)
        self.assertEqual(deg["total"], 2)
        self.assertEqual(deg["hid_active"], 0)
        self.assertEqual(deg["hid_listen"], 0)
        self.assertEqual(deg["session_active"], 1)
        self.assertEqual(deg["flags_changed_hid_active"], 0)

        with mock.patch.object(mg.sys, "platform", "linux"):
            sk = mg.probe_stuck_keys()
            self.assertEqual(sk, {"supported": False, "combined": [], "hid": []})
            dtaps = mg.probe_process_event_taps([903])
            self.assertFalse(dtaps["supported"])
            self.assertEqual(dtaps["total"], 0)


class TestManageGuardCLI(unittest.TestCase):
    def test_help_and_minimal_path_diagnose_schema(self) -> None:
        cp_help = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "manage_guard.py"), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(cp_help.returncode, 0)
        for subcmd in ("diagnose", "status", "install", "start", "stop", "uninstall", "self-test"):
            self.assertIn(subcmd, cp_help.stdout)

        # Minimal GUI PATH test (ensures fallback discovery works without Homebrew PATH)
        env = {"HOME": os.environ["HOME"], "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
        cp_diag = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "manage_guard.py"), "diagnose"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(cp_diag.returncode, 0, cp_diag.stderr)
        data = json.loads(cp_diag.stdout)
        self.assertEqual(data["status"], "ok")
        self.assertIn("input_source", data)
        self.assertIn("current", data["input_source"])
        self.assertIn("ascii_target", data["input_source"])
        self.assertIn("stuck_keys", data)
        self.assertIn("combined", data["stuck_keys"])
        self.assertIn("hid", data["stuck_keys"])
        self.assertIn("doubao_taps", data)
        self.assertIn("hid_active", data["doubao_taps"])
        if sys.platform == "darwin":
            self.assertTrue(data["tools"]["swiftc"])
            self.assertTrue(data["stuck_keys"]["supported"])
            self.assertTrue(data["doubao_taps"]["supported"])

    def test_dry_run_install_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hs-test-dry-") as td:
            cfg = Path(td)
            init_lua = cfg / "init.lua"
            original = 'require("hs.ipc")\n'
            init_lua.write_text(original, encoding="utf-8")

            cp_un = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "manage_guard.py"), "--config-dir", str(cfg), "uninstall", "--no-reload", "--dry-run"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(cp_un.returncode, 0, cp_un.stdout + cp_un.stderr)
            self.assertEqual(json.loads(cp_un.stdout)["status"], "dry_run")
            self.assertEqual(init_lua.read_text(encoding="utf-8"), original)

            if sys.platform == "darwin":
                cp_in = subprocess.run(
                    [sys.executable, str(SCRIPTS_DIR / "manage_guard.py"), "--config-dir", str(cfg), "install", "--no-reload", "--dry-run"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(cp_in.returncode, 0, cp_in.stdout + cp_in.stderr)
                self.assertEqual(json.loads(cp_in.stdout)["status"], "dry_run")
                self.assertEqual(init_lua.read_text(encoding="utf-8"), original)

    @unittest.skipUnless(sys.platform == "darwin" and mg.find_swiftc(), "requires macOS swiftc")
    def test_isolated_install_and_uninstall_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hs-test-cfg-") as td:
            cfg = Path(td)
            init_lua = cfg / "init.lua"
            original = 'require("hs.ipc")\n-- keep me\n'
            init_lua.write_text(original, encoding="utf-8")

            cp_inst = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "manage_guard.py"), "--config-dir", str(cfg), "install", "--no-reload"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(cp_inst.returncode, 0, cp_inst.stdout + cp_inst.stderr)
            inst_data = json.loads(cp_inst.stdout)
            self.assertEqual(inst_data["status"], "installed")
            self.assertEqual(inst_data["init_action"], "appended_fenced_block")
            self.assertTrue((cfg / "remote-ime-guard" / "remote-ime-guard").is_file())
            self.assertTrue((cfg / "remote-ime-guard.lua").is_file())
            self.assertTrue(inst_data["init_backup"] and Path(inst_data["init_backup"]).is_file())

            # Second install must be idempotent and leave init.lua unchanged (no extra backup)
            cp_inst2 = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "manage_guard.py"), "--config-dir", str(cfg), "install", "--no-reload"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(cp_inst2.returncode, 0, cp_inst2.stdout + cp_inst2.stderr)
            inst_data2 = json.loads(cp_inst2.stdout)
            self.assertEqual(inst_data2["init_action"], "updated_fenced_block")
            self.assertIsNone(inst_data2["init_backup"])

            # Uninstall must remove installed files and restore original content cleanly
            cp_un = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "manage_guard.py"), "--config-dir", str(cfg), "uninstall", "--no-reload"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(cp_un.returncode, 0, cp_un.stdout + cp_un.stderr)
            un_data = json.loads(cp_un.stdout)
            self.assertEqual(un_data["status"], "uninstalled")
            self.assertFalse((cfg / "remote-ime-guard").exists())
            self.assertFalse((cfg / "remote-ime-guard.lua").exists())
            self.assertEqual(init_lua.read_text(encoding="utf-8"), original)

    def test_malformed_init_lua_refuses_and_stays_byte_identical(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hs-test-bad-") as td:
            cfg = Path(td)
            init_lua = cfg / "init.lua"
            broken = f'require("hs.ipc")\n{mg.START_MARKER}\n-- broken without end\n'
            init_lua.write_text(broken, encoding="utf-8")

            # uninstall reaches remove_init_lua_block on both Linux and macOS (no swiftc dependency)
            cp_un = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "manage_guard.py"), "--config-dir", str(cfg), "uninstall", "--no-reload"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(cp_un.returncode, 2)
            self.assertIn("Malformed", cp_un.stdout)
            self.assertEqual(init_lua.read_text(encoding="utf-8"), broken)

            if sys.platform == "darwin" and mg.find_swiftc():
                cp_in = subprocess.run(
                    [sys.executable, str(SCRIPTS_DIR / "manage_guard.py"), "--config-dir", str(cfg), "install", "--no-reload"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(cp_in.returncode, 2)
                self.assertIn("Malformed", cp_in.stdout)
                self.assertEqual(init_lua.read_text(encoding="utf-8"), broken)

    def test_uninstall_without_hs_cli_checks_residual_processes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hs-test-nohs-") as td:
            cfg = Path(td)
            residual = [{"pid": 4242, "uid": 501, "comm": "/opt/mock-home/.hammerspoon/remote-ime-guard/remote-ime-guard"}]
            ns = mg.build_parser().parse_args(["--config-dir", str(cfg), "uninstall"])
            with mock.patch.object(mg, "find_hs", return_value=None), \
                 mock.patch.object(mg, "_stop_via_supervisor", return_value=(False, "guard process still running after stop request")), \
                 mock.patch.object(mg, "list_matching_processes", return_value=residual):
                rc = mg.cmd_uninstall(ns)
            self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
