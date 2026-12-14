# -*- coding: utf-8 -*-
"""卡 v3 CLI：pack --format/--pmx/--hint-from、report 摘要、match-live2d、退出码。"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import types
import unittest
import zipfile
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _path in (_ROOT, _HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import _helpers as H  # noqa: E402
import _v3_helpers as V  # noqa: E402
from core import live2d as live2d_mod  # noqa: E402
from core import report as report_mod  # noqa: E402

try:
    import live2dkit  # noqa: F401
except Exception:  # noqa: BLE001
    live2dkit = None

CLI = os.path.join(_ROOT, "cli.py")
_USE_REAL = object()


def run_cli(*args):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, CLI] + list(args),
        cwd=_ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def run_main(argv, kit=_USE_REAL, pmxkit=_USE_REAL):
    """进程内跑 cli.main（便于 patch 可选依赖），返回 (exit_code, stdout, stderr)。"""
    import cli

    stdout, stderr = io.StringIO(), io.StringIO()
    patches = []
    if kit is not _USE_REAL:
        patches.append(mock.patch.object(live2d_mod, "_load_live2dkit", return_value=kit))
    if pmxkit is not _USE_REAL:
        patches.append(mock.patch.object(report_mod, "_load_pmxkit", return_value=pmxkit))
    try:
        for patch in patches:
            patch.start()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                code = cli.main(argv)
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 1
    finally:
        for patch in reversed(patches):
            patch.stop()
    return code, stdout.getvalue(), stderr.getvalue()


def fake_kit(matches=None, hint=None):
    state = {"written": [], "module": None}

    def scan_library(_models_dir):
        return {"version": 1, "models": [{"modelId": "m1"}]}

    def match(*_args):
        return {"matches": list(matches or [])}

    def write_bindings(path, bindings):
        state["written"].append((path, bindings))

    attrs = {
        "scan_library": scan_library,
        "match": match,
        "write_bindings": write_bindings,
    }
    if hint is not None:
        attrs["build_hint"] = lambda _target: dict(hint)
    state["module"] = types.SimpleNamespace(**attrs)
    return state


class CliPackV3Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)
        self.source = V.make_v3_source(os.path.join(self.tmp, "src"))

    def _read_zip(self, path):
        with zipfile.ZipFile(path) as archive:
            return archive.namelist(), lambda name: archive.read(name)

    def test_pack_format3_prints_report_summary(self):
        out = os.path.join(self.tmp, "v3.lcard")
        code, stdout, stderr = run_main(
            ["pack", self.source, "-o", out, "--format", "3", "--id", "v3cli", "--name", "V3 CLI"],
            pmxkit=None,
        )
        self.assertEqual(code, 0, stderr + stdout)
        self.assertIn("（manifest v3）", stdout)
        self.assertIn("report：", stdout)
        self.assertIn("counts vertices=0", stdout)
        self.assertIn("textures.bytesDecoded=", stdout)
        self.assertIn("coverage keyBones=", stdout)
        self.assertIn("结果：通过", stdout)
        with zipfile.ZipFile(out) as archive:
            self.assertEqual(json.loads(archive.read("manifest.json"))["version"], 3)
            self.assertIn("report.json", archive.namelist())
            payload = json.loads(archive.read("report.json"))
            self.assertEqual(payload["version"], 1)

    def test_pack_auto_detects_pmx_and_writes_v3(self):
        out = os.path.join(self.tmp, "auto.lcard")
        code, stdout, _stderr = run_main(
            ["pack", self.source, "-o", out, "--id", "v3auto", "--name", "V3 Auto"], pmxkit=None
        )
        self.assertEqual(code, 0, stdout)
        self.assertIn("（manifest v3）", stdout)
        with zipfile.ZipFile(out) as archive:
            self.assertEqual(json.loads(archive.read("manifest.json"))["version"], 3)

    def test_pack_auto_live2d_stays_v2_without_report_summary(self):
        out = os.path.join(self.tmp, "v2.lcard")
        code, stdout, _stderr = run_main(
            ["pack", str(H.minimal_src()), "-o", out, "--id", "minimal", "--name", "最小测试卡"],
            pmxkit=None,
        )
        self.assertEqual(code, 0, stdout)
        self.assertIn("（manifest v2）", stdout)
        self.assertNotIn("report：", stdout, "v2 Live2D 卡没有 report.json 摘要")
        with zipfile.ZipFile(out) as archive:
            self.assertNotIn("report.json", archive.namelist())

    def test_pack_force_v2_on_live2d(self):
        out = os.path.join(self.tmp, "v2forced.lcard")
        code, stdout, _stderr = run_main(
            ["pack", str(H.minimal_src()), "-o", out, "--format", "2", "--id", "minimal"],
            pmxkit=None,
        )
        self.assertEqual(code, 0, stdout)
        self.assertIn("（manifest v2）", stdout)

    def test_pack_pmx_relative_path(self):
        out = os.path.join(self.tmp, "relpmx.lcard")
        code, _stdout, stderr = run_main(
            ["pack", self.source, "-o", out, "--format", "3", "--pmx", "model.pmx", "--id", "rel"],
            pmxkit=None,
        )
        self.assertEqual(code, 0, stderr)
        with zipfile.ZipFile(out) as archive:
            manifest = json.loads(archive.read("manifest.json"))
        self.assertEqual(manifest["contents"]["anim"]["model"], "pmx/model.pmx")

    def test_pack_missing_pmx_exits_3(self):
        out = os.path.join(self.tmp, "missing.lcard")
        code, _stdout, stderr = run_main(
            ["pack", self.source, "-o", out, "--format", "3", "--pmx", "nope.pmx", "--id", "m"],
            pmxkit=None,
        )
        self.assertEqual(code, 3)
        self.assertIn("PMX 文件不存在", stderr)
        self.assertFalse(os.path.exists(out))

    def test_pack_bad_format_choice_is_usage_error(self):
        out = os.path.join(self.tmp, "bad.lcard")
        completed = run_cli("pack", str(H.minimal_src()), "-o", out, "--format", "9")
        self.assertEqual(completed.returncode, 2)

    def test_pack_hint_from_without_live2dkit_exits_2(self):
        out = os.path.join(self.tmp, "hint.lcard")
        code, _stdout, stderr = run_main(
            [
                "pack",
                str(H.minimal_src()),
                "-o",
                out,
                "--format",
                "3",
                "--hint-from",
                str(H.minimal_src() / "live2d"),
            ],
            kit=None,
            pmxkit=None,
        )
        self.assertEqual(code, 2)
        self.assertIn("live2dkit 不可用", stderr)
        self.assertFalse(os.path.exists(out))

    def test_pack_hint_from_real_live2dkit(self):
        if live2dkit is None:
            self.skipTest("live2dkit 未合入")
        out = os.path.join(self.tmp, "hint-real.lcard")
        code, _stdout, stderr = run_main(
            [
                "pack",
                str(H.minimal_src()),
                "-o",
                out,
                "--format",
                "3",
                "--id",
                "hinted",
                "--name",
                "Hinted",
                "--hint-from",
                str(H.minimal_src() / "live2d"),
            ],
            pmxkit=None,
        )
        self.assertEqual(code, 0, stderr)
        with zipfile.ZipFile(out) as archive:
            manifest = json.loads(archive.read("manifest.json"))
        hint = manifest["contents"].get("live2dHint")
        self.assertIsInstance(hint, dict)
        self.assertTrue(hint.get("names"))
        # 带 live2dHint 的卡 validate 不应再报 I8001
        validated, stdout, _stderr = run_main(["validate", out, "--json"], kit=None, pmxkit=None)
        self.assertEqual(validated, 0)
        self.assertNotIn("I8001", stdout)

    def test_pack_json_output_has_report_json(self):
        out = os.path.join(self.tmp, "json.lcard")
        code, stdout, _stderr = run_main(
            [
                "pack",
                self.source,
                "-o",
                out,
                "--format",
                "3",
                "--id",
                "v3json",
                "--name",
                "V3 JSON",
                "--json",
            ],
            pmxkit=None,
        )
        self.assertEqual(code, 0)
        data = json.loads(stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["manifest_version"], 3)
        self.assertEqual(data["report_json"]["version"], 1)
        self.assertTrue(data["report"]["ok"])


class CliValidateV3Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)
        self.card = os.path.join(self.tmp, "v3.lcard")
        V.make_v3_card(self.card)

    def test_validate_human_shows_anim_and_hint(self):
        completed = run_cli("validate", self.card)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("归一化：version=3", completed.stdout)
        self.assertIn("anim=pmx model=pmx/model.pmx", completed.stdout)
        self.assertIn("live2dHint names=V3Unit", completed.stdout)

    def test_validate_v3_path_mismatch_exits_1(self):
        manifest = V.v3_baseline_manifest(anim={"type": "pmx", "model": "pmx/nope.pmx"})
        card = os.path.join(self.tmp, "bad-path.lcard")
        V.make_v3_card(card, manifest_obj=manifest)
        completed = run_cli("validate", card)
        self.assertEqual(completed.returncode, 1)
        self.assertIn("E8003", completed.stdout)

    def test_validate_v3_missing_report_exits_1(self):
        card = os.path.join(self.tmp, "no-report.lcard")
        V.make_v3_card(card, remove=["report.json"])
        completed = run_cli("validate", card)
        self.assertEqual(completed.returncode, 1)
        self.assertIn("E8004", completed.stdout)


class CliMatchLive2dTests(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)
        self.card = os.path.join(self.tmp, "card.lcard")
        V.make_v3_card(self.card)
        self.models = os.path.join(self.tmp, "models")
        os.makedirs(self.models)
        self.out = os.path.join(self.tmp, "bindings.json")

    def test_missing_live2dkit_exits_2(self):
        code, _stdout, stderr = run_main(
            ["match-live2d", "--card", self.card, "--models", self.models, "--out", self.out],
            kit=None,
        )
        self.assertEqual(code, 2)
        self.assertIn("live2dkit 不可用", stderr)
        self.assertFalse(os.path.exists(self.out))

    def test_missing_card_exits_3(self):
        code, _stdout, stderr = run_main(
            [
                "match-live2d",
                "--card",
                os.path.join(self.tmp, "nope.lcard"),
                "--models",
                self.models,
                "--out",
                self.out,
            ],
            kit=None,
        )
        self.assertEqual(code, 3)
        self.assertIn("路径不存在", stderr)

    def test_missing_models_dir_exits_3(self):
        code, _stdout, stderr = run_main(
            [
                "match-live2d",
                "--card",
                self.card,
                "--models",
                os.path.join(self.tmp, "nope-models"),
                "--out",
                self.out,
            ],
            kit=None,
        )
        self.assertEqual(code, 3)
        self.assertIn("Live2D 模型库目录不存在", stderr)

    def test_high_confidence_human_output(self):
        state = fake_kit(
            [{"modelId": "m1", "score": 90, "basis": ["name", "paramSig"], "confidence": "high"}]
        )
        code, stdout, _stderr = run_main(
            ["match-live2d", "--card", self.card, "--models", self.models, "--out", self.out],
            kit=state["module"],
        )
        self.assertEqual(code, 0, stdout)
        self.assertIn("自动绑定", stdout)
        self.assertIn("m1", stdout)
        self.assertIn("score=90", stdout)
        self.assertIn("bindings：", stdout)
        self.assertEqual(len(state["written"]), 1)

    def test_low_confidence_json_output(self):
        state = fake_kit(
            [{"modelId": "m2", "score": 30, "basis": ["motionGroups"], "confidence": "low"}]
        )
        code, stdout, _stderr = run_main(
            [
                "match-live2d",
                "--card",
                self.card,
                "--models",
                self.models,
                "--out",
                self.out,
                "--json",
            ],
            kit=state["module"],
        )
        self.assertEqual(code, 0, stdout)
        data = json.loads(stdout)
        self.assertTrue(data["ok"])
        self.assertIsNone(data["binding"])
        self.assertEqual(data["candidates"][0]["modelId"], "m2")
        self.assertEqual(data["candidates"][0]["confidence"], "low")
        self.assertTrue(data["written"])

    def test_missing_required_args_is_usage_error(self):
        completed = run_cli("match-live2d", "--card", self.card)
        self.assertEqual(completed.returncode, 2)

    def test_real_live2dkit_small_library(self):
        if live2dkit is None:
            self.skipTest("live2dkit 未合入")
        models_root = os.path.join(self.tmp, "library")
        shutil.copytree(str(H.minimal_src() / "live2d"), os.path.join(models_root, "minimal"))
        manifest_obj = V.v3_baseline_manifest()
        manifest_obj["id"] = "minimal"
        manifest_obj["name"] = "最小测试卡"
        card = os.path.join(self.tmp, "minimal.lcard")
        V.make_v3_card(card, manifest_obj=manifest_obj)
        out = os.path.join(self.tmp, "real-bindings.json")
        code, stdout, stderr = run_main(
            ["match-live2d", "--card", card, "--models", models_root, "--out", out]
        )
        self.assertEqual(code, 0, stderr + stdout)
        self.assertIn("自动绑定", stdout)
        self.assertIn("minimal", stdout)
        with open(out, "r", encoding="utf-8") as handle:
            doc = json.load(handle)
        self.assertEqual(doc["bindings"]["minimal"]["modelId"], "minimal")
        self.assertEqual(doc["bindings"]["minimal"]["source"], "packager")


if __name__ == "__main__":
    unittest.main()
