# -*- coding: utf-8 -*-
"""pmxkit 真实模型测试：三张目标卡模型 + ``F:\\MMD\\模型\\人物`` 全部 24 个 PMX（只读）。

夹具不存在时整类 skip（不会修改 F: 盘或 E:\\自研引擎 下任何文件）。
覆盖数据来自 2026-12-14 与自研引擎 mmd-standard.js / mmd-expression.js 的逐模型对拍。
"""

from __future__ import annotations

import json
import math
import sys
import unittest
from pathlib import Path

_CARDSTUDIO = Path(__file__).resolve().parent.parent
if str(_CARDSTUDIO) not in sys.path:
    sys.path.insert(0, str(_CARDSTUDIO))

import pmxkit  # noqa: E402
from pmxkit.morph import NINE_GROUPS  # noqa: E402
from pmxkit.semantic import ALL_SEMANTIC_IDS, KEY_SEMANTICS  # noqa: E402

MODEL_ROOT = Path(r"F:\MMD\模型\人物")

TARGETS = {
    "HK416": Path(r"F:\MMD\模型\人物\HK416_Upload_0127\HK416_V081.pmx"),
    "Clukay": Path(r"F:\MMD\模型\人物\可露凯Q版\Clukay.pmx"),
    "Noelle": Path(r"F:\MMD\模型\人物\Genshin impact Noelle 原神诺艾尔 模型\Noelle.pmx"),
}

KEY11 = (
    "center", "upperBody", "upperBody2", "neck", "head",
    "shoulder.L", "shoulder.R", "arm.L", "arm.R", "leg.L", "leg.R",
)

EXPECTED = {
    "HK416": {
        "counts": {
            "vertices": 53505, "triangles": 62131, "materials": 77, "bones": 292,
            "morphs": 235, "rigidBodies": 150, "joints": 132,
        },
        "key11": {
            "center": 2, "upperBody": 27, "upperBody2": 28, "neck": 29, "head": 30,
            "shoulder.L": 44, "shoulder.R": 80, "arm.L": 46, "arm.R": 82,
            "leg.L": 8, "leg.R": 16,
        },
        "modelHeight": 21.2088,
        "unresolved": [
            "center2", "upperBody3", "hand.L", "hand.R", "mouth", "jaw",
            "breast2.L", "breast2.R", "hair", "hairFront", "hairSide.L",
            "hairSide.R", "hairBack", "ahoge", "skirtFront", "skirtBack",
        ],
        "conf_counts": {"high": 105, "medium": 1, "low": 2},
        "groups": {
            "blink": [2, 0, 3, 1, 4, 5],
            "mouth": [120, 85, 86, 91, 87, 88, 89, 144, 102, 118, 119, 131, 132, 133, 139],
            "blush": [212, 213, 214],
            "smile": [5, 97, 108, 142, 185, 49, 50, 158, 160],
            "angry": [7, 178, 179, 180, 45, 46, 51, 52],
            "sad": [19, 26, 176, 177, 182, 200, 201, 159, 161],
            "tear": [224, 225, 226, 227, 228, 229, 230, 231, 222, 223],
            "sweat": [218],
            "shadow": [42, 43, 44],
        },
        "expr_confidence": {
            "blink": "high", "mouth": "high", "blush": "medium", "smile": "high",
            "angry": "high", "sad": "high", "tear": "high", "sweat": "high",
            "shadow": "medium",
        },
        "expr_unresolved": [],
        "types_count": 63,
        "textures": {
            "used": 15, "loaded": 15, "missing": [], "converted": 0,
            "bytesBefore": 25732946, "bytesAfter": 25732946,
            "bytesDecoded": 427889260,
            "oversize": [
                {"path": "sourceimages\\face_hk416.png", "w": 4096, "h": 4096},
                {"path": "sourceimages\\body_hk416.png", "w": 4096, "h": 4096},
                {"path": "sourceimages\\hair_hk416.png", "w": 4096, "h": 4096},
                {"path": "sourceimages\\Jacket_R_HK416.png", "w": 4096, "h": 4096},
                {"path": "sourceimages\\Jacket_L_HK416.png", "w": 4096, "h": 4096},
            ],
        },
        "hidden": [(10, "Tongue_BEEEEE_mtr", 0.0)],
        "transparent": [(62, "Hair_Shadow_mtr", 0.4), (63, "Eye_Shadow_mtr", 0.6)],
        "hide": (["shadow"], 2),
        "texture_path_0": ("sourceimages\\pupil_hk416.png", "Pupil_HK416.png"),
        "warn_count": 11,
        "warn_contains": [
            "[rig] 低置信度骨映射 mouth", "[rig] 低置信度骨映射 jaw",
            "4096 > 2048", "大小写不一致", "超过 128 MB 预算",
            "Hair_Shadow_mtr alpha=0.4", "Eye_Shadow_mtr alpha=0.6",
        ],
    },
    "Clukay": {
        "counts": {
            "vertices": 11422, "triangles": 13416, "materials": 47, "bones": 472,
            "morphs": 53, "rigidBodies": 346, "joints": 596,
        },
        "key11": {
            "center": 2, "upperBody": 6, "upperBody2": 7, "neck": 8, "head": 9,
            "shoulder.L": 27, "shoulder.R": 42, "arm.L": 29, "arm.R": 44,
            "leg.L": 11, "leg.R": 16,
        },
        "modelHeight": 10.0601,
        "unresolved": [
            "center2", "upperBody3", "hand.L", "hand.R", "toe.L", "toe.R",
            "eyeTarget.L", "eyeTarget.R", "mouth", "jaw", "breast2.L", "breast2.R",
            "breastTip.L", "breastTip.R", "hips.L", "hips.R", "hairSide.L",
            "hairSide.R", "hairBack", "ahoge", "skirtFront", "skirtBack",
            "waistCancel.L", "waistCancel.R",
        ],
        "conf_counts": {"high": 95, "medium": 3, "low": 0},
        "groups": {
            "blink": [9, 10, 13, 11, 14],
            "mouth": [16, 18, 20, 17, 19, 1],
            "blush": [], "smile": [12, 15], "angry": [22, 8], "sad": [3, 23],
            "tear": [], "sweat": [7], "shadow": [],
        },
        "expr_confidence": {
            "blink": "high", "mouth": "high", "smile": "high",
            "angry": "high", "sad": "high", "sweat": "high",
        },
        "expr_unresolved": ["blush", "tear", "shadow"],
        "types_count": 18,
        "textures": {
            "used": 2, "loaded": 2, "missing": [], "converted": 0,
            "bytesBefore": 2227674, "bytesAfter": 2227674,
            "bytesDecoded": 20971520, "oversize": [],
        },
        "hidden": [],
        "transparent": [],
        "hide": ([], 0),
        "texture_path_0": ("Clukay_head.png", "Clukay_head.png"),
        "warn_count": 1,
        "warn_contains": ["blush 未解析"],
    },
    "Noelle": {
        "counts": {
            "vertices": 19040, "triangles": 22778, "materials": 28, "bones": 329,
            "morphs": 49, "rigidBodies": 235, "joints": 357,
        },
        "key11": {
            "center": 1, "upperBody": 10, "upperBody2": 11, "neck": 13, "head": 14,
            "shoulder.L": 34, "shoulder.R": 16, "arm.L": 36, "arm.R": 18,
            "leg.L": 61, "leg.R": 57,
        },
        "modelHeight": 18.7938,
        "unresolved": [
            "center2", "upperBody3", "eyeTarget.L", "eyeTarget.R", "mouth", "jaw",
            "breast.R", "breast2.L", "breast2.R", "hips.L", "hips.R", "hair",
            "hairFront", "hairSide.L", "hairSide.R", "hairBack", "ahoge",
            "skirtFront", "skirtBack", "waistCancel.L", "waistCancel.R", "viewControl",
        ],
        "conf_counts": {"high": 98, "medium": 2, "low": 2},
        "groups": {
            "blink": [0, 2, 4, 3, 5, 1, 6, 7],
            "mouth": [28, 29, 30, 31, 32, 33, 34, 35, 36, 39, 40, 43, 44],
            "blush": [45], "smile": [1, 23, 37, 38, 41], "angry": [11, 12, 24],
            "sad": [9, 22, 42], "tear": [], "sweat": [], "shadow": [],
        },
        "expr_confidence": {
            "blink": "high", "mouth": "high", "blush": "high",
            "smile": "high", "angry": "high", "sad": "high",
        },
        "expr_unresolved": ["tear", "sweat", "shadow"],
        "types_count": 32,
        "textures": {
            "used": 5, "loaded": 5, "missing": [], "converted": 0,
            "bytesBefore": 3211940, "bytesAfter": 3211940,
            "bytesDecoded": 72687908, "oversize": [],
        },
        "hidden": [],
        "transparent": [],
        "hide": ([], 0),
        "texture_path_0": ("tex\\头发.png", "头发.png"),
        "warn_count": 2,
        "warn_contains": ["[rig] 低置信度骨映射 mouth", "[rig] 低置信度骨映射 jaw"],
    },
}


def _check_idle(test, idle, height):
    test.assertEqual(idle["version"], 1)
    test.assertEqual(idle["fps"], 30)
    test.assertEqual(idle["durationSec"], 4.0)
    test.assertTrue(idle["loop"])
    test.assertTrue(idle["firstFrameClosesLoop"])
    pairs = {(t["bone"], t["channel"]) for t in idle["boneTracks"]}
    for need in (
        ("center", "translation"), ("center", "rotation"),
        ("upperBody", "translation"), ("upperBody", "rotation"),
        ("head", "translation"), ("head", "rotation"),
    ):
        test.assertIn(need, pairs)
    for track in idle["boneTracks"]:
        keys = track["keys"]
        test.assertEqual(keys[0][0], 0.0)
        test.assertEqual(keys[-1][0], 4.0)
        test.assertEqual(len(keys), 121)
        for a, b in zip(keys[0][1:], keys[-1][1:]):
            test.assertLess(abs(a - b), 1e-3, track)
        times = [k[0] for k in keys]
        test.assertEqual(times, sorted(times))
        if track["channel"] == "rotation":
            for key in keys:
                q = key[1:]
                test.assertAlmostEqual(math.sqrt(sum(v * v for v in q)), 1.0, places=5)
    center_t = next(t for t in idle["boneTracks"] if t["bone"] == "center" and t["channel"] == "translation")
    test.assertAlmostEqual(max(abs(k[1]) for k in center_t["keys"]), 0.0035 * height, places=4)
    test.assertAlmostEqual(max(abs(k[2]) for k in center_t["keys"]), 0.002 * height, places=4)
    head_t = next(t for t in idle["boneTracks"] if t["bone"] == "head" and t["channel"] == "translation")
    test.assertAlmostEqual(max(abs(k[2]) for k in head_t["keys"]), 0.001 * height, places=4)
    test.assertTrue(idle["morphTracks"])
    blink = idle["morphTracks"][0]
    test.assertEqual(blink["morph"], "blink")
    test.assertEqual(blink["keys"][0], [0.0, 0.0])
    test.assertEqual(blink["keys"][-1], [4.0, 0.0])
    test.assertTrue(any(k[1] == 1.0 for k in blink["keys"]))


def _check_rig_invariants(test, result, require_key6=True):
    counts = result["counts"]
    rig = result["rig"]
    test.assertEqual(rig["version"], 1)
    test.assertEqual(list(rig["bones"].keys()), list(ALL_SEMANTIC_IDS))
    test.assertEqual(len(rig["bones"]), 122)
    test.assertEqual(rig["normalizedAmplitudes"], {"breath": 0.002, "sway": 0.0035, "headBob": 0.001})
    test.assertGreater(rig["modelHeight"], 0)
    test.assertEqual(
        rig["unresolved"],
        [sem for sem in ALL_SEMANTIC_IDS if rig["bones"][sem] < 0],
    )
    for sem_id, index in rig["bones"].items():
        test.assertIn(index, (-1,) + tuple(range(counts["bones"])))
        if index >= 0:
            test.assertIn(sem_id, rig["confidence"])
            test.assertIn(rig["confidence"][sem_id], ("high", "medium", "low"))
        if sem_id in rig["confidence"] and rig["confidence"][sem_id] == "low":
            test.assertEqual(index, -1, sem_id)
            test.assertIn(sem_id, rig["unresolved"])
    for sem_id, tier in rig["confidence"].items():
        test.assertIn(tier, ("high", "medium", "low"))
    if require_key6:
        for sem_id in KEY_SEMANTICS:
            test.assertGreaterEqual(rig["bones"][sem_id], 0, sem_id)


def _check_expressions_invariants(test, result):
    exp = result["expressions"]
    test.assertEqual(exp["version"], 1)
    test.assertEqual(tuple(exp["groups"].keys()), NINE_GROUPS)
    test.assertEqual(exp["types"], {str(k): v for k, v in exp["types"].items()})
    for group, indices in exp["groups"].items():
        test.assertIsInstance(indices, list)
        test.assertEqual(len(indices), len(set(indices)), f"{group} 有重复下标")
        for info in indices:
            test.assertTrue(0 <= info < result["counts"]["morphs"], f"{group}: {info}")
            test.assertIn(str(info), exp["types"])
            test.assertIn(
                exp["types"][str(info)],
                ("group", "vertex", "bone", "uv", "uv1", "uv2", "uv3", "uv4", "material", "flip", "impulse"),
            )
    test.assertEqual(
        exp["unresolved"],
        [g for g in NINE_GROUPS if not exp["groups"][g]],
    )
    for group in NINE_GROUPS:
        if exp["groups"][group]:
            test.assertIn(group, exp["confidence"])
            test.assertIn(exp["confidence"][group], ("high", "medium", "low"))
        else:
            test.assertNotIn(group, exp["confidence"])


def _check_materials_invariants(test, result):
    mats = result["materials"]
    test.assertEqual(mats["version"], 1)
    test.assertEqual(len(mats["items"]), result["counts"]["materials"])
    test.assertEqual([i["index"] for i in mats["items"]], list(range(result["counts"]["materials"])))
    for item in mats["items"]:
        test.assertIsInstance(item["name"], str)
        test.assertTrue(0.0 <= item["alpha"] <= 1.0)
        test.assertIn(item["depthHint"], ("opaque", "transparent"))
        hidden = item["alpha"] <= 0.004
        test.assertEqual(item["hiddenByDefault"], hidden, item)
        if hidden:
            test.assertEqual(item.get("reason"), "alpha<=0.004")
            test.assertFalse(item["transparent"])
            test.assertEqual(item["depthHint"], "opaque")
        else:
            test.assertNotIn("reason", item)
            test.assertEqual(item["depthHint"], "transparent" if item["transparent"] else "opaque")
    test.assertIsInstance(mats["hidePatterns"], list)
    test.assertIsInstance(mats["matchedHidden"], int)
    test.assertGreaterEqual(mats["matchedHidden"], 0)


@unittest.skipUnless(all(p.is_file() for p in TARGETS.values()), "真实 PMX 夹具不存在（F:\\MMD\\模型\\人物）")
class TargetModelTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.results = {name: pmxkit.analyze(path) for name, path in TARGETS.items()}

    def test_counts(self):
        for name, expected in EXPECTED.items():
            with self.subTest(model=name):
                self.assertEqual(self.results[name]["counts"], expected["counts"])

    def test_rig(self):
        for name, expected in EXPECTED.items():
            with self.subTest(model=name):
                result = self.results[name]
                rig = result["rig"]
                _check_rig_invariants(self, result)
                for sem_id in KEY11:
                    self.assertEqual(rig["bones"][sem_id], expected["key11"][sem_id], f"{name}.{sem_id}")
                for sem_id in KEY_SEMANTICS:
                    self.assertEqual(rig["confidence"][sem_id], "high", f"{name}.{sem_id}")
                self.assertAlmostEqual(rig["modelHeight"], expected["modelHeight"], places=4)
                self.assertEqual(rig["unresolved"], expected["unresolved"])
                counts = {"high": 0, "medium": 0, "low": 0}
                for tier in rig["confidence"].values():
                    counts[tier] += 1
                self.assertEqual(counts, expected["conf_counts"])
                if expected["conf_counts"]["low"]:
                    self.assertTrue(any("低置信度骨映射" in w for w in result["warnings"]))

    def test_expressions(self):
        for name, expected in EXPECTED.items():
            with self.subTest(model=name):
                result = self.results[name]
                exp = result["expressions"]
                _check_expressions_invariants(self, result)
                self.assertEqual(exp["groups"], expected["groups"])
                self.assertEqual(exp["confidence"], expected["expr_confidence"])
                self.assertEqual(exp["unresolved"], expected["expr_unresolved"])
                self.assertEqual(len(exp["types"]), expected["types_count"])
        # 具体类型与首选顺序（引擎口径：blink 家族合并 wink，mouth 家族合并元音）
        hk = self.results["HK416"]["expressions"]
        self.assertEqual(hk["types"]["2"], "group")
        self.assertEqual(hk["types"]["212"], "vertex")
        cl = self.results["Clukay"]["expressions"]
        self.assertEqual(cl["types"]["9"], "vertex")
        self.assertEqual(cl["types"]["16"], "vertex")
        no = self.results["Noelle"]["expressions"]
        self.assertEqual(no["types"]["0"], "group")
        self.assertEqual(no["types"]["45"], "vertex")

    def test_textures(self):
        for name, expected in EXPECTED.items():
            with self.subTest(model=name):
                result = self.results[name]
                self.assertEqual(result["textures"], expected["textures"])
                result_paths = result["texturePaths"]
                self.assertEqual(len(result_paths), expected["textures"]["used"])
                self.assertEqual(len(result["textureResolved"]), expected["textures"]["loaded"])
                for resolved in result["textureResolved"].values():
                    self.assertTrue(Path(resolved).is_file())
                raw, disk_name = expected["texture_path_0"]
                self.assertEqual(result_paths[0], raw)
                self.assertEqual(Path(result["textureResolved"][raw]).name, disk_name)
        hk = self.results["HK416"]
        self.assertTrue(any("大小写不一致" in w for w in hk["warnings"]))
        self.assertTrue(any("超过 128 MB 预算" in w for w in hk["warnings"]))

    def test_materials(self):
        for name, expected in EXPECTED.items():
            with self.subTest(model=name):
                result = self.results[name]
                mats = result["materials"]
                _check_materials_invariants(self, result)
                hidden = [
                    (i["index"], i["name"], i["alpha"])
                    for i in mats["items"] if i["hiddenByDefault"]
                ]
                transparent = [
                    (i["index"], i["name"], round(i["alpha"], 1))
                    for i in mats["items"] if i["transparent"]
                ]
                self.assertEqual(hidden, expected["hidden"])
                self.assertEqual(transparent, expected["transparent"])
                self.assertEqual((mats["hidePatterns"], mats["matchedHidden"]), expected["hide"])
                self.assertFalse(any("fallbackColor" in i for i in mats["items"]))
        hk_items = {i["index"]: i for i in self.results["HK416"]["materials"]["items"]}
        self.assertEqual(hk_items[62]["depthHint"], "transparent")
        self.assertAlmostEqual(hk_items[62]["alpha"], 0.4, places=5)
        self.assertAlmostEqual(hk_items[63]["alpha"], 0.6, places=5)
        self.assertEqual(hk_items[10]["reason"], "alpha<=0.004")

    def test_idle(self):
        for name in TARGETS:
            with self.subTest(model=name):
                result = self.results[name]
                _check_idle(self, result["idle"], result["rig"]["modelHeight"])

    def test_warnings_and_errors(self):
        for name, expected in EXPECTED.items():
            with self.subTest(model=name):
                result = self.results[name]
                self.assertEqual(result["errors"], [])
                self.assertEqual(len(result["warnings"]), expected["warn_count"], result["warnings"])
                for fragment in expected["warn_contains"]:
                    self.assertTrue(
                        any(fragment in w for w in result["warnings"]),
                        f"{name} 缺少告警片段 {fragment!r}: {result['warnings']}",
                    )
        # 三张卡的表达式告警：只有 Clukay 缺 blush
        self.assertEqual(self.results["HK416"]["expressions"]["unresolved"], [])
        self.assertIn("blush", self.results["Clukay"]["expressions"]["unresolved"])
        self.assertIn("tear", self.results["Noelle"]["expressions"]["unresolved"])

    def test_list_textures_and_texture_files_helpers(self):
        p = TARGETS["HK416"]
        paths = pmxkit.list_textures(p)
        self.assertEqual(paths, self.results["HK416"]["texturePaths"])
        files = pmxkit.texture_files(p)
        self.assertEqual(files, self.results["HK416"]["textureResolved"])
        self.assertEqual(Path(files[paths[0]]).name, "Pupil_HK416.png")

    def test_json_serializable(self):
        for name, result in self.results.items():
            with self.subTest(model=name):
                text = json.dumps(result, ensure_ascii=False, allow_nan=False)
                self.assertGreater(len(text), 1000)
                parsed = json.loads(text)
                self.assertEqual(parsed["counts"], result["counts"])


@unittest.skipUnless(MODEL_ROOT.is_dir(), "真实 PMX 目录不存在（F:\\MMD\\模型\\人物）")
class BatchCoverageTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.files = sorted(MODEL_ROOT.rglob("*.pmx"))
        cls.records = []
        for path in cls.files:
            rel = str(path.relative_to(MODEL_ROOT))
            try:
                result = pmxkit.analyze(path)
                cls.records.append({"file": rel, "ok": True, "result": result})
            except pmxkit.PmxError as exc:
                cls.records.append({"file": rel, "ok": False, "error": str(exc)})
        cls.parsed = [r for r in cls.records if r["ok"]]
        cls.failed = [r for r in cls.records if not r["ok"]]
        cls.characters = [r for r in cls.parsed if r["result"]["counts"]["bones"] >= 20]
        cls.props = [r for r in cls.parsed if r["result"]["counts"]["bones"] < 20]

    def test_corpus_size_and_parse_failures(self):
        self.assertEqual(len(self.files), 24)
        self.assertEqual(len(self.parsed), 22)
        self.assertEqual(len(self.failed), 2)
        failed_names = sorted(r["file"].rsplit("\\", 1)[-1] for r in self.failed)
        self.assertEqual(failed_names, ["ボサ髪.pmx", "克劳迪娅.pmx"])
        for rec in self.failed:
            self.assertIn("[pmx]", rec["error"])

    def test_characters_and_props(self):
        self.assertEqual(len(self.characters), 19)
        self.assertEqual(len(self.props), 3)
        prop_names = sorted(r["file"].rsplit("\\", 1)[-1] for r in self.props)
        self.assertEqual(prop_names, ["Props.pmx", "Sword.pmx", "花枪.pmx"])

    def test_key_bones_and_coverage(self):
        key_total = 0
        key_hits = 0
        key11_total = 0
        key11_hits = 0
        for rec in self.characters:
            result = rec["result"]
            rig = result["rig"]
            self.assertGreaterEqual(result["counts"]["bones"], 20, rec["file"])
            for sem_id in KEY_SEMANTICS:
                key_total += 1
                if rig["bones"].get(sem_id, -1) >= 0:
                    key_hits += 1
            for sem_id in KEY11:
                key11_total += 1
                if rig["bones"].get(sem_id, -1) >= 0:
                    key11_hits += 1
            self.assertEqual(
                sum(1 for sem_id in KEY_SEMANTICS if rig["bones"].get(sem_id, -1) >= 0),
                6,
                rec["file"],
            )
        self.assertEqual((key_hits, key_total), (114, 114))
        self.assertEqual((key11_hits, key11_total), (209, 209))
        # 全部 22 个可解析模型（含道具）的 rig 不变量（道具不做关键骨要求）
        for rec in self.parsed:
            _check_rig_invariants(
                self, rec["result"], require_key6=rec["result"]["counts"]["bones"] >= 20
            )

    def test_blink_mouth_blush(self):
        blink = [r for r in self.characters if r["result"]["expressions"]["groups"]["blink"]]
        mouth = [r for r in self.characters if r["result"]["expressions"]["groups"]["mouth"]]
        blush = [r for r in self.characters if r["result"]["expressions"]["groups"]["blush"]]
        self.assertEqual(len(blink), 19)
        self.assertEqual(len(mouth), 19)
        self.assertEqual(len(blush), 15)
        missing_blush = sorted(
            r["file"].rsplit("\\", 1)[-1] for r in self.characters
            if not r["result"]["expressions"]["groups"]["blush"]
        )
        self.assertEqual(missing_blush, ["Clukay.pmx", "ちびW.pmx", "可露凱.pmx", "砂糖.pmx"])
        self.assertTrue(any(
            "blush" in w
            for r in self.characters
            if r["file"].endswith("Clukay.pmx")
            for w in r["result"]["warnings"]
        ))

    def test_all_parsed_invariants(self):
        for rec in self.parsed:
            result = rec["result"]
            _check_expressions_invariants(self, result)
            _check_materials_invariants(self, result)
            _check_idle(self, result["idle"], result["rig"]["modelHeight"])
            tex = result["textures"]
            self.assertEqual(tex["used"], len(result["texturePaths"]))
            self.assertEqual(tex["loaded"] + len(tex["missing"]), tex["used"])
            self.assertEqual(tex["loaded"], len(result["textureResolved"]))
            self.assertEqual(tex["bytesAfter"], tex["bytesBefore"])
            self.assertEqual(tex["converted"], 0)
            self.assertGreater(tex["bytesDecoded"], 0)
            self.assertEqual(result["errors"], [])
            # 贴图预算告警与 bytesDecoded 一致
            over_budget = any("128 MB 预算" in w for w in result["warnings"])
            self.assertEqual(over_budget, tex["bytesDecoded"] > 128 * 1024 * 1024, rec["file"])

    def test_tga_dds_warnings(self):
        by_name = {r["file"].rsplit("\\", 1)[-1]: r["result"] for r in self.parsed}
        self.assertTrue(any("TGA" in w for w in by_name["TDA Snowflake Haku.Pmx"]["warnings"]))
        self.assertTrue(any("DDS" in w for w in by_name["司令琴里.pmx"]["warnings"]))
        dds_mats = [
            i["index"] for i in by_name["司令琴里.pmx"]["materials"]["items"]
            if "fallbackColor" in i
        ]
        self.assertTrue(dds_mats)
        # DDS 不解析：不能把未知尺寸计入 bytesDecoded（口径见 README）
        self.assertGreater(by_name["司令琴里.pmx"]["textures"]["bytesDecoded"], 0)


if __name__ == "__main__":
    unittest.main()
