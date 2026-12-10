"""Regression checks for the developer-environment inventory."""

import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import analyze_dev_env


class OldGitReposTests(unittest.TestCase):
    def test_find_receives_only_string_arguments(self):
        with tempfile.TemporaryDirectory() as home:
            (Path(home) / "workspace").mkdir()
            calls = []

            def fake_run(argv, **kwargs):
                calls.append(argv)
                return subprocess.CompletedProcess(argv, 0, "", "")

            with patch.object(analyze_dev_env.Path, "home", return_value=Path(home)), \
                    patch("analyze_dev_env.subprocess.run", side_effect=fake_run), \
                    contextlib.redirect_stdout(io.StringIO()):
                analyze_dev_env.check_old_git_repos()

        find_calls = [argv for argv in calls if argv and argv[0] == "find"]
        self.assertEqual(len(find_calls), 1)
        self.assertTrue(all(isinstance(arg, str) for arg in find_calls[0]))
        self.assertIn("-maxdepth", find_calls[0])


if __name__ == "__main__":
    unittest.main()
