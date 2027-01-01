"""发布版本、Windows 入口和命令行应保持一致。"""

import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import multidisc_tracker
from colliding import VERSION


class VersionTests(unittest.TestCase):
    def test_readme_and_windows_launcher(self):
        root = Path(__file__).resolve().parents[1]
        readme = (root / "README.md").read_text(encoding="utf-8")
        launcher = f"启动视频追踪v{VERSION}.cmd"
        self.assertEqual(readme.splitlines()[0].split()[-1], f"v{VERSION}")
        self.assertIn(launcher, readme)
        self.assertTrue((root / launcher).is_file(), launcher)

    def test_version_exits_before_starting_session(self):
        output = io.StringIO()
        with (
            patch.object(sys, "argv", ["multidisc_tracker.py", "--version"]),
            patch.object(multidisc_tracker, "start_session") as start,
            redirect_stdout(output),
            self.assertRaises(SystemExit) as exit_info,
        ):
            multidisc_tracker.main()
        self.assertEqual(exit_info.exception.code, 0)
        self.assertEqual(output.getvalue().strip(), f"视频追踪 v{VERSION}")
        start.assert_not_called()
