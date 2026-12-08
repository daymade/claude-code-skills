#!/usr/bin/env python3
"""Durable, per-endpoint DSH JSONL inboxes for the local peer transport."""

from __future__ import annotations

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import stat
from typing import Any, Callable
import uuid


INBOX_DIR = "dsh-inbox"
MAX_RECORD_BYTES = 1_048_576
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{1,127}")


class DshError(ValueError):
    """An invalid address or unsafe/inconsistent inbox."""


class DshRecordTooLarge(DshError):
    """The serialized record exceeds the write limit before any file changes."""


def is_dsh_target(target: str) -> bool:
    return isinstance(target, str) and target.startswith("dsh:")


def parse_dsh_id(target: str) -> str:
    if not is_dsh_target(target):
        raise DshError("expected an exact dsh:<id> address")
    endpoint_id = target.removeprefix("dsh:")
    if not _ID.fullmatch(endpoint_id) or ".." in endpoint_id:
        raise DshError("invalid DSH endpoint ID: use 2–128 ASCII letters, digits, dots, underscores or hyphens, starting with a letter or digit and without '..'")
    return endpoint_id


def inbox_paths(state_dir: Path, endpoint_id: str) -> tuple[Path, Path]:
    endpoint_id = parse_dsh_id(f"dsh:{endpoint_id}")
    base = Path(state_dir).expanduser() / INBOX_DIR
    return base / f"{endpoint_id}.jsonl", base / f"{endpoint_id}.cursor"


def _check_private_file(info: os.stat_result, name: str) -> None:
    if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_uid != os.geteuid() or info.st_nlink != 1):
        raise DshError(f"unsafe DSH inbox file {name!r}: require an owner-only regular file (0600)")


@contextmanager
def _inbox_directory(state_dir: Path, *, create: bool = False):
    # Treat the configured state directory as the anchor. Open everything below
    # it by descriptor so a replaced inbox directory cannot redirect file I/O.
    root = Path(state_dir).expanduser()
    if create:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    except FileNotFoundError:
        yield None
        return
    try:
        if create:
            try:
                os.mkdir(INBOX_DIR, mode=0o700, dir_fd=root_fd)
            except FileExistsError:
                pass
        try:
            directory = os.open(INBOX_DIR, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
        except FileNotFoundError:
            if create:
                raise
            yield None
            return
        try:
            info = os.fstat(directory)
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise DshError("unsafe DSH inbox directory: require owner-only mode 0700")
            if create:
                os.fsync(root_fd)
            yield directory
        finally:
            os.close(directory)
    finally:
        os.close(root_fd)


def _file_exists(directory: int, name: str, *, names: set[str] | None = None) -> bool:
    try:
        info = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return False
    _check_private_file(info, name)
    # A case-insensitive filesystem must not deliver to a different spelling.
    if name not in (os.listdir(directory) if names is None else names):
        raise DshError(f"DSH inbox file does not match exact endpoint spelling: {name!r}")
    return True


def validate_endpoint(state_dir: Path, endpoint_id: str) -> None:
    inbox, cursor = inbox_paths(state_dir, endpoint_id)
    with _inbox_directory(state_dir) as directory:
        if directory is not None:
            _file_exists(directory, inbox.name)
            _file_exists(directory, cursor.name)


@contextmanager
def _locked_inbox(directory: int, name: str, *, write: bool = False, ack: bool = False):
    present = _file_exists(directory, name)
    if not present and not write:
        yield None
        return
    flags = (os.O_RDWR if write else os.O_RDONLY) | os.O_NOFOLLOW | os.O_NONBLOCK
    if not present:
        try:
            fd = os.open(name, flags | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
        except FileExistsError:
            # Another writer won first creation. Validate its entry before opening.
            _file_exists(directory, name)
            fd = os.open(name, flags, dir_fd=directory)
    else:
        fd = os.open(name, flags, dir_fd=directory)
    try:
        _check_private_file(os.fstat(fd), name)
        fcntl.flock(fd, fcntl.LOCK_EX if write or ack else fcntl.LOCK_SH)
        yield fd
    finally:
        os.close(fd)


def _read_cursor(directory: int, name: str) -> int:
    if not _file_exists(directory, name):
        return 0
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, "rb") as stream:
        _check_private_file(os.fstat(stream.fileno()), name)
        raw = stream.read(32)
    if not re.fullmatch(rb"[0-9]{1,30}\n", raw):
        raise DshError(f"malformed DSH inbox cursor {name!r}")
    return int(raw)


def _write_cursor(directory: int, name: str, offset: int) -> None:
    temp_name = f".cursor.{uuid.uuid4().hex}"
    fd = os.open(temp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(f"{offset}\n".encode("ascii"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, name, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        try:
            os.unlink(temp_name, dir_fd=directory)
        except FileNotFoundError:
            pass


def enqueue_inbox(state_dir: Path, endpoint_id: str, record: dict[str, Any]) -> Path:
    """Append a complete record and sync both its contents and directory entry."""
    inbox, cursor = inbox_paths(state_dir, endpoint_id)
    encoded = (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")
    if len(encoded) > MAX_RECORD_BYTES:
        raise DshRecordTooLarge(
            f"DSH JSONL record is {len(encoded)} bytes including its newline; "
            f"maximum is {MAX_RECORD_BYTES} bytes (1 MiB)"
        )
    with _inbox_directory(state_dir, create=True) as directory:
        if _file_exists(directory, cursor.name) and not _file_exists(directory, inbox.name):
            raise DshError(f"DSH inbox cursor exists without inbox {inbox.name!r}")
        with _locked_inbox(directory, inbox.name, write=True) as fd:
            start = os.lseek(fd, 0, os.SEEK_END)
            if start and os.pread(fd, 1, start - 1) != b"\n":
                raise DshError(f"incomplete last DSH inbox line in {inbox.name!r}; retain inbox")
            offset = _read_cursor(directory, cursor.name)
            if offset > start or (offset and os.pread(fd, 1, offset - 1) != b"\n"):
                raise DshError(f"DSH inbox cursor is outside record boundaries in {inbox.name!r}")
            try:
                remaining = memoryview(encoded)
                while remaining:
                    written = os.write(fd, remaining)
                    if written <= 0:
                        raise OSError("short DSH inbox write")
                    remaining = remaining[written:]
                os.fsync(fd)
            except OSError:
                os.ftruncate(fd, start)
                os.fsync(fd)
                raise
            os.fsync(directory)
    return inbox


def read_inbox(state_dir: Path, endpoint_id: str, *, include_drained: bool = False,
               ack: bool = False, validate_record: Callable[[dict[str, Any]], bool] | None = None) -> dict[str, Any]:
    """Read a stable snapshot and optionally acknowledge exactly its unread rows."""
    inbox, cursor = inbox_paths(state_dir, endpoint_id)
    snapshot = {"path": str(inbox), "cursor_path": str(cursor), "exists": False,
                "cursor": 0, "size": 0, "total_count": 0, "unread_count": 0, "items": []}
    with _inbox_directory(state_dir) as directory:
        if directory is None:
            return snapshot
        with _locked_inbox(directory, inbox.name, ack=ack) as fd:
            if fd is None:
                if _file_exists(directory, cursor.name) and not _file_exists(directory, inbox.name):
                    raise DshError(f"DSH inbox cursor exists without inbox {inbox.name!r}")
                return snapshot
            offset = _read_cursor(directory, cursor.name)
            items = []
            unread_count = 0
            end = 0
            line = 0
            with os.fdopen(os.dup(fd), "rb") as stream:
                for line, raw in enumerate(stream, 1):
                    start, end = end, end + len(raw)
                    if not raw.endswith(b"\n") or start < offset < end:
                        raise DshError(f"incomplete line or invalid cursor in DSH inbox {inbox.name!r}:{line}")
                    try:
                        record = json.loads(raw.decode("utf-8"))
                    except (UnicodeDecodeError, ValueError) as exc:
                        raise DshError(f"malformed JSON in DSH inbox {inbox.name!r}:{line}") from exc
                    if (not isinstance(record, dict) or type(record.get("v")) is not int or record["v"] != 1
                            or any(not isinstance(record.get(key), str) or not record[key]
                                   for key in ("message_id", "envelope", "sender"))
                            or (validate_record is not None and not validate_record(record))):
                        raise DshError(f"malformed record in DSH inbox {inbox.name!r}:{line}")
                    drained = end <= offset
                    if not drained:
                        unread_count += 1
                    if (include_drained and not ack) or not drained:
                        items.append({**record, "line": line, "offset": start,
                                      "end_offset": end, "drained": drained})
            if offset > end:
                raise DshError(f"DSH inbox cursor is past the end of {inbox.name!r}")
            if ack and unread_count:
                _write_cursor(directory, cursor.name, end)
            return {**snapshot, "exists": True, "cursor": end if ack else offset,
                    "size": end, "total_count": line,
                    "unread_count": 0 if ack else unread_count, "items": items}


def list_endpoints(state_dir: Path, limit: int, *, strict: bool = True) -> tuple[list[str], bool, str | None]:
    """List safe inbox filenames and report the first excluded entry in aggregate mode."""
    with _inbox_directory(state_dir) as directory:
        if directory is None:
            return [], False, None
        names = set(os.listdir(directory))
        ids = []
        truncated = False
        warning = None
        for name in sorted(names):
            if not name.endswith(".jsonl"):
                continue
            try:
                endpoint_id = parse_dsh_id(f"dsh:{name.removesuffix('.jsonl')}")
                if not _file_exists(directory, name, names=names):
                    continue
                _file_exists(directory, f"{endpoint_id}.cursor", names=names)
            except (DshError, OSError) as exc:
                if strict:
                    raise
                if warning is None:
                    warning = str(exc)
                continue
            if len(ids) == limit:
                truncated = True
            else:
                ids.append(endpoint_id)
        return ids, truncated, warning
