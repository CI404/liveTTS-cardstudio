# -*- coding: utf-8 -*-
"""卡 v3 打包：report.json、PMX 重排进 pmx/、四个烘焙文件、pmxkit 可选依赖。"""

import json
import os
import shutil
import struct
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
from core import api, constants, pack as pack_mod, pmxlayout, report as report_mod  # noqa: E402


def fake_analysis():
    return {
        "counts": {
            "vertices": 100,
            "triangles": 200,
            "materials": 3,
            "bones": 10,
            "morphs": 5,
            "rigidBodies": 2,
            "joints": 1,
        },
        "textures": {
            "used": 1,
            "loaded": 1,
            "missing": [],
            "converted": 0,
            "bytesBefore": 10,
            "bytesAfter": 10,
            "bytesDecoded": 16384,
            "oversize": [],
        },
        "rig": {
            "version": 1,
            "modelHeight": 20.0,
            "bones": {
                "center": 1,
                "upperBody": 2,
                "neck": 3,
                "head": 4,
                "arm.L": 5,
                "arm.R": 6,
            },
            "confidence": {
                "center": "high",
                "upperBody": "high",
                "neck": "high",
                "head": "high",
                "arm.L": "high",
                "arm.R": "high",
            },
            "unresolved": [],
            "normalizedAmplitudes": {"breath": 0.002},
        },
        "expressions": {
            "version": 1,
            "groups": {"blink": [1], "mouth": [2], "blush": []},
            "types": {"1": "vertex"},
            "confidence": {"blink": "high", "mouth": "high"},
            "unresolved": ["blush"],
        },
        "materials": {
            "version": 1,
            "items": [{"index": 0, "name": "Body", "alpha": 1.0}],
            "hidePatterns": ["shadow"],
            "matchedHidden": 0,
        },
        "idle": {"version": 1, "fps": 30, "loop": True, "durationSec": 4.0,
                 "boneTracks": [], "morphTracks": []},
        "warnings": ["pmxkit warning"],
        "errors": [],
        "texturePaths": ["sourceimages\\body.png"],
        "textureResolved": {},
    }


def fake_pmxkit(analysis=None, boom=False):
    if boom:
        def analyze(_path):
            raise RuntimeError("PmxError: 坏文件")
    else:
        payload = analysis if analysis is not None else fake_analysis()
        analyze = lambda _path: payload  # noqa: E731
    return types.SimpleNamespace(analyze=analyze)


def weighted_pmx(textures, *, vertex_width=2, bone_width=1, weight_type=0):
    """合成 PMX：1 个顶点 / 0 面 / 指定贴图表。

    顶点索引宽（globals[2]）与骨骼索引宽（globals[5]）可以不同，用来回归
    pmxlayout 的权重尺寸表必须用骨骼索引宽（花枪.pmx / 可露凱.pmx 的触发条件）。
    """

    def text(value):
        raw = value.encode("utf-16-le")
        return struct.pack("<i", len(raw)) + raw

    def index(value):
        return int(value).to_bytes(bone_width, "little", signed=True)

    globals_bytes = bytes([0, 0, vertex_width, 1, 1, bone_width, 2, 2])
    parts = [
        b"PMX ",
        struct.pack("<f", 2.0),
        bytes([len(globals_bytes)]),
        globals_bytes,
        text("WeightedModel"),
        text(""),
        text(""),
        text(""),
        struct.pack("<i", 1),  # 顶点数
        struct.pack("<8f", 0, 0, 0, 0, 1, 0, 0, 0),  # 位置(3) + 法线(3) + UV(2)
        bytes([weight_type]),
    ]
    if weight_type == 0:
        parts.append(index(0))
    elif weight_type == 1:
        parts.append(index(0) + index(1) + struct.pack("<f", 0.5))
    elif weight_type in (2, 4):
        parts.append(
            b"".join(index(item) for item in (0, 1, 2, 3))
            + struct.pack("<4f", 0.25, 0.25, 0.25, 0.25)
        )
    elif weight_type == 3:
        parts.append(
            index(0)
            + index(1)
            + struct.pack("<f", 0.5)
            + struct.pack("<9f", *([0.0] * 9))  # C / R0 / R1
        )
    else:
        raise ValueError("不支持的权重类型：%r" % (weight_type,))
    parts.append(struct.pack("<f", 1.0))  # 边缘缩放
    parts.append(struct.pack("<i", 0))  # 面索引数
    parts.append(struct.pack("<i", len(textures)))  # 贴图数
    parts.extend(text(item) for item in textures)
    return b"".join(parts)


class V3PackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)

    def _out(self, name="out.lcard"):
        return os.path.join(self.tmp, name)

    def _zip(self, path):
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            contents = {name: archive.read(name) for name in names}
        return names, contents.__getitem__

    # -- 没有 pmxkit 也能打 ---------------------------------------------------

    def test_pack_pmx_auto_is_v3_without_pmxkit(self):
        source = V.make_v3_source(
            os.path.join(self.tmp, "pmx-src"),
            pmx_textures=("sourceimages\\body.png",),
            disk_textures={"sourceimages\\body.png": "sourceimages/Body.PNG"},
        )
        out = self._out("probe.lcard")
        with mock.patch.object(report_mod, "_load_pmxkit", return_value=None):
            result = api.pack(source, out, meta={"id": "v3probe", "name": "V3Probe"})
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(result["manifest_version"], 3)
        self.assertIsNotNone(result["report_json"])
        names, read = self._zip(out)
        self.assertEqual(names[0], "manifest.json")
        self.assertEqual(
            names,
            [
                "manifest.json",
                "lines.json",
                "persona.txt",
                "pmx/model.pmx",
                "pmx/sourceimages/body.png",
                "report.json",
            ],
        )
        manifest = json.loads(read("manifest.json"))
        self.assertEqual(manifest["version"], 3)
        self.assertEqual(manifest["contents"]["anim"], {"type": "pmx", "model": "pmx/model.pmx"})
        self.assertEqual(manifest["contents"]["persona"], "persona.txt")
        self.assertEqual(manifest["contents"]["lines"], "lines.json")
        payload = json.loads(read("report.json"))
        self.assertEqual(payload["version"], constants.REPORT_VERSION)
        self.assertEqual(
            payload["source"]["sizeBytes"],
            os.path.getsize(os.path.join(source, "model.pmx")),
        )
        self.assertTrue(all(value == 0 for value in payload["counts"].values()))
        self.assertTrue(any("pmxkit 不可用" in item for item in payload["errors"]))
        for key in constants.REPORT_REQUIRED_KEYS:
            self.assertIn(key, payload)
        codes = [item["code"] for item in result["report"]["issues"]]
        self.assertIn("I8001", codes, "没有 --hint-from 的 v3 卡给 I8001 提示")
        self.assertNotIn("E8003", codes)
        self.assertNotIn("E8004", codes)
        # 贴图按 PMX 引用命名（大小写逐字节一致），磁盘实际文件名大小写不同也能找到
        self.assertEqual(read("pmx/sourceimages/body.png"), V.png_header(64, 64))
        # 源目录里的根 PMX / 未引用文件不进卡（只保留卡文件）
        self.assertNotIn("model.pmx", names)
        self.assertNotIn("sourceimages/body.png", names)

    def test_pack_prunes_unreferenced_files_in_pmx_dir(self):
        source = V.make_v3_source(os.path.join(self.tmp, "src"))
        with open(os.path.join(source, "中文未引用.png"), "wb") as handle:
            handle.write(b"x")
        with open(os.path.join(source, "readme.txt"), "w", encoding="utf-8") as handle:
            handle.write("unreferenced")
        out = self._out("prune.lcard")
        with mock.patch.object(report_mod, "_load_pmxkit", return_value=None):
            result = api.pack(source, out, meta={"id": "pruned", "name": "Pruned"})
        self.assertTrue(result["ok"], result.get("error"))
        names, _read = self._zip(out)
        self.assertNotIn("中文未引用.png", names)
        self.assertNotIn("readme.txt", names)

    def test_pack_non_ascii_texture_name_is_allowed_for_v3(self):
        """v3 PMX 卡允许中文贴图名（HANDOFF §1）：条目名与 PMX 引用逐字节一致。"""
        source = V.make_v3_source(
            os.path.join(self.tmp, "cn-src"), pmx_textures=("贴图\\中文.png",)
        )
        out = self._out("cn.lcard")
        with mock.patch.object(report_mod, "_load_pmxkit", return_value=None):
            result = api.pack(source, out, meta={"id": "cn", "name": "CN"})
        self.assertTrue(result["ok"], json.dumps(result.get("source_report"), ensure_ascii=False))
        names, read = self._zip(out)
        self.assertIn("pmx/贴图/中文.png", names)
        self.assertEqual(read("pmx/贴图/中文.png"), V.png_header(64, 64))
        manifest = json.loads(read("manifest.json"))
        self.assertEqual(manifest["contents"]["anim"]["model"], "pmx/model.pmx")
        codes = [item["code"] for item in result["report"]["issues"]]
        self.assertNotIn("W1003", codes, "v3 PMX 卡的中文条目名不再报 W1003")
        self.assertTrue(result["report"]["ok"])

    def test_pack_non_ascii_pmx_filename_is_allowed_for_v3(self):
        source = V.make_v3_source(
            os.path.join(self.tmp, "cn-pmx-src"),
            pmx_rel="模型.pmx",
            pmx_textures=("贴图\\中文.png",),
        )
        out = self._out("cn-pmx.lcard")
        with mock.patch.object(report_mod, "_load_pmxkit", return_value=None):
            result = api.pack(source, out, meta={"id": "cnpmx", "name": "CNPMX"})
        self.assertTrue(result["ok"], json.dumps(result.get("source_report"), ensure_ascii=False))
        names, read = self._zip(out)
        self.assertIn("pmx/模型.pmx", names)
        self.assertIn("pmx/贴图/中文.png", names)
        manifest = json.loads(read("manifest.json"))
        self.assertEqual(manifest["contents"]["anim"]["model"], "pmx/模型.pmx")

    def test_pack_forced_v2_with_non_ascii_is_still_e7002(self):
        """v2 Live2D 卡保持 ASCII 规则（E7002 保留）：model3.json 按文件名引用资源。"""
        source = os.path.join(self.tmp, "mixed-cn-src")
        shutil.copytree(str(H.minimal_src()), source)
        with open(os.path.join(source, "model.pmx"), "wb") as handle:
            handle.write(V.make_fake_pmx(["贴图\\中文.png"]))
        os.makedirs(os.path.join(source, "贴图"))
        with open(os.path.join(source, "贴图", "中文.png"), "wb") as handle:
            handle.write(V.png_header(64, 64))
        out = self._out("mixed-cn-v2.lcard")
        with mock.patch.object(report_mod, "_load_pmxkit", return_value=None):
            result = api.pack(source, out, meta={"id": "mixedcn", "name": "MixedCN"}, fmt="2")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "E7002")
        self.assertIn("非 ASCII", result["error"]["message"])
        self.assertFalse(os.path.exists(out))

    def test_pack_writes_sdef_flag_into_report_json(self):
        source = V.make_v3_source(os.path.join(self.tmp, "sdef-src"))
        analysis = fake_analysis()
        analysis["sdef"] = True
        out = self._out("sdef.lcard")
        with mock.patch.object(report_mod, "_load_pmxkit", return_value=fake_pmxkit(analysis)):
            result = api.pack(source, out, meta={"id": "sdef", "name": "Sdef"})
        self.assertEqual(result["report_json"]["sdef"], True)
        _names, read = self._zip(out)
        self.assertIs(json.loads(read("report.json"))["sdef"], True)
        with mock.patch.object(report_mod, "_load_pmxkit", return_value=None):
            plain = self._out("sdef-plain.lcard")
            result2 = api.pack(source, plain, meta={"id": "sdef2", "name": "Sdef2"})
        self.assertIs(result2["report_json"]["sdef"], False, "pmxkit 缺省时 sdef=false")

    # -- 有 pmxkit：四件烘焙 + report 数值 -------------------------------------

    def test_pack_with_pmxkit_writes_four_bake_files(self):
        source = V.make_v3_source(os.path.join(self.tmp, "pmx-src"))
        out = self._out("baked.lcard")
        with mock.patch.object(report_mod, "_load_pmxkit", return_value=fake_pmxkit()):
            result = api.pack(source, out, meta={"id": "baked", "name": "Baked"})
        self.assertTrue(result["ok"], result.get("error"))
        names, read = self._zip(out)
        for filename in (
            constants.RIG_FILE,
            constants.EXPRESSIONS_FILE,
            constants.MATERIALS_FILE,
            constants.IDLE_FILE,
            constants.REPORT_FILE,
        ):
            self.assertIn(filename, names)
        manifest = json.loads(read("manifest.json"))
        anim = manifest["contents"]["anim"]
        self.assertEqual(anim["rig"], "rig.json")
        self.assertEqual(anim["expressions"], "expressions.json")
        self.assertEqual(anim["materials"], "materials.json")
        self.assertEqual(anim["idleBaked"], "idle.json")
        self.assertNotIn(
            "hide",
            anim,
            "不按启发式自动隐藏材质；hidePatterns 留在 materials.json 等运行时 Phase B 读取，"
            "用户显式 meta.anim.hide 才透传",
        )
        self.assertEqual(json.loads(read("rig.json"))["bones"]["head"], 4)
        self.assertEqual(json.loads(read("idle.json"))["fps"], 30)
        payload = json.loads(read("report.json"))
        self.assertEqual(payload["counts"]["vertices"], 100)
        self.assertEqual(payload["counts"]["triangles"], 200)
        self.assertEqual(payload["textures"]["bytesDecoded"], 16384)
        self.assertEqual(
            payload["coverage"],
            {"keyBones": "6/6", "blink": True, "mouth": True, "blush": False},
        )
        self.assertIn("pmxkit warning", payload["warnings"])
        self.assertEqual(payload["errors"], [])
        self.assertEqual(result["report_json"], payload)
        codes = [item["code"] for item in result["report"]["issues"]]
        self.assertNotIn("E8006", codes, "烘焙文件都在卡里")
        self.assertNotIn("W8001", codes)

    def test_pack_pmxkit_exception_falls_back_to_minimal_report(self):
        source = V.make_v3_source(os.path.join(self.tmp, "pmx-src"))
        out = self._out("badpmx.lcard")
        with mock.patch.object(report_mod, "_load_pmxkit", return_value=fake_pmxkit(boom=True)):
            result = api.pack(source, out, meta={"id": "badpmx", "name": "BadPmx"})
        self.assertTrue(result["ok"], result.get("error"))
        names, read = self._zip(out)
        self.assertNotIn("rig.json", names)
        manifest = json.loads(read("manifest.json"))
        self.assertNotIn("rig", manifest["contents"]["anim"])
        payload = json.loads(read("report.json"))
        self.assertTrue(any("pmxkit.analyze 失败" in item for item in payload["errors"]))
        self.assertEqual(payload["counts"]["vertices"], 0)

    def test_pack_uses_pmxkit_texture_paths_as_fallback(self):
        """本包的最小 PMX 解析失败时，用 pmxkit 的 texturePaths/textureResolved 补复制贴图。"""
        source = os.path.join(self.tmp, "odd-pmx")
        os.makedirs(os.path.join(source, "sourceimages"))
        with open(os.path.join(source, "persona.txt"), "w", encoding="utf-8") as handle:
            handle.write("你是测试角色。")
        with open(os.path.join(source, "lines.json"), "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"lines": [{"key": "hi", "text": "你好"}]}, ensure_ascii=False))
        # 故意写一个我们最小解析器认不出的 PMX 头（pmxkit 分析由 fake 提供）
        with open(os.path.join(source, "model.pmx"), "wb") as handle:
            handle.write(b"PMX \x00\x00\x00\x40")
        tex_path = os.path.join(source, "sourceimages", "body.png")
        with open(tex_path, "wb") as handle:
            handle.write(V.png_header(64, 64))
        analysis = fake_analysis()
        analysis["texturePaths"] = ["sourceimages\\body.png"]
        analysis["textureResolved"] = {"sourceimages\\body.png": os.path.abspath(tex_path)}
        out = self._out("odd.lcard")
        with mock.patch.object(report_mod, "_load_pmxkit", return_value=fake_pmxkit(analysis)):
            result = api.pack(source, out, meta={"id": "odd", "name": "Odd"})
        self.assertTrue(result["ok"], json.dumps(result.get("source_report"), ensure_ascii=False))
        names, _read = self._zip(out)
        self.assertIn("pmx/model.pmx", names)
        self.assertIn("pmx/sourceimages/body.png", names)
        self.assertNotIn("sourceimages/body.png", names)

    # -- 显式 --pmx / 路径一致性 ------------------------------------------------

    def test_pack_explicit_pmx_outside_source(self):
        source = os.path.join(self.tmp, "card-root")
        os.makedirs(source)
        with open(os.path.join(source, "persona.txt"), "w", encoding="utf-8") as handle:
            handle.write("你是测试角色。")
        outside = os.path.join(self.tmp, "model-outside")
        os.makedirs(os.path.join(outside, "tex"))
        with open(os.path.join(outside, "Foo.pmx"), "wb") as handle:
            handle.write(V.make_fake_pmx(["tex\\a.png"]))
        with open(os.path.join(outside, "tex", "a.png"), "wb") as handle:
            handle.write(V.png_header(64, 64))
        pmx_path = os.path.join(outside, "Foo.pmx")
        out = self._out("outside.lcard")
        with mock.patch.object(report_mod, "_load_pmxkit", return_value=None):
            result = api.pack(
                source, out, meta={"id": "outside", "name": "Outside"}, fmt="3", pmx=pmx_path
            )
        self.assertTrue(result["ok"], json.dumps(result.get("source_report"), ensure_ascii=False))
        names, read = self._zip(out)
        self.assertIn("pmx/Foo.pmx", names)
        self.assertIn("pmx/tex/a.png", names)
        self.assertIn("report.json", names)
        manifest = json.loads(read("manifest.json"))
        self.assertEqual(manifest["contents"]["anim"]["model"], "pmx/Foo.pmx")
        payload = json.loads(read("report.json"))
        self.assertEqual(payload["source"]["pmx"], "Foo.pmx")

    def test_pack_missing_explicit_pmx_is_refused_with_e8003(self):
        source = V.make_v3_source(os.path.join(self.tmp, "src"))
        out = self._out("missing-pmx.lcard")
        result = api.pack(source, out, meta={"id": "m", "name": "M"}, fmt="3", pmx="nope.pmx")
        self.assertFalse(result["ok"])
        self.assertTrue(result.get("refused"))
        self.assertIn("E8003", [item["code"] for item in result["source_report"]["issues"]])
        self.assertFalse(os.path.exists(out))

    # -- 版本策略 ---------------------------------------------------------------

    def test_pack_v2_live2d_unchanged(self):
        out = self._out("v2.lcard")
        result = api.pack(str(H.minimal_src()), out, meta={"id": "minimal", "name": "最小测试卡"})
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(result["manifest_version"], 2)
        self.assertIsNone(result["report_json"], "v2 Live2D 卡不写 report.json")
        names, read = self._zip(out)
        self.assertEqual(len(names), 14)
        self.assertNotIn("report.json", names)
        self.assertNotIn("rig.json", names)
        self.assertEqual(json.loads(read("manifest.json"))["version"], 2)

    def test_pack_forced_v3_live2d_source_prunes_live2d_and_writes_hint(self):
        source = os.path.join(self.tmp, "live2d-src")
        shutil.copytree(str(H.minimal_src()), source)
        hint = {
            "names": ["minimal"],
            "motionGroups": ["Idle"],
            "paramSig": "sha1:" + "c" * 40,
            "textureCount": 1,
            "preferredModelId": "minimal",
            "params": ["ParamAngleX"],
            "paramSource": "cdi3",
        }
        out = self._out("minimal-v3.lcard")
        result = api.pack(
            source, out, meta={"id": "minimal", "name": "最小测试卡"}, fmt="3", live2d_hint=hint
        )
        self.assertTrue(result["ok"], result.get("error"))
        names, read = self._zip(out)
        self.assertFalse(any(name.startswith("live2d/") for name in names), "v3 不内嵌 Live2D")
        self.assertIn("report.json", names)
        manifest = json.loads(read("manifest.json"))
        self.assertEqual(manifest["version"], 3)
        self.assertNotIn("avatar", manifest["contents"])
        self.assertEqual(manifest["contents"]["live2dHint"], hint)
        codes = [item["code"] for item in result["report"]["issues"]]
        self.assertNotIn("E3006", codes)
        self.assertNotIn("W3001", codes)
        self.assertNotIn("I8001", codes)
        self.assertNotIn("E8004", codes)

    def test_pack_forced_v2_with_pmx_keeps_avatar_and_anim(self):
        source = os.path.join(self.tmp, "mixed-src")
        shutil.copytree(str(H.minimal_src()), source)
        with open(os.path.join(source, "model.pmx"), "wb") as handle:
            handle.write(V.make_fake_pmx(["tex\\a.png"]))
        os.makedirs(os.path.join(source, "tex"))
        with open(os.path.join(source, "tex", "a.png"), "wb") as handle:
            handle.write(V.png_header(64, 64))
        out = self._out("mixed-v2.lcard")
        with mock.patch.object(report_mod, "_load_pmxkit", return_value=None):
            result = api.pack(
                source, out, meta={"id": "mixed", "name": "Mixed"}, fmt="2"
            )
        self.assertTrue(result["ok"], json.dumps(result.get("source_report"), ensure_ascii=False))
        self.assertEqual(result["manifest_version"], 2)
        names, read = self._zip(out)
        manifest = json.loads(read("manifest.json"))
        self.assertEqual(manifest["version"], 2)
        self.assertEqual(manifest["contents"]["avatar"]["entry"], "live2d/minimal.model3.json")
        self.assertEqual(manifest["contents"]["anim"]["model"], "pmx/model.pmx")
        self.assertTrue(any(name.startswith("live2d/") for name in names), "v2 卡保留 Live2D")
        self.assertIn("pmx/model.pmx", names)
        self.assertIn("pmx/tex/a.png", names)
        self.assertNotIn("model.pmx", names)
        self.assertIn("report.json", names, "有 PMX 的 v2 卡也写自证 report")


class PmxLayoutUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)

    def test_weight_bone_index_width_differs_from_vertex_index_width(self):
        for vertex_width, bone_width in ((2, 1), (4, 2), (1, 2), (4, 1)):
            for weight_type in (0, 1, 2, 3, 4):
                with self.subTest(
                    vertex_width=vertex_width, bone_width=bone_width, weight_type=weight_type
                ):
                    path = os.path.join(
                        self.tmp, "w-%d-%d-%d.pmx" % (vertex_width, bone_width, weight_type)
                    )
                    with open(path, "wb") as handle:
                        handle.write(
                            weighted_pmx(
                                ("贴图\\中文.png",),
                                vertex_width=vertex_width,
                                bone_width=bone_width,
                                weight_type=weight_type,
                            )
                        )
                    self.assertEqual(pmxlayout.pmx_texture_refs(path), ["贴图\\中文.png"])

    def test_real_models_with_mismatched_index_widths(self):
        paths = [
            r"F:\MMD\模型\人物\云堇\花枪.pmx",
            r"F:\MMD\模型\人物\可露凯\可露凱.pmx",
        ]
        present = [path for path in paths if os.path.isfile(path)]
        if not present:
            self.skipTest("真实 PMX 夹具不存在（F:\\MMD\\模型\\人物）")
        for position, path in enumerate(present):
            with self.subTest(path=path):
                source = os.path.join(self.tmp, "real-src-%d" % position)
                os.makedirs(source)
                plan = pmxlayout.plan_pmx(source, pmx=path)
                self.assertTrue(plan["found"])
                self.assertGreater(plan["texture_count"], 0)
                self.assertFalse(
                    any("解析失败" in warning for warning in plan["warnings"]),
                    plan["warnings"],
                )
                self.assertEqual(plan["missing_textures"], [])

    def test_allows_non_ascii_entries_condition(self):
        def manifest(version, anim_type):
            contents = {"anim": {"type": anim_type}} if anim_type else {}
            return {"version": version, "contents": contents}

        for anim_type in ("pmx", "gltf", "image"):
            self.assertTrue(pack_mod._allows_non_ascii_entries(manifest(3, anim_type)))
        self.assertFalse(pack_mod._allows_non_ascii_entries(manifest(2, "pmx")))
        self.assertFalse(pack_mod._allows_non_ascii_entries(manifest(3, "live2d")))
        self.assertFalse(pack_mod._allows_non_ascii_entries(manifest(3, None)))
        self.assertFalse(pack_mod._allows_non_ascii_entries(None))

    def test_unsafe_texture_refs_are_skipped(self):
        source = V.make_v3_source(
            os.path.join(self.tmp, "src"), pmx_textures=("good\\tex.png",)
        )
        with open(os.path.join(source, "model.pmx"), "wb") as handle:
            handle.write(
                V.make_fake_pmx(["../evil.png", "/abs.png", "C:\\x.png", "good\\tex.png"])
            )
        plan = pmxlayout.plan_pmx(source)
        self.assertTrue(plan["found"])
        self.assertIn("pmx/good/tex.png", plan["extra_files"])
        self.assertEqual(len(plan["extra_files"]), 2, "只应有 pmx + 一张安全贴图")
        self.assertEqual(len(plan["warnings"]), 3)
        self.assertTrue(all("不安全" in item for item in plan["warnings"]))
        self.assertEqual(plan["texture_count"], 4)

    def test_missing_texture_is_recorded(self):
        source = os.path.join(self.tmp, "src")
        os.makedirs(source)
        with open(os.path.join(source, "model.pmx"), "wb") as handle:
            handle.write(V.make_fake_pmx(["missing\\a.png"]))
        plan = pmxlayout.plan_pmx(source)
        self.assertEqual(plan["missing_textures"], ["missing\\a.png"])
        self.assertTrue(any("贴图缺失" in item for item in plan["errors"]))
        self.assertEqual(set(plan["extra_files"]), {"pmx/model.pmx"})

    def test_duplicate_refs_are_deduped(self):
        source = V.make_v3_source(
            os.path.join(self.tmp, "src"),
            pmx_textures=("tex\\a.png", "tex\\a.png", "tex/a.png"),
        )
        plan = pmxlayout.plan_pmx(source)
        self.assertEqual(set(plan["extra_files"]), {"pmx/model.pmx", "pmx/tex/a.png"})

    def test_find_pmx_prefers_pmx_dir(self):
        source = os.path.join(self.tmp, "src")
        os.makedirs(os.path.join(source, "pmx"))
        os.makedirs(os.path.join(source, "other"))
        with open(os.path.join(source, "root.pmx"), "wb") as handle:
            handle.write(V.make_fake_pmx([]))
        with open(os.path.join(source, "pmx", "preferred.pmx"), "wb") as handle:
            handle.write(V.make_fake_pmx([]))
        with open(os.path.join(source, "other", "nested.pmx"), "wb") as handle:
            handle.write(V.make_fake_pmx([]))
        self.assertEqual(pmxlayout.find_pmx(source), "pmx/preferred.pmx")

    def test_plan_without_pmx(self):
        source = os.path.join(self.tmp, "empty")
        os.makedirs(source)
        plan = pmxlayout.plan_pmx(source)
        self.assertFalse(plan["found"])
        self.assertFalse(plan["requested"])
        self.assertEqual(plan["anim"], None)
        self.assertEqual(plan["extra_files"], {})


if __name__ == "__main__":
    unittest.main()
