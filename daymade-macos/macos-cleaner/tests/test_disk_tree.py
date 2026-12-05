"""Known-answer checks for the disk tree's measurement and display boundaries."""

import contextlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import disk_tree


def native_rows(rows):
    return json.dumps({"disk-usage-information": {"paths": rows}}).encode()


class DiskTreeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path("/fixture")

    @patch("disk_tree.subprocess.run")
    def test_denied_children_are_unknown_and_do_not_hide_readable_siblings(self, run):
        run.return_value = subprocess.CompletedProcess(
            [], 1, native_rows([{"blocks": 3072, "path": "/fixture/media"},
                                {"blocks": 3072, "path": "/fixture"}]),
            b"du: /fixture/private: Permission denied\n",
        )
        sizes, gaps = disk_tree.read_du(self.root, 1, 3)
        result = disk_tree.summarize(self.root, sizes, {}, gaps)
        self.assertEqual(result["bytes"], 3 * 1024**2)
        self.assertTrue(result["partial"])
        media, private = result["children"]
        self.assertEqual(media["bytes"], 3 * 1024**2)
        self.assertFalse(media["partial"])
        self.assertIsNone(private["bytes"])
        self.assertTrue(private["partial"])

    @patch("disk_tree.subprocess.run")
    def test_timeout_retains_finished_rows_and_a_lower_bound(self, run):
        run.side_effect = subprocess.TimeoutExpired(
            "du", 3, output=b'{"disk-usage-information": {"paths": [{"blocks":2048,"path":"/fixture/finished\tmedia"}, {"path":"/fixture/incomp'
        )
        sizes, gaps = disk_tree.read_du(self.root, 2, 3)
        result = disk_tree.summarize(self.root, sizes, {}, gaps)
        self.assertEqual(result["bytes"], 2 * 1024**2)
        self.assertEqual([child["name"] for child in result["children"]], ["finished\tmedia"])
        self.assertTrue(result["partial"])

    @patch("disk_tree.subprocess.run")
    def test_report_preserves_control_characters_in_directory_names(self, run):
        name = "/fixture/reported-prefix\nrest\tlast"
        rows = native_rows([{"blocks": 4096, "path": name}, {"blocks": 4096, "path": "/fixture"}])
        run.return_value = subprocess.CompletedProcess(
            [], 0, rows.replace(b"\\t", b"\t"), b""
        )
        sizes, gaps = disk_tree.read_du(self.root, 1, 3)
        self.assertEqual(set(sizes), {self.root, Path(name)})
        self.assertFalse(gaps)

    def test_partition_totals_do_not_add_descendants_twice(self):
        app = self.root / "apps"
        sizes = {app: 6 * 1024**2, app / "largest": 4 * 1024**2,
                 app / "small": 2 * 1024**2}
        with patch.object(disk_tree, "DATA", self.root):
            result = disk_tree.summarize(self.root, sizes, {self.root: 4096}, set())
        self.assertEqual(result["path"], "/")
        self.assertEqual(result["bytes"], 6 * 1024**2 + 4096)
        self.assertEqual([child["name"] for child in result["children"][0]["children"]],
                         ["largest", "small"])
        self.assertFalse(result["partial"])

    @patch("disk_tree.get_disk_usage", return_value={"used": 7, "available": 3, "total": 10})
    @patch("disk_tree.collect")
    def test_local_export_keeps_literal_paths_and_refuses_existing_output(self, collect, _usage):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            hostile = root / "<script>"
            collect.return_value = ({root: 8 * 1024**2, hostile: 8 * 1024**2}, {}, set())
            output = root / "output.html"
            args = ["--root", str(root), "--output", str(output)]
            with patch.object(sys, "platform", "darwin"), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(disk_tree.main(args), 0)
                with self.assertRaises(SystemExit) as refused, contextlib.redirect_stderr(io.StringIO()):
                    disk_tree.main(args)
            self.assertEqual(refused.exception.code, 1)
            page = output.read_text()
            payload = re.search(r'id="disk-data">(.*?)</script>', page, re.S)[1]
            self.assertNotIn("<script>", payload)
            data = json.loads(payload)
            self.assertEqual(data["tree"]["children"][0]["path"], str(hostile))
            self.assertEqual(data["volume"]["available"], 3)
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)

    @patch("disk_tree.get_disk_usage", return_value={"used": 7, "available": 3, "total": 10})
    @patch("disk_tree.collect")
    def test_exit_two_delivers_a_partial_report(self, collect, _usage):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            collect.return_value = ({root: 1024}, {}, {root / "unreadable"})
            output = root / "partial.html"
            args = ["--root", str(root), "--output", str(output)]
            with patch.object(sys, "platform", "darwin"), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(disk_tree.main(args), 2)
            self.assertTrue(output.is_file())


if __name__ == "__main__":
    unittest.main()
