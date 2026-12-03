#!/usr/bin/env python3
"""Budget Git inputs and runs; explicitly register and retire consumed outputs (POSIX)."""
from __future__ import annotations

import argparse
import contextlib
import errno
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import signal
import stat
import subprocess
import sys
import threading
import time

STATE = ".materialization.json"
LOCK = ".materialization.lock"
EXIT = {"budget_exceeded": 20, "free_space_low": 21, "measurement_unknown": 22,
        "child_failed": 23, "closeout_pending": 24, "interrupted": 130, "invalid_manifest": 2}
OUTPUT_KINDS = ("rebuildable", "transport", "evidence", "unique")


class MaterializationError(Exception):
    def __init__(self, message, reason="invalid_manifest"):
        super().__init__(message)
        self.reason = reason


def relative_path(value, *, allow_git=False):
    if not isinstance(value, str) or not value or value.startswith(("/", ":")):
        raise MaterializationError("paths must be explicit repository-relative paths")
    forbidden = ("", ".", "..") if allow_git else ("", ".", "..", ".git")
    if any(p in forbidden for p in value.split("/")) or "\x00" in value:
        raise MaterializationError(f"unsafe path: {value!r}")
    return value


def capacity_config_path(value):
    if not isinstance(value, str) or not value.strip():
        raise MaterializationError("capacity_config must be a nonblank absolute physical path")
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts:
        raise MaterializationError("capacity_config must be an absolute physical path")
    return path


def resolve_capacity_limits(record, capacity_config=None):
    """Freeze a caller-selected reserve; never discover a machine policy implicitly.

    Mutate only the selected binding and its greatest observed reserve. Callers
    persisting a task record must hold that task's lock before adopting a change.
    Cleanup uses the stored contract without calling this execution preflight.
    """
    selected = record.get("capacity_config")
    if capacity_config is not None:
        requested = str(capacity_config_path(capacity_config))
        if "capacity_config" in record and requested != str(capacity_config_path(selected)):
            raise MaterializationError("an existing capacity_config binding cannot be replaced")
        selected = requested
    limits = {key: record[key] for key in ("max_total_bytes", "minimum_free_bytes")}
    if selected is None and "capacity_config" not in record:
        return limits
    path = capacity_config_path(selected)
    try:
        if path.resolve(strict=True) != path:
            raise ValueError("capacity config path is not physical")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd) as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise ValueError("capacity config is not a regular file")
            value = json.load(source)
    except (OSError, ValueError) as error:
        raise MaterializationError("selected capacity config is unavailable or invalid") from error
    floor = value.get("minimum_free_bytes") if isinstance(value, dict) else None
    if type(floor) is not int or floor <= 0:
        raise MaterializationError("capacity config minimum_free_bytes must be a positive integer")
    frozen = record.get("capacity_policy", {}).get("minimum_free_bytes", floor)
    if type(frozen) is not int or frozen <= 0:
        raise MaterializationError("invalid frozen capacity reserve")
    frozen = max(frozen, floor)
    limits["minimum_free_bytes"] = max(limits["minimum_free_bytes"], frozen)
    record["capacity_config"] = str(path)
    record["capacity_policy"] = {"minimum_free_bytes": frozen,
                                 "effective_minimum_free_bytes": limits["minimum_free_bytes"]}
    return limits


def validate_manifest(data, require_source=True):
    if not isinstance(data, dict):
        raise MaterializationError("manifest must be an object")
    for key in ("source_repo", "source_ref", "owner"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise MaterializationError(f"missing/blank {key}")
    if not re.fullmatch(r"[0-9a-fA-F]{40}", data["source_ref"]):
        raise MaterializationError("source_ref must be a full immutable 40-hex commit")
    for key in ("max_total_bytes", "minimum_free_bytes"):
        if type(data.get(key)) is not int or data[key] <= 0:
            raise MaterializationError(f"{key} must be an explicit positive integer")
    if "capacity_config" in data:
        capacity_config_path(data["capacity_config"])
    if "capacity_policy" in data:
        policy = data["capacity_policy"]
        if ("capacity_config" not in data or not isinstance(policy, dict)
                or any(type(policy.get(key)) is not int or policy[key] <= 0
                       for key in ("minimum_free_bytes", "effective_minimum_free_bytes"))):
            raise MaterializationError("invalid persisted capacity policy")
    if not isinstance(data.get("paths"), list) or not data["paths"]:
        raise MaterializationError("paths must be a nonempty explicit list; no whole repository")
    paths = [relative_path(p) for p in data["paths"]]
    if len(set(paths)) != len(paths):
        raise MaterializationError("duplicate paths")
    arms = data.get("arms")
    if not isinstance(arms, list) or not arms or any(
            not isinstance(a, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", a)
            for a in arms) or len(set(arms)) != len(arms):
        raise MaterializationError("arms must be unique simple nonempty names")
    if "materialize_lfs" in data and type(data["materialize_lfs"]) is not bool:
        raise MaterializationError("materialize_lfs must be boolean")
    result = dict(data)
    result["source_ref"] = data["source_ref"].lower()
    result["source_repo"] = str(Path(data["source_repo"]).resolve(strict=require_source))
    return result


def git(repo, *args):
    # Read only object plumbing: no filters, checkout, network, or history copies.
    p = subprocess.run(["git", "--literal-pathspecs", "-C", repo, *args],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=git_environment())
    if p.returncode:
        raise MaterializationError(p.stderr.decode(errors="replace").strip())
    return p.stdout


def git_environment():
    env = dict(os.environ)
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_NAMESPACE", "GIT_INDEX_FILE"):
        env.pop(key, None)
    # Partial clones must not turn an object read into a fetch. The protocol
    # restriction also fails closed on Git versions without the lazy-fetch flag.
    env.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_NO_REPLACE_OBJECTS="1",
               GIT_OPTIONAL_LOCKS="0")
    return env


def blob_chunks(repo, oid):
    p = subprocess.Popen(["git", "-C", repo, "cat-file", "blob", oid],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=git_environment())
    try:
        while chunk := p.stdout.read(65536):
            yield chunk
        if p.wait() != 0:
            raise MaterializationError(f"cannot read blob {oid}")
    finally:
        p.stdout.close()
        if p.poll() is None:
            p.kill()
        p.wait()


def digest_chunks(chunks):
    digest = hashlib.sha256()
    size = 0
    for chunk in chunks:
        digest.update(chunk)
        size += len(chunk)
    return digest.hexdigest(), size


def lfs_pointer(content):
    match = re.fullmatch(rb"version https://git-lfs.github.com/spec/v1\n"
                         rb"oid sha256:([0-9a-f]{64})\nsize ([0-9]+)\n?", content)
    return (match[1].decode(), int(match[2])) if match else None


def local_lfs(repo, oid, size):
    objects = Path(os.fsdecode(git(repo, "rev-parse", "--git-path", "lfs/objects")).strip())
    if not objects.is_absolute():
        objects = Path(repo) / objects
    candidate = objects / oid[:2] / oid[2:4] / oid
    # No symlink, external cache, or download fallback.
    current = candidate
    while current != current.parent:
        if current.is_symlink():
            raise MaterializationError("symlink in local LFS object path")
        current = current.parent
    try:
        with candidate.open("rb") as f:
            actual_hash, actual_size = digest_chunks(iter(lambda: f.read(65536), b""))
    except OSError as e:
        raise MaterializationError(f"local LFS object unavailable: {oid}") from e
    if (actual_hash, actual_size) != (oid, size):
        raise MaterializationError(f"local LFS object hash/size mismatch: {oid}")
    return str(candidate)


def inventory(data):
    repo, ref = data["source_repo"], data["source_ref"]
    if git(repo, "cat-file", "-t", ref).strip() != b"commit":
        raise MaterializationError("source_ref must name a commit object")
    for path in data["paths"]:
        git(repo, "cat-file", "-t", f"{ref}:{path}")
    selected = git(repo, "ls-tree", "-r", "-z", ref, "--", *data["paths"])
    files = []
    projected = 0
    for entry in selected.split(b"\x00"):
        if not entry:
            continue
        header, name = entry.split(b"\t", 1)
        mode, kind, oid = header.decode().split()
        path = relative_path(os.fsdecode(name))
        if kind != "blob" or mode not in ("100644", "100755"):
            raise MaterializationError(f"symlinks/submodules unsupported: {path}")
        size = int(git(repo, "cat-file", "-s", oid))
        local = None
        pointer = lfs_pointer(b"".join(blob_chunks(repo, oid))) if size <= 1024 else None
        if data.get("materialize_lfs", False) and pointer:
            hash_value, size = pointer
        projected += size * len(data["arms"])
        if projected > data["max_total_bytes"]:
            raise MaterializationError("selected ref × all arms exceeds budget before export", "budget_exceeded")
        if data.get("materialize_lfs", False) and pointer:
            local = local_lfs(repo, *pointer)
        else:
            hash_value, observed = digest_chunks(blob_chunks(repo, oid))
            if observed != size:
                raise MaterializationError("blob changed while reading")
        files.append({"path": path, "oid": oid, "size": size, "sha256": hash_value,
                      "mode": mode, "local_lfs": local, "rebuildable": True})
    if not files:
        raise MaterializationError("selected paths contain no supported files")
    return files


def free_bytes(root):
    try:
        v = os.statvfs(root)
        return v.f_bavail * v.f_frsize
    except OSError as e:
        raise MaterializationError("free-space measurement unavailable", "measurement_unknown") from e


def check_limits(record, root):
    limits = resolve_capacity_limits(record)
    if record["charged_bytes"] > limits["max_total_bytes"]:
        raise MaterializationError("cumulative task byte budget exceeded", "budget_exceeded")
    available = free_bytes(root)
    sampled_at = time.time()
    capacity = record.setdefault("capacity", {
        "scope": "mixed_filesystem_available_space",
        "initial_free_bytes": available, "initial_sampled_at": sampled_at,
        "min_free_bytes": available, "min_sampled_at": sampled_at})
    capacity.update(latest_free_bytes=available, latest_sampled_at=sampled_at)
    if available < capacity["min_free_bytes"]:
        capacity.update(min_free_bytes=available, min_sampled_at=sampled_at)
    if available < limits["minimum_free_bytes"]:
        raise MaterializationError("free space below explicit minimum", "free_space_low")


def scan(root, *, retained_specials=()):
    """Bounded to this root; account allocated and logical sizes, never follow links."""
    sizes = {}

    def walk_error(error):
        if (isinstance(error, FileNotFoundError) and error.errno == errno.ENOENT
                and isinstance(error.filename, str) and error.filename):
            try:
                missing = Path(os.path.abspath(error.filename)).relative_to(root.absolute())
            except ValueError:
                pass
            else:
                if missing.parts:
                    return
        raise error

    try:
        root_stat = root.lstat()
        if not stat.S_ISDIR(root_stat.st_mode):
            raise OSError("task root is no longer a directory")
        sizes["."] = max(root_stat.st_size, root_stat.st_blocks * 512)
        for directory, dirs, files in os.walk(root, followlinks=False, onerror=walk_error):
            for name in list(dirs) + files:
                path = Path(directory) / name
                try:
                    s = path.lstat()
                except FileNotFoundError as error:
                    if error.errno != errno.ENOENT:
                        raise
                    continue
                if not (stat.S_ISREG(s.st_mode) or stat.S_ISDIR(s.st_mode) or stat.S_ISLNK(s.st_mode)
                        or path.relative_to(root).as_posix() in retained_specials):
                    raise OSError(f"cannot account special file: {path}")
                sizes[path.relative_to(root).as_posix()] = max(s.st_size, s.st_blocks * 512)
        after = root.lstat()
        if (not stat.S_ISDIR(after.st_mode)
                or (after.st_dev, after.st_ino) != (root_stat.st_dev, root_stat.st_ino)):
            raise OSError("task root changed during measurement")
    except OSError as e:
        raise MaterializationError(f"task-size measurement unavailable: {e}", "measurement_unknown") from e
    return sizes


def measure(record, root, *, enforce_limits=True):
    specials = retained_special_paths(record)
    sizes = scan(root, retained_specials=specials) if specials else scan(root)
    highwater = record["path_highwater"]
    for name, size in sizes.items():
        old = highwater.get(name, 0)
        record["charged_bytes"] += max(0, size - old)
        highwater[name] = max(old, size)
    record["observed_bytes"] = sum(sizes.values())
    if enforce_limits:
        check_limits(record, root)


def save(root, record):
    # Direct write with no-follow: a child replacing the receipt with a link fails closed.
    fd = os.open(root / STATE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(record, f, sort_keys=True, indent=2)
        f.write("\n")


def root_record(root, owner):
    root = Path(root).absolute()
    if root.is_symlink():
        raise MaterializationError("root must not be a symlink")
    root = root.resolve(strict=True)
    fd = os.open(root / STATE, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd) as f:
        record = json.load(f)
    s = root.stat()
    if record.get("owner") != owner or record.get("root") != str(root) or record.get("root_identity") != [s.st_dev, s.st_ino]:
        raise MaterializationError("root identity/owner mismatch")
    # Validate the persisted critical contract before launch or deletion.
    validate_manifest(record, require_source=False)
    for entry in record["inputs"]:
        relative_path(entry["path"])
        if (not entry["path"].startswith("arms/") or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])
                or entry.get("mode") not in ("100644", "100755")):
            raise MaterializationError("invalid persisted input entry")
    validate_outputs(record)
    return root, record


def alive(pid, group=False):
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        (os.killpg if group else os.kill)(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


@contextlib.contextmanager
def lock_root(root, owner):
    try:
        fd = os.open(root / LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    except FileExistsError as e:
        raise MaterializationError("root is locked; do not mutate it concurrently") from e
    identity = os.fstat(fd)
    with os.fdopen(fd, "w") as f:
        json.dump({"owner": owner, "pid": os.getpid()}, f)
    try:
        yield
    finally:
        try:
            s = (root / LOCK).lstat()
            if (s.st_dev, s.st_ino) == (identity.st_dev, identity.st_ino):
                (root / LOCK).unlink()
        except FileNotFoundError:
            pass


def prepare(manifest, destination, *, capacity_config=None):
    data = validate_manifest(manifest)
    limits = resolve_capacity_limits(data, capacity_config)
    target = Path(destination).absolute()
    if target.exists() or target.is_symlink():
        raise MaterializationError("destination must be new; existing roots are never reused")
    parent = target.parent.resolve(strict=True)
    target = parent / target.name
    files = inventory(data)
    try:
        block = os.statvfs(parent).f_frsize
        if block <= 0:
            raise OSError("unknown allocation unit")
    except OSError as e:
        raise MaterializationError("allocation measurement unavailable", "measurement_unknown") from e
    estimate = sum(max(block, math.ceil(f["size"] / block) * block) for f in files) * len(data["arms"])
    if estimate > data["max_total_bytes"]:
        raise MaterializationError("selected ref × all arms exceeds budget before export", "budget_exceeded")
    if free_bytes(parent) - estimate < limits["minimum_free_bytes"]:
        raise MaterializationError("projected free space below explicit minimum", "free_space_low")
    target.mkdir(mode=0o700)
    s = target.stat()
    record = {**data, "root": str(target), "root_identity": [s.st_dev, s.st_ino],
              "pid": os.getpid(), "state": "preparing", "estimated_input_bytes": estimate,
              "charged_bytes": 0, "path_highwater": {}, "runs": [], "inputs": [],
              "created_at": time.time()}
    for arm in data["arms"]:
        for f in files:
            record["inputs"].append({**f, "path": f"arms/{arm}/{f['path']}"})
    save(target, record)
    try:
        measure(record, target)
        for f in record["inputs"]:
            path = target / f["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as out:
                if f["local_lfs"]:
                    with open(f["local_lfs"], "rb") as src:
                        chunks = iter(lambda: src.read(65536), b"")
                        digest = hashlib.sha256()
                        size = 0
                        for chunk in chunks:
                            out.write(chunk)
                            digest.update(chunk)
                            size += len(chunk)
                else:
                    digest = hashlib.sha256()
                    size = 0
                    for chunk in blob_chunks(data["source_repo"], f["oid"]):
                        out.write(chunk)
                        digest.update(chunk)
                        size += len(chunk)
                if (digest.hexdigest(), size) != (f["sha256"], f["size"]):
                    raise MaterializationError("export hash/size mismatch")
            path.chmod(0o755 if f["mode"] == "100755" else 0o644)
            measure(record, target)
        (target / "artifacts").mkdir()
        record["state"] = "prepared"
        record["prepared_at"] = time.time()
        save(target, record)
        measure(record, target)
        save(target, record)
        return record
    except BaseException as e:
        record["state"] = "interrupted" if isinstance(e, KeyboardInterrupt) else "prepare_failed"
        record["reason"] = getattr(e, "reason", "prepare_failed")
        save(target, record)
        raise


def stop_group(process):
    # Only the session/process group created by this Popen; no broad process search.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def run(root, owner, arm, argv, poll_interval=0.1, *, capacity_config=None):
    if not argv or not all(isinstance(a, str) and a for a in argv):
        raise MaterializationError("run requires a nonempty argv, never a shell string")
    if not math.isfinite(poll_interval) or poll_interval <= 0:
        raise MaterializationError("poll_interval must be positive and finite")
    root, record = root_record(root, owner)
    if arm not in record["arms"] or not record.get("prepared_at") or record["state"] in ("preparing", "prepare_failed", "finished", "closeout_pending"):
        raise MaterializationError("arm unavailable or root not prepared")
    if alive(record.get("child_pgid"), group=True):
        raise MaterializationError("a child process group is still active")
    with lock_root(root, owner):
        process = None
        trial = {"arm": arm, "argv": argv, "started_at": time.time(), "state": "starting"}
        record["runs"].append(trial)
        try:
            resolve_capacity_limits(record, capacity_config)
            measure(record, root)
            cwd = root / "arms" / arm
            # cwd and output directory must not traverse any child-created symlink.
            with safe_directory(root, f"arms/{arm}"):
                pass
            with safe_directory(root, "artifacts"):
                pass
            logs = root / "artifacts" / f"run-{len(record['runs']):04d}"
            logs.mkdir()
            with (logs / "stdout.log").open("xb") as out, (logs / "stderr.log").open("xb") as err:
                measure(record, root)
                process = subprocess.Popen(argv, cwd=cwd, stdout=out, stderr=err, start_new_session=True)
                record["child_pgid"] = process.pid
                record["pid"] = os.getpid()
                record["state"] = trial["state"] = "running"
                save(root, record)
                while process.poll() is None:
                    measure(record, root)
                    time.sleep(poll_interval)
                # A quick child can exceed budget entirely between samples.
                measure(record, root)
                trial["returncode"] = process.returncode
                record["state"] = trial["state"] = "run_succeeded" if process.returncode == 0 else "child_failed"
                if alive(process.pid, group=True):
                    stop_group(process)
        except KeyboardInterrupt:
            record["state"] = trial["state"] = "interrupted"
        except MaterializationError as e:
            record["state"] = trial["state"] = e.reason
            trial["error"] = str(e)
        except OSError as e:
            record["state"] = trial["state"] = "measurement_unknown"
            trial["error"] = str(e)
        finally:
            if process is not None and alive(process.pid, group=True):
                stop_group(process)
            record["child_pgid"] = None
            trial["finished_at"] = time.time()
            if process is not None:
                trial["returncode"] = process.returncode
            save(root, record)
            try:
                measure(record, root)
            except MaterializationError as e:
                if record["state"] != "interrupted":
                    record["state"] = trial["state"] = e.reason
                    trial["error"] = str(e)
            save(root, record)
        return record, EXIT.get(record["state"], 0)


@contextlib.contextmanager
def safe_directory(root, relative=""):
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in PurePosixPath(relative).parts:
            if part in (".", ".."):
                raise MaterializationError("unsafe directory")
            new = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = new
        yield fd
    finally:
        os.close(fd)


def remove_unchanged(root, entry):
    if not entry.get("rebuildable"):
        return False
    relative = PurePosixPath(relative_path(entry["path"]))
    if relative.parts[0] == "artifacts":
        return False
    try:
        with safe_directory(root, str(relative.parent)) as parent_fd:
            before = os.stat(relative.name, dir_fd=parent_fd, follow_symlinks=False)
            expected_mode = 0o755 if entry["mode"] == "100755" else 0o644
            if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                    or stat.S_IMODE(before.st_mode) != expected_mode):
                return False
            fd = os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent_fd)
            with os.fdopen(fd, "rb") as f:
                opened = os.fstat(f.fileno())
                value, size = digest_chunks(iter(lambda: f.read(65536), b""))
            after = os.stat(relative.name, dir_fd=parent_fd, follow_symlinks=False)
            stable = lambda s: (s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_nlink)
            if stable(before) != stable(opened) or stable(before) != stable(after):
                return False
            if (value, size) != (entry["sha256"], entry["size"]):
                return False
            os.unlink(relative.name, dir_fd=parent_fd)
            return True
    except (OSError, MaterializationError):
        return False


def output_contract(data, record):
    """Validate one caller classification; no discovery or external-path adoption."""
    if not isinstance(data, dict):
        raise MaterializationError("output manifest must be an object")
    if set(data) - {"path", "kind", "consumer", "rebuild_from", "consumer_pid", "retention_only"}:
        raise MaterializationError("unknown output manifest field")
    if "retention_only" in data and type(data["retention_only"]) is not bool:
        raise MaterializationError("retention_only must be an explicit boolean")
    retention_only = data.get("retention_only", False)
    if retention_only and data.get("kind") not in ("unique", "evidence"):
        raise MaterializationError("retention_only is restricted to unique/evidence; it never authorizes deletion")
    path = relative_path(data.get("path"), allow_git=retention_only)
    parts = PurePosixPath(path).parts
    if (path in (STATE, LOCK) or parts[0].startswith(".materialization.")
            or (parts[0] == "artifacts" and len(parts) < 2)
            or (parts[0] == "arms" and (len(parts) < 3 or parts[1] not in record["arms"]))):
        raise MaterializationError("output must name an exact non-runner path within the task root")
    if data.get("kind") not in OUTPUT_KINDS:
        raise MaterializationError("output kind must be rebuildable, transport, evidence or unique")
    if not isinstance(data.get("consumer"), str) or not data["consumer"].strip():
        raise MaterializationError("output consumer must be nonblank")
    if (data["kind"] in ("rebuildable", "transport") or "rebuild_from" in data) and (
            not isinstance(data.get("rebuild_from"), str) or not data["rebuild_from"].strip()):
        raise MaterializationError("rebuildable/transport outputs require nonblank rebuild_from")
    if "consumer_pid" in data and (type(data["consumer_pid"]) is not int or data["consumer_pid"] <= 0):
        raise MaterializationError("consumer_pid must be a positive integer when supplied")
    if (data["kind"] in ("rebuildable", "transport") and parts[0] == "artifacts"
            and re.fullmatch(r"run-[0-9]+", parts[1])):
        raise MaterializationError("runner logs are retained evidence, not disposable outputs")
    for entry in record["inputs"]:
        if overlaps(path, entry["path"]) and not (
                path == entry["path"] and data["kind"] in ("unique", "evidence")):
            raise MaterializationError("output classification overlaps a declared input")
    return dict(data)


def overlaps(left, right):
    return left == right or left.startswith(right + "/") or right.startswith(left + "/")


def file_identity(value):
    return [value.st_dev, value.st_ino, value.st_mode, value.st_size,
            value.st_mtime_ns, value.st_ctime_ns, value.st_nlink]


def retained_special_paths(record):
    return {item["path"] for output in record.get("outputs", [])
            if output.get("retention_only") is True for item in output["files"]}


def validate_outputs(record):
    outputs = record.get("outputs", [])
    if not isinstance(outputs, list):
        raise MaterializationError("invalid persisted outputs")
    seen = []
    for output in outputs:
        if not isinstance(output, dict):
            raise MaterializationError("invalid persisted output")
        declaration = {key: output[key] for key in
                       ("path", "kind", "consumer", "rebuild_from", "consumer_pid", "retention_only") if key in output}
        output_contract(declaration, record)
        retention_only = output.get("retention_only", False)
        if any(overlaps(output["path"], path) for path in seen):
            raise MaterializationError("overlapping persisted outputs")
        seen.append(output["path"])
        if (output.get("state") not in ("registered", "retired", "retained")
                or not isinstance(output.get("files"), list)
                or not isinstance(output.get("directories"), list)
                or not isinstance(output.get("ancestors"), list)
                or not (output["files"] or output["directories"])):
            raise MaterializationError("invalid persisted output inventory")
        names = set()
        for key in ("files", "directories", "ancestors"):
            for item in output[key]:
                if not isinstance(item, dict):
                    raise MaterializationError("invalid persisted output entry")
                name = relative_path(item.get("path"), allow_git=retention_only)
                identity = item.get("identity")
                length = 7 if key == "files" else 2
                if (not isinstance(identity, list) or len(identity) != length
                        or any(type(value) is not int for value in identity)):
                    raise MaterializationError("invalid persisted output identity")
                if key == "ancestors":
                    if not output["path"].startswith(name + "/"):
                        raise MaterializationError("invalid output ancestor")
                    continue
                if (name in names or not (name == output["path"] or name.startswith(output["path"] + "/"))):
                    raise MaterializationError("output entry escapes its declared path")
                names.add(name)
                if key == "files" and not retention_only and (not isinstance(item.get("sha256"), str)
                                        or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
                                        or not stat.S_ISREG(identity[2]) or identity[6] != 1):
                    raise MaterializationError("invalid persisted output file")
                if key == "files" and retention_only and (stat.S_ISDIR(identity[2])
                        or stat.S_IFMT(identity[2]) not in (stat.S_IFREG, stat.S_IFLNK, stat.S_IFIFO,
                                                           stat.S_IFSOCK, stat.S_IFCHR, stat.S_IFBLK)):
                    raise MaterializationError("invalid retained-only entry type")


def snapshot_output(root, declaration):
    files, directories, ancestors = [], [], []
    path = PurePosixPath(declaration["path"])
    retention_only = declaration.get("retention_only", False)
    for index in range(1, len(path.parts)):
        name = PurePosixPath(*path.parts[:index]).as_posix()
        with safe_directory(root, name) as fd:
            value = os.fstat(fd)
            ancestors.append({"path": name, "identity": [value.st_dev, value.st_ino]})

    def visit(parent_fd, name, relative):
        relative_path(relative, allow_git=retention_only)
        before = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        if stat.S_ISDIR(before.st_mode):
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
            try:
                current = os.fstat(fd)
                if (before.st_dev, before.st_ino) != (current.st_dev, current.st_ino):
                    raise MaterializationError("output directory changed while registering")
                directories.append({"path": relative, "identity": [current.st_dev, current.st_ino]})
                for child in sorted(os.listdir(fd)):
                    visit(fd, child, relative + "/" + child)
                after = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
                if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
                    raise MaterializationError("output directory changed while registering")
                if retention_only and file_identity(before) != file_identity(after):
                    raise MaterializationError("retained-only directory changed while registering")
            finally:
                os.close(fd)
        elif retention_only:
            item = {"path": relative, "identity": file_identity(before)}
            if stat.S_ISLNK(before.st_mode):
                item["link_target"] = os.readlink(name, dir_fd=parent_fd)
            after = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
            if file_identity(before) != file_identity(after):
                raise MaterializationError("retained-only entry changed while registering")
            # Metadata-only retention never opens a FIFO/device or follows links,
            # hashes Git objects, or creates an output eligible for retirement.
            files.append(item)
        elif stat.S_ISREG(before.st_mode) and before.st_nlink == 1:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
            with os.fdopen(fd, "rb") as source:
                opened = os.fstat(source.fileno())
                if file_identity(before) != file_identity(opened):
                    raise MaterializationError("output file changed while opening")
                digest, size = digest_chunks(iter(lambda: source.read(65536), b""))
            after = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
            if file_identity(before) != file_identity(opened) or file_identity(before) != file_identity(after):
                raise MaterializationError("output file changed while registering")
            files.append({"path": relative, "identity": file_identity(before), "sha256": digest})
        else:
            raise MaterializationError("output inventory refuses symlinks, hard links and special files")

    with safe_directory(root, str(path.parent)) as parent_fd:
        visit(parent_fd, path.name, path.as_posix())
    return {**declaration, "files": files, "directories": directories, "ancestors": ancestors,
            "state": "registered", "registered_at": time.time()}


def register_output(root, owner, declaration, *, replace=False):
    if type(replace) is not bool:
        raise MaterializationError("replace must be an explicit boolean")
    root, _record = root_record(root, owner)
    with lock_root(root, owner):
        root, record = root_record(root, owner)
        if record["state"] == "preparing" or alive(record.get("child_pgid"), group=True):
            raise MaterializationError("registration refuses an active child process group")
        declaration = output_contract(declaration, record)
        existing = [output for output in record.get("outputs", [])
                    if overlaps(declaration["path"], output["path"])]
        if existing and (not replace or len(existing) != 1 or existing[0]["path"] != declaration["path"]):
            raise MaterializationError("output already registered or overlaps a registration; use a new path")
        if replace and not existing:
            raise MaterializationError("replacement requires an existing exact registration")
        if existing and alive(existing[0].get("consumer_pid")):
            raise MaterializationError("replacement refuses an active consumer PID")
        output = snapshot_output(root, declaration)
        # Registration allocates no payload and remains available when cleanup is
        # urgent. Charge observed storage without admitting a child or resetting limits.
        if existing:
            old = existing[0]
            output["replaces"] = {"kind": old["kind"], "state": old["state"],
                                  "snapshot_sha256": hashlib.sha256(
                                      json.dumps(old, sort_keys=True).encode()).hexdigest()}
            record["outputs"][record["outputs"].index(old)] = output
        else:
            record.setdefault("outputs", []).append(output)
        if "cleanup" in record:
            invalidate_closeout(record)
        save(root, record)
        measure(record, root, enforce_limits=False)
        if "cleanup" in record:
            refresh_closeout(root, record)
        save(root, record)
        return record


@contextlib.contextmanager
def output_parent(root, relative, identities):
    """Hold physical parent descriptors and verify registered directory identities."""
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        current = []
        for part in PurePosixPath(relative).parent.parts:
            current.append(part)
            new = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = new
            value = os.fstat(fd)
            if identities.get("/".join(current)) != [value.st_dev, value.st_ino]:
                raise MaterializationError("registered output parent changed")
        yield fd
    finally:
        os.close(fd)


def retire_output_file(root, item, identities):
    relative = PurePosixPath(item["path"])
    try:
        with output_parent(root, relative, identities) as parent_fd:
            before = os.stat(relative.name, dir_fd=parent_fd, follow_symlinks=False)
            if file_identity(before) != item["identity"] or not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                return "retained"
            fd = os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
            with os.fdopen(fd, "rb") as source:
                opened = os.fstat(source.fileno())
                if file_identity(opened) != item["identity"]:
                    return "retained"
                digest, size = digest_chunks(iter(lambda: source.read(65536), b""))
            after = os.stat(relative.name, dir_fd=parent_fd, follow_symlinks=False)
            if (file_identity(opened) != item["identity"] or file_identity(after) != item["identity"]
                    or digest != item["sha256"] or size != item["identity"][3]):
                return "retained"
            os.unlink(relative.name, dir_fd=parent_fd)
            return "removed"
    except FileNotFoundError:
        return "missing"
    except (OSError, MaterializationError):
        return "retained"


def retire(root, owner, consumer, *, consumed=False):
    if not isinstance(consumer, str) or not consumer.strip() or consumed is not True:
        raise MaterializationError("retire requires a nonblank consumer and explicit consumed=True")
    root, _record = root_record(root, owner)
    with lock_root(root, owner):
        root, record = root_record(root, owner)
        if record["state"] == "preparing" or alive(record.get("child_pgid"), group=True):
            raise MaterializationError("retirement refuses an active child process group")
        selected = [output for output in record.get("outputs", []) if output["consumer"] == consumer]
        if not selected:
            raise MaterializationError("no outputs registered for this consumer")
        if any(alive(output.get("consumer_pid")) for output in selected):
            raise MaterializationError("registered consumer PID is still active; no processes are stopped")
        result = {"consumer": consumer, "removed": [], "retained": [], "missing": [],
                  "directories_removed": [], "complete": True, "consumed_at": time.time()}
        for output in selected:
            if output["kind"] not in ("rebuildable", "transport"):
                result["retained"].append(output["path"])
                output["state"] = "retained"
                continue
            identities = {item["path"]: item["identity"] for item in output["ancestors"] + output["directories"]}
            retained = False
            for item in output["files"]:
                disposition = retire_output_file(root, item, identities)
                result[disposition].append(item["path"])
                retained |= disposition == "retained"
            for item in reversed(output["directories"]):
                relative = PurePosixPath(item["path"])
                try:
                    with output_parent(root, relative, identities) as parent_fd:
                        value = os.stat(relative.name, dir_fd=parent_fd, follow_symlinks=False)
                        if not stat.S_ISDIR(value.st_mode) or [value.st_dev, value.st_ino] != item["identity"]:
                            raise MaterializationError("registered output directory changed")
                        os.rmdir(relative.name, dir_fd=parent_fd)
                        result["directories_removed"].append(item["path"])
                except FileNotFoundError:
                    pass
                except (OSError, MaterializationError):
                    retained = True
                    result["retained"].append(item["path"])
            output["state"] = "retained" if retained else "retired"
            result["complete"] &= not retained
        record["output_retirement"] = result
        if "cleanup" in record:
            refresh_closeout(root, record)
        # No capacity config read or free-space gate can block safe retirement.
        # Keep cumulative charges and the original run/finish state intact.
        save(root, record)
        return record


def closeout_status(root, record):
    """Inspect the live root without deleting or guessing classifications.

    Only the runner's exact metadata, declared input container directories and
    recorded stdout/stderr paths are implicitly covered. Registrations cover
    their captured entries, never later additions under the same directory.
    """
    specials = retained_special_paths(record)
    current = scan(root, retained_specials=specials) if specials else scan(root)
    covered = {".", STATE, LOCK}

    def cover_directory(name):
        if name in current and stat.S_ISDIR((root / name).lstat().st_mode):
            covered.add(name)

    cover_directory("arms")
    cover_directory("artifacts")
    for arm in record["arms"]:
        cover_directory("arms/" + arm)

    def ancestors(name):
        for parent in PurePosixPath(name).parents:
            if parent.as_posix() != ".":
                cover_directory(parent.as_posix())

    for entry in record["inputs"]:
        ancestors(entry["path"])
    runs = record.get("runs")
    if not isinstance(runs, list) or any(not isinstance(run, dict) for run in runs):
        raise MaterializationError("invalid run inventory for closeout")
    for index, _run in enumerate(runs, 1):
        directory = f"artifacts/run-{index:04d}"
        if directory in current and stat.S_ISDIR((root / directory).lstat().st_mode):
            covered.add(directory)
        for name in (directory + "/stdout.log", directory + "/stderr.log"):
            if name in current and stat.S_ISREG((root / name).lstat().st_mode):
                covered.add(name)
    pending, missing = [], []
    for output in record.get("outputs", []):
        disposable = output["kind"] in ("rebuildable", "transport")
        entries = output["files"] + output["directories"]
        if disposable and (output["state"] != "retired"
                           or any(item["path"] in current for item in entries)):
            pending.append(output["path"])
        for item, regular in [(item, True) for item in output["files"]] + [
                (item, False) for item in output["directories"]]:
            name = item["path"]
            if name not in current:
                if not disposable:
                    missing.append(name)
                continue
            value = (root / name).lstat()
            retained_type = output.get("retention_only") is True and regular and (
                stat.S_IFMT(value.st_mode) == stat.S_IFMT(item["identity"][2]))
            if (retained_type or (regular and stat.S_ISREG(value.st_mode))
                    or (not regular and stat.S_ISDIR(value.st_mode))):
                covered.add(name)
                ancestors(name)
        for item in output["ancestors"]:
            name = item["path"]
            if name in current and stat.S_ISDIR((root / name).lstat().st_mode):
                covered.add(name)
    unclassified = sorted(set(current) - covered)
    cleanup = record.get("cleanup")
    input_complete = isinstance(cleanup, dict) and cleanup.get("inventory_complete") is True
    active_child = alive(record.get("child_pgid"), group=True)
    complete = input_complete and not (unclassified or pending or missing or active_child)
    return {"scope": "task_root", "complete": complete, "inventory_complete": True,
            "unclassified": unclassified, "pending_retirement": sorted(pending),
            "missing_preserved": sorted(missing), "active_child": active_child,
            "checked_at": time.time()}


def invalidate_closeout(record):
    record["state"] = "closeout_pending"
    record["closeout"] = {"scope": "task_root", "complete": False, "inventory_complete": False,
                          "unclassified": None, "pending_retirement": None, "missing_preserved": None,
                          "checked_at": time.time()}


def refresh_closeout(root, record):
    invalidate_closeout(record)
    try:
        record["closeout"] = closeout_status(root, record)
    except (MaterializationError, OSError):
        save(root, record)
        raise
    record["state"] = "finished" if record["closeout"]["complete"] else "closeout_pending"


def finish(root, owner):
    root, record = root_record(root, owner)
    if alive(record.get("child_pgid"), group=True):
        raise MaterializationError("finish refuses an active child process group")
    with lock_root(root, owner):
        root, record = root_record(root, owner)
        if alive(record.get("child_pgid"), group=True):
            raise MaterializationError("finish refuses an active child process group")
        removed = []
        retained = []
        inventory_complete = False
        record["outcome_before_finish"] = record.get("outcome_before_finish", record.get("recovered_from", record["state"]))
        invalidate_closeout(record)
        try:
            # Inventory before deletion; unreadable contents are not a green cleanup.
            for directory, dirs, files in os.walk(root, followlinks=False,
                                                  onerror=lambda e: (_ for _ in ()).throw(e)):
                for name in files + [d for d in dirs if (Path(directory) / d).is_symlink()]:
                    relative = (Path(directory) / name).relative_to(root).as_posix()
                    if relative not in (STATE, LOCK):
                        retained.append(relative)
            inventory_complete = True
            preserved = {item["path"] for output in record.get("outputs", [])
                         if output["kind"] in ("evidence", "unique") for item in output["files"]}
            for entry in record["inputs"]:
                if entry["path"] not in preserved and remove_unchanged(root, entry):
                    removed.append(entry["path"])
            record["state"] = "closeout_pending"
        except KeyboardInterrupt:
            record["state"] = "cleanup_interrupted"
            raise
        except OSError as e:
            record["state"] = "cleanup_failed"
            record["cleanup_error"] = str(e)
            raise MaterializationError("cleanup inventory unknown; inputs preserved", "measurement_unknown") from e
        finally:
            record["cleanup"] = {"removed": removed, "retained": sorted(set(retained) - set(removed)),
                                 "inventory_complete": inventory_complete,
                                 "finished_at": time.time()}
            save(root, record)
        refresh_closeout(root, record)
        save(root, record)
        return record


def recover(root, owner):
    """Release only an owner-matched stale runner lock; never kill a discovered PID."""
    root, record = root_record(root, owner)
    if alive(record.get("child_pgid"), group=True):
        raise MaterializationError("child group is active; recovery does not kill existing processes")
    marker = root / LOCK
    fd = os.open(marker, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd) as f:
        identity = os.fstat(f.fileno())
        value = json.load(f)
    if value.get("owner") != owner or type(value.get("pid")) is not int or value["pid"] <= 0 or alive(value["pid"]):
        raise MaterializationError("lock owner unknown or runner PID active; preserve it")
    after = marker.lstat()
    if (after.st_dev, after.st_ino) != (identity.st_dev, identity.st_ino):
        raise MaterializationError("lock changed during recovery")
    marker.unlink()
    record["recovered_from"] = record["state"]
    record["state"] = "recovered"
    record["recovered_at"] = time.time()
    save(root, record)
    return record


def cleanup_summary(record):
    """Project declared-input cleanup scope and counts; unknown stays unknown.

    This finish-only projection reports declared inputs; output retirement is
    separate. Counts are reported only when the
    recorded inventory is complete; a missing, null, or failed inventory stays
    unknown instead of implying an emptied directory. Paths are never echoed.
    """
    cleanup = record.get("cleanup")
    if not isinstance(cleanup, dict):
        return None
    complete = cleanup.get("inventory_complete")
    removed, retained = cleanup.get("removed"), cleanup.get("retained")
    counts_known = complete is True and isinstance(removed, list) and isinstance(retained, list)
    return {"scope": "declared_inputs",
            "inventory_complete": complete if isinstance(complete, bool) else None,
            "removed_count": len(removed) if counts_known else None,
            "retained_count": len(retained) if counts_known else None}


def receipt_summary(record, *, include_arm_paths=False):
    """Project recorded outcomes without echoing input inventories or child argv."""
    result = {key: record[key] for key in
              ("state", "charged_bytes", "max_total_bytes", "outcome_before_finish")
              if key in record}
    root = Path(record["root"])
    result["receipt_path"] = str(root / STATE)
    if include_arm_paths:
        result["arm_paths"] = {arm: str(root / "arms" / arm) for arm in record["arms"]}
        result["skill_dirs"] = [
            str((root / entry["path"]).parent) for entry in record["inputs"]
            if Path(entry["path"]).name == "SKILL.md"
        ]
    if "capacity_policy" in record:
        result["capacity_policy"] = {key: record["capacity_policy"][key] for key in
                                     ("minimum_free_bytes", "effective_minimum_free_bytes")
                                     if key in record["capacity_policy"]}
    if "capacity" in record:
        result["capacity"] = {key: record["capacity"][key] for key in
                              ("scope", "initial_free_bytes", "initial_sampled_at",
                               "latest_free_bytes", "latest_sampled_at",
                               "min_free_bytes", "min_sampled_at") if key in record["capacity"]}
    runs = record.get("runs")
    if isinstance(runs, list) and runs and isinstance(runs[-1], dict):
        result["last_run"] = {key: runs[-1][key] for key in ("state", "returncode")
                              if key in runs[-1]}
    cleanup = cleanup_summary(record)
    if cleanup is not None:
        result["cleanup"] = cleanup
    if "outputs" in record:
        result["output_count"] = len(record["outputs"])
    closeout = record.get("closeout")
    if isinstance(closeout, dict):
        result["closeout"] = {"scope": "task_root", "complete": closeout["complete"],
                              **{key + "_count": len(closeout[key]) if isinstance(closeout.get(key), list) else None for key in
                                 ("unclassified", "pending_retirement", "missing_preserved")}}
    retirement = record.get("output_retirement")
    if isinstance(retirement, dict):
        result["output_retirement"] = {"scope": "registered_outputs", "complete": retirement["complete"],
                                       **{key + "_count": len(retirement[key]) for key in
                                          ("removed", "retained", "missing", "directories_removed")}}
    return result


def _main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--manifest", required=True)
    p.add_argument("--root", required=True)
    p.add_argument("--capacity-config", help="explicit physical JSON with minimum_free_bytes; no implicit machine policy")
    p.add_argument("--summary", action="store_true",
                   help="print outcome fields, arm paths, skill directories and the full receipt path")
    for command in ("run", "finish", "recover", "register-output", "retire"):
        p = sub.add_parser(command)
        p.add_argument("--root", required=True)
        p.add_argument("--owner", required=True)
        p.add_argument("--summary", action="store_true",
                       help="print outcome fields and the full receipt path instead of the full JSON")
        if command == "run":
            p.add_argument("--arm", required=True)
            p.add_argument("--capacity-config", help="select or retain this task's explicit capacity config")
            p.add_argument("--poll-interval", type=float, default=0.1)
            p.add_argument("argv", nargs=argparse.REMAINDER)
        elif command == "register-output":
            p.add_argument("--manifest", required=True,
                           help="JSON with exact in-root path, kind, consumer and rebuild_from for disposable payloads")
            p.add_argument("--replace", action="store_true",
                           help="explicitly reclassify and resnapshot one existing exact registration")
        elif command == "retire":
            p.add_argument("--consumer", required=True)
            p.add_argument("--consumed", action="store_true", required=True,
                           help="assert all consumers finished; retire only unchanged registered rebuildable/transport files")
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            with open(args.manifest) as f:
                result, code = prepare(json.load(f), args.root, capacity_config=args.capacity_config), 0
        elif args.command == "finish":
            result = finish(args.root, args.owner)
            code = EXIT.get(result["state"], 0)
        elif args.command == "recover":
            result, code = recover(args.root, args.owner), 0
        elif args.command == "register-output":
            with open(args.manifest) as f:
                result, code = register_output(args.root, args.owner, json.load(f), replace=args.replace), 0
        elif args.command == "retire":
            result, code = retire(args.root, args.owner, args.consumer, consumed=args.consumed), 0
        else:
            command = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
            result, code = run(args.root, args.owner, args.arm, command, args.poll_interval,
                               capacity_config=args.capacity_config)
        if args.summary:
            result = receipt_summary(result, include_arm_paths=args.command == "prepare")
        print(json.dumps(result, sort_keys=True))
        return code
    except (MaterializationError, OSError, ValueError, KeyError) as e:
        reason = getattr(e, "reason", "invalid_manifest")
        print(json.dumps({"state": reason, "error": str(e)}), file=sys.stderr)
        return EXIT.get(reason, 2)
    except KeyboardInterrupt:
        return 130


def main(argv=None):
    if threading.current_thread() is not threading.main_thread():
        return _main(argv)
    def interrupted(_signum, _frame):
        raise KeyboardInterrupt
    previous = signal.signal(signal.SIGTERM, interrupted)
    try:
        return _main(argv)
    finally:
        signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    sys.exit(main())
