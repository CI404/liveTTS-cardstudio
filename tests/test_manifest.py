# -*- coding: utf-8 -*-
"""manifest 归一化 / v2 构建（SPEC §2.0、§5.2、§7.1、§7.2、§7.3）。"""

import json
import os
import shutil
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _path in (_ROOT, _HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import _helpers as H  # noqa: E402
from core import api, constants, manifest  # noqa: E402


class NormalizeTests(unittest.TestCase):
    def test_v1_without_voice(self):
        raw = {
            "format": "lcard",
            "version": 1,
            "id": "legacy1",
            "name": "旧版无语音卡",
            "subtitle": "v1",
            "author": "CardStudio",
            "createdAt": "2026-11-27T13:00:23Z",
            "contents": {
                "live2d": {"entry": "live2d/minimal.model3.json"},
                "persona": "persona.txt",
            },
        }
        normalized = manifest.normalize(raw)
        self.assertEqual(normalized["version"], 2, "归一化后一律按 v2 结构")
        self.assertEqual(normalized["source_version"], 1)
        avatar = normalized["contents"]["avatar"]
        self.assertTrue(avatar["present"])
        self.assertEqual(avatar["type"], "live2d")
        self.assertEqual(avatar["entry"], "live2d/minimal.model3.json")
        self.assertEqual(avatar["viewHint"], "auto", "v1 缺 viewHint 归一化为 auto")
        voice = normalized["contents"]["voice"]
        self.assertFalse(voice["present"])
        self.assertEqual(voice["dir"], "")
        self.assertEqual(voice["sampleRate"], 0)
        self.assertEqual(normalized["contents"]["persona"], "persona.txt")
        self.assertIsNone(normalized["contents"]["lines"])

    def test_v1_live2d_without_entry_is_absent(self):
        raw = {
            "format": "lcard",
            "version": 1,
            "id": "x",
            "name": "x",
            "contents": {"live2d": {}, "persona": "persona.txt"},
        }
        normalized = manifest.normalize(raw)
        self.assertFalse(
            normalized["contents"]["avatar"]["present"],
            "v1 的 live2d.entry 为空时整块视为不存在（CM:1511-1517）",
        )

    def test_v1_with_vits(self):
        raw = {
            "format": "lcard",
            "version": 1,
            "id": "legacy2",
            "name": "旧版带语音卡",
            "contents": {
                "live2d": {"entry": "live2d/minimal.model3.json", "viewHint": "full"},
                "vits": {"dir": "vits", "sampleRate": 22050},
                "persona": "persona.txt",
                "lines": "lines.json",
            },
        }
        normalized = manifest.normalize(raw)
        self.assertEqual(normalized["source_version"], 1)
        self.assertEqual(normalized["contents"]["avatar"]["viewHint"], "full")
        voice = normalized["contents"]["voice"]
        self.assertTrue(voice["present"])
        self.assertEqual(voice["dir"], "vits")
        self.assertEqual(voice["sampleRate"], 22050)
        self.assertEqual(normalized["contents"]["lines"], "lines.json")

    def test_v2_roundtrip(self):
        raw = H.default_manifest()
        normalized = manifest.normalize(raw)
        self.assertEqual(normalized["version"], 2)
        self.assertEqual(normalized["source_version"], 2)
        contents = normalized["contents"]
        self.assertEqual(contents["avatar"]["entry"], "live2d/minimal.model3.json")
        self.assertEqual(contents["avatar"]["viewHint"], "bust")
        self.assertEqual(contents["voice"]["dir"], "vits")
        self.assertEqual(contents["voice"]["sampleRate"], 22050)
        self.assertEqual(contents["persona"], "persona.txt")
        self.assertEqual(contents["lines"], "vits/lines.json")

    def test_v2_type_and_viewhint_defaults(self):
        raw = {
            "format": "lcard",
            "version": 2,
            "id": "x",
            "name": "x",
            "contents": {
                "avatar": {"entry": "live2d/x.model3.json"},
                "voice": {"dir": "vits"},
            },
        }
        normalized = manifest.normalize(raw)
        avatar = normalized["contents"]["avatar"]
        self.assertEqual(avatar["type"], "live2d", "type 缺失按 live2d")
        self.assertEqual(avatar["viewHint"], "auto", "viewHint 缺失按 auto")
        self.assertEqual(normalized["contents"]["voice"]["sampleRate"], 0)

    def test_voice_has_priority_over_vits(self):
        raw = {
            "format": "lcard",
            "version": 2,
            "id": "x",
            "name": "x",
            "contents": {
                "voice": {"dir": "voice", "sampleRate": 48000},
                "vits": {"dir": "vits", "sampleRate": 22050},
            },
        }
        normalized = manifest.normalize(raw)
        self.assertEqual(normalized["contents"]["voice"]["dir"], "voice")
        self.assertEqual(normalized["contents"]["voice"]["sampleRate"], 48000)

    def test_invalid_view_hint_falls_back_to_auto(self):
        raw = H.default_manifest()
        raw["contents"]["avatar"]["viewHint"] = "side"
        self.assertEqual(manifest.normalize(raw)["contents"]["avatar"]["viewHint"], "auto")

    def test_persona_empty_string_is_undeclared(self):
        raw = H.default_manifest()
        raw["contents"]["persona"] = ""
        self.assertIsNone(manifest.normalize(raw)["contents"]["persona"])

    def test_non_string_path_field_is_dropped(self):
        raw = H.default_manifest()
        raw["contents"]["persona"] = 123
        self.assertIsNone(manifest.normalize(raw)["contents"]["persona"])

    def test_fixture_normalization(self):
        """用真实夹具反推归一化结果（v1 无语音 / v1 带 vits / v2）。"""
        no_voice = api.inspect(str(H.sample("legacy-v1-no-voice.lcard")))["normalized_manifest"]
        self.assertEqual(no_voice["source_version"], 1)
        self.assertFalse(no_voice["contents"]["voice"]["present"])

        with_vits = api.inspect(str(H.sample("legacy-v1-with-vits.lcard")))["normalized_manifest"]
        self.assertEqual(with_vits["source_version"], 1)
        self.assertTrue(with_vits["contents"]["voice"]["present"])
        self.assertEqual(with_vits["contents"]["voice"]["sampleRate"], 22050)

        v2 = api.inspect(str(H.sample("minimal.lcard")))["normalized_manifest"]
        self.assertEqual(v2["source_version"], 2)
        self.assertEqual(v2["version"], 2)


class BuildManifestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)

    def test_build_from_minimal_src(self):
        built = api.build_manifest(str(H.minimal_src()), None)
        self.assertEqual(built["format"], "lcard")
        self.assertEqual(built["version"], 2, "只写整数 2")
        self.assertIsInstance(built["version"], int)
        self.assertEqual(built["id"], "minimal-src", "缺省 id 来自目录名")
        self.assertEqual(built["name"], "minimal-src")
        contents = built["contents"]
        self.assertEqual(contents["persona"], "persona.txt")
        self.assertEqual(contents["lines"], "vits/lines.json", "规避布局：必须指向语音目录")
        self.assertEqual(contents["voice"]["dir"], "vits")
        self.assertEqual(contents["voice"]["sampleRate"], 22050, "sampleRate 取自 meta.json 真值")
        self.assertEqual(contents["avatar"]["type"], "live2d")
        self.assertEqual(contents["avatar"]["entry"], "live2d/minimal.model3.json")
        self.assertEqual(contents["avatar"]["viewHint"], "bust", "打包器不写 auto")
        self.assertNotIn("checks", built)
        self.assertNotIn("minAppVersion", built)
        self.assertRegex(built["createdAt"], constants.CREATED_AT_PATTERN)

    def test_build_with_user_meta(self):
        built = api.build_manifest(
            str(H.minimal_src()),
            {
                "id": "my_role",
                "name": "我的角色",
                "subtitle": "副标题",
                "author": "作者",
                "view_hint": "full",
            },
        )
        self.assertEqual(built["id"], "my_role")
        self.assertEqual(built["name"], "我的角色")
        self.assertEqual(built["subtitle"], "副标题")
        self.assertEqual(built["author"], "作者")
        self.assertEqual(built["contents"]["avatar"]["viewHint"], "full")

    def test_build_never_writes_auto_view_hint(self):
        for value in ("auto", "side", "", None):
            built = api.build_manifest(str(H.minimal_src()), {"view_hint": value})
            self.assertEqual(built["contents"]["avatar"]["viewHint"], "bust")

    def test_build_does_not_clean_invalid_id(self):
        built = api.build_manifest(str(H.minimal_src()), {"id": "星野爱", "name": "x"})
        self.assertEqual(built["id"], "星野爱", "禁止静默截断/清洗非法 id（SPEC §2.2）")

    def test_build_reads_sample_rate_from_meta(self):
        source = os.path.join(self.tmp, "src")
        shutil.copytree(str(H.minimal_src()), source)
        meta_path = os.path.join(source, "vits", "meta.json")
        with open(meta_path, "r", encoding="utf-8") as handle:
            meta = json.load(handle)
        meta["sample_rate"] = 48000
        with open(meta_path, "w", encoding="utf-8") as handle:
            json.dump(meta, handle, ensure_ascii=False, indent=2)
        built = api.build_manifest(source, {"id": "unit", "name": "x"})
        self.assertEqual(built["contents"]["voice"]["sampleRate"], 48000)

    def test_build_ignores_existing_manifest(self):
        source = os.path.join(self.tmp, "src2")
        shutil.copytree(str(H.minimal_src()), source)
        with open(os.path.join(source, "manifest.json"), "w", encoding="utf-8") as handle:
            json.dump({"format": "lcard", "version": 1, "id": "old", "name": "old"}, handle)
        built = api.build_manifest(source, {"id": "new", "name": "新卡"})
        self.assertEqual(built["id"], "new")
        self.assertEqual(built["version"], 2)

    def test_build_without_voice(self):
        source = os.path.join(self.tmp, "src3")
        os.makedirs(source)
        shutil.copy(str(H.minimal_src() / "persona.txt"), os.path.join(source, "persona.txt"))
        built = api.build_manifest(source, {"id": "unit", "name": "x"})
        self.assertNotIn("voice", built["contents"])
        self.assertEqual(built["contents"]["persona"], "persona.txt")
        self.assertNotIn("lines", built["contents"])

    def test_build_with_only_voice_lines_mirror(self):
        source = os.path.join(self.tmp, "src4")
        shutil.copytree(str(H.minimal_src()), source, ignore=shutil.ignore_patterns("lines.json"))
        with open(os.path.join(source, "vits", "lines.json"), "wb") as handle:
            handle.write(b'{"lines": []}')
        built = api.build_manifest(source, {"id": "unit", "name": "x"})
        self.assertEqual(built["contents"]["lines"], "vits/lines.json")

    def test_id_validator(self):
        self.assertTrue(manifest.is_valid_id("abc"))
        self.assertTrue(manifest.is_valid_id("a_b-c9"))
        self.assertTrue(manifest.is_valid_id("9"))
        self.assertFalse(manifest.is_valid_id("Xya"))
        self.assertFalse(manifest.is_valid_id("星野爱"))
        self.assertFalse(manifest.is_valid_id(""))
        self.assertFalse(manifest.is_valid_id("a" * 33))
        # 保留名本身符合字符集，由 E2007 单独判定
        self.assertIn("_import", constants.RESERVED_IDS)
        self.assertIn("builtin", constants.RESERVED_IDS)

    def test_default_id_from_directory_name(self):
        self.assertEqual(manifest.default_id_from_dir("minimal-src"), "minimal-src")
        self.assertEqual(manifest.default_id_from_dir("My Role"), "my-role")
        self.assertFalse(
            manifest.is_valid_id(manifest.default_id_from_dir("我的角色")),
            "中文目录名生成非法 id 时由校验报 E2006，不做静默清洗",
        )

    def test_dumps_is_utf8_without_bom(self):
        data = manifest.dumps(api.build_manifest(str(H.minimal_src()), {"id": "unit", "name": "中文"}))
        self.assertFalse(data.startswith(b"\xef\xbb\xbf"))
        self.assertIn("中文".encode("utf-8"), data, "ensure_ascii=False：中文不转义")
        self.assertEqual(json.loads(data.decode("utf-8"))["id"], "unit")


if __name__ == "__main__":
    unittest.main()
