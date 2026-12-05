#!/usr/bin/env python3
"""Read process start identities without relying on a PID or changing command line."""
from __future__ import annotations

import ctypes
from functools import lru_cache
from pathlib import Path
import sys
from typing import Optional

_PLATFORM = sys.platform
_PROC_PIDTBSDINFO = 3
_SZOMB = 5


class _ProcBSDInfo(ctypes.Structure):
    # Layout from the macOS SDK's sys/proc_info.h.
    _fields_ = [
        ("flags", ctypes.c_uint32),
        ("status", ctypes.c_uint32),
        ("exit_status", ctypes.c_uint32),
        ("pid", ctypes.c_uint32),
        ("parent_pid", ctypes.c_uint32),
        ("credentials_and_reserved", ctypes.c_uint32 * 7),
        ("comm", ctypes.c_char * 16),
        ("name", ctypes.c_char * 32),
        ("process_details", ctypes.c_uint32 * 6),
        ("start_seconds", ctypes.c_uint64),
        ("start_microseconds", ctypes.c_uint64),
    ]


@lru_cache(maxsize=1)
def _macos_pidinfo():
    libproc = ctypes.CDLL("/usr/lib/libproc.dylib")
    pidinfo = libproc.proc_pidinfo
    pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
    pidinfo.restype = ctypes.c_int
    return pidinfo


def process_identity(pid: int) -> Optional[str]:
    """Return a start identity, None if unavailable, or raise ProcessLookupError for an exited process."""
    try:
        if _PLATFORM == "darwin":
            info = _ProcBSDInfo()
            size = ctypes.sizeof(info)
            read = _macos_pidinfo()(pid, _PROC_PIDTBSDINFO, 0, ctypes.byref(info), size)
            if read == size and info.pid == pid:
                if info.status == _SZOMB:
                    raise ProcessLookupError(pid)
                if info.start_seconds:
                    return f"darwin:{info.start_seconds}:{info.start_microseconds}"
        elif _PLATFORM.startswith("linux"):
            # The comm field is parenthesized and can itself contain spaces or ')'.
            stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
            fields = stat.rpartition(")")[2].split()
            if fields and fields[0] in ("Z", "X", "x"):
                raise ProcessLookupError(pid)
            if len(fields) > 19 and fields[19].isdigit():
                boot_id = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
                if boot_id:
                    return f"linux:{boot_id}:{fields[19]}"
    except ProcessLookupError:
        raise
    except (OSError, AttributeError):
        pass
    return None
