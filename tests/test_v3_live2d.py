# -*- coding: utf-8 -*-
"""live2dkit 可选依赖桥：hint-from / match-live2d 编排（HANDOFF §12）。"""

import json
import os
import re
import shutil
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
import _v3_helpers as V  # noqa: E402
from core import api, live2d as live2d_mod, manifest  # noqa: E402

try:  # 真实 live2dkit（另一工作包）；没有时相关用例 skip
    import live2dkit  # noqa: F401
except Exception:  # noqa: BLE001
    live2dkit = None


def fake_kit(matches=None, scan_error=None, two_arg=False, with_write=True, hint=None):
    state = {"scanned": [], "match_args": None, "written": [], "module": None}

    def scan_library(models_dir):
        state["scanned"].append(models_dir)
        if scan_error is not None:
            raise scan_error
        return {"version": 1, "models": [{"modelId": "m1"}]}

    def match(*args):
        state["match_args"] = args
        if two_arg:
            if len(args) != 2:
                raise TypeError("expected 2 args")
        elif len(args) != 3:
            raise TypeError("expected 3 args")
        return {"matches": list(matches or [])}

    attrs = {"scan_library": scan_library, "match": match}
    if with_write:
        def write_bindings(path, bindings):
            state["written"].append((path, bindings))

        attrs["write_bindings"] = write_bindings
    if hint is not None:
        attrs["build_hint"] = lambda _target: dict(hint)
    state["module"] = types.SimpleNamespace(**attrs)
    return state


def high_match(model_id="m1", score=90):
    return {"modelId": model_id, "score": score, "basis": ["name"], "confidence": "high"}


class Live2dBridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)
        self.card = os.path.join(self.tmp, "card.lcard")
        V.make_v3_card(self.card)
        self.models = os.path.join(self.tmp, "models")
        os.makedirs(self.models)
        self.out = os.path.join(self.tmp, "bindings.json")

    # -- hint-from -----------------------------------------------------------

    def test_hint_without_live2dkit(self):
        with mock.patch.object(live2d_mod, "_load_live2dkit", return_value=None):
            result = api.hint_from_live2d(os.path.join(self.tmp, "nomodel"))
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_kind"], "live2dkit_missing")
        self.assertIn("live2dkit 不可用", result["error"])

    def test_hint_with_fake_live2dkit(self):
        state = fake_kit(hint={"names": ["HK416"], "textureCount": 2})
        with mock.patch.object(live2d_mod, "_load_live2dkit", return_value=state["module"]):
            result = api.hint_from_live2d(self.models)
        self.assertTrue(result["ok"])
        self.assertEqual(result["hint"], {"names": ["HK416"], "textureCount": 2})

    def test_hint_missing_build_hint_function(self):
        module = types.SimpleNamespace(scan_library=lambda _p: {"version": 1, "models": []})
        with mock.patch.object(live2d_mod, "_load_live2dkit", return_value=module):
            result = api.hint_from_live2d(self.models)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_kind"], "live2dkit_missing")

    def test_hint_build_error_is_io(self):
        def boom(_target):
            raise ValueError("目录里没有 *.model3.json")

        module = types.SimpleNamespace(build_hint=boom)
        with mock.patch.object(live2d_mod, "_load_live2dkit", return_value=module):
            result = api.hint_from_live2d(self.models)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_kind"], "io")
        self.assertIn("model3.json", result["error"])

    def test_hint_real_live2dkit_on_minimal_model(self):
        if live2dkit is None:
            self.skipTest("live2dkit 未合入")
        result = api.hint_from_live2d(str(H.minimal_src() / "live2d"))
        self.assertTrue(result["ok"], result.get("error"))
        hint = result["hint"]
        self.assertIsInstance(hint, dict)
        self.assertIn("names", hint)
        self.assertIn("motionGroups", hint)
        self.assertIn("textureCount", hint)
        self.assertEqual(hint["textureCount"], 1)

    # -- match-live2d --------------------------------------------------------

    def test_match_without_live2dkit(self):
        with mock.patch.object(live2d_mod, "_load_live2dkit", return_value=None):
            result = api.match_live2d(self.card, self.models, self.out)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_kind"], "live2dkit_missing")
        self.assertIn("live2dkit 不可用", result["error"])
        self.assertFalse(os.path.exists(self.out))

    def test_match_high_confidence_writes_binding(self):
        state = fake_kit([high_match("m1", 90)])
        with mock.patch.object(live2d_mod, "_load_live2dkit", return_value=state["module"]):
            result = api.match_live2d(self.card, self.models, self.out)
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(result["card_id"], "v3unit")
        self.assertEqual(result["candidates"][0]["modelId"], "m1")
        self.assertEqual(result["live2dMatch"], {
            "modelId": "m1", "score": 90, "basis": ["name"], "confidence": "high"
        })
        binding = result["binding"]
        self.assertEqual(binding["modelId"], "m1")
        self.assertEqual(binding["confidence"], "high")
        self.assertEqual(binding["source"], "packager")
        self.assertRegex(binding["boundAt"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertTrue(result["written"])
        self.assertEqual(len(state["written"]), 1)
        path, doc = state["written"][0]
        self.assertEqual(path, self.out)
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["bindings"]["v3unit"]["modelId"], "m1")
        # 3 参优先：match(card_id, manifest, index)
        args = state["match_args"]
        self.assertEqual(len(args), 3)
        self.assertEqual(args[0], "v3unit")
        self.assertEqual(args[1]["id"], "v3unit")
        self.assertEqual(args[2]["version"], 1)

    def test_match_medium_confidence_binds(self):
        matches = [{"modelId": "m1", "score": 55, "basis": ["paramSig"], "confidence": "medium"}]
        state = fake_kit(matches)
        with mock.patch.object(live2d_mod, "_load_live2dkit", return_value=state["module"]):
            result = api.match_live2d(self.card, self.models, self.out)
        self.assertTrue(result["ok"])
        self.assertEqual(result["binding"]["confidence"], "medium")

    def test_match_low_confidence_does_not_bind(self):
        matches = [{"modelId": "m1", "score": 30, "basis": ["motionGroups"], "confidence": "low"}]
        state = fake_kit(matches)
        with mock.patch.object(live2d_mod, "_load_live2dkit", return_value=state["module"]):
            result = api.match_live2d(self.card, self.models, self.out)
        self.assertTrue(result["ok"])
        self.assertIsNone(result["binding"])
        self.assertIsNotNone(result["live2dMatch"])
        self.assertEqual(result["candidates"][0]["confidence"], "low")
        self.assertTrue(result["written"])
        _path, doc = state["written"][0]
        self.assertEqual(doc, {"version": 1, "bindings": {}})

    def test_match_no_candidates(self):
        state = fake_kit([])
        with mock.patch.object(live2d_mod, "_load_live2dkit", return_value=state["module"]):
            result = api.match_live2d(self.card, self.models, self.out)
        self.assertTrue(result["ok"])
        self.assertEqual(result["candidates"], [])
        self.assertIsNone(result["live2dMatch"])
        self.assertIsNone(result["binding"])

    def test_match_falls_back_to_two_arg_interface(self):
        state = fake_kit([high_match()], two_arg=True)
        with mock.patch.object(live2d_mod, "_load_live2dkit", return_value=state["module"]):
            result = api.match_live2d(self.card, self.models, self.out)
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(len(state["match_args"]), 2)
        self.assertEqual(result["binding"]["modelId"], "m1")

    def test_match_scan_error_is_io(self):
        state = fake_kit(scan_error=FileNotFoundError("no such dir"))
        with mock.patch.object(live2d_mod, "_load_live2dkit", return_value=state["module"]):
            result = api.match_live2d(self.card, self.models, self.out)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_kind"], "io")
        self.assertIn("Live2D 模型库目录不存在", result["error"])

    def test_match_write_error_is_io(self):
        state = fake_kit([high_match()])
        def bad_write(_path, _bindings):
            raise ValueError("损坏的 bindings.json")
        state["module"].write_bindings = bad_write
        with mock.patch.object(live2d_mod, "_load_live2dkit", return_value=state["module"]):
            result = api.match_live2d(self.card, self.models, self.out)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_kind"], "io")
        self.assertIn("写入 bindings 失败", result["error"])

    def test_match_uses_fallback_writer_when_live2dkit_lacks_it(self):
        state = fake_kit([high_match()], with_write=False)
        with mock.patch.object(live2d_mod, "_load_live2dkit", return_value=state["module"]):
            result = api.match_live2d(self.card, self.models, self.out)
        self.assertTrue(result["ok"], result.get("error"))
        self.assertTrue(result["written"])
        with open(self.out, "r", encoding="utf-8") as handle:
            doc = json.load(handle)
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["bindings"]["v3unit"]["modelId"], "m1")
        self.assertEqual(doc["bindings"]["v3unit"]["source"], "packager")

    def test_fallback_writer_keeps_other_cards_and_user_choice(self):
        state = fake_kit([high_match()], with_write=False)
        existing = {
            "version": 1,
            "bindings": {
                "other": {"modelId": "x", "confidence": "high", "basis": [], "source": "packager"},
                "v3unit": {"modelId": "old", "confidence": "low", "basis": [], "source": "user"},
            },
        }
        with open(self.out, "w", encoding="utf-8") as handle:
            json.dump(existing, handle, ensure_ascii=False)
        with mock.patch.object(live2d_mod, "_load_live2dkit", return_value=state["module"]):
            result = api.match_live2d(self.card, self.models, self.out)
        self.assertTrue(result["ok"], result.get("error"))
        with open(self.out, "r", encoding="utf-8") as handle:
            doc = json.load(handle)
        self.assertEqual(doc["bindings"]["other"]["modelId"], "x")
        self.assertEqual(doc["bindings"]["v3unit"]["modelId"], "old", "用户手选优先")
        self.assertEqual(doc["bindings"]["v3unit"]["source"], "user")

    def test_match_skips_write_when_out_empty(self):
        state = fake_kit([high_match()])
        with mock.patch.object(live2d_mod, "_load_live2dkit", return_value=state["module"]):
            result = api.match_live2d(self.card, self.models, "")
        self.assertTrue(result["ok"])
        self.assertFalse(result["written"])
        self.assertEqual(state["written"], [])

    # -- 读卡 manifest --------------------------------------------------------

    def test_read_card_manifest_variants(self):
        manifest_obj, error = live2d_mod.read_card_manifest(self.card)
        self.assertEqual(error, "")
        self.assertEqual(manifest_obj["id"], "v3unit")

        card_dir = os.path.join(self.tmp, "card-dir")
        os.makedirs(card_dir)
        with open(os.path.join(card_dir, "manifest.json"), "w", encoding="utf-8") as handle:
            json.dump({"format": "lcard", "version": 3, "id": "dirid", "name": "D"}, handle)
        manifest_obj, error = live2d_mod.read_card_manifest(card_dir)
        self.assertEqual(error, "")
        self.assertEqual(manifest_obj["id"], "dirid")

        source_dir = os.path.join(self.tmp, "mysrc")
        os.makedirs(source_dir)
        with open(os.path.join(source_dir, "persona.txt"), "w", encoding="utf-8") as handle:
            handle.write("persona")
        manifest_obj, error = live2d_mod.read_card_manifest(source_dir)
        self.assertEqual(error, "")
        self.assertEqual(manifest_obj["id"], "mysrc")
        self.assertEqual(manifest_obj["format"], "lcard")

        missing, error = live2d_mod.read_card_manifest(os.path.join(self.tmp, "nope.lcard"))
        self.assertIsNone(missing)
        self.assertIn("读取 .lcard 失败", error)

    def test_read_card_manifest_rejects_bad_json(self):
        bad_dir = os.path.join(self.tmp, "bad-dir")
        os.makedirs(bad_dir)
        with open(os.path.join(bad_dir, "manifest.json"), "w", encoding="utf-8") as handle:
            handle.write("{oops")
        manifest_obj, error = live2d_mod.read_card_manifest(bad_dir)
        self.assertIsNone(manifest_obj)
        self.assertIn("manifest.json", error)

    # -- 真实 live2dkit 端到端（小模型库） --------------------------------------

    def test_match_real_live2dkit_small_library(self):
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
        result = api.match_live2d(card, models_root, out)
        self.assertTrue(result["ok"], result.get("error"))
        self.assertTrue(result["binding"], result.get("candidates"))
        self.assertEqual(result["binding"]["modelId"], "minimal")
        self.assertIn(result["binding"]["confidence"], ("high", "medium"))
        self.assertTrue(result["written"])
        with open(out, "r", encoding="utf-8") as handle:
            doc = json.load(handle)
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["bindings"]["minimal"]["modelId"], "minimal")
        self.assertEqual(doc["bindings"]["minimal"]["source"], "packager")

    def test_build_hint_real_matches_manifest_sanitizer_keys(self):
        if live2dkit is None:
            self.skipTest("live2dkit 未合入")
        result = api.hint_from_live2d(str(H.minimal_src() / "live2d"))
        self.assertTrue(result["ok"], result.get("error"))
        from core import constants

        self.assertTrue(set(result["hint"]).issubset(set(constants.LIVE2D_HINT_KEYS)))
        # 写进 manifest 后还能原样保留 params / paramSource（不丢 Jaccard 证据）
        built = manifest.build_manifest(
            str(H.minimal_src()), {"id": "m", "name": "M", "format": "3"}, live2d_hint=result["hint"]
        )
        written = built["contents"]["live2dHint"]
        self.assertEqual(written.get("names"), result["hint"].get("names"))
        self.assertEqual(written.get("params"), result["hint"].get("params"))
        self.assertEqual(written.get("paramSource"), result["hint"].get("paramSource"))
        self.assertIsNotNone(json.dumps(written, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
