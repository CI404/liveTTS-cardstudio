# -*- coding: utf-8 -*-
"""CLI 冒烟：4 个子命令 + SPEC §9.4 的 4 种退出码（0/1/2/3）。"""

import json
import os
import subprocess
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _path in (_ROOT, _HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import _helpers as H  # noqa: E402

CLI = os.path.join(_ROOT, "cli.py")


def run_cli(*args, cwd=None):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, CLI] + list(args),
        cwd=cwd or _ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def run_json(*args):
    completed = run_cli(*args)
    return completed, _parse_json(completed.stdout)


def _parse_json(text):
    text = text.strip()
    if not text:
        return None
    return json.loads(text)


class CliValidateTests(unittest.TestCase):
    def test_validate_ok(self):
        completed, data = run_json("validate", str(H.sample("minimal.lcard")), "--json")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue(data["ok"])
        self.assertTrue(data["parsable"])
        self.assertTrue(data["importable"])
        self.assertEqual(data["issues"][0]["code"], "I5001")
        self.assertEqual(set(data), {"ok", "parsable", "importable", "issues", "normalized_manifest"})

    def test_validate_invalid(self):
        completed, data = run_json("validate", str(H.sample("broken", "traversal.lcard")), "--json")
        self.assertEqual(completed.returncode, 1, completed.stderr)
        self.assertFalse(data["ok"])
        codes = [item["code"] for item in data["issues"]]
        self.assertIn("E6003", codes)
        self.assertIn("E1008", codes)

    def test_validate_missing_path(self):
        completed = run_cli("validate", str(H.sample("no-such-card.lcard")), "--json")
        self.assertEqual(completed.returncode, 3)
        self.assertIn("路径不存在", completed.stderr)

    def test_validate_directory_mode(self):
        completed, data = run_json(
            "validate", str(H.minimal_src()), "--mode", "dir", "--json"
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue(data["importable"])
        self.assertEqual(data["normalized_manifest"]["contents"]["lines"], "vits/lines.json")

    def test_validate_human_output(self):
        completed = run_cli("validate", str(H.sample("minimal.lcard")))
        self.assertEqual(completed.returncode, 0)
        self.assertIn("校验：", completed.stdout)
        self.assertIn("结果：通过", completed.stdout)
        self.assertIn("可解析：是", completed.stdout)

    def test_validate_human_lists_all_issues(self):
        completed = run_cli("validate", str(H.sample("broken", "traversal.lcard")))
        self.assertEqual(completed.returncode, 1)
        self.assertIn("E6003", completed.stdout)
        self.assertIn("E1008", completed.stdout)
        self.assertIn("建议：", completed.stdout)


class CliPackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)

    def test_pack_ok(self):
        out = os.path.join(self.tmp, "packed.lcard")
        completed, data = run_json(
            "pack",
            str(H.minimal_src()),
            "-o",
            out,
            "--id",
            "minimal",
            "--name",
            "最小测试卡",
            "--json",
        )
        self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["entries"], 14)
        self.assertGreater(data["bytes"], 0)
        self.assertTrue(os.path.isfile(out))
        self.assertTrue(data["report"]["ok"])
        self.assertTrue(data["source_report"]["ok"])
        self.assertIsNone(data["error"])

    def test_pack_invalid_id(self):
        out = os.path.join(self.tmp, "bad.lcard")
        completed, data = run_json(
            "pack", str(H.minimal_src()), "-o", out, "--id", "BAD", "--json"
        )
        self.assertEqual(completed.returncode, 1, completed.stderr + completed.stdout)
        self.assertFalse(data["ok"])
        self.assertIn("E2006", [item["code"] for item in data["source_report"]["issues"]])
        self.assertFalse(os.path.exists(out))

    def test_pack_missing_source(self):
        completed = run_cli(
            "pack", str(H.sample("no-such-dir")), "-o", os.path.join(self.tmp, "x.lcard")
        )
        self.assertEqual(completed.returncode, 3)
        self.assertIn("路径不存在", completed.stderr)

    def test_pack_without_out_is_usage_error(self):
        completed = run_cli("pack", str(H.minimal_src()))
        self.assertEqual(completed.returncode, 2)

    def test_pack_human_output(self):
        out = os.path.join(self.tmp, "human.lcard")
        completed = run_cli("pack", str(H.minimal_src()), "-o", out, "--id", "minimal")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("打包：", completed.stdout)
        self.assertIn("完成：14 个条目", completed.stdout)


class CliUnpackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)

    def test_unpack_ok(self):
        dest = os.path.join(self.tmp, "dest")
        completed, data = run_json("unpack", str(H.sample("minimal.lcard")), "-d", dest, "--json")
        self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["entries"], 14)
        self.assertTrue(os.path.isfile(os.path.join(dest, "manifest.json")))
        self.assertTrue(data["report"]["ok"])

    def test_unpack_missing(self):
        completed = run_cli(
            "unpack", str(H.sample("no-such.lcard")), "-d", os.path.join(self.tmp, "x")
        )
        self.assertEqual(completed.returncode, 3)

    def test_unpack_card_with_errors_still_exits_one(self):
        ded = os.path.join(self.tmp, "legacy")
        completed, data = run_json(
            "unpack", str(H.sample("legacy-v1-no-voice.lcard")), "-d", ded, "--json"
        )
        self.assertEqual(completed.returncode, 1, "卡有 error → 退出码 1（虽然能解包）")
        self.assertTrue(data["ok"])


class CliInspectTests(unittest.TestCase):
    def test_inspect_ok(self):
        completed, data = run_json("inspect", str(H.sample("minimal.lcard")), "--json")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(data["entries"], 14)
        self.assertGreater(data["uncompressed_bytes"], 0)
        self.assertEqual(data["manifest"]["id"], "minimal")
        self.assertIn("vits", data["top_level"])
        self.assertIn("live2d", data["top_level"])

    def test_inspect_broken_card(self):
        completed, data = run_json("inspect", str(H.sample("broken", "missing-manifest.lcard")), "--json")
        self.assertEqual(completed.returncode, 1)
        self.assertIsNone(data["manifest"])

    def test_inspect_missing(self):
        completed = run_cli("inspect", str(H.sample("no-such.lcard")))
        self.assertEqual(completed.returncode, 3)


class CliUsageTests(unittest.TestCase):
    def test_no_arguments(self):
        completed = run_cli()
        self.assertEqual(completed.returncode, 2)

    def test_unknown_subcommand(self):
        completed = run_cli("frobnicate")
        self.assertEqual(completed.returncode, 2)

    def test_unknown_option(self):
        completed = run_cli("validate", str(H.sample("minimal.lcard")), "--nope")
        self.assertEqual(completed.returncode, 2)


class CliEncodingTests(unittest.TestCase):
    """非 TTY（管道/重定向）时必须输出 UTF-8；TTY 保持系统语言。"""

    def _run_bytes(self, *args):
        """字节模式跑 CLI，并删掉 PYTHONIOENCODING（模拟被别的程序调用）。"""
        env = dict(os.environ)
        env.pop("PYTHONIOENCODING", None)
        return subprocess.run(
            [sys.executable, CLI] + list(args),
            cwd=_ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    def test_non_tty_output_is_utf8(self):
        # stderr：路径不存在的中文提示
        completed = self._run_bytes("validate", str(H.sample("no-such-card.lcard")))
        self.assertEqual(completed.returncode, 3)
        stderr_text = completed.stderr.decode("utf-8")  # 非 UTF-8 会抛 UnicodeDecodeError
        self.assertIn("错误", stderr_text)
        self.assertIn("路径不存在", stderr_text)

        # stdout：--json 里的中文卡名
        completed = self._run_bytes("validate", str(H.sample("minimal.lcard")), "--json")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        stdout_text = completed.stdout.decode("utf-8")
        self.assertIn("最小测试卡", stdout_text)
        self.assertTrue(json.loads(stdout_text)["ok"])


if __name__ == "__main__":
    unittest.main()
