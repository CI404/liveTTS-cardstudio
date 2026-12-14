# -*- coding: utf-8 -*-
"""tools/entry.py：EXE 入口分发（CLI 子命令 → cli.py；否则 GUI；顶层 --help）。"""

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import types
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _path in (_ROOT, _HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import _helpers as H  # noqa: E402

ENTRY = os.path.join(_ROOT, "tools", "entry.py")


def _load_entry():
    spec = importlib.util.spec_from_file_location("cardstudio_entry", ENTRY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


entry = _load_entry()


def _run_subprocess(*args):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, ENTRY] + list(args),
        cwd=_ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


class EntryDispatchTests(unittest.TestCase):
    def test_top_level_help_lists_both_entries(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = entry.main(["--help"])
        self.assertEqual(code, 0)
        text = stdout.getvalue()
        for word in ("validate", "pack", "unpack", "inspect", "match-live2d", "--smoke", "GUI"):
            self.assertIn(word, text)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(entry.main(["-h"]), 0, "-h 等价于 --help")

    def test_cli_subcommand_goes_to_cli_not_gui(self):
        fake_gui = types.ModuleType("gui.app")

        def gui_main(_argv=None):
            raise AssertionError("CLI 子命令不能走 GUI")

        fake_gui.main = gui_main
        stdout = io.StringIO()
        with mock.patch.dict(sys.modules, {"gui.app": fake_gui}):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(io.StringIO()):
                code = entry.main(["validate", str(H.sample("minimal.lcard")), "--json"])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(stdout.getvalue())["ok"])

    def test_gui_args_still_go_to_gui(self):
        recorded = []
        fake_gui = types.ModuleType("gui.app")

        def gui_main(argv=None):
            recorded.append(list(argv or []))
            return 7

        fake_gui.main = gui_main
        with mock.patch.dict(sys.modules, {"gui.app": fake_gui}):
            code = entry.main(["--smoke", "--real"])
        self.assertEqual(code, 7)
        self.assertEqual(recorded, [["--smoke", "--real"]])

    def test_cli_subprocess_json_stdout_is_clean(self):
        completed = _run_subprocess(
            "validate", str(H.sample("minimal.lcard")), "--json"
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertNotIn("[entry]", completed.stdout, "横幅不能污染 --json 的 stdout")
        self.assertTrue(json.loads(completed.stdout)["ok"])

    def test_cli_subprocess_help_and_exit_codes(self):
        helped = _run_subprocess("match-live2d", "--help")
        self.assertEqual(helped.returncode, 0, helped.stderr)
        self.assertIn("match-live2d", helped.stdout)
        missing = _run_subprocess("match-live2d", "--card", "x")
        self.assertEqual(missing.returncode, 2, "缺必填参数保持退出码 2（argparse usage error）")
        missing_file = _run_subprocess("validate", os.path.join(_ROOT, "no-such.lcard"))
        self.assertEqual(missing_file.returncode, 3, "输入不存在保持退出码 3（IO 错误）")


if __name__ == "__main__":
    unittest.main()
