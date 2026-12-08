#!/usr/bin/env python3
"""Install, diagnose, verify, pause, resume, and uninstall macos-remote-ime-guard.

Stdlib-only manager CLI designed to work both in interactive shells and under minimal
GUI PATH (/usr/bin:/bin:/usr/sbin:/sbin).
"""

from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

SKILL_DIR = Path(__file__).resolve().parent.parent
SWIFT_SRC = SKILL_DIR / "scripts" / "remote-ime-guard.swift"
E2E_SWIFT_SRC = SKILL_DIR / "scripts" / "test_guard_e2e.swift"
LUA_TEMPLATE = SKILL_DIR / "assets" / "remote-ime-guard.lua"

START_MARKER = "-- >>> macos-remote-ime-guard >>>"
END_MARKER = "-- <<< macos-remote-ime-guard <<<"

LOADER_BLOCK = (
    f"{START_MARKER}\n"
    "-- 远程输入法守护：UU 远程 / ToDesk 语音文本免吞字 + 自动切换 ASCII / 物理键盘还原输入法\n"
    'remoteImeGuard = dofile(hs.configdir .. "/remote-ime-guard.lua")\n'
    "remoteImeGuard.start()\n"
    f"{END_MARKER}\n"
)

LEGACY_PATTERN = re.compile(
    r"(?:^-{10,}\n-- 远程输入法守护：[^\n]*\n-{10,}\n)?"
    r'remoteImeGuard\s*=\s*dofile\(hs\.configdir\s*\.\.\s*"/remote-ime-guard\.lua"\)\s*\n'
    r"remoteImeGuard\.start\(\)\s*\n?",
    re.MULTILINE,
)


def find_executable(name: str, fallbacks: list[str]) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for cand in fallbacks:
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def find_hs() -> str | None:
    return find_executable(
        "hs",
        [
            "/opt/homebrew/bin/hs",
            "/usr/local/bin/hs",
            "/Applications/Hammerspoon.app/Contents/Frameworks/hs/hs",
        ],
    )


def find_swiftc() -> str | None:
    return find_executable(
        "swiftc",
        [
            "/usr/bin/swiftc",
            "/Library/Developer/CommandLineTools/usr/bin/swiftc",
        ],
    )


def run_cmd(
    argv: list[str], *, timeout: int = 15, check: bool = False
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=check,
    )


def lua_quote(s: str) -> str:
    escaped = s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


def probe_hs_state(hs_bin: str | None) -> dict[str, Any]:
    if not hs_bin:
        return {"cli": None, "running": False, "ipc_ok": False}
    lua = (
        "local s = remoteImeGuard and remoteImeGuard.status and remoteImeGuard.status() or nil;"
        "local layouts = hs.keycodes.layouts() or {};"
        'local ascii = "unknown";'
        "for _, l in ipairs(layouts) do "
        'if l == "ABC" then ascii = "com.apple.keylayout.ABC"; break '
        'elseif l == "U.S." and ascii == "unknown" then ascii = "com.apple.keylayout.US" end '
        "end;"
        'print("CONFIGDIR=" .. tostring(hs.configdir));'
        'print("ACCESSIBILITY=" .. tostring(hs.accessibilityState()));'
        'print("AUTOLAUNCH=" .. tostring(hs.autoLaunch()));'
        'print("HSPID=" .. tostring(hs.processInfo.processID));'
        'print("TIS=" .. tostring(hs.keycodes.currentSourceID()));'
        'print("ASCII_CANDIDATE=" .. ascii);'
        'print("GUARD_RUNNING=" .. tostring(s and s.running or false));'
        'print("GUARD_PID=" .. tostring(s and s.pid or "nil"))'
    )
    try:
        cp = run_cmd([hs_bin, "-t", "3", "-c", lua], timeout=6)
    except subprocess.TimeoutExpired:
        return {"cli": hs_bin, "running": False, "ipc_ok": False, "error": "hs_ipc_timeout"}
    if cp.returncode != 0:
        return {
            "cli": hs_bin,
            "running": False,
            "ipc_ok": False,
            "stderr": cp.stderr.strip(),
        }
    parsed: dict[str, str] = {}
    for line in cp.stdout.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            parsed[k.strip()] = v.strip()
    ascii_cand = parsed.get("ASCII_CANDIDATE")
    return {
        "cli": hs_bin,
        "running": True,
        "ipc_ok": True,
        "configdir": parsed.get("CONFIGDIR"),
        "accessibility": parsed.get("ACCESSIBILITY") == "true",
        "autolaunch": parsed.get("AUTOLAUNCH") == "true",
        "hs_pid": int(parsed["HSPID"]) if parsed.get("HSPID", "").isdigit() else None,
        "current_tis": parsed.get("TIS"),
        "ascii_candidate": None if ascii_cand in (None, "", "unknown") else ascii_cand,
        "guard_running": parsed.get("GUARD_RUNNING") == "true",
        "guard_pid": int(parsed["GUARD_PID"]) if parsed.get("GUARD_PID", "").isdigit() else None,
    }


def parse_ps_processes(
    ps_stdout: str,
    *,
    exact_basenames: tuple[str, ...] = (),
    exec_path_tokens: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Filter `ps -axo pid=,uid=,comm=` by executable path/basename (handles spaces in paths, ignores args)."""
    out: list[dict[str, Any]] = []
    for line in ps_stdout.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) < 3:
            continue
        pid_s, uid_s, comm = parts
        if not (pid_s.isdigit() and uid_s.isdigit()):
            continue
        exec_path = comm.strip()
        base = os.path.basename(exec_path)
        matched = (base in exact_basenames) or any(tok in exec_path for tok in exec_path_tokens)
        if matched:
            out.append({"pid": int(pid_s), "uid": int(uid_s), "comm": exec_path})
    return out


def list_matching_processes(
    *,
    exact_basenames: tuple[str, ...] = (),
    exec_path_tokens: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    try:
        cp = run_cmd(["/bin/ps", "-axo", "pid=,uid=,comm="], timeout=5)
    except Exception:
        return []
    return parse_ps_processes(
        cp.stdout,
        exact_basenames=exact_basenames,
        exec_path_tokens=exec_path_tokens,
    )


def parse_status_file(path: Path) -> dict[str, str] | None:
    if not path.is_file():
        return None
    data: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            data[k.strip()] = v.strip()
    return data


def parse_status_timestamp(ts: str | None) -> dt.datetime | None:
    if not ts:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            return dt.datetime.strptime(ts, fmt)
        except ValueError:
            continue
    return None


def evaluate_guard_health(
    procs: list[dict[str, Any]],
    hs_state: dict[str, Any],
    status_data: dict[str, str] | None,
    *,
    now: dt.datetime | None = None,
    max_age_sec: float = 15.0,
    previous_pid: int | None = None,
) -> tuple[bool, list[str]]:
    """Verify live process, Hammerspoon supervisor PID, status-file PID/freshness, and both taps."""
    reasons: list[str] = []
    if len(procs) != 1:
        reasons.append(f"expected_1_guard_process_got_{len(procs)}")
        return False, reasons

    live_pid = procs[0]["pid"]
    if previous_pid is not None and live_pid == previous_pid:
        reasons.append(f"pid_unchanged_after_reload:{live_pid}")

    if hs_state.get("ipc_ok"):
        if not hs_state.get("guard_running"):
            reasons.append("hammerspoon_reports_guard_not_running")
        if hs_state.get("guard_pid") != live_pid:
            reasons.append(f"hs_pid_mismatch:hs={hs_state.get('guard_pid')},live={live_pid}")

    if status_data is None:
        reasons.append("status_file_missing")
        return False, reasons

    if status_data.get("pid") != str(live_pid):
        reasons.append(f"status_pid_mismatch:file={status_data.get('pid')},live={live_pid}")
    if status_data.get("keydown_hid_tap_enabled") != "true":
        reasons.append(f"keydown_hid_tap_disabled:{status_data.get('keydown_hid_tap_enabled')}")
    if status_data.get("mouse_listen_tap_enabled") != "true":
        reasons.append(f"mouse_listen_tap_disabled:{status_data.get('mouse_listen_tap_enabled')}")

    updated_dt = parse_status_timestamp(status_data.get("updated"))
    ref_now = now or dt.datetime.now()
    if updated_dt is None:
        reasons.append("status_updated_timestamp_missing_or_invalid")
    else:
        age = abs((ref_now - updated_dt).total_seconds())
        if age > max_age_sec:
            reasons.append(f"status_file_stale:{age:.1f}s")

    return len(reasons) == 0, reasons


def upsert_init_lua_block(content: str) -> tuple[str, str]:
    """Insert or replace the fenced loader block. Fails loudly on malformed anchors."""
    start_count = content.count(START_MARKER)
    end_count = content.count(END_MARKER)
    if start_count != end_count or start_count > 1:
        raise ValueError(
            f"Malformed macos-remote-ime-guard markers in init.lua "
            f"(start={start_count}, end={end_count}); refusing to edit."
        )
    if start_count == 1:
        s_idx = content.index(START_MARKER)
        e_idx = content.index(END_MARKER)
        if e_idx < s_idx:
            raise ValueError("Reversed macos-remote-ime-guard markers in init.lua; refusing to edit.")
        after_end = e_idx + len(END_MARKER)
        if after_end < len(content) and content[after_end : after_end + 1] == "\n":
            after_end += 1
        updated = content[:s_idx] + LOADER_BLOCK + content[after_end:]
        return updated, "updated_fenced_block"

    if LEGACY_PATTERN.search(content):
        updated = LEGACY_PATTERN.sub(LOADER_BLOCK, content, count=1)
        return updated, "migrated_legacy_block"

    sep = "" if (not content or content.endswith("\n\n")) else ("\n" if content.endswith("\n") else "\n\n")
    return content + sep + LOADER_BLOCK, "appended_fenced_block"


def remove_init_lua_block(content: str) -> tuple[str, str]:
    """Remove the fenced (or legacy) loader block. Fails loudly on malformed anchors."""
    start_count = content.count(START_MARKER)
    end_count = content.count(END_MARKER)
    if start_count != end_count or start_count > 1:
        raise ValueError(
            f"Malformed macos-remote-ime-guard markers in init.lua "
            f"(start={start_count}, end={end_count}); refusing to edit."
        )
    if start_count == 1:
        s_idx = content.index(START_MARKER)
        e_idx = content.index(END_MARKER)
        if e_idx < s_idx:
            raise ValueError("Reversed macos-remote-ime-guard markers in init.lua; refusing to edit.")
        after_end = e_idx + len(END_MARKER)
        if after_end < len(content) and content[after_end : after_end + 1] == "\n":
            after_end += 1
        prefix = content[:s_idx].rstrip("\n")
        suffix = content[after_end:].lstrip("\n")
        if prefix and suffix:
            updated = prefix + "\n\n" + suffix
        elif prefix:
            updated = prefix + "\n"
        else:
            updated = suffix
        return updated, "removed_fenced_block"

    if LEGACY_PATTERN.search(content):
        updated = LEGACY_PATTERN.sub("", content, count=1).rstrip("\n")
        if updated:
            updated += "\n"
        return updated, "removed_legacy_block"

    return content, "not_present"


def atomic_write_text(target: Path, text: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def backup_file(target: Path, tag: str) -> Path | None:
    if not target.is_file():
        return None
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = target.parent / f"{target.name}.before-{tag}-{stamp}"
    shutil.copy2(target, backup)
    return backup


def resolve_config_dir(override: str | None, hs_state: dict[str, Any]) -> Path:
    if override:
        return Path(override).expanduser().resolve()
    if hs_state.get("configdir"):
        return Path(hs_state["configdir"]).expanduser().resolve()
    return (Path.home() / ".hammerspoon").resolve()


def check_config_dir_reload_safety(override: str | None, hs_state: dict[str, Any], no_reload: bool) -> str | None:
    if no_reload or not override or not hs_state.get("configdir"):
        return None
    chosen = Path(override).expanduser().resolve()
    live = Path(hs_state["configdir"]).expanduser().resolve()
    if chosen != live:
        return (
            f"--config-dir ({chosen}) differs from live Hammerspoon hs.configdir ({live}); "
            "pass --no-reload when staging into a non-live directory."
        )
    return None


def probe_stuck_keys() -> dict[str, Any]:
    """Read-only scan of CGEventSourceKeyState (0..127) on combined & hid sources.

    Never queries kCGEventSourceStatePrivate (-1), which hangs on macOS.
    """
    if sys.platform != "darwin":
        return {"supported": False, "combined": [], "hid": []}
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cg.CGEventSourceKeyState.argtypes = [ctypes.c_int32, ctypes.c_uint16]
        cg.CGEventSourceKeyState.restype = ctypes.c_bool
        cg.CGEventSourceFlagsState.argtypes = [ctypes.c_int32]
        cg.CGEventSourceFlagsState.restype = ctypes.c_uint64
        combined = [k for k in range(128) if cg.CGEventSourceKeyState(0, k)]
        hid = [k for k in range(128) if cg.CGEventSourceKeyState(1, k)]
        return {
            "supported": True,
            "combined": combined,
            "hid": hid,
            "combined_flags_hex": hex(cg.CGEventSourceFlagsState(0)),
            "hid_flags_hex": hex(cg.CGEventSourceFlagsState(1)),
        }
    except Exception as exc:
        return {"supported": False, "combined": [], "hid": [], "error": str(exc)}


def summarize_process_taps(taps: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize CGEventTap entries for a target process (e.g. DoubaoIme)."""
    hid_active = 0
    hid_listen = 0
    session_active = 0
    flags_changed_hid_active = 0
    for tap in taps:
        if not tap.get("enabled"):
            continue
        point = tap.get("tap_point")
        opt = tap.get("options")
        mask = tap.get("events_mask_int", 0)
        if point == "HID" and opt == "active":
            hid_active += 1
            if mask & (1 << 12):  # CGEventType.flagsChanged
                flags_changed_hid_active += 1
        elif point == "HID" and opt == "listenOnly":
            hid_listen += 1
        elif point == "Session" and opt == "active":
            session_active += 1
    return {
        "total": len(taps),
        "hid_active": hid_active,
        "hid_listen": hid_listen,
        "session_active": session_active,
        "flags_changed_hid_active": flags_changed_hid_active,
        "taps": taps,
    }


def probe_process_event_taps(target_pids: list[int]) -> dict[str, Any]:
    """Read-only query of CGGetEventTapList filtered to target_pids."""
    if sys.platform != "darwin":
        return {"supported": False, **summarize_process_taps([])}
    pid_set = set(target_pids)
    if not pid_set:
        return {"supported": True, **summarize_process_taps([])}
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")

        class _TapInfo(ctypes.Structure):
            _fields_ = [
                ("eventTapID", ctypes.c_uint32),
                ("tapPoint", ctypes.c_uint32),
                ("options", ctypes.c_uint32),
                ("eventsOfInterest", ctypes.c_uint64),
                ("tappingProcess", ctypes.c_int32),
                ("processBeingTapped", ctypes.c_int32),
                ("enabled", ctypes.c_bool),
                ("minUsecLatency", ctypes.c_float),
                ("avgUsecLatency", ctypes.c_float),
                ("maxUsecLatency", ctypes.c_float),
            ]

        count = ctypes.c_uint32(0)
        cg.CGGetEventTapList.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        cg.CGGetEventTapList.restype = ctypes.c_int32
        if cg.CGGetEventTapList(0, None, ctypes.byref(count)) != 0 or count.value == 0:
            return {"supported": True, **summarize_process_taps([])}
        buf_size = max(count.value + 16, 64)
        taps_arr = (_TapInfo * buf_size)()
        out_count = ctypes.c_uint32(0)
        if cg.CGGetEventTapList(buf_size, taps_arr, ctypes.byref(out_count)) != 0:
            return {"supported": False, "error": "CGGetEventTapList_failed", **summarize_process_taps([])}
        point_names = {0: "HID", 1: "Session", 2: "AnnotatedSession"}
        matched: list[dict[str, Any]] = []
        for idx in range(min(out_count.value, buf_size)):
            t = taps_arr[idx]
            if t.tappingProcess not in pid_set:
                continue
            matched.append(
                {
                    "tap_id": int(t.eventTapID),
                    "tapping_pid": int(t.tappingProcess),
                    "tap_point": point_names.get(int(t.tapPoint), f"raw({int(t.tapPoint)})"),
                    "options": "listenOnly" if (t.options & 1) else "active",
                    "enabled": bool(t.enabled),
                    "events_mask": hex(int(t.eventsOfInterest)),
                    "events_mask_int": int(t.eventsOfInterest),
                }
            )
        return {"supported": True, **summarize_process_taps(matched)}
    except Exception as exc:
        return {"supported": False, "error": str(exc), **summarize_process_taps([])}


def cmd_diagnose(args: argparse.Namespace) -> int:
    hs_bin = find_hs()
    swiftc_bin = find_swiftc()
    hs_state = probe_hs_state(hs_bin)
    cfg_dir = resolve_config_dir(args.config_dir, hs_state)
    guard_bin = cfg_dir / "remote-ime-guard" / "remote-ime-guard"
    status_file = cfg_dir / "remote-ime-guard.status"
    status_data = parse_status_file(status_file)
    guard_procs = list_matching_processes(exact_basenames=("remote-ime-guard",))
    remote_procs = list_matching_processes(exec_path_tokens=("UURemote", "ToDesk"))
    doubao_procs = list_matching_processes(exact_basenames=("DoubaoIme",))

    current_tis = hs_state.get("current_tis") or (status_data.get("current_tis") if status_data else None)
    ascii_target = (status_data.get("ascii_target_tis") if status_data else None) or hs_state.get("ascii_candidate")
    stuck_keys = probe_stuck_keys()
    doubao_taps = probe_process_event_taps([p["pid"] for p in doubao_procs])

    report = {
        "status": "ok",
        "tools": {"swiftc": swiftc_bin, "hs": hs_bin},
        "hammerspoon": hs_state,
        "config_dir": str(cfg_dir),
        "input_source": {
            "current": current_tis,
            "ascii_target": ascii_target,
        },
        "stuck_keys": stuck_keys,
        "guard": {
            "binary_path": str(guard_bin),
            "binary_exists": guard_bin.is_file() and os.access(guard_bin, os.X_OK),
            "lua_exists": (cfg_dir / "remote-ime-guard.lua").is_file(),
            "processes": guard_procs,
            "status_file": status_data,
        },
        "remote_processes": remote_procs,
        "doubao_processes": doubao_procs,
        "doubao_taps": doubao_taps,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    hs_bin = find_hs()
    hs_state = probe_hs_state(hs_bin)
    cfg_dir = resolve_config_dir(args.config_dir, hs_state)
    status_file = cfg_dir / "remote-ime-guard.status"
    log_file = Path.home() / "Library" / "Logs" / "remote-ime-guard.log"
    log_tail: list[str] = []
    if log_file.is_file():
        log_tail = log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-10:]
    procs = list_matching_processes(exact_basenames=("remote-ime-guard",))
    status_data = parse_status_file(status_file)
    healthy, reasons = evaluate_guard_health(procs, hs_state, status_data)
    report = {
        "status": "healthy" if healthy else "degraded",
        "health_reasons": reasons,
        "config_dir": str(cfg_dir),
        "hammerspoon": {
            "ipc_ok": hs_state.get("ipc_ok"),
            "accessibility": hs_state.get("accessibility"),
            "guard_running": hs_state.get("guard_running"),
            "guard_pid": hs_state.get("guard_pid"),
        },
        "processes": procs,
        "status_file_path": str(status_file),
        "status_file": status_data,
        "log_tail": log_tail,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if healthy else 1


def cmd_install(args: argparse.Namespace) -> int:
    swiftc_bin = find_swiftc()
    if not swiftc_bin:
        print(json.dumps({"status": "error", "reason": "swiftc not found; install Xcode Command Line Tools"}))
        return 2

    hs_bin = find_hs()
    hs_state = probe_hs_state(hs_bin) if not args.no_reload else {"cli": hs_bin, "ipc_ok": False}
    mismatch = check_config_dir_reload_safety(args.config_dir, hs_state, args.no_reload)
    if mismatch:
        print(json.dumps({"status": "error", "reason": mismatch}, ensure_ascii=False))
        return 2

    if not args.no_reload:
        if not hs_state.get("ipc_ok"):
            print(
                json.dumps(
                    {
                        "status": "error",
                        "reason": "Hammerspoon CLI/IPC unavailable; ensure Hammerspoon is running with require('hs.ipc')",
                        "hammerspoon": hs_state,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 2
        if not hs_state.get("accessibility"):
            print(
                json.dumps(
                    {
                        "status": "error",
                        "reason": "Hammerspoon lacks Accessibility permission; grant it in System Settings first",
                        "hammerspoon": hs_state,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 2

    cfg_dir = resolve_config_dir(args.config_dir, hs_state)
    guard_dir = cfg_dir / "remote-ime-guard"
    dst_swift = guard_dir / "remote-ime-guard.swift"
    dst_bin = guard_dir / "remote-ime-guard"
    dst_lua = cfg_dir / "remote-ime-guard.lua"
    init_lua = cfg_dir / "init.lua"

    existing_init = init_lua.read_text(encoding="utf-8") if init_lua.is_file() else ""
    try:
        new_init, init_action = upsert_init_lua_block(existing_init)
    except ValueError as exc:
        print(json.dumps({"status": "error", "reason": str(exc)}, ensure_ascii=False))
        return 2

    if args.dry_run:
        print(
            json.dumps(
                {
                    "status": "dry_run",
                    "config_dir": str(cfg_dir),
                    "swiftc": swiftc_bin,
                    "dst_bin": str(dst_bin),
                    "dst_lua": str(dst_lua),
                    "init_action": init_action,
                    "would_reload": not args.no_reload,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    pre_procs = list_matching_processes(exact_basenames=("remote-ime-guard",)) if not args.no_reload else []
    pre_pid = pre_procs[0]["pid"] if len(pre_procs) == 1 else None

    guard_dir.mkdir(parents=True, exist_ok=True)
    # Compile directly from SWIFT_SRC into a temp sibling binary BEFORE overwriting dst_swift/dst_bin
    tmp_bin = guard_dir / f".remote-ime-guard.build.{os.getpid()}"
    try:
        cp = run_cmd([swiftc_bin, "-O", "-warnings-as-errors", str(SWIFT_SRC), "-o", str(tmp_bin)], timeout=60)
        if cp.returncode != 0:
            print(
                json.dumps(
                    {"status": "error", "reason": "swiftc compilation failed", "stderr": cp.stderr.strip()},
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 1
        os.chmod(tmp_bin, 0o755)
        os.replace(tmp_bin, dst_bin)
        atomic_write_text(dst_swift, SWIFT_SRC.read_text(encoding="utf-8"))
    finally:
        if tmp_bin.exists():
            tmp_bin.unlink()

    atomic_write_text(dst_lua, LUA_TEMPLATE.read_text(encoding="utf-8"))

    backup_path: Path | None = None
    if new_init != existing_init:
        backup_path = backup_file(init_lua, "remote-ime-guard")
        atomic_write_text(init_lua, new_init)

    reload_info: dict[str, Any] = {"skipped": args.no_reload}
    if not args.no_reload and hs_bin:
        try:
            run_cmd([hs_bin, "-t", "5", "-c", "hs.reload()"], timeout=8)
        except Exception:
            # hs.reload() commonly resets the IPC port mid-reply; poll via fresh CLI calls below
            pass

        deadline = time.monotonic() + 7.0
        ok = False
        reasons: list[str] = ["poll_not_started"]
        post_hs: dict[str, Any] = {}
        post_procs: list[dict[str, Any]] = []
        post_status: dict[str, str] | None = None
        while time.monotonic() < deadline:
            time.sleep(0.35)
            post_hs = probe_hs_state(hs_bin)
            post_procs = list_matching_processes(exact_basenames=("remote-ime-guard",))
            post_status = parse_status_file(cfg_dir / "remote-ime-guard.status")
            ok, reasons = evaluate_guard_health(
                post_procs, post_hs, post_status, previous_pid=pre_pid
            )
            if ok:
                break

        reload_info = {
            "skipped": False,
            "verified": ok,
            "previous_pid": pre_pid,
            "health_reasons": reasons,
            "hammerspoon": post_hs,
            "processes": post_procs,
            "status_file": post_status,
        }
        result = {
            "status": "installed" if ok else "install_verify_failed",
            "config_dir": str(cfg_dir),
            "binary": str(dst_bin),
            "lua_module": str(dst_lua),
            "init_action": init_action,
            "init_backup": str(backup_path) if backup_path else None,
            "reload": reload_info,
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    print(
        json.dumps(
            {
                "status": "installed",
                "config_dir": str(cfg_dir),
                "binary": str(dst_bin),
                "lua_module": str(dst_lua),
                "init_action": init_action,
                "init_backup": str(backup_path) if backup_path else None,
                "reload": reload_info,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_start(args: argparse.Namespace) -> int:
    hs_bin = find_hs()
    hs_state = probe_hs_state(hs_bin)
    if not hs_bin or not hs_state.get("ipc_ok"):
        print(
            json.dumps(
                {
                    "status": "error",
                    "reason": "Hammerspoon CLI/IPC unavailable; cannot resume remoteImeGuard",
                    "hammerspoon": hs_state,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2
    cfg_dir = resolve_config_dir(args.config_dir, hs_state)
    cp = run_cmd(
        [
            hs_bin,
            "-t",
            "5",
            "-c",
            "if remoteImeGuard and remoteImeGuard.start then print(tostring(remoteImeGuard.start())) else print('MISSING') end",
        ],
        timeout=8,
    )
    if "MISSING" in cp.stdout or cp.returncode != 0:
        print(
            json.dumps(
                {
                    "status": "error",
                    "reason": "remoteImeGuard module not loaded in Hammerspoon; run `install` first",
                    "stdout": cp.stdout.strip(),
                    "stderr": cp.stderr.strip(),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1

    deadline = time.monotonic() + 5.0
    ok = False
    reasons: list[str] = []
    post_hs: dict[str, Any] = {}
    post_procs: list[dict[str, Any]] = []
    post_status: dict[str, str] | None = None
    while time.monotonic() < deadline:
        time.sleep(0.3)
        post_hs = probe_hs_state(hs_bin)
        post_procs = list_matching_processes(exact_basenames=("remote-ime-guard",))
        post_status = parse_status_file(cfg_dir / "remote-ime-guard.status")
        ok, reasons = evaluate_guard_health(post_procs, post_hs, post_status)
        if ok:
            break

    print(
        json.dumps(
            {
                "status": "running" if ok else "start_verify_failed",
                "health_reasons": reasons,
                "processes": post_procs,
                "status_file": post_status,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if ok else 1


def _stop_via_supervisor(hs_bin: str | None) -> tuple[bool, str]:
    """Stop guard through Hammerspoon supervisor when Hammerspoon is running.

    Fails closed if Hammerspoon is alive but IPC is unreachable (otherwise Hammerspoon's
    auto-restart timer would respawn the guard seconds after a bare pkill).
    """
    hs_running = bool(list_matching_processes(exact_basenames=("Hammerspoon",)))
    hs_state = probe_hs_state(hs_bin)
    if hs_running and not hs_state.get("ipc_ok"):
        return False, "Hammerspoon is running but hs IPC is unreachable; refusing bare pkill because supervisor may respawn guard"

    if hs_bin and hs_state.get("ipc_ok"):
        cp = run_cmd(
            [hs_bin, "-t", "5", "-c", "if remoteImeGuard and remoteImeGuard.stop then remoteImeGuard.stop() end"],
            timeout=8,
        )
        if cp.returncode != 0:
            return False, f"hs IPC stop command failed: {cp.stderr.strip()}"
    elif not hs_running:
        run_cmd(["/usr/bin/pkill", "-TERM", "-u", str(os.getuid()), "-x", "remote-ime-guard"], timeout=5)

    deadline = time.monotonic() + 2.5
    while time.monotonic() < deadline:
        if not list_matching_processes(exact_basenames=("remote-ime-guard",)):
            return True, "stopped"
        time.sleep(0.2)
    return False, "guard process still running after stop request"


def cmd_stop(args: argparse.Namespace) -> int:
    hs_bin = find_hs()
    ok, detail = _stop_via_supervisor(hs_bin)
    remaining = list_matching_processes(exact_basenames=("remote-ime-guard",))
    if not ok and "unreachable" in detail:
        print(
            json.dumps(
                {"status": "supervisor_unreachable", "reason": detail, "remaining": remaining},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1
    print(
        json.dumps(
            {"status": "stopped" if (ok and not remaining) else "still_running", "detail": detail, "remaining": remaining},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if (ok and not remaining) else 1


def cmd_uninstall(args: argparse.Namespace) -> int:
    hs_bin = find_hs()
    hs_state = probe_hs_state(hs_bin) if not args.no_reload else {"cli": hs_bin, "ipc_ok": False}
    mismatch = check_config_dir_reload_safety(args.config_dir, hs_state, args.no_reload)
    if mismatch:
        print(json.dumps({"status": "error", "reason": mismatch}, ensure_ascii=False))
        return 2

    cfg_dir = resolve_config_dir(args.config_dir, hs_state)
    init_lua = cfg_dir / "init.lua"

    existing_init = init_lua.read_text(encoding="utf-8") if init_lua.is_file() else ""
    try:
        new_init, init_action = remove_init_lua_block(existing_init)
    except ValueError as exc:
        print(json.dumps({"status": "error", "reason": str(exc)}, ensure_ascii=False))
        return 2

    if args.dry_run:
        print(
            json.dumps(
                {
                    "status": "dry_run",
                    "config_dir": str(cfg_dir),
                    "init_action": init_action,
                    "would_remove": [
                        str(cfg_dir / "remote-ime-guard"),
                        str(cfg_dir / "remote-ime-guard.lua"),
                        str(cfg_dir / "remote-ime-guard.status"),
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if not args.no_reload:
        stopped, stop_detail = _stop_via_supervisor(hs_bin)
        if not stopped and "unreachable" in stop_detail:
            print(json.dumps({"status": "supervisor_unreachable", "reason": stop_detail}, ensure_ascii=False))
            return 1

    backup_path: Path | None = None
    if new_init != existing_init:
        backup_path = backup_file(init_lua, "remote-ime-guard-uninstall")
        atomic_write_text(init_lua, new_init)

    removed: list[str] = []
    guard_dir = cfg_dir / "remote-ime-guard"
    if guard_dir.exists():
        shutil.rmtree(guard_dir)
        removed.append(str(guard_dir))
    for p in (cfg_dir / "remote-ime-guard.lua", cfg_dir / "remote-ime-guard.status"):
        if p.exists():
            p.unlink()
            removed.append(str(p))

    remaining: list[dict[str, Any]] = []
    if not args.no_reload:
        if hs_bin:
            try:
                run_cmd([hs_bin, "-t", "5", "-c", "hs.reload()"], timeout=8)
            except Exception:
                pass
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                remaining = list_matching_processes(exact_basenames=("remote-ime-guard",))
                if not remaining:
                    break
                time.sleep(0.25)
        else:
            remaining = list_matching_processes(exact_basenames=("remote-ime-guard",))

    ok = len(remaining) == 0
    print(
        json.dumps(
            {
                "status": "uninstalled" if ok else "uninstall_residual_process",
                "config_dir": str(cfg_dir),
                "init_action": init_action,
                "init_backup": str(backup_path) if backup_path else None,
                "removed": removed,
                "remaining_processes": remaining,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if ok else 1


def _run_selftest_via_hammerspoon(
    hs_bin: str, probe_bin: Path, guard_bin: Path, cjk_source: str | None, out_json: Path
) -> tuple[int, str]:
    """Run compiled E2E probe via Hammerspoon hs.task so it inherits Hammerspoon's Accessibility TCC."""
    arg_list = ["--binary", str(guard_bin), "--output", str(out_json)]
    if cjk_source:
        arg_list.extend(["--cjk-source", cjk_source])
    lua_args = ", ".join(lua_quote(a) for a in arg_list)
    lua = (
        f"local t = hs.task.new({lua_quote(str(probe_bin))}, nil, {{{lua_args}}});"
        "if t and t:start() then print('STARTED=' .. tostring(t:pid())) else print('START_FAILED') end"
    )
    cp = run_cmd([hs_bin, "-t", "5", "-c", lua], timeout=8)
    if cp.returncode != 0 or "STARTED=" not in cp.stdout:
        return 2, json.dumps(
            {"status": "error", "reason": "failed to launch self-test via Hammerspoon hs.task", "stderr": cp.stderr.strip()}
        )

    deadline = time.monotonic() + 25.0
    while time.monotonic() < deadline:
        if out_json.is_file():
            text = out_json.read_text(encoding="utf-8", errors="replace").strip()
            if text:
                try:
                    parsed = json.loads(text)
                    parsed["runner"] = "hammerspoon_hs_task"
                    code = 0 if parsed.get("status") == "pass" else (2 if parsed.get("status") == "error" else 1)
                    return code, json.dumps(parsed, ensure_ascii=False, indent=2)
                except json.JSONDecodeError:
                    pass
        time.sleep(0.2)

    return 2, json.dumps({"status": "error", "reason": "self-test timed out waiting for Hammerspoon hs.task output"})


def cmd_self_test(args: argparse.Namespace) -> int:
    swiftc_bin = find_swiftc()
    if not swiftc_bin:
        print(json.dumps({"status": "error", "reason": "swiftc not found"}))
        return 2
    hs_bin = find_hs()
    hs_state = probe_hs_state(hs_bin)
    cfg_dir = resolve_config_dir(args.config_dir, hs_state)
    guard_bin = Path(args.binary).expanduser().resolve() if args.binary else (cfg_dir / "remote-ime-guard" / "remote-ime-guard")
    if not (guard_bin.is_file() and os.access(guard_bin, os.X_OK)):
        print(json.dumps({"status": "error", "reason": f"guard binary not executable: {guard_bin}"}))
        return 2

    with tempfile.TemporaryDirectory(prefix="remote-ime-guard-selftest-") as tmpdir:
        probe_bin = Path(tmpdir) / "test_guard_e2e"
        cp_build = run_cmd(
            [swiftc_bin, "-O", "-warnings-as-errors", str(E2E_SWIFT_SRC), "-o", str(probe_bin)],
            timeout=60,
        )
        if cp_build.returncode != 0:
            print(
                json.dumps(
                    {"status": "error", "reason": "failed to compile E2E probe", "stderr": cp_build.stderr.strip()},
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 1

        # Prefer running via Hammerspoon hs.task so the E2E probe inherits Hammerspoon's Accessibility grant
        # even when the invoking terminal/agent host does not hold Accessibility permission.
        if not args.direct and hs_bin and hs_state.get("ipc_ok") and hs_state.get("accessibility"):
            out_json = Path(tmpdir) / "selftest-result.json"
            code, output = _run_selftest_via_hammerspoon(hs_bin, probe_bin, guard_bin, args.cjk_source, out_json)
            print(output)
            return code

        cmd = [str(probe_bin), "--binary", str(guard_bin)]
        if args.cjk_source:
            cmd.extend(["--cjk-source", args.cjk_source])
        cp_run = run_cmd(cmd, timeout=30)
        if cp_run.stdout.strip():
            try:
                parsed = json.loads(cp_run.stdout.strip())
                parsed["runner"] = "direct_shell"
                print(json.dumps(parsed, ensure_ascii=False, indent=2))
            except json.JSONDecodeError:
                print(cp_run.stdout.strip())
        else:
            print(
                json.dumps(
                    {"status": "error", "reason": "E2E probe produced no stdout", "stderr": cp_run.stderr.strip()},
                    ensure_ascii=False,
                    indent=2,
                )
            )
        return cp_run.returncode


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Manage macos-remote-ime-guard (UU Remote / ToDesk + DoubaoIme HID & IME guard)."
    )
    p.add_argument("--config-dir", default=None, help="Override Hammerspoon config directory (default: hs.configdir or ~/.hammerspoon).")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("diagnose", help="Read-only inspection of tools, Hammerspoon IPC/Accessibility, input source, stuck virtual keys, remote/Doubao PIDs, Doubao Event Taps, and guard state.")
    sub.add_parser("status", help="Read-only check of live guard process, PID/freshness binding, tap health, counters, and recent logs.")

    p_inst = sub.add_parser("install", help="Compile native Swift guard, install Hammerspoon module, update init.lua, and verify reload.")
    p_inst.add_argument("--dry-run", action="store_true", help="Plan changes without writing files or reloading Hammerspoon.")
    p_inst.add_argument("--no-reload", action="store_true", help="Skip Hammerspoon IPC check and hs.reload() (required when --config-dir differs from live hs.configdir).")

    sub.add_parser("start", help="Resume the installed remote-ime-guard via Hammerspoon supervisor and verify health.")
    sub.add_parser("stop", help="Pause the running remote-ime-guard via Hammerspoon supervisor without editing init.lua.")

    p_un = sub.add_parser("uninstall", help="Stop guard, remove fenced loader block from init.lua, remove installed guard files, reload, and verify stopped.")
    p_un.add_argument("--dry-run", action="store_true", help="Plan uninstall without modifying files.")
    p_un.add_argument("--no-reload", action="store_true", help="Skip stopping live process and hs.reload() (for offline/temp-dir testing).")

    p_st = sub.add_parser("self-test", help="Run headless zero-leak E2E verification against the compiled guard binary.")
    p_st.add_argument("--binary", default=None, help="Path to compiled remote-ime-guard binary (default: <configdir>/remote-ime-guard/remote-ime-guard).")
    p_st.add_argument("--cjk-source", default=None, help="Override CJK input source ID used for Case A/C.")
    p_st.add_argument("--direct", action="store_true", help="Run directly from current shell instead of delegating to Hammerspoon hs.task (requires Accessibility on caller shell).")

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        "diagnose": cmd_diagnose,
        "status": cmd_status,
        "install": cmd_install,
        "start": cmd_start,
        "stop": cmd_stop,
        "uninstall": cmd_uninstall,
        "self-test": cmd_self_test,
    }
    return dispatch[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
