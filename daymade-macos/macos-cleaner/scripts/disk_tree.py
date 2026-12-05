#!/usr/bin/env python3
"""Export a read-only directory inventory as a self-contained HTML tree."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

from cleanup_report import get_disk_usage


DATA = Path("/System/Volumes/Data")
TEMPLATE = Path(__file__).resolve().with_name("disk_tree.html")
DISPLAY_MINIMUM = 1_000_000


def du_records(output, timed_out):
    text = output.decode("utf-8", errors="surrogateescape")
    # macOS libxo leaves some control characters, including tabs, unescaped.
    decoder = json.JSONDecoder(strict=False)
    try:
        return decoder.decode(text)["disk-usage-information"]["paths"]
    except (ValueError, KeyError, TypeError):
        if not timed_out:
            return None

    # libxo closes the array at process exit. Recover only complete entries
    # when interrupted while writing the array.
    marker = re.search(r'"paths"\s*:\s*\[\s*', text)
    if marker is None:
        return None
    records = []
    cursor = marker.end()
    while text.startswith("{", cursor):
        try:
            record, cursor = decoder.raw_decode(text, cursor)
        except ValueError:
            break
        records.append(record)
        while cursor < len(text) and text[cursor].isspace():
            cursor += 1
        if not text.startswith(",", cursor):
            break
        cursor += 1
        while cursor < len(text) and text[cursor].isspace():
            cursor += 1
    return records


def read_du(path, depth, budget):
    command = ["/usr/bin/du", "--libxo", "json", "-P", "-x", "-k", "-d", str(depth), str(path)]
    timed_out = False
    try:
        result = subprocess.run(command, capture_output=True, timeout=budget)
        output, stderr, failed = result.stdout, result.stderr, result.returncode != 0
    except subprocess.TimeoutExpired as error:
        output, stderr, failed = error.stdout or b"", error.stderr or b"", True
        timed_out = True
    sizes, blocked = {}, set()
    records = du_records(output, timed_out)
    if not isinstance(records, list):
        return {}, {path}
    for record in records:
        if (not isinstance(record, dict) or not isinstance(record.get("path"), str)
                or type(record.get("blocks")) is not int or record["blocks"] < 0):
            return {}, {path}
        child = Path(record["path"])
        if (not child.is_relative_to(path) or ".." in child.parts
                or len(child.relative_to(path).parts) > depth or child in sizes):
            return {}, {path}
        sizes[child] = record["blocks"] * 1024
    for line in os.fsdecode(stderr).splitlines():
        name, _, _ = line.removeprefix("du: ").rpartition(": ")
        child = Path(name)
        if child.is_relative_to(path):
            if len(child.relative_to(path).parts) > depth:
                child = path.joinpath(*child.relative_to(path).parts[:depth])
            blocked.add(child)
    if failed or stderr or path not in sizes:
        blocked.add(path)
    return sizes, blocked


def collect(root, depth, budget):
    if not read_du(TEMPLATE, 0, min(budget, 5))[0]:
        raise OSError("the installed /usr/bin/du does not provide usable libxo JSON")
    device = root.stat().st_dev
    deadline = time.monotonic() + budget
    direct, jobs, incomplete = {}, [], set()
    split = {root}
    if root == DATA:
        home = root.joinpath(*Path.home().parts[1:])
        split.update((root / "Users", home, home / "Library", home / "workspace"))

    def partition(path):
        level = len(path.relative_to(root).parts)
        if path not in split or level == depth:
            jobs.append((path, depth - level))
            return
        direct[path] = path.lstat().st_blocks * 512
        try:
            with os.scandir(path) as entries:
                for entry in entries:
                    child = Path(entry.path)
                    try:
                        info = entry.stat(follow_symlinks=False)
                        if info.st_dev != device:
                            continue
                        if stat.S_ISDIR(info.st_mode):
                            partition(child)
                        else:
                            direct[path] += info.st_blocks * 512
                    except OSError:
                        incomplete.add(child)
        except OSError:
            incomplete.add(path)

    partition(root)
    jobs.sort(key=lambda item: str(item[0]))

    def measure(job):
        path, levels = job
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return {}, {path}
        return read_du(path, levels, min(remaining, budget * 0.7))

    sizes = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        for measured, blocked in pool.map(measure, jobs):
            sizes.update(measured)
            incomplete.update(blocked)
    return sizes, direct, incomplete


def summarize(root, sizes, direct, incomplete):
    children = {}
    for path in sizes.keys() | direct.keys() | incomplete:
        while path != root:
            children.setdefault(path.parent, set()).add(path)
            path = path.parent

    def display_path(path):
        if root == DATA:
            return "/" + path.relative_to(root).as_posix() if path != root else "/"
        return str(path)

    def node(path):
        all_children = [node(child) for child in children.get(path, ())]
        known_children = [child["bytes"] for child in all_children if child["bytes"] is not None]
        total = sizes.get(path)
        if total is None and (path in direct or known_children):
            total = direct.get(path, 0) + sum(known_children)
        partial = path in incomplete or any(child["partial"] for child in all_children)
        if path not in sizes and path not in direct:
            partial = True
        visible = [child for child in all_children if
                   child["partial"] or child["bytes"] >= DISPLAY_MINIMUM or child["children"]]
        visible.sort(key=lambda child: (-(child["bytes"] or 0), child["name"].casefold(), child["path"]))
        return dict(name=path.name or "/", path=display_path(path), bytes=total,
                    partial=partial, children=visible)

    return node(root)


def identity(path):
    info = path.stat()
    return info.st_dev, info.st_ino


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path, help="Authorized directory to scan")
    parser.add_argument("--output", required=True, type=Path, help="New HTML file in an existing directory")
    parser.add_argument("--depth", type=int, choices=range(1, 9), default=5,
                        help="Displayed levels below the root (default: 5)")
    parser.add_argument("--timeout", type=int, default=300, help="Scan budget in seconds (default: 300)")
    parser.add_argument("--language", choices=("en", "zh"), default="en")
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if sys.platform != "darwin":
        parser.exit(1, "disk-tree requires macOS.\n")

    try:
        root = args.root.expanduser().resolve(strict=True)
        output = args.output.expanduser().absolute()
        if not root.is_dir() or output.suffix.lower() != ".html":
            raise ValueError("provide a directory to scan and a new .html output path")
        if os.path.lexists(output):
            raise FileExistsError(output)
        root_identity = identity(root)
        output_identity = identity(output.parent)
        template = TEMPLATE.read_text(encoding="utf-8")
        sizes, direct, incomplete = collect(root, args.depth, args.timeout)
        if identity(root) != root_identity or identity(output.parent) != output_identity:
            raise OSError("scan root or output directory changed during inventory")
        volume = get_disk_usage(str(root))
        if volume is None:
            raise OSError("df could not measure the scanned volume")
        tree = summarize(root, sizes, direct, incomplete)
        if tree["bytes"] is None:
            raise OSError("the scan returned no directory measurements")
        report = dict(tree=tree, scope=str(root), depth=args.depth, language=args.language,
                      volume=volume, generated=datetime.now().astimezone().isoformat(timespec="seconds"),
                      incomplete=len(incomplete), home=str(Path.home()))
        data = json.dumps(report).replace("<", "\\u003c")
        html = template.replace("__DISK_TREE_DATA__", data, 1)
        with os.fdopen(os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w",
                       encoding="utf-8") as stream:
            stream.write(html)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"disk-tree: {error}\n")

    print(f'{"partial" if tree["partial"] else "complete"}: {output}')
    return 2 if tree["partial"] else 0


if __name__ == "__main__":
    sys.exit(main())
