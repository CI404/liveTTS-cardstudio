# -*- coding: utf-8 -*-
"""live2dkit 真实素材测试（只读 E:\\liveTTS\\_cards 与 _newbie_test）。

真实模型：
* E:\\liveTTS\\_cards\\hk416_src\\live2d\\hk416.model3.json —— 参数来自带 BOM 的
  hk416.xklive.json（输出 17 个 Param*）；moc3 文件头版本字节 = 1。
* E:\\liveTTS\\_cards\\xya\\live2d\\xya.model3.json —— 没有 cdi3/xklive，参数从
  Groups + motions/*.motion3.json 收集；moc3 版本字节 = 3。
* E:\\liveTTS\\_newbie_test\\春田-A整理过\\live2d\\normal.model3.json —— 第三个模型（春田/M1903）。

素材缺失时对应用例 skip（不会造假数据）。
"""

import hashlib
import json
import os
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)  # cardstudio
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import live2dkit  # noqa: E402

WORKSPACE = os.path.dirname(_ROOT)  # E:\liveTTS
CARDS_DIR = os.path.join(WORKSPACE, "_cards")
NEWBIE_DIR = os.path.join(WORKSPACE, "_newbie_test")
HK416_DIR = os.path.join(CARDS_DIR, "hk416_src", "live2d")
XYA_DIR = os.path.join(CARDS_DIR, "xya", "live2d")
NEWBIE_CHUNTIAN_DIR = os.path.join(NEWBIE_DIR, "春田-A整理过", "live2d")

CARDS_AVAILABLE = os.path.isdir(HK416_DIR) and os.path.isdir(XYA_DIR)
NEWBIE_AVAILABLE = os.path.isdir(NEWBIE_CHUNTIAN_DIR)


@unittest.skipUnless(CARDS_AVAILABLE, "真实素材缺失: %s" % CARDS_DIR)
class RealLibraryTests(unittest.TestCase):
    """对 E:\\liveTTS\\_cards 的扫描 / hint / match。"""

    @classmethod
    def setUpClass(cls):
        cls.index = live2dkit.scan_library(CARDS_DIR)
        cls.by_id = {entry["modelId"]: entry for entry in cls.index["models"]}
        cls.hk416 = cls.by_id.get("hk416_src")
        cls.xya = cls.by_id.get("xya")

    def test_scan_cards_library(self):
        index = self.index
        self.assertEqual(index["version"], 1)
        self.assertEqual(
            [m["modelId"] for m in index["models"]],
            sorted(self.by_id, key=lambda s: (s.casefold(), s)),
        )
        # 真实存在的两个模型都在（_cards 以后若新增模型目录，用例不因此失败）
        self.assertIn("hk416_src", self.by_id)
        self.assertIn("xya", self.by_id)

    def test_scan_hk416_entry(self):
        hk = self.hk416
        self.assertIsNotNone(hk)
        self.assertEqual(hk["name"], "hk416")          # 来自带 BOM 的 xklive.json 的 Name
        self.assertEqual(hk["dir"], "hk416_src/live2d")  # 相对 models_dir、正斜杠
        self.assertEqual(hk["entry"], "hk416.model3.json")
        self.assertEqual(hk["source"], "user")
        self.assertEqual(hk["paramSource"], "xklive")
        self.assertEqual(hk["params"], sorted(hk["params"]))
        self.assertEqual(len(hk["params"]), 17)
        self.assertIn("ParamAngleX", hk["params"])
        self.assertIn("ParamMouthOpenY", hk["params"])
        self.assertNotIn("FaceAngleX", hk["params"])   # xklive 的 Input 不是 Live2D 参数
        self.assertEqual(set(hk["motionGroups"]), {"Idle", "TapHead", "TapBody"})
        self.assertEqual(hk["textures"], 1)
        self.assertEqual(hk["mocVersion"], 1)
        self.assertTrue(hk["paramSig"].startswith("sha1:"))
        self.assertEqual(len(hk["paramSig"]), len("sha1:") + 40)
        self.assertNotIn("forCard", hk)

    def test_scan_xya_entry(self):
        xya = self.xya
        self.assertIsNotNone(xya)
        self.assertEqual(xya["name"], "xya")
        self.assertEqual(xya["dir"], "xya/live2d")
        self.assertEqual(xya["entry"], "xya.model3.json")
        self.assertEqual(xya["paramSource"], "model3")   # 无 cdi3/xklive → Groups+motions
        self.assertEqual(xya["params"], sorted(xya["params"]))
        self.assertGreaterEqual(len(xya["params"]), 20)
        self.assertIn("ParamMouthOpenY", xya["params"])   # 来自 Groups.LipSync
        self.assertIn("ParamEyeLOpen", xya["params"])     # 来自 Groups.EyeBlink
        self.assertIn("ParamCheek", xya["params"])        # 来自 motions 曲线
        self.assertEqual(xya["motionGroups"], ["Idle"])
        self.assertEqual(xya["textures"], 2)
        self.assertEqual(xya["mocVersion"], 3)
        self.assertTrue(xya["paramSig"].startswith("sha1:"))

    def test_param_sig_format_is_stable(self):
        hk = self.hk416
        ids = sorted(set(hk["params"]))
        expected = "sha1:" + hashlib.sha1("\n".join(ids).encode("utf-8")).hexdigest()
        self.assertEqual(hk["paramSig"], expected)
        # 跨模型可比：不同参数集 → 不同签名
        self.assertNotEqual(self.hk416["paramSig"], self.xya["paramSig"])

    def test_build_hint_from_entry(self):
        hint = live2dkit.build_hint(self.hk416)
        self.assertIn("hk416", [n.casefold() for n in hint["names"]])
        self.assertIn("hk416_src", [n.casefold() for n in hint["names"]])
        self.assertEqual(set(hint["motionGroups"]), {"Idle", "TapHead", "TapBody"})
        self.assertEqual(hint["paramSig"], self.hk416["paramSig"])
        self.assertEqual(hint["textureCount"], 1)
        self.assertEqual(hint["preferredModelId"], "hk416_src")
        # 扩展字段：params 用于 Jaccard 指纹；paramSource 标注来源
        self.assertEqual(hint["params"], self.hk416["params"])
        self.assertEqual(hint["paramSource"], "xklive")
        # 结果可 JSON 序列化
        json.dumps(hint, ensure_ascii=False)

    def test_build_hint_from_model_dir_and_model3_path(self):
        from_entry = live2dkit.build_hint(self.hk416)
        from_dir = live2dkit.build_hint(HK416_DIR)
        from_file = live2dkit.build_hint(os.path.join(HK416_DIR, "hk416.model3.json"))
        self.assertEqual(from_dir, from_entry)
        self.assertEqual(from_file, from_entry)
        # 卡根目录（live2d 在子目录里）也能给出同样的 modelId
        from_card_dir = live2dkit.build_hint(os.path.dirname(HK416_DIR))
        self.assertEqual(from_card_dir["preferredModelId"], "hk416_src")
        self.assertEqual(from_card_dir["paramSig"], self.hk416["paramSig"])
        self.assertEqual(set(from_card_dir["motionGroups"]), {"Idle", "TapHead", "TapBody"})

    def test_build_hint_xya(self):
        hint = live2dkit.build_hint(self.xya)
        self.assertIn("xya", [n.casefold() for n in hint["names"]])
        self.assertEqual(hint["motionGroups"], ["Idle"])
        self.assertEqual(hint["textureCount"], 2)
        self.assertEqual(hint["preferredModelId"], "xya")
        self.assertEqual(hint["paramSig"], self.xya["paramSig"])

    def test_match_hk416_card(self):
        hint = live2dkit.build_hint(self.hk416)
        manifest = {
            "format": "lcard",
            "version": 3,
            "id": "hk416",
            "name": "HK416",
            "contents": {"live2dHint": hint},
        }
        result = live2dkit.match("hk416", manifest, self.index)
        matches = result["matches"]
        self.assertTrue(matches)
        hits = [m for m in matches if m["modelId"] == "hk416_src"]
        self.assertEqual(len(hits), 1, "应命中 hk416 模型")
        hk = hits[0]
        self.assertIn("name", hk["basis"])
        self.assertNotIn("explicit", hk["basis"])
        self.assertEqual(hk["confidence"], "high")
        self.assertGreaterEqual(hk["score"], 70)
        self.assertEqual(hk["score"], matches[0]["score"])  # 并列最高分
        self.assertNotIn("xya", [m["modelId"] for m in matches])

    def test_match_xya_card(self):
        hint = live2dkit.build_hint(self.xya)
        manifest = {"id": "xya", "name": "星野爱", "contents": {"live2dHint": hint}}
        matches = live2dkit.match("xya", manifest, self.index)["matches"]
        self.assertTrue(matches)
        hits = [m for m in matches if m["modelId"] == "xya"]
        self.assertEqual(len(hits), 1, "应命中 xya 模型")
        top = hits[0]
        self.assertIn("explicit", top["basis"])
        self.assertIn("name", top["basis"])
        self.assertEqual(top["confidence"], "high")
        self.assertEqual(top["score"], matches[0]["score"])  # 并列最高分

    def test_match_unrelated_card_is_empty(self):
        manifest = {"id": "nope_xyz", "name": "Nope", "contents": {}}
        matches = live2dkit.match("nope_xyz", manifest, self.index)["matches"]
        # 允许为空；若因未来新增模型出现候选，也必须全部是 low
        for match in matches:
            self.assertEqual(match["confidence"], "low")
        self.assertEqual(
            [m for m in matches if m["modelId"] in ("hk416_src", "xya")], []
        )

    def test_match_unrelated_card_with_generic_idle_hint_is_all_low(self):
        # 只带一个泛用动作组 "Idle"，名字完全不相关 → 最多低置信候选，绝不 high
        manifest = {
            "id": "nope_xyz",
            "name": "Nope",
            "contents": {"live2dHint": {"names": ["Nope"], "motionGroups": ["Idle"]}},
        }
        matches = live2dkit.match("nope_xyz", manifest, self.index)["matches"]
        self.assertTrue(matches)
        for match in matches:
            self.assertEqual(match["confidence"], "low")
            self.assertLess(match["score"], 40)
            self.assertNotIn("name", match["basis"])
        ids = [m["modelId"] for m in matches]
        self.assertIn("xya", ids)  # xya 的动作组正好是 Idle
        self.assertNotIn("hk416_src", ids)

    def test_match_without_hint_uses_explicit_and_name(self):
        manifest = {"id": "xya", "name": "星野爱", "contents": {}}
        matches = live2dkit.match("xya", manifest, self.index)["matches"]
        self.assertEqual([m["modelId"] for m in matches], ["xya"])
        self.assertIn("explicit", matches[0]["basis"])

    def test_two_arg_compat_call(self):
        hint = live2dkit.build_hint(self.hk416)
        manifest = {"id": "hk416", "name": "HK416", "contents": {"live2dHint": hint}}
        three = live2dkit.match("hk416", manifest, self.index)
        two = live2dkit.match(manifest, self.index)
        self.assertEqual(two, three)

    def test_bindings_roundtrip_and_merge_in_tempdir(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "live2d", "bindings.json")
            self.assertEqual(live2dkit.read_bindings(path), {"version": 1, "bindings": {}})
            live2dkit.write_bindings(path, {
                "version": 1,
                "bindings": {
                    "hk416": {
                        "modelId": "hk416_src",
                        "confidence": "high",
                        "basis": ["name", "motionGroups", "paramSig"],
                        "source": "packager",
                    }
                },
            })
            doc = live2dkit.read_bindings(path)
            hk = doc["bindings"]["hk416"]
            self.assertEqual(hk["modelId"], "hk416_src")
            self.assertEqual(hk["source"], "packager")
            self.assertRegex(hk["boundAt"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
            # 写第二张卡：第一张卡保留
            live2dkit.write_bindings(path, {
                "bindings": {
                    "xya": {
                        "modelId": "xya",
                        "confidence": "high",
                        "basis": ["explicit", "name"],
                        "boundAt": "2026-12-14T00:00:00Z",
                        "source": "packager",
                    }
                }
            })
            doc = live2dkit.read_bindings(path)
            self.assertEqual(set(doc["bindings"]), {"hk416", "xya"})
            self.assertEqual(doc["bindings"]["hk416"], hk)
            # 原始文件 UTF-8 无 BOM
            with open(path, "rb") as handle:
                raw = handle.read()
            self.assertTrue(raw.startswith(b"{"))
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))


@unittest.skipUnless(NEWBIE_AVAILABLE, "真实素材缺失: %s" % NEWBIE_CHUNTIAN_DIR)
class RealNewbieTests(unittest.TestCase):
    """第三个真实模型（春田/M1903）与 _newbie_test 目录扫描。"""

    @classmethod
    def setUpClass(cls):
        cls.index = live2dkit.scan_library(NEWBIE_DIR)
        cls.by_id = {entry["modelId"]: entry for entry in cls.index["models"]}
        cls.chuntian = cls.by_id.get("春田-A整理过")

    def test_scan_third_model(self):
        entry = self.chuntian
        self.assertIsNotNone(entry)
        self.assertEqual(entry["dir"], "春田-A整理过/live2d")
        self.assertEqual(entry["entry"], "normal.model3.json")
        self.assertEqual(entry["name"], "normal")
        self.assertEqual(entry["paramSource"], "model3")
        self.assertIn("ParamMouthOpenY", entry["params"])
        self.assertIn("ParamUmbrella", entry["params"])   # 只在 motion 曲线里出现的参数
        self.assertEqual(entry["motionGroups"], [])       # model3 里只有一个空动作组键 ""
        self.assertEqual(entry["textures"], 1)
        self.assertEqual(entry["mocVersion"], 3)

    def test_build_hint_third_model_from_dir(self):
        hint = live2dkit.build_hint(NEWBIE_CHUNTIAN_DIR)
        self.assertEqual(hint["preferredModelId"], "春田-A整理过")
        self.assertEqual(hint["textureCount"], 1)
        self.assertIn("春田-A整理过", hint["names"])
        self.assertEqual(hint["paramSig"], self.chuntian["paramSig"])
        self.assertEqual(hint["motionGroups"], [])

    def test_multiple_name_candidates_all_low(self):
        # 卡名 "春田" 是多个模型目录名的前缀 → 多候选、最高分 40 < 60 → 全部 low
        manifest = {
            "id": "chuntian_unknown",
            "name": "春田",
            "contents": {"live2dHint": {"names": ["春田"]}},
        }
        matches = live2dkit.match("chuntian_unknown", manifest, self.index)["matches"]
        self.assertGreaterEqual(len(matches), 2)
        for match in matches:
            self.assertEqual(match["confidence"], "low")
            self.assertIn("name", match["basis"])
        ids = [m["modelId"] for m in matches]
        self.assertIn("春田-A整理过", ids)


if __name__ == "__main__":
    unittest.main()
