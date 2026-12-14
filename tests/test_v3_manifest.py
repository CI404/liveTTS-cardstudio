# -*- coding: utf-8 -*-
"""卡 v3 manifest：归一化 / 版本选择 / build_manifest_info（HANDOFF §12.2、ALIGN D1/D4）。"""

import json
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _path in (_ROOT, _HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import _helpers as H  # noqa: E402
import _v3_helpers as V  # noqa: E402
from core import api, constants, manifest, pmxlayout  # noqa: E402


def full_v3_manifest():
    return {
        "format": "lcard",
        "version": 3,
        "id": "hk416",
        "name": "HK416",
        "subtitle": "3D",
        "author": "tester",
        "createdAt": V.CREATED_AT,
        "contents": {
            "persona": "persona.txt",
            "voice": {"dir": "vits", "sampleRate": 22050},
            "lines": "vits/lines.json",
            "anim": {
                "type": "pmx",
                "model": "pmx/x.pmx",
                "motion": "pmx/motion/wave.vmd",
                "idle": "pmx/motion/breathe.vmd",
                "rig": "rig.json",
                "expressions": "expressions.json",
                "materials": "materials.json",
                "idleBaked": "idle.json",
                "expressionsMap": {"blush": "照れ"},
                "hide": ["shadow", "輪郭"],
            },
            "live2dHint": {
                "names": ["HK416", "HK416_Upload", "416"],
                "motionGroups": ["TapHead", "TapBody", "Idle"],
                "paramSig": "sha1:" + "a" * 40,
                "textureCount": 2,
                "preferredModelId": "hk416_full",
                "params": ["ParamAngleX", "ParamAngleY"],
                "paramSource": "cdi3",
            },
        },
    }


class V3NormalizeTests(unittest.TestCase):
    def test_v3_anim_and_hint_are_normalized(self):
        normalized = manifest.normalize(full_v3_manifest())
        self.assertEqual(normalized["version"], 3)
        self.assertEqual(normalized["source_version"], 3)
        contents = normalized["contents"]
        anim = contents["anim"]
        self.assertTrue(anim["present"])
        self.assertEqual(anim["type"], "pmx")
        self.assertEqual(anim["model"], "pmx/x.pmx")
        self.assertEqual(anim["motion"], "pmx/motion/wave.vmd")
        self.assertEqual(anim["idle"], "pmx/motion/breathe.vmd")
        self.assertEqual(anim["rig"], "rig.json")
        self.assertEqual(anim["expressions"], "expressions.json")
        self.assertEqual(anim["materials"], "materials.json")
        self.assertEqual(anim["idleBaked"], "idle.json")
        self.assertEqual(anim["expressionsMap"], {"blush": "照れ"})
        self.assertEqual(anim["hide"], ["shadow", "輪郭"])
        hint = contents["live2dHint"]
        self.assertTrue(hint["present"])
        self.assertEqual(hint["names"], ["HK416", "HK416_Upload", "416"])
        self.assertEqual(hint["motionGroups"], ["TapHead", "TapBody", "Idle"])
        self.assertEqual(hint["paramSig"], "sha1:" + "a" * 40)
        self.assertEqual(hint["textureCount"], 2)
        self.assertEqual(hint["preferredModelId"], "hk416_full")
        self.assertEqual(hint["params"], ["ParamAngleX", "ParamAngleY"])
        self.assertEqual(hint["paramSource"], "cdi3")
        # voice / persona / lines 与 v2 同一套规则
        self.assertTrue(contents["voice"]["present"])
        self.assertEqual(contents["voice"]["dir"], "vits")
        self.assertEqual(contents["persona"], "persona.txt")
        self.assertEqual(contents["lines"], "vits/lines.json")
        self.assertFalse(contents["avatar"]["present"])

    def test_v3_missing_anim_and_hint_default_to_absent(self):
        raw = {
            "format": "lcard",
            "version": 3,
            "id": "voiceonly",
            "name": "纯语音",
            "contents": {"persona": "persona.txt"},
        }
        normalized = manifest.normalize(raw)
        self.assertEqual(normalized["version"], 3)
        self.assertFalse(normalized["contents"]["anim"]["present"])
        self.assertFalse(normalized["contents"]["live2dHint"]["present"])
        self.assertEqual(normalized["contents"]["anim"]["model"], "")
        self.assertEqual(normalized["contents"]["live2dHint"]["names"], [])

    def test_non_dict_anim_and_hint_are_tolerated(self):
        raw = {
            "format": "lcard",
            "version": 3,
            "id": "x",
            "name": "x",
            "contents": {"anim": "pmx/x.pmx", "live2dHint": ["HK416"]},
        }
        normalized = manifest.normalize(raw)
        anim = normalized["contents"]["anim"]
        self.assertTrue(anim["present"], "anim 块存在但不是对象：交给 E8002 报")
        self.assertEqual(anim["type"], "")
        self.assertFalse(
            normalized["contents"]["live2dHint"]["present"],
            "live2dHint 非对象 = 没有可用 hint（I8001）",
        )

    def test_anim_bad_field_types_are_dropped(self):
        raw = V.v3_baseline_manifest(
            anim={
                "type": "pmx",
                "model": 123,
                "hide": ["shadow", 5],
                "expressionsMap": {"blush": "照れ", "bad": 1},
            }
        )
        anim = manifest.normalize(raw)["contents"]["anim"]
        self.assertEqual(anim["model"], "")
        self.assertEqual(anim["hide"], ["shadow"])
        self.assertEqual(anim["expressionsMap"], {"blush": "照れ"})

    def test_v1_v2_normalization_unchanged(self):
        v2 = manifest.normalize(H.default_manifest())
        self.assertEqual(v2["version"], 2)
        self.assertEqual(v2["source_version"], 2)
        self.assertFalse(v2["contents"]["anim"]["present"])
        self.assertFalse(v2["contents"]["live2dHint"]["present"])
        v1 = manifest.normalize(
            {
                "format": "lcard",
                "version": 1,
                "id": "old",
                "name": "old",
                "contents": {"live2d": {"entry": "live2d/x.model3.json"}, "persona": "persona.txt"},
            }
        )
        self.assertEqual(v1["version"], 2)
        self.assertEqual(v1["source_version"], 1)
        self.assertTrue(v1["contents"]["avatar"]["present"])

    def test_v2_with_contents_anim_is_recognized(self):
        """2026-12-12 起的 v2 PMX 卡（如 _cards/hk416pmxs.lcard）带 contents.anim。"""
        raw = {
            "format": "lcard",
            "version": 2,
            "id": "pmxcard",
            "name": "v2 PMX",
            "contents": {"anim": {"type": "pmx", "model": "pmx/x.pmx"}},
        }
        normalized = manifest.normalize(raw)
        self.assertEqual(normalized["version"], 2)
        self.assertTrue(normalized["contents"]["anim"]["present"])
        self.assertEqual(normalized["contents"]["anim"]["model"], "pmx/x.pmx")

    def test_unknown_version_4_normalizes_to_v3(self):
        raw = V.v3_baseline_manifest()
        raw["version"] = 4
        normalized = manifest.normalize(raw)
        self.assertEqual(normalized["source_version"], 4)
        self.assertEqual(normalized["version"], 3)


class FormatSelectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)

    def _minimal_info(self, **kwargs):
        return manifest.build_manifest_info(str(H.minimal_src()), None, **kwargs)

    def _pmx_source(self, name="pmx-src"):
        return V.make_v3_source(os.path.join(self.tmp, name))

    def test_resolve_format(self):
        self.assertEqual(manifest.resolve_format(None), "auto")
        self.assertEqual(manifest.resolve_format(""), "auto")
        self.assertEqual(manifest.resolve_format("auto"), "auto")
        self.assertEqual(manifest.resolve_format("2"), "2")
        self.assertEqual(manifest.resolve_format(3), "3")
        self.assertEqual(manifest.resolve_format("v3"), "3")
        self.assertEqual(manifest.resolve_format("V2"), "2")
        for bad in ("1", "4", "zip", True, [], 2.5):
            with self.assertRaises(ValueError):
                manifest.resolve_format(bad)

    def test_auto_live2d_source_writes_v2(self):
        info = self._minimal_info()
        built = info["manifest"]
        self.assertEqual(built["version"], 2)
        self.assertEqual(info["version"], 2)
        self.assertEqual(built["contents"]["avatar"]["entry"], "live2d/minimal.model3.json")
        self.assertNotIn("anim", built["contents"])
        self.assertNotIn("live2dHint", built["contents"])
        self.assertEqual(info["extra_files"], {})
        self.assertEqual(info["prune_prefixes"], [])

    def test_auto_pmx_source_writes_v3(self):
        source = self._pmx_source()
        info = manifest.build_manifest_info(source, {"id": "pmxcard", "name": "PMX"})
        built = info["manifest"]
        self.assertEqual(built["version"], 3)
        self.assertEqual(built["contents"]["anim"]["type"], "pmx")
        self.assertEqual(built["contents"]["anim"]["model"], "pmx/model.pmx")
        self.assertEqual(built["contents"]["persona"], "persona.txt")
        self.assertEqual(built["contents"]["lines"], "lines.json")
        self.assertNotIn("avatar", built["contents"])
        # 打包重排预演：PMX 与贴图映射到卡内 pmx/ 路径
        self.assertIn("pmx/model.pmx", info["extra_files"])
        self.assertIn("pmx/sourceimages/body.png", info["extra_files"])
        self.assertTrue(os.path.isfile(info["extra_files"]["pmx/sourceimages/body.png"]))
        # 贴图条目名按 PMX 引用（反斜杠 → 斜杠）
        self.assertNotIn("pmx/sourceimages\\body.png", info["extra_files"])

    def test_forced_formats(self):
        info2 = self._minimal_info(fmt="2")
        self.assertEqual(info2["manifest"]["version"], 2)
        info3 = self._minimal_info(fmt="3")
        self.assertEqual(info3["manifest"]["version"], 3)
        self.assertNotIn("avatar", info3["manifest"]["contents"])
        self.assertEqual(info3["prune_prefixes"], ["live2d/"], "v3 不内嵌 Live2D 模型文件")

        source = self._pmx_source()
        forced2 = manifest.build_manifest_info(source, {"id": "pmxcard", "name": "P"}, fmt="2")
        self.assertEqual(forced2["manifest"]["version"], 2)
        self.assertEqual(forced2["manifest"]["contents"]["anim"]["type"], "pmx")

    def test_hint_only_written_in_v3(self):
        hint = {
            "names": ["HK416"],
            "motionGroups": ["Idle"],
            "paramSig": "sha1:" + "b" * 40,
            "textureCount": 2,
            "preferredModelId": "hk416_full",
            "params": ["ParamAngleX"],
            "paramSource": "cdi3",
        }
        v3 = self._minimal_info(fmt="3", live2d_hint=hint)["manifest"]
        self.assertEqual(v3["contents"]["live2dHint"], hint)
        v2 = self._minimal_info(fmt="2", live2d_hint=hint)["manifest"]
        self.assertNotIn("live2dHint", v2["contents"], "v2 manifest 不写 live2dHint")

    def test_hint_from_meta_and_filtering(self):
        hint = {
            "names": ["HK416", 123],
            "motionGroups": ["Idle"],
            "paramSig": "sha1:x",
            "textureCount": 2,
            "params": ["ParamAngleX"],
            "paramSource": "cdi3",
            "unknownKey": "dropped",
        }
        built = manifest.build_manifest(str(H.minimal_src()), {"format": "3", "live2d_hint": hint})
        written = built["contents"]["live2dHint"]
        self.assertEqual(written["names"], ["HK416"])
        self.assertEqual(written["params"], ["ParamAngleX"])
        self.assertEqual(written["paramSource"], "cdi3")
        self.assertNotIn("unknownKey", written)
        self.assertEqual(written["textureCount"], 2)

    def test_gltf_source_auto_v3(self):
        source = os.path.join(self.tmp, "gltf-src")
        os.makedirs(source)
        with open(os.path.join(source, "model.glb"), "wb") as handle:
            handle.write(b"glTF")
        info = manifest.build_manifest_info(source, {"id": "gltfcard", "name": "G"})
        self.assertEqual(info["manifest"]["version"], 3)
        self.assertEqual(info["manifest"]["contents"]["anim"], {"type": "gltf", "model": "model.glb"})
        self.assertEqual(info["extra_files"], {})

    def test_meta_anim_image_block(self):
        source = os.path.join(self.tmp, "img-src")
        os.makedirs(source)
        with open(os.path.join(source, "bg.png"), "wb") as handle:
            handle.write(V.png_header())
        built = manifest.build_manifest(
            source, {"id": "imgcard", "name": "I", "anim": {"type": "image", "model": "bg.png"}}
        )
        self.assertEqual(built["version"], 3)
        self.assertEqual(built["contents"]["anim"]["type"], "image")
        self.assertEqual(built["contents"]["anim"]["model"], "bg.png")

    def test_meta_anim_hide_is_passed_through(self):
        source = self._pmx_source("hide-src")
        built = manifest.build_manifest(
            source,
            {"id": "h", "name": "H", "anim": {"type": "pmx", "hide": ["影", "輪郭"]}},
        )
        self.assertEqual(built["version"], 3)
        self.assertEqual(built["contents"]["anim"]["model"], "pmx/model.pmx")
        self.assertEqual(built["contents"]["anim"]["hide"], ["影", "輪郭"])

    def test_pmx_explicit_outside_source(self):
        source = os.path.join(self.tmp, "card-root")
        os.makedirs(source)
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        pmx_path = os.path.join(outside, "Foo.pmx")
        with open(pmx_path, "wb") as handle:
            handle.write(V.make_fake_pmx(["tex\\a.png"]))
        tex_dir = os.path.join(outside, "tex")
        os.makedirs(tex_dir)
        with open(os.path.join(tex_dir, "a.png"), "wb") as handle:
            handle.write(V.png_header())
        info = manifest.build_manifest_info(
            source, {"id": "foo", "name": "Foo"}, fmt="3", pmx=pmx_path
        )
        self.assertEqual(info["manifest"]["contents"]["anim"]["model"], "pmx/Foo.pmx")
        self.assertIn("pmx/Foo.pmx", info["extra_files"])
        self.assertIn("pmx/tex/a.png", info["extra_files"])

    def test_pmx_explicit_relative_to_source(self):
        source = self._pmx_source()
        info = manifest.build_manifest_info(
            source, {"id": "foo", "name": "Foo"}, fmt="3", pmx="model.pmx"
        )
        self.assertEqual(info["manifest"]["contents"]["anim"]["model"], "pmx/model.pmx")

    def test_missing_explicit_pmx_is_reported_by_layout(self):
        source = os.path.join(self.tmp, "empty-src")
        os.makedirs(source)
        info = manifest.build_manifest_info(
            source, {"id": "foo", "name": "Foo"}, fmt="3", pmx="nope.pmx"
        )
        plan = info["pmx_plan"]
        self.assertFalse(plan["found"])
        self.assertTrue(plan["requested"])
        self.assertEqual(info["manifest"]["contents"]["anim"]["model"], "pmx/nope.pmx")
        self.assertTrue(any("PMX 文件不存在" in item for item in plan["errors"]))

    def test_build_manifest_backward_compatible(self):
        built = api.build_manifest(str(H.minimal_src()), {"id": "unit", "name": "x"})
        self.assertEqual(built["version"], 2)
        self.assertEqual(built["id"], "unit")
        # 位置参数 (src, None) 仍然可用
        built2 = manifest.build_manifest(str(H.minimal_src()))
        self.assertEqual(built2["version"], 2)
        self.assertEqual(built2["id"], "minimal-src")

    def test_motion_vmd_is_picked_up(self):
        source = self._pmx_source("pmx-motion")
        motion_dir = os.path.join(source, "motion")
        os.makedirs(motion_dir)
        for name in ("wave.vmd", "breathe.vmd"):
            with open(os.path.join(motion_dir, name), "wb") as handle:
                handle.write(b"Vocaloid Motion Data 0002")
        info = manifest.build_manifest_info(source, {"id": "m", "name": "M"})
        anim = info["manifest"]["contents"]["anim"]
        self.assertEqual(anim["motion"], "pmx/motion/wave.vmd")
        self.assertEqual(anim["idle"], "pmx/motion/breathe.vmd")
        self.assertIn("pmx/motion/wave.vmd", info["extra_files"])
        self.assertIn("pmx/motion/breathe.vmd", info["extra_files"])

    def test_auto_repack_of_v3_source_keeps_v3_and_hint(self):
        """已解包的 v3 素材目录（有 manifest.json v3 / live2dHint）自动继续写 v3。"""
        source = os.path.join(self.tmp, "unpacked-v3")
        os.makedirs(source)
        hint = {
            "names": ["HK416"],
            "motionGroups": ["Idle"],
            "paramSig": "sha1:" + "d" * 40,
            "textureCount": 1,
            "params": ["ParamAngleX"],
            "paramSource": "cdi3",
        }
        with open(os.path.join(source, "manifest.json"), "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "format": "lcard",
                    "version": 3,
                    "id": "old",
                    "name": "old",
                    "contents": {"persona": "persona.txt", "live2dHint": hint},
                },
                handle,
                ensure_ascii=False,
            )
        with open(os.path.join(source, "persona.txt"), "w", encoding="utf-8") as handle:
            handle.write("persona")
        info = manifest.build_manifest_info(source, {"id": "new", "name": "新卡"})
        built = info["manifest"]
        self.assertEqual(built["version"], 3, "v3 素材目录自动重打包不回退到 v2")
        self.assertEqual(built["id"], "new", "id/name 仍以 meta 为准，不沿用旧 manifest")
        self.assertEqual(built["contents"]["live2dHint"], hint)

    def test_v2_source_manifest_does_not_force_v3(self):
        source = os.path.join(self.tmp, "unpacked-v2")
        os.makedirs(source)
        with open(os.path.join(source, "manifest.json"), "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "format": "lcard",
                    "version": 2,
                    "id": "old",
                    "name": "old",
                    "contents": {"voice": {"dir": "vits"}},
                },
                handle,
            )
        with open(os.path.join(source, "persona.txt"), "w", encoding="utf-8") as handle:
            handle.write("persona")
        built = manifest.build_manifest(source, {"id": "new", "name": "新卡"})
        self.assertEqual(built["version"], 2)


class ConstantsTests(unittest.TestCase):
    def test_v3_constants(self):
        self.assertEqual(constants.WRITE_FORMAT_VERSION, 3)
        self.assertEqual(constants.SUPPORTED_FORMAT_VERSIONS, (1, 2, 3))
        self.assertEqual(constants.ANIM_TYPES, ("pmx", "gltf", "image"))
        self.assertEqual(constants.REPORT_FILE, "report.json")
        self.assertEqual(constants.RIG_FILE, "rig.json")
        self.assertEqual(constants.EXPRESSIONS_FILE, "expressions.json")
        self.assertEqual(constants.MATERIALS_FILE, "materials.json")
        self.assertEqual(constants.IDLE_FILE, "idle.json")
        self.assertIn("anim", constants.CONTENTS_KNOWN_KEYS)
        self.assertIn("live2dHint", constants.CONTENTS_KNOWN_KEYS)
        self.assertEqual(constants.TEXTURE_BUDGET_BYTES, 128 * 1024 * 1024)
        self.assertEqual(constants.TEXTURE_MAX_SIDE, 2048)

    def test_pmxlayout_refs_parser(self):
        data = V.make_fake_pmx(["a\\b.png", "c.png"])
        # 直接走字节解析：写临时文件
        tmp = H.temp_dir(self)
        path = os.path.join(tmp, "x.pmx")
        with open(path, "wb") as handle:
            handle.write(data)
        self.assertEqual(pmxlayout.pmx_texture_refs(path), ["a\\b.png", "c.png"])

    def test_pmxlayout_rejects_garbage(self):
        tmp = H.temp_dir(self)
        path = os.path.join(tmp, "bad.pmx")
        with open(path, "wb") as handle:
            handle.write(b"NOTPMX")
        with self.assertRaises(pmxlayout.PmxParseError):
            pmxlayout.pmx_texture_refs(path)

    def test_pmxlayout_truncated_pmx_raises(self):
        tmp = H.temp_dir(self)
        path = os.path.join(tmp, "cut.pmx")
        with open(path, "wb") as handle:
            handle.write(V.make_fake_pmx(["a.png"])[:30])
        with self.assertRaises(pmxlayout.PmxParseError):
            pmxlayout.pmx_texture_refs(path)


if __name__ == "__main__":
    unittest.main()
