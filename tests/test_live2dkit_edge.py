# -*- coding: utf-8 -*-
"""live2dkit 边界用例：用 tempfile 合成最小模型库（不碰真实素材）。

覆盖：空目录 / 无 model3.json / 坏 JSON / BOM / 缺失 model3 字段 / 参数来源优先级 /
显式匹配（forCard.txt、目录名）/ 名字归一化 / 动作组比例 / 指纹（paramSig、Jaccard）/
置信度与多候选规则 / bindings 写入、合并、用户手选优先、损坏文件。
"""

import copy
import json
import os
import re
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)  # cardstudio
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import live2dkit  # noqa: E402

ISO_Z_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


# --------------------------------------------------------------------------- #
# 合成素材工具
# --------------------------------------------------------------------------- #
def write_text(path, text, encoding="utf-8"):
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding=encoding, newline="\n") as handle:
        handle.write(text)


def write_json(path, data, encoding="utf-8"):
    write_text(path, json.dumps(data, ensure_ascii=False, indent=2), encoding=encoding)


def write_moc(path, version=3, magic=b"MOC3"):
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(magic + bytes([version]) + b"\x00" * 8)


def make_model(
    root,
    *,
    entry="model.model3.json",
    moc="model.moc3",
    moc_version=3,
    textures=None,
    motions=None,
    groups=None,
    motion_files=None,
    write_moc3=True,
):
    """在 root 下造一个最小模型目录，返回 root。"""
    os.makedirs(root, exist_ok=True)
    refs = {
        "Textures": ["textures/texture_00.png"] if textures is None else textures,
        "Motions": motions if motions is not None else {},
    }
    if moc is not None:
        refs["Moc"] = moc
    doc = {"Version": 3, "FileReferences": refs, "Groups": groups if groups is not None else []}
    write_json(os.path.join(root, entry), doc)
    if write_moc3 and moc:
        write_moc(os.path.join(root, moc), moc_version)
    for rel, content in (motion_files or {}).items():
        path = os.path.join(root, rel)
        if isinstance(content, str):
            write_text(path, content)
        else:
            write_json(path, content)
    return root


def fake_entry(
    model_id="m1",
    *,
    name="zzz",
    entry="zzz.model3.json",
    dir_name="d1",
    params=None,
    motion_groups=None,
    param_sig=None,
    textures=0,
    param_source="none",
    **extra
):
    """直接造一条 models.json entry（用于只测 match 的用例）。"""
    entry_doc = {
        "modelId": model_id,
        "name": name,
        "dir": dir_name,
        "entry": entry,
        "params": list(params or []),
        "motionGroups": list(motion_groups or []),
        "paramSig": param_sig,
        "textures": textures,
        "mocVersion": 3,
        "source": "user",
        "paramSource": param_source,
    }
    entry_doc.update(extra)
    return entry_doc


def card_doc(card_id="card0", name="Unrelated", hint=None):
    contents = {}
    if hint is not None:
        contents["live2dHint"] = hint
    return {"format": "lcard", "version": 3, "id": card_id, "name": name, "contents": contents}


def index_of(*entries):
    return {"version": 1, "models": list(entries)}


# --------------------------------------------------------------------------- #
# scan_library
# --------------------------------------------------------------------------- #
class ScanEdgeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name
        self.lib = os.path.join(self.tmp, "lib")
        os.makedirs(self.lib)

    def test_scan_empty_dir(self):
        doc = live2dkit.scan_library(self.lib)
        self.assertEqual(doc, {"version": 1, "models": []})
        self.assertNotIn("errors", doc)

    def test_scan_dir_without_model3(self):
        write_text(os.path.join(self.lib, "readme.txt"), "hello")
        os.makedirs(os.path.join(self.lib, "not_a_model", "nested"))
        write_text(os.path.join(self.lib, "not_a_model", "x.json"), "{}")
        self.assertEqual(live2dkit.scan_library(self.lib), {"version": 1, "models": []})

    def test_scan_bad_json_skipped_and_reported(self):
        bad = os.path.join(self.lib, "bad")
        os.makedirs(bad)
        write_text(os.path.join(bad, "model.model3.json"), "{ this is not json")
        make_model(os.path.join(self.lib, "good"))
        doc = live2dkit.scan_library(self.lib)
        self.assertEqual([m["modelId"] for m in doc["models"]], ["good"])
        self.assertEqual(len(doc["errors"]), 1)
        self.assertEqual(doc["errors"][0]["dir"], "bad")
        self.assertTrue(doc["errors"][0]["error"])

    def test_scan_model3_not_object_is_skipped(self):
        bad = os.path.join(self.lib, "bad")
        os.makedirs(bad)
        write_text(os.path.join(bad, "model.model3.json"), "[]")
        doc = live2dkit.scan_library(self.lib)
        self.assertEqual(doc["models"], [])
        self.assertEqual(doc["errors"][0]["dir"], "bad")

    def test_scan_missing_or_non_dir_raises(self):
        with self.assertRaises(FileNotFoundError):
            live2dkit.scan_library(os.path.join(self.tmp, "nope"))
        plain = os.path.join(self.tmp, "plain.txt")
        write_text(plain, "x")
        with self.assertRaises(NotADirectoryError):
            live2dkit.scan_library(plain)

    def test_scan_tolerates_bom_in_model3_and_xklive(self):
        root = os.path.join(self.lib, "bom_model")
        os.makedirs(root)
        model3_doc = {
            "Version": 3,
            "FileReferences": {"Moc": "m.moc3", "Textures": ["t.png"], "Motions": {}},
            "Groups": [],
        }
        write_json(os.path.join(root, "m.model3.json"), model3_doc, encoding="utf-8-sig")
        xklive_doc = {
            "Name": "HK-416",
            "Parameters": [
                {"Input": "FaceAngleX", "Output": "ParamAngleX"},
                {"Output": "ParamMouthOpenY"},
                "ParamCheek",
            ],
        }
        write_json(os.path.join(root, "m.xklive.json"), xklive_doc, encoding="utf-8-sig")
        write_moc(os.path.join(root, "m.moc3"), 3)

        doc = live2dkit.scan_library(self.lib)
        entry = doc["models"][0]
        self.assertEqual(entry["name"], "HK-416")
        self.assertEqual(entry["params"], ["ParamAngleX", "ParamCheek", "ParamMouthOpenY"])
        self.assertEqual(entry["paramSource"], "xklive")
        self.assertNotIn("FaceAngleX", entry["params"])  # Input 是面捕输入，不是 Live2D 参数
        self.assertTrue(entry["paramSig"].startswith("sha1:"))

    def test_xklive_without_outputs_falls_back_to_model3(self):
        root = os.path.join(self.lib, "xklive_no_params")
        make_model(root, moc="m.moc3", groups=[{"Target": "Parameter", "Name": "LipSync", "Ids": ["ParamMouthOpenY"]}])
        write_json(os.path.join(root, "model.xklive.json"), {"Parameters": [{"Input": "FaceAngleX"}]})
        entry = live2dkit.scan_library(self.lib)["models"][0]
        self.assertEqual(entry["params"], ["ParamMouthOpenY"])
        self.assertEqual(entry["paramSource"], "model3")
        self.assertEqual(entry["name"], "model")  # xklive 没有 Name → 退回 model3 文件名 stem

    def test_cdi3_has_priority_over_xklive(self):
        root = os.path.join(self.lib, "with_cdi3")
        make_model(root)
        write_json(
            os.path.join(root, "model.cdi3.json"),
            {"Parameters": [{"Id": "ParamCdiA"}, {"Id": "ParamCdiB"}]},
            encoding="utf-8-sig",
        )
        write_json(
            os.path.join(root, "model.xklive.json"),
            {"Name": "ShouldNotWin", "Parameters": [{"Output": "ParamXklive"}]},
        )
        entry = live2dkit.scan_library(self.lib)["models"][0]
        self.assertEqual(entry["params"], ["ParamCdiA", "ParamCdiB"])
        self.assertEqual(entry["paramSource"], "cdi3")
        self.assertEqual(entry["name"], "ShouldNotWin")  # 名字仍可来自 xklive.Name

    def test_broken_cdi3_falls_back_to_xklive(self):
        root = os.path.join(self.lib, "broken_cdi3")
        make_model(root)
        write_text(os.path.join(root, "model.cdi3.json"), "{ broken")
        write_json(os.path.join(root, "model.xklive.json"), {"Parameters": [{"Output": "ParamX"}]})
        entry = live2dkit.scan_library(self.lib)["models"][0]
        self.assertEqual(entry["params"], ["ParamX"])
        self.assertEqual(entry["paramSource"], "xklive")

    def test_model3_fallback_groups_plus_motions(self):
        root = os.path.join(self.lib, "fallback")
        make_model(
            root,
            motions={
                "Idle": [{"File": "motions/a.motion3.json"}],
                "": [{"File": "motions/missing.motion3.json"}],
                "TapHead": [{"File": "motions/bad.motion3.json"}],
            },
            groups=[
                {"Target": "Parameter", "Name": "LipSync", "Ids": ["ParamMouthOpenY"]},
                {"Target": "Part", "Name": "Parts", "Ids": ["NotAParam"]},
            ],
            motion_files={
                "motions/a.motion3.json": {
                    "Version": 3,
                    "Curves": [
                        {"Target": "Parameter", "Id": "ParamAngleX", "Segments": [0, 0]},
                        {"Target": "PartOpacity", "Id": "PartX", "Segments": [0, 1]},
                    ],
                },
                "motions/bad.motion3.json": "{ nope",
            },
        )
        entry = live2dkit.scan_library(self.lib)["models"][0]
        self.assertEqual(entry["params"], ["ParamAngleX", "ParamMouthOpenY"])
        self.assertEqual(entry["paramSource"], "model3")
        self.assertEqual(entry["motionGroups"], ["Idle", "TapHead"])  # 空键 "" 不算动作组
        self.assertEqual(entry["paramSig"], live2dkit.compute_param_sig(entry["params"]))

    def test_no_params_is_annotated(self):
        root = os.path.join(self.lib, "empty_model")
        make_model(root)
        entry = live2dkit.scan_library(self.lib)["models"][0]
        self.assertEqual(entry["params"], [])
        self.assertIsNone(entry["paramSig"])
        self.assertEqual(entry["paramSource"], "none")

        hint = live2dkit.build_hint(entry)
        self.assertIsNone(hint["paramSig"])
        self.assertEqual(hint["params"], [])
        self.assertEqual(hint["paramSource"], "none")
        self.assertEqual(hint["textureCount"], 1)
        self.assertIn("model", [n.casefold() for n in hint["names"]])

    def test_moc_version_and_missing_moc(self):
        root = os.path.join(self.lib, "moc4")
        make_model(root, moc_version=4)
        self.assertEqual(live2dkit.scan_library(self.lib)["models"][0]["mocVersion"], 4)

        root2 = os.path.join(self.lib, "nomoc")
        make_model(root2, moc=None, write_moc3=False)
        entry = {m["modelId"]: m for m in live2dkit.scan_library(self.lib)["models"]}["nomoc"]
        self.assertIsNone(entry["mocVersion"])

    def test_moc_version_bad_magic_is_null(self):
        root = os.path.join(self.lib, "badmoc")
        make_model(root, moc="bad.moc3", write_moc3=False)
        write_moc(os.path.join(root, "bad.moc3"), 3, magic=b"XXXX")
        entry = live2dkit.scan_library(self.lib)["models"][0]
        self.assertIsNone(entry["mocVersion"])

    def test_moc_version_falls_back_to_scanning_moc3_files(self):
        root = os.path.join(self.lib, "moc_discover")
        make_model(root, moc=None, write_moc3=False)
        write_moc(os.path.join(root, "whatever.moc3"), 3)
        entry = live2dkit.scan_library(self.lib)["models"][0]
        self.assertEqual(entry["mocVersion"], 3)

    def test_texture_count(self):
        root = os.path.join(self.lib, "tex")
        make_model(root, textures=["a.png", "b.png", "c.png"])
        entry = live2dkit.scan_library(self.lib)["models"][0]
        self.assertEqual(entry["textures"], 3)
        hint = live2dkit.build_hint(entry)
        self.assertEqual(hint["textureCount"], 3)

    def test_forcard_and_dir_explicit(self):
        weird = os.path.join(self.lib, "whatever_dir")
        make_model(weird)
        write_text(os.path.join(weird, "forCard.txt"), "  my_card \n")
        doc = live2dkit.scan_library(self.lib)
        entry = doc["models"][0]
        self.assertEqual(entry["forCard"], "my_card")

        # forCard.txt 内容（去空白、大小写不敏感）== 卡 id → 显式命中
        matches = live2dkit.match("MY_CARD", card_doc("MY_CARD", "某卡"), doc)["matches"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["modelId"], "whatever_dir")
        self.assertEqual(matches[0]["basis"], ["explicit"])
        self.assertEqual(matches[0]["score"], 85)
        self.assertEqual(matches[0]["confidence"], "high")

    def test_explicit_by_directory_name(self):
        make_model(os.path.join(self.lib, "hero"))
        doc = live2dkit.scan_library(self.lib)
        self.assertEqual(doc["models"][0]["modelId"], "hero")
        self.assertEqual(doc["models"][0]["dir"], "hero")
        matches = live2dkit.match("hero", card_doc("hero", "某卡"), doc)["matches"]
        self.assertEqual([m["modelId"] for m in matches], ["hero"])
        self.assertEqual(matches[0]["basis"], ["explicit", "name"])
        self.assertEqual(matches[0]["score"], 100)
        self.assertEqual(matches[0]["confidence"], "high")
        # 显式比较大小写不敏感
        matches_upper = live2dkit.match("HERO", card_doc("HERO", "某卡"), doc)["matches"]
        self.assertEqual([m["modelId"] for m in matches_upper], ["hero"])
        self.assertIn("explicit", matches_upper[0]["basis"])

    def test_nested_card_layout_model_id(self):
        root = make_model(os.path.join(self.lib, "card_src", "live2d"))
        entry = live2dkit.scan_library(self.lib)["models"][0]
        self.assertEqual(entry["modelId"], "card_src")
        self.assertEqual(entry["dir"], "card_src/live2d")
        self.assertEqual(entry["entry"], "model.model3.json")
        # build_hint：直接给模型目录 / 给卡根目录 / 给库根，modelId 推导一致
        self.assertEqual(live2dkit.build_hint(root)["preferredModelId"], "card_src")
        self.assertEqual(
            live2dkit.build_hint(os.path.dirname(root))["preferredModelId"], "card_src"
        )

    def test_scan_library_can_be_a_single_model_dir(self):
        solo = os.path.join(self.tmp, "solo")
        make_model(solo)
        doc = live2dkit.scan_library(solo)
        self.assertEqual(len(doc["models"]), 1)
        entry = doc["models"][0]
        self.assertEqual(entry["modelId"], "solo")
        self.assertEqual(entry["dir"], ".")
        hint = live2dkit.build_hint(solo)
        self.assertEqual(hint["preferredModelId"], "solo")

    def test_scan_library_root_named_live2d_uses_parent_name(self):
        root = make_model(os.path.join(self.tmp, "card_x", "live2d"))
        doc = live2dkit.scan_library(root)
        entry = doc["models"][0]
        self.assertEqual(entry["modelId"], "card_x")
        self.assertEqual(entry["dir"], ".")
        # scan → entry → build_hint 与 build_hint(路径) 结果一致（core-v3 的 --hint-from 用法）
        self.assertEqual(live2dkit.build_hint(entry), live2dkit.build_hint(root))
        self.assertEqual(live2dkit.build_hint(entry)["preferredModelId"], "card_x")
        self.assertNotIn("live2d", [n.casefold() for n in live2dkit.build_hint(entry)["names"]])

    def test_nested_variants_dedupe_to_shallowest(self):
        make_model(os.path.join(self.lib, "pack", "live2d", "a"))
        make_model(os.path.join(self.lib, "pack", "live2d", "b"))
        make_model(os.path.join(self.lib, "pack", "shallow"))
        doc = live2dkit.scan_library(self.lib)
        self.assertEqual(len(doc["models"]), 1)
        entry = doc["models"][0]
        self.assertEqual(entry["modelId"], "pack")
        self.assertEqual(entry["dir"], "pack/shallow")  # 深度 2 < 深度 3


# --------------------------------------------------------------------------- #
# build_hint
# --------------------------------------------------------------------------- #
class HintEdgeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name

    def test_build_hint_from_entry(self):
        entry = fake_entry(
            "m1",
            name="N",
            entry="x.model3.json",
            dir_name="m1",
            params=["B", "A", "A"],
            motion_groups=["Idle", "idle", "TapHead"],
            textures=2,
            param_source="cdi3",
        )
        hint = live2dkit.build_hint(entry)
        self.assertEqual(hint["names"], ["N", "m1", "x"])
        self.assertEqual(hint["motionGroups"], ["Idle", "TapHead"])
        self.assertEqual(len(hint["params"]), 2)
        self.assertEqual(sorted(hint["params"]), ["A", "B"])
        self.assertEqual(hint["paramSig"], live2dkit.compute_param_sig(["A", "B"]))
        self.assertEqual(hint["textureCount"], 2)
        self.assertEqual(hint["preferredModelId"], "m1")
        self.assertEqual(hint["paramSource"], "cdi3")

    def test_build_hint_without_params_extension(self):
        entry = fake_entry("m1", params=["A"], param_source="cdi3")
        hint = live2dkit.build_hint(entry, include_params=False)
        self.assertNotIn("params", hint)
        self.assertEqual(hint["paramSig"], live2dkit.compute_param_sig(["A"]))

    def test_build_hint_empty_entry(self):
        hint = live2dkit.build_hint({})
        self.assertEqual(hint["names"], [])
        self.assertEqual(hint["motionGroups"], [])
        self.assertIsNone(hint["paramSig"])
        self.assertEqual(hint["textureCount"], 0)
        self.assertEqual(hint["params"], [])
        self.assertEqual(hint["paramSource"], "none")
        self.assertNotIn("preferredModelId", hint)

    def test_build_hint_bad_paths(self):
        with self.assertRaises(FileNotFoundError):
            live2dkit.build_hint(os.path.join(self.tmp, "nope"))
        with self.assertRaises(ValueError):
            live2dkit.build_hint(self.tmp)  # 目录里没有 model3.json
        plain = os.path.join(self.tmp, "not_a_model.txt")
        write_text(plain, "x")
        with self.assertRaises(ValueError):
            live2dkit.build_hint(plain)

    def test_build_hint_resolves_model3_in_subdir(self):
        root = os.path.join(self.tmp, "outer", "live2d")
        make_model(root, entry="hero.model3.json")
        hint = live2dkit.build_hint(os.path.join(self.tmp, "outer"))
        self.assertEqual(hint["preferredModelId"], "outer")
        self.assertIn("hero", [n.casefold() for n in hint["names"]])


# --------------------------------------------------------------------------- #
# match
# --------------------------------------------------------------------------- #
class MatchEdgeTests(unittest.TestCase):
    def test_name_exact_nfkc_and_separators(self):
        entry = fake_entry("m1", name="HK-416", dir_name="dir_m1", textures=0)
        manifest = card_doc(card_id="custom", name="ＨＫ_４１６")
        matches = live2dkit.match("custom", manifest, index_of(entry))["matches"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["score"], 50)
        self.assertEqual(matches[0]["basis"], ["name"])
        self.assertEqual(matches[0]["confidence"], "medium")

    def test_name_prefix_contains_sorted_and_all_low(self):
        entries = [
            fake_entry("m_exact", name="hk416", dir_name="d1"),
            fake_entry("m_prefix", name="hk416upload", dir_name="d2"),
            fake_entry("m_contains", name="xhk416x", dir_name="d3"),
            fake_entry("m_other", name="other", dir_name="d4"),
        ]
        manifest = card_doc(card_id="card_a", name="HK416")
        matches = live2dkit.match("card_a", manifest, index_of(*entries))["matches"]
        self.assertEqual([m["modelId"] for m in matches], ["m_exact", "m_prefix", "m_contains"])
        self.assertEqual([m["score"] for m in matches], [50, 40, 30])
        # 多候选、最高分 50 < 60 → 全部压成 low
        for match in matches:
            self.assertEqual(match["confidence"], "low")
            self.assertEqual(match["basis"], ["name"])

    def test_name_short_ascii_not_contained(self):
        entry = fake_entry("m9", name="hk416", dir_name="d9")
        manifest = card_doc(card_id="card0", name="hk")
        self.assertEqual(live2dkit.match("card0", manifest, index_of(entry))["matches"], [])

    def test_name_two_char_cjk_prefix_allowed(self):
        entry = fake_entry("m1", name="春田A整理过", dir_name="d1")
        manifest = card_doc(card_id="card0", name="春田")
        matches = live2dkit.match("card0", manifest, index_of(entry))["matches"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["score"], 40)
        self.assertEqual(matches[0]["confidence"], "medium")

    def test_motion_groups_jaccard_boundaries(self):
        entry = fake_entry(
            "m1", name="zzz", dir_name="d1", motion_groups=["Idle", "TapHead", "TapBody"]
        )
        idx = index_of(entry)

        def score(groups):
            manifest = card_doc(card_id="card0", name="Unrelated", hint={"motionGroups": groups})
            matches = live2dkit.match("card0", manifest, idx)["matches"]
            return matches[0] if matches else None

        same = score(["Idle", "TapHead", "TapBody"])
        self.assertEqual(same["score"], 30)
        self.assertEqual(same["basis"], ["motionGroups"])
        self.assertEqual(same["confidence"], "low")

        four = score(["Idle", "TapHead", "TapBody", "Extra"])  # 3/4 = 0.75
        self.assertEqual(four["score"], 26)

        five = score(["Idle", "TapHead", "TapBody", "Extra", "Extra2"])  # 3/5 = 0.6
        self.assertEqual(five["score"], 24)

        two = score(["Idle", "TapHead"])  # 2/3 ≈ 0.667
        self.assertEqual(two["score"], 25)

        self.assertIsNone(score(["Idle"]))  # 1/3 < 0.6
        self.assertIsNone(score(["Idle", "TapHead", "TapBody", "E4", "E5", "E6"]))  # 0.5

        case_folded = score(["idle", "TAPHEAD", "tapbody"])
        self.assertEqual(case_folded["score"], 30)

    def test_fingerprint_sig_equal_by_source(self):
        params = ["ParamA", "ParamB"]
        sig = live2dkit.compute_param_sig(params)
        manifest = card_doc(card_id="card0", name="Unrelated", hint={"paramSig": sig})

        def score(source, **kwargs):
            entry = fake_entry(
                "m1",
                name="zzz",
                dir_name="d1",
                params=params,
                param_sig=sig,
                textures=1,
                param_source=source,
                **kwargs
            )
            matches = live2dkit.match("card0", manifest, index_of(entry))["matches"]
            return matches[0] if matches else None

        cdi3 = score("cdi3")
        self.assertEqual(cdi3["score"], 85)
        self.assertEqual(cdi3["basis"], ["paramSig"])
        self.assertEqual(cdi3["confidence"], "high")

        xklive = score("xklive")
        self.assertEqual(xklive["score"], 55)
        self.assertEqual(xklive["confidence"], "medium")
        self.assertEqual(xklive["basis"], ["paramSig"])

        # 外部索引没有 paramSource → 保守按 xklive 级（55），指纹单独不能给 high
        entry_unknown = fake_entry(
            "m1", name="zzz", dir_name="d1", params=params, param_sig=sig, textures=1
        )
        del entry_unknown["paramSource"]
        unknown = live2dkit.match("card0", manifest, index_of(entry_unknown))["matches"][0]
        self.assertEqual(unknown["score"], 55)
        self.assertEqual(unknown["confidence"], "medium")

        # 从 Groups/motions 反推的参数（model3）不可跨模型比较 → 不采信
        self.assertIsNone(score("model3"))
        self.assertIsNone(score("none"))

    def test_fingerprint_jaccard_requires_texture_count(self):
        sig_none_hint = {"params": ["A", "B", "C", "D"], "textureCount": 1}
        manifest = card_doc(card_id="card0", name="Unrelated", hint=sig_none_hint)

        def score(params, source, textures):
            entry = fake_entry(
                "m1",
                name="zzz",
                dir_name="d1",
                params=params,
                textures=textures,
                param_source=source,
            )
            matches = live2dkit.match("card0", manifest, index_of(entry))["matches"]
            return matches[0] if matches else None

        hit = score(["A", "B", "C", "D", "E"], "cdi3", 1)  # 4/5 = 0.8
        self.assertEqual(hit["score"], 60)
        self.assertEqual(hit["basis"], ["paramJaccard"])
        self.assertEqual(hit["confidence"], "medium")

        self.assertIsNone(score(["A", "B", "C", "D", "E"], "cdi3", 2))  # 贴图数不同
        self.assertIsNone(score(["A", "B", "C", "D", "E", "F"], "cdi3", 1))  # 4/6 < 0.8
        weak = score(["A", "B", "C", "D", "E"], "xklive", 1)
        self.assertEqual(weak["score"], 30)
        self.assertEqual(weak["confidence"], "low")
        self.assertIsNone(score(["A", "B", "C", "D", "E"], "model3", 1))

        # 贴图数为 0 时「贴图数相同」无意义，不算命中
        zero_manifest = card_doc(
            card_id="card0", name="Unrelated", hint={"params": ["A", "B"], "textureCount": 0}
        )
        zero_entry = fake_entry(
            "m1", name="zzz", dir_name="d1", params=["A", "B"], textures=0, param_source="cdi3"
        )
        self.assertEqual(
            live2dkit.match("card0", zero_manifest, index_of(zero_entry))["matches"], []
        )

    def test_fingerprint_uses_entry_params_when_param_sig_missing(self):
        params = ["ParamA", "ParamB"]
        entry = fake_entry(
            "m1", name="zzz", dir_name="d1", params=params, textures=1, param_source="cdi3"
        )
        manifest = card_doc(
            card_id="card0",
            name="Unrelated",
            hint={"paramSig": live2dkit.compute_param_sig(params)},
        )
        matches = live2dkit.match("card0", manifest, index_of(entry))["matches"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["score"], 85)
        self.assertEqual(matches[0]["basis"], ["paramSig"])

    def test_multiple_candidates_confidence_cap(self):
        # 单候选 50 分 → medium
        entry = fake_entry("m_a", name="Hero", dir_name="d_a")
        manifest = card_doc(card_id="card0", name="Hero")
        single = live2dkit.match("card0", manifest, index_of(entry))["matches"]
        self.assertEqual(single[0]["score"], 50)
        self.assertEqual(single[0]["confidence"], "medium")
        # 两候选都 50 分 → 最高分 < 60 → 全部 low
        entry2 = fake_entry("m_b", name="Hero", dir_name="d_b")
        multi = live2dkit.match("card0", manifest, index_of(entry, entry2))["matches"]
        self.assertEqual(len(multi), 2)
        self.assertEqual([m["confidence"] for m in multi], ["low", "low"])
        # 两候选都 80 分（≥ 60）→ 允许 high
        entry3 = fake_entry("m_a", name="Hero", dir_name="d_a", motion_groups=["Idle"])
        entry4 = fake_entry("m_b", name="Hero", dir_name="d_b", motion_groups=["Idle"])
        manifest2 = card_doc(card_id="card0", name="Hero", hint={"motionGroups": ["Idle"]})
        strong = live2dkit.match("card0", manifest2, index_of(entry3, entry4))["matches"]
        self.assertEqual([m["score"] for m in strong], [80, 80])
        self.assertEqual([m["confidence"] for m in strong], ["high", "high"])

    def test_all_candidates_above_threshold_returned(self):
        entries = [
            fake_entry("m_contains", name="xherox", dir_name="d3"),
            fake_entry("m_exact", name="hero", dir_name="d1"),
            fake_entry("m_prefix", name="heroine", dir_name="d2"),
            fake_entry("m_none", name="other", dir_name="d4"),
        ]
        manifest = card_doc(card_id="card_a", name="hero")
        matches = live2dkit.match("card_a", manifest, index_of(*entries))["matches"]
        self.assertEqual([m["modelId"] for m in matches], ["m_exact", "m_prefix", "m_contains"])
        self.assertEqual([m["score"] for m in matches], [50, 40, 30])

    def test_basis_order_with_all_levels(self):
        params = ["A", "B"]
        sig = live2dkit.compute_param_sig(params)
        entry = fake_entry(
            "card1",
            name="card1",
            entry="model.model3.json",
            dir_name="card1",
            params=params,
            motion_groups=["Idle"],
            param_sig=sig,
            textures=1,
            param_source="cdi3",
        )
        manifest = card_doc(
            card_id="card1",
            name="card1",
            hint={
                "names": ["card1"],
                "motionGroups": ["Idle"],
                "paramSig": sig,
                "params": params,
                "textureCount": 1,
            },
        )
        matches = live2dkit.match("card1", manifest, index_of(entry))["matches"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["score"], 100)
        self.assertEqual(
            matches[0]["basis"],
            ["explicit", "name", "motionGroups", "paramSig", "paramJaccard"],
        )
        self.assertEqual(matches[0]["confidence"], "high")

    def test_match_dedupes_same_model_id(self):
        entries = [
            fake_entry("m1", name="hero", dir_name="d1"),
            fake_entry("m1", name="heroine", dir_name="d2"),
        ]
        manifest = card_doc(card_id="card_a", name="hero")
        matches = live2dkit.match("card_a", manifest, index_of(*entries))["matches"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["score"], 50)

    def test_match_does_not_mutate_inputs(self):
        entry = fake_entry("m1", name="hero", dir_name="d1", param_source="cdi3")
        idx = index_of(entry)
        manifest = card_doc(card_id="hero", name="Hero", hint={"names": ["Hero"]})
        before_idx = copy.deepcopy(idx)
        before_manifest = copy.deepcopy(manifest)
        live2dkit.match("hero", manifest, idx)
        self.assertEqual(idx, before_idx)
        self.assertEqual(manifest, before_manifest)

    def test_match_tolerates_bad_inputs(self):
        entry = fake_entry("m1", name="hero", dir_name="d1")
        empty = {"matches": []}
        self.assertEqual(live2dkit.match("x", {"id": "x"}, {"version": 1, "models": []}), empty)
        self.assertEqual(live2dkit.match("x", {"id": "x"}, []), empty)
        self.assertEqual(live2dkit.match("x", None, None), empty)
        # 列表形式的 models_index 也能用
        as_list = live2dkit.match("card0", card_doc(), [entry, "not-a-dict", None])
        as_doc = live2dkit.match("card0", card_doc(), index_of(entry))
        self.assertEqual(as_list, as_doc)
        # hint 不是 dict 不崩
        weird = {"id": "x", "name": "y", "contents": {"live2dHint": "oops"}}
        self.assertEqual(live2dkit.match("x", weird, index_of(entry)), {"matches": []})


# --------------------------------------------------------------------------- #
# bindings
# --------------------------------------------------------------------------- #
class BindingsEdgeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name
        self.path = os.path.join(self.tmp, "sub", "bindings.json")

    @staticmethod
    def binding(model_id, *, source="packager", bound_at=None, confidence="high", basis=None):
        entry = {
            "modelId": model_id,
            "confidence": confidence,
            "basis": list(basis or ["name"]),
            "source": source,
        }
        if bound_at is not None:
            entry["boundAt"] = bound_at
        return entry

    def test_missing_file_returns_skeleton(self):
        self.assertEqual(live2dkit.read_bindings(self.path), {"version": 1, "bindings": {}})

    def test_write_full_doc_creates_dirs_and_fills_bound_at(self):
        live2dkit.write_bindings(
            self.path,
            {"version": 1, "bindings": {"hk416": self.binding("hk416_src", basis=["name", "paramSig"])}},
        )
        doc = live2dkit.read_bindings(self.path)
        self.assertEqual(doc["version"], 1)
        hk = doc["bindings"]["hk416"]
        self.assertEqual(hk["modelId"], "hk416_src")
        self.assertEqual(hk["basis"], ["name", "paramSig"])
        self.assertEqual(hk["source"], "packager")
        self.assertRegex(hk["boundAt"], ISO_Z_RE)
        with open(self.path, "rb") as handle:
            raw = handle.read()
        self.assertTrue(raw.startswith(b"{"))
        self.assertNotIn(b"\xef\xbb\xbf", raw[:3])
        self.assertTrue(raw.endswith(b"\n"))

    def test_write_bare_mapping_accepted(self):
        live2dkit.write_bindings(self.path, {"xya": self.binding("xya", bound_at="2026-01-01T00:00:00Z")})
        doc = live2dkit.read_bindings(self.path)
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["bindings"]["xya"]["modelId"], "xya")
        self.assertEqual(doc["bindings"]["xya"]["boundAt"], "2026-01-01T00:00:00Z")

    def test_merge_keeps_other_cards(self):
        live2dkit.write_bindings(self.path, {"a": self.binding("m_a", bound_at="2026-01-01T00:00:00Z")})
        live2dkit.write_bindings(self.path, {"b": self.binding("m_b", bound_at="2026-01-02T00:00:00Z")})
        doc = live2dkit.read_bindings(self.path)
        self.assertEqual(set(doc["bindings"]), {"a", "b"})
        self.assertEqual(doc["bindings"]["a"]["modelId"], "m_a")
        self.assertEqual(doc["bindings"]["b"]["modelId"], "m_b")

    def test_user_binding_is_not_overwritten_by_packager(self):
        live2dkit.write_bindings(
            self.path,
            {"a": self.binding("user_choice", source="user", bound_at="2026-01-01T00:00:00Z")},
        )
        live2dkit.write_bindings(self.path, {"a": self.binding("packager_choice", source="packager")})
        doc = live2dkit.read_bindings(self.path)
        self.assertEqual(doc["bindings"]["a"]["modelId"], "user_choice")
        self.assertEqual(doc["bindings"]["a"]["source"], "user")
        self.assertEqual(doc["bindings"]["a"]["boundAt"], "2026-01-01T00:00:00Z")
        # 缺 source 的新条目按 packager 处理，同样不覆盖用户绑定
        live2dkit.write_bindings(self.path, {"a": {"modelId": "no_source_choice"}})
        doc = live2dkit.read_bindings(self.path)
        self.assertEqual(doc["bindings"]["a"]["modelId"], "user_choice")

    def test_user_can_override_user_and_packager_can_override_packager(self):
        live2dkit.write_bindings(
            self.path,
            {"a": self.binding("packager_v1", source="packager", bound_at="2026-01-01T00:00:00Z")},
        )
        live2dkit.write_bindings(
            self.path,
            {"a": self.binding("packager_v2", source="packager", bound_at="2026-01-02T00:00:00Z")},
        )
        self.assertEqual(live2dkit.read_bindings(self.path)["bindings"]["a"]["modelId"], "packager_v2")

        live2dkit.write_bindings(
            self.path, {"a": self.binding("user_v1", source="user", bound_at="2026-01-03T00:00:00Z")}
        )
        live2dkit.write_bindings(
            self.path, {"a": self.binding("user_v2", source="user", bound_at="2026-01-04T00:00:00Z")}
        )
        doc = live2dkit.read_bindings(self.path)
        self.assertEqual(doc["bindings"]["a"]["modelId"], "user_v2")
        self.assertEqual(doc["bindings"]["a"]["source"], "user")

    def test_write_bindings_full_doc_merges_not_replaces(self):
        live2dkit.write_bindings(self.path, {"a": self.binding("m_a")})
        live2dkit.write_bindings(
            self.path, {"version": 1, "bindings": {"b": self.binding("m_b")}}
        )
        self.assertEqual(set(live2dkit.read_bindings(self.path)["bindings"]), {"a", "b"})

    def test_corrupt_json_raises_and_is_not_clobbered(self):
        write_text(self.path, "{ not json at all")
        with self.assertRaises(ValueError):
            live2dkit.read_bindings(self.path)
        with self.assertRaises(ValueError):
            live2dkit.write_bindings(self.path, {"a": self.binding("m_a")})
        with open(self.path, "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "{ not json at all")

    def test_bad_structure_raises(self):
        write_text(self.path, json.dumps({"version": 1, "bindings": []}))
        with self.assertRaises(ValueError):
            live2dkit.read_bindings(self.path)
        write_text(self.path, json.dumps({"version": 1, "bindings": {"a": "nope"}}))
        with self.assertRaises(ValueError):
            live2dkit.read_bindings(self.path)
        write_text(self.path, json.dumps(["top-level", "list"]))
        with self.assertRaises(ValueError):
            live2dkit.read_bindings(self.path)

    def test_empty_file_or_bom(self):
        write_text(self.path, "")
        self.assertEqual(live2dkit.read_bindings(self.path), {"version": 1, "bindings": {}})
        write_text(
            self.path,
            json.dumps({"version": 1, "bindings": {"a": self.binding("m_a")}}),
            encoding="utf-8-sig",
        )
        doc = live2dkit.read_bindings(self.path)
        self.assertEqual(doc["bindings"]["a"]["modelId"], "m_a")
        # 再写一次 → 输出无 BOM
        live2dkit.write_bindings(self.path, {"b": self.binding("m_b")})
        with open(self.path, "rb") as handle:
            self.assertTrue(handle.read().startswith(b"{"))

    def test_bad_incoming_types_raise(self):
        with self.assertRaises(TypeError):
            live2dkit.write_bindings(self.path, [])
        with self.assertRaises(TypeError):
            live2dkit.write_bindings(self.path, {1: {"modelId": "m"}})
        with self.assertRaises(TypeError):
            live2dkit.write_bindings(self.path, {"a": "not-a-dict"})

    def test_extra_top_level_keys_preserved(self):
        live2dkit.write_bindings(self.path, {"a": self.binding("m_a")})
        with open(self.path, "r", encoding="utf-8") as handle:
            doc = json.load(handle)
        doc["note"] = "keep-me"
        write_text(self.path, json.dumps(doc, ensure_ascii=False))
        live2dkit.write_bindings(self.path, {"b": self.binding("m_b")})
        doc = live2dkit.read_bindings(self.path)
        self.assertEqual(doc["note"], "keep-me")
        self.assertEqual(set(doc["bindings"]), {"a", "b"})


if __name__ == "__main__":
    unittest.main()
