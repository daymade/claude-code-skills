#!/usr/bin/env python3
"""Temporarily preserve a shared-checkout WIP around one same-HEAD operation.

The wrapper is deliberately fail-closed. It supports ordinary tracked files plus
enumerated untracked regular files and symlinks, and refuses index states that can
hide physical bytes (assume-unchanged, skip-worktree, intent-to-add).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
from typing import Any


class PreservationError(RuntimeError):
    pass


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_env() -> dict[str, str]:
    env = os.environ.copy()
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    return env


def run_git(
    repo: Path,
    *args: str,
    input_bytes: bytes | None = None,
    env: dict[str, str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[bytes]:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        input=input_bytes,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env or git_env(),
        check=False,
    )
    if check and result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise PreservationError(f"git {' '.join(args)} failed: {detail}")
    return result


def git_text(repo: Path, *args: str) -> str:
    return run_git(repo, *args).stdout.decode("utf-8", "surrogateescape").strip()


def split_nul(data: bytes) -> list[bytes]:
    if not data:
        return []
    if not data.endswith(b"\0"):
        raise PreservationError("Git returned an unterminated NUL record")
    return data[:-1].split(b"\0")


def validate_relative_path(raw: bytes) -> str:
    path = os.fsdecode(raw)
    pure = PurePosixPath(path)
    if not path or pure.is_absolute() or any(part in {"", ".", ".."} for part in pure.parts):
        raise PreservationError(f"unsafe repository path: {path!r}")
    return path


def digest_path(path: Path) -> dict[str, Any]:
    if path.is_symlink():
        return {"type": "symlink", "sha256": sha256_bytes(os.fsencode(os.readlink(path)))}
    if path.is_file():
        return {"type": "file", "sha256": sha256_file(path)}
    if not path.exists():
        return {"type": "missing", "sha256": None}
    raise PreservationError(f"unsupported path type: {path}")


def write_manifest(path: Path, entries: list[dict[str, Any]]) -> None:
    payload = "".join(
        json.dumps(entry, ensure_ascii=True, sort_keys=True) + "\n" for entry in entries
    )
    path.write_text(payload, encoding="utf-8")


def read_manifest(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        raise PreservationError(f"refusing to remove non-file path: {path}")


class SharedWipPreserver:
    def __init__(self, repo: Path, backup: Path) -> None:
        self.repo = repo.resolve()
        self.backup = backup.resolve()
        self.branch = ""
        self.head = ""
        self.head_tree = ""
        self.index_tree = ""
        self.index_sha256 = ""
        self.index_path = Path()
        self.status_before = b""
        self.paths: list[str] = []
        self.tracked_paths: list[str] = []
        self.untracked: list[str] = []
        self.tracked_snapshots: dict[str, dict[str, Any]] = {}
        self.manifest_before: list[dict[str, Any]] = []
        self.staged_patch = b""
        self.unstaged_patch = b""
        self.moved_untracked: list[str] = []
        self.clean_baseline_recorded = False
        self.clean_index_sha256 = ""

    def validate(self) -> None:
        if not self.repo.is_absolute() or not self.repo.is_dir():
            raise PreservationError("--repo must be an absolute existing directory")
        if self.backup == self.repo or self.repo in self.backup.parents:
            raise PreservationError("--backup must be outside the repository")
        if self.backup.exists():
            raise PreservationError("--backup must not already exist")
        if os.environ.get("GIT_INDEX_FILE"):
            raise PreservationError("GIT_INDEX_FILE is outside this recipe")
        if run_git(self.repo, "rev-parse", "--is-inside-work-tree", check=False).stdout.strip() != b"true":
            raise PreservationError("--repo is not a Git worktree")

        branch_result = run_git(self.repo, "symbolic-ref", "--quiet", "--short", "HEAD", check=False)
        if branch_result.returncode != 0:
            raise PreservationError("detached HEAD is outside this recipe; use an independent worktree")
        self.branch = branch_result.stdout.decode("utf-8", "surrogateescape").strip()
        if self.branch == "main":
            raise PreservationError("main is outside this recipe; use an independent worktree")

        split_index = run_git(self.repo, "config", "--bool", "core.splitIndex", check=False)
        if split_index.returncode == 0 and split_index.stdout.strip() == b"true":
            raise PreservationError("split-index is outside this recipe")

        status_v2 = run_git(self.repo, "status", "--porcelain=v2", "-z").stdout
        if any(record.startswith(b"1 .A ") for record in split_nul(status_v2)):
            raise PreservationError("intent-to-add entries are outside this recipe")

        for record in split_nul(run_git(self.repo, "ls-files", "-v", "-z").stdout):
            if not record:
                continue
            tag = record[:1]
            if tag == b"S" or tag.islower():
                raise PreservationError("assume-unchanged/skip-worktree entries can hide WIP; refusing")

        for record in split_nul(run_git(self.repo, "ls-files", "--stage", "-z").stdout):
            metadata = record.split(b"\t", 1)[0]
            if metadata.startswith(b"160000 "):
                raise PreservationError("submodules are outside this recipe")

        index_raw = Path(git_text(self.repo, "rev-parse", "--git-path", "index"))
        self.index_path = index_raw if index_raw.is_absolute() else self.repo / index_raw
        self.index_path = self.index_path.resolve()
        if not self.index_path.is_file():
            raise PreservationError("cannot locate the worktree index")

    def freeze(self) -> None:
        self.head = git_text(self.repo, "rev-parse", "HEAD")
        self.head_tree = git_text(self.repo, "rev-parse", "HEAD^{tree}")
        self.index_tree = git_text(self.repo, "write-tree")
        self.index_sha256 = sha256_bytes(run_git(self.repo, "ls-files", "--stage", "-z").stdout)
        self.status_before = run_git(
            self.repo, "status", "--porcelain=v1", "-z", "--untracked-files=all"
        ).stdout

        unstaged = split_nul(
            run_git(self.repo, "diff", "--name-only", "-z", "--no-renames").stdout
        )
        staged = split_nul(
            run_git(self.repo, "diff", "--cached", "--name-only", "-z", "--no-renames").stdout
        )
        untracked = split_nul(
            run_git(self.repo, "ls-files", "--others", "--exclude-standard", "-z").stdout
        )
        self.tracked_paths = list(
            dict.fromkeys(validate_relative_path(item) for item in unstaged + staged)
        )
        self.untracked = [validate_relative_path(item) for item in untracked]
        self.paths = list(dict.fromkeys(self.tracked_paths + self.untracked))

        if self.paths:
            attr_input = b"".join(os.fsencode(path) + b"\0" for path in self.paths)
            attrs = run_git(self.repo, "check-attr", "-z", "--stdin", "filter", input_bytes=attr_input).stdout
            fields = split_nul(attrs)
            for offset in range(0, len(fields), 3):
                if offset + 2 >= len(fields):
                    raise PreservationError("malformed git check-attr output")
                value = fields[offset + 2]
                if value not in {b"", b"unspecified", b"unset"}:
                    raise PreservationError("clean/smudge filters are outside this recipe")

        self.manifest_before = []
        for relative in self.paths:
            self.manifest_before.append({"path": relative, **digest_path(self.repo / relative)})

        self.staged_patch = run_git(
            self.repo,
            "diff",
            "--cached",
            "--binary",
            "--full-index",
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
        ).stdout
        self.unstaged_patch = run_git(
            self.repo,
            "diff",
            "--binary",
            "--full-index",
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
        ).stdout

        self.backup.mkdir(parents=True, exist_ok=False)
        (self.backup / "branch.before").write_text(self.branch + "\n", encoding="utf-8")
        (self.backup / "head.before").write_text(self.head + "\n", encoding="utf-8")
        (self.backup / "head-tree.before").write_text(self.head_tree + "\n", encoding="utf-8")
        (self.backup / "index-tree.before").write_text(self.index_tree + "\n", encoding="utf-8")
        (self.backup / "index-sha256.before").write_text(self.index_sha256 + "\n", encoding="utf-8")
        (self.backup / "status.before.z").write_bytes(self.status_before)
        (self.backup / "staged.patch").write_bytes(self.staged_patch)
        (self.backup / "unstaged.patch").write_bytes(self.unstaged_patch)
        (self.backup / "SHA256SUMS").write_text(
            f"{sha256_bytes(self.staged_patch)}  staged.patch\n"
            f"{sha256_bytes(self.unstaged_patch)}  unstaged.patch\n",
            encoding="utf-8",
        )
        write_manifest(self.backup / "worktree-sha256.before", self.manifest_before)
        (self.backup / "untracked.paths.z").write_bytes(
            b"".join(os.fsencode(path) + b"\0" for path in self.untracked)
        )
        shutil.copy2(self.index_path, self.backup / "index.before")
        self.snapshot_tracked_paths()

    def snapshot_tracked_paths(self) -> None:
        for relative in self.tracked_paths:
            source = self.repo / relative
            destination = self.backup / "tracked" / relative
            if relative in self.untracked:
                # A staged deletion can coexist with an untracked replacement at the
                # same path. The physical file belongs to the untracked layer; the
                # tracked snapshot is the missing/deleted state.
                self.tracked_snapshots[relative] = {"type": "missing", "sha256": None}
                continue
            observation = digest_path(source)
            self.tracked_snapshots[relative] = observation
            if observation["type"] == "missing":
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            if observation["type"] == "symlink":
                os.symlink(os.readlink(source), destination)
            else:
                shutil.copy2(source, destination, follow_symlinks=False)
            if digest_path(destination) != observation:
                raise PreservationError(f"tracked snapshot hash changed: {relative}")

    def preflight(self) -> None:
        with tempfile.TemporaryDirectory(prefix="preflight-", dir=self.backup) as temporary:
            head_index = Path(temporary) / "head.index"
            current_index = Path(temporary) / "current.index"
            head_env = {**git_env(), "GIT_INDEX_FILE": str(head_index)}
            current_env = {**git_env(), "GIT_INDEX_FILE": str(current_index)}
            run_git(self.repo, "read-tree", self.head_tree, env=head_env)
            run_git(self.repo, "read-tree", self.index_tree, env=current_env)
            if self.staged_patch:
                patch = str(self.backup / "staged.patch")
                run_git(self.repo, "apply", "--cached", "--check", patch, env=head_env)
                run_git(self.repo, "apply", "--cached", "-R", "--check", patch, env=current_env)
            if self.unstaged_patch:
                patch = str(self.backup / "unstaged.patch")
                run_git(self.repo, "apply", "--cached", "--check", patch, env=current_env)
                run_git(self.repo, "apply", "-R", "--check", patch)

    def move_untracked_out(self) -> None:
        for relative in self.untracked:
            source = self.repo / relative
            destination = self.backup / "untracked" / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            before = digest_path(source)
            shutil.move(str(source), str(destination))
            self.moved_untracked.append(relative)
            after = digest_path(destination)
            if before != after:
                raise PreservationError(f"untracked hash changed while moving: {relative}")

    def restore_untracked(self) -> None:
        errors: list[str] = []
        for relative in reversed(self.moved_untracked):
            source = self.backup / "untracked" / relative
            destination = self.repo / relative
            try:
                if destination.exists() or destination.is_symlink():
                    raise PreservationError(f"refusing to overwrite untracked path: {relative}")
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(source), str(destination))
                expected = next(entry for entry in self.manifest_before if entry["path"] == relative)
                if digest_path(destination) != {"type": expected["type"], "sha256": expected["sha256"]}:
                    raise PreservationError(f"untracked hash mismatch after restore: {relative}")
                self.moved_untracked.remove(relative)
            except Exception as exc:
                errors.append(f"{relative}: {exc}")
        if errors:
            raise PreservationError("untracked restoration failed: " + "; ".join(errors))

    def restore_tracked(self) -> None:
        errors: list[str] = []
        for relative in self.tracked_paths:
            source = self.backup / "tracked" / relative
            destination = self.repo / relative
            expected = self.tracked_snapshots[relative]
            try:
                destination.parent.mkdir(parents=True, exist_ok=True)
                if expected["type"] == "missing":
                    remove_path(destination)
                elif expected["type"] == "symlink":
                    remove_path(destination)
                    os.symlink(os.readlink(source), destination)
                else:
                    if destination.is_dir() and not destination.is_symlink():
                        raise PreservationError("destination is a directory")
                    shutil.copy2(source, destination, follow_symlinks=False)
                if digest_path(destination) != {"type": expected["type"], "sha256": expected["sha256"]}:
                    raise PreservationError("tracked hash mismatch after restore")
            except Exception as exc:
                errors.append(f"{relative}: {exc}")
        try:
            shutil.copy2(self.backup / "index.before", self.index_path)
        except Exception as exc:
            errors.append(f"index: {exc}")
        if errors:
            raise PreservationError("tracked restoration failed: " + "; ".join(errors))

    def assert_tracked_clean(self) -> None:
        if run_git(self.repo, "diff", "--quiet", check=False).returncode != 0:
            raise PreservationError("worktree is not clean")
        if run_git(self.repo, "diff", "--cached", "--quiet", check=False).returncode != 0:
            raise PreservationError("index is not clean")
        if git_text(self.repo, "write-tree") != self.head_tree:
            raise PreservationError("index tree does not match frozen HEAD tree")

    def assert_clean(self) -> None:
        self.assert_tracked_clean()
        status = run_git(
            self.repo, "status", "--porcelain=v1", "-z", "--untracked-files=all"
        ).stdout
        if status:
            raise PreservationError("untracked or otherwise unreported changes remain")

    def clear_wip(self) -> None:
        self.move_untracked_out()
        if self.unstaged_patch:
            run_git(self.repo, "apply", "-R", "--binary", str(self.backup / "unstaged.patch"))
        run_git(self.repo, "status", "--porcelain=v1", "--untracked-files=no")
        if self.staged_patch:
            run_git(self.repo, "apply", "--index", "-R", "--binary", str(self.backup / "staged.patch"))
        self.assert_clean()
        self.clean_index_sha256 = sha256_bytes(run_git(self.repo, "ls-files", "--stage", "-z").stdout)
        (self.backup / "index-tree.clean").write_text(self.head_tree + "\n", encoding="utf-8")
        (self.backup / "index-sha256.clean").write_text(self.clean_index_sha256 + "\n", encoding="utf-8")
        self.clean_baseline_recorded = True

    def assert_original_identity(self) -> None:
        if git_text(self.repo, "symbolic-ref", "--quiet", "--short", "HEAD") != self.branch:
            raise PreservationError("original branch changed during the operation")
        if git_text(self.repo, "rev-parse", "HEAD") != self.head:
            raise PreservationError("original HEAD changed during the operation")

    def restore(self) -> None:
        errors: list[str] = []
        identity_ok = True
        try:
            self.assert_original_identity()
        except Exception as exc:
            identity_ok = False
            errors.append(str(exc))

        if identity_ok:
            can_restore_tracked = True
            if self.clean_baseline_recorded:
                try:
                    self.assert_tracked_clean()
                except Exception as exc:
                    can_restore_tracked = False
                    errors.append(str(exc))
            if can_restore_tracked:
                try:
                    self.restore_tracked()
                except Exception as exc:
                    errors.append(str(exc))

        try:
            self.restore_untracked()
        except Exception as exc:
            errors.append(str(exc))

        try:
            self.assert_original_identity()
            if git_text(self.repo, "write-tree") != self.index_tree:
                raise PreservationError("restored index tree does not match frozen index tree")
            if sha256_bytes(run_git(self.repo, "ls-files", "--stage", "-z").stdout) != self.index_sha256:
                raise PreservationError("restored index entries do not match frozen index entries")
            status_after = run_git(
                self.repo, "status", "--porcelain=v1", "-z", "--untracked-files=all"
            ).stdout
            if status_after != self.status_before:
                raise PreservationError("restored status does not match frozen status")
            manifest_after = [
                {"path": relative, **digest_path(self.repo / relative)} for relative in self.paths
            ]
            if manifest_after != self.manifest_before:
                raise PreservationError("restored worktree bytes do not match frozen manifest")
            staged_after = run_git(
                self.repo,
                "diff",
                "--cached",
                "--binary",
                "--full-index",
                "--no-ext-diff",
                "--no-textconv",
                "--no-color",
            ).stdout
            unstaged_after = run_git(
                self.repo,
                "diff",
                "--binary",
                "--full-index",
                "--no-ext-diff",
                "--no-textconv",
                "--no-color",
            ).stdout
            if staged_after != self.staged_patch or unstaged_after != self.unstaged_patch:
                raise PreservationError("restored patch streams do not match frozen patches")
        except Exception as exc:
            errors.append(str(exc))

        if errors:
            raise PreservationError("WIP restoration failed: " + "; ".join(errors))

    def run(self, command: list[str]) -> int:
        self.validate()
        self.freeze()
        self.preflight()
        operation_rc = 0
        original_error: Exception | None = None
        restore_error: Exception | None = None
        try:
            self.clear_wip()
            operation_rc = subprocess.run(command, cwd=self.repo, check=False).returncode
        except Exception as exc:
            original_error = exc
        finally:
            try:
                self.restore()
            except Exception as exc:
                restore_error = exc

        if original_error is not None:
            print(f"git-preserve-shared-wip: preservation/operation error: {original_error}", file=sys.stderr)
            if restore_error is not None:
                print(f"git-preserve-shared-wip: restore error: {restore_error}; backup retained at {self.backup}", file=sys.stderr)
                return 125
            return 1
        if restore_error is not None:
            print(f"git-preserve-shared-wip: {restore_error}; backup retained at {self.backup}", file=sys.stderr)
            return 125
        print(json.dumps({
            "status": "restored",
            "repo": str(self.repo),
            "backup": str(self.backup),
            "branch": self.branch,
            "head": self.head,
            "operationExitCode": operation_rc,
        }, ensure_ascii=True))
        return operation_rc if operation_rc >= 0 else 128 - operation_rc


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, help="absolute shared checkout path")
    parser.add_argument("--backup", required=True, help="new absolute backup directory outside the repo")
    parser.add_argument("operation", nargs=argparse.REMAINDER, help="command after --")
    args = parser.parse_args(argv)
    if args.operation[:1] == ["--"]:
        args.operation = args.operation[1:]
    if not args.operation:
        parser.error("an operation command is required after --")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        return SharedWipPreserver(Path(args.repo), Path(args.backup)).run(args.operation)
    except PreservationError as exc:
        print(f"git-preserve-shared-wip: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
